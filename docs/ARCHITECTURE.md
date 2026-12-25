# Architecture Overview

OmniPulse is designed as a domain-agnostic review analysis pipeline that separates platform ingestion, persistence/deduplication, bounded LLM extraction, and HTTP/SSE delivery.

## Data Flow

```mermaid
flowchart LR
    A[App Store Adapter] --> N[RawReview]
    B[Play Store Adapter] --> N
    C[CSV Loader Adapter] --> N
    Y[YouTube Adapter] --> N
    N --> D["ReviewStore\n(source, review_id) dedup"]
    D --> P["Pipeline\nSemaphore + tenacity"]
    P --> L["OpenAICompatibleLLMClient\nstrict JSON Schema / fallback"]
    L -->|Valid ReviewInsight| I["Insights Store\n(updated_at DESC)"]
    L -->|Parse / Exhausted Retry| Q["DLQ Store\n(upsert + resolved_at)"]
    I --> M[AggregatedMetrics]
    Q --> M
    M --> S["FastAPI + CORS + SSE\n/health /dashboard /ingest /analyze /summary/stream"]
    S --> UI["React Dashboard\nVite + Recharts"]
```

## 1. Canonical Data Layer & Validation (`src/schemas.py`, `src/config.py`)
All platform adapters normalize incoming feedback into `RawReview`. Downstream LLM analysis never depends on source-specific payloads. Pydantic v2 validation is enforced consistently across boundaries (`ConfigDict`, `@field_validator`, `@model_validator`, `model_validate_json`, `model_dump_json`):
- **Strict request models:** `IngestRequest` is a discriminated union (`AppStoreIngestRequest | PlayStoreIngestRequest | CsvIngestRequest` on `source`) with `extra="forbid"` on request and param models (`AppStoreIngestParams`, `PlayStoreIngestParams`, `CsvIngestParams`, `AnalyzeRequest`). Unknown fields and invalid parameters fail fast with HTTP `422`.
- **Configuration (`Settings`):** encapsulates provider presets (`PROVIDER_BASE_URLS`, `PROVIDER_DEFAULT_MODELS` as `ClassVar`), normalizes blank env values to `None`, validates `LLM_BASE_URL` uses `http://` or `https://`, validates `LOG_LEVEL`, and requires non-empty `SQLITE_PATH` when `STORE_BACKEND=sqlite`.
- **Typed telemetry & SSE models:** `PipelineConfig`, `TimerTelemetryEvent`, `TokenUsageEvent`, `SseChunkEvent`, `SseDoneEvent`, and `SseErrorEvent`.

Core extraction output (`ReviewInsight`):
- `sentiment`: `positive` | `negative` | `neutral`
- `issues`: deduplicated multi-label list (`delivery`, `quality`, `pricing`, `usability`, `performance`, `support`, `missing_feature_or_item`, `none`). `"none"` cannot be combined with other issue categories; empty lists (`[]`) are allowed.
- `urgency`: `high` | `medium` | `low`
- `requires_followup`: boolean flag
- `actionable_summary`: concise non-blank one-sentence summary (`max_length=180`)

## 2. Deduplication & Persistence (`src/store.py`)
`InMemoryReviewStore` and `SQLiteReviewStore` (WAL mode with automatic legacy schema migration) inherit from `BaseReviewStore(ABC)` (with `from_settings()` factory classmethod, default `close()`, and `ReviewStore` alias preserved for typing compatibility):
- **Reviews:** deduplicated by composite key `(source, review_id)`.
- **Insights:** upserted by `(source, review_id)` with `updated_at` (ISO-8601 UTC), validated directly via `model_validate_json()` on SQLite reads, and queried deterministically via `ORDER BY updated_at DESC`.
- **Dead Letter Queue (DLQ):** deduplicated by `(source, review_id)` via upsert that accumulates `attempts`, records `last_error` and `updated_at`, preserves `failed_at`, and automatically sets `resolved_at` when a later analysis succeeds.

## 3. Adapters & Registry (`src/adapters/`)
- `BaseReviewAdapter(ABC)` (`src/adapters/base.py`) defines `source_name`, optional `params_model`, `validate_params()`, and `async def fetch(**params) -> list[RawReview]`.
- Concrete subclasses: `AppStoreAdapter` (internal `_AppStoreEntry` model), `PlayStoreAdapter` (internal `_PlayStoreItem` model), `CsvReviewAdapter` (row-level `RawReview` validation with `parse_with_report()` and `last_skipped_rows`), and `YouTubeAdapter` (internal `_YouTubeCommentThread` models with `nextPageToken` pagination and API key redaction). Module-level wrapper functions are preserved for backward compatibility.
- `AdapterRegistry` (`src/adapters/registry.py`) maps canonical source names to adapter instances (via `AdapterRegistry.create_default()`) so `POST /ingest` dispatches dynamically without `if/elif` chains.

## 4. Pipeline & LLM Abstraction (`src/pipeline.py`)
- **`ReviewPipeline`** validates tuning via `PipelineConfig` and encapsulates deduplication (`deduplicate_in_batch`, `deduplicate_reviews`), bounded async classification (`_classify_one`, `analyze_reviews`), metric aggregation (`@staticmethod aggregate_insights`), and summary streaming (`stream_manager_summary`). Module-level wrapper functions delegate to `ReviewPipeline`.
- **Bounded concurrency:** `asyncio.Semaphore` caps in-flight outbound LLM requests to stay within rate limits.
- **Retries:** `tenacity.AsyncRetrying` applies exponential backoff with jitter only for transient network/429/5xx errors.
- **Schema enforcement:** `_strict_insight_schema()` recursively enforces `additionalProperties: False` and complete `required` lists across nested objects, arrays, `anyOf`, and `$defs`. If a provider rejects `json_schema`, `OpenAICompatibleLLMClient` falls back to `json_object` mode with strict Pydantic validation.
- **DLQ isolation:** validation errors, malformed JSON, and exhausted retries are routed to the DLQ per review so a single failure never aborts a batch.
- **Provider-agnostic:** `OpenAICompatibleLLMClient` inherits from `BaseLLMClient(ABC)` (with default `async def aclose()` and `LLMClient` alias) and works with Gemini, Groq, OpenAI, or any OpenAI-compatible endpoint via `src/config.py` / `.env`.
- **Observability:** `TelemetryLogger` encapsulates structured `async_timer` and `llm_usage` JSON logs when providers return token counts.

## 5. API & Streaming Lifecycle (`src/main.py`)
- `ServiceContainer` owns startup/shutdown lifecycle for `Settings`, `BaseReviewStore`, `AdapterRegistry`, optional `BaseLLMClient`, and `ReviewPipeline` attached to `app.state`, cleanly awaiting `llm_client.aclose()` and calling `store.close()`.
- Dependencies (`get_settings`, `get_store`, `get_adapter_registry`, `get_llm_client`, `get_pipeline`) are injected via `Depends(...)` so endpoints stay thin and easy to override in tests.
- `GET /dashboard` returns a single `DashboardResponse` snapshot (`metrics`, `insights`, `dlq`, `counts`, `sources`) with optional `?source=` and `?include_resolved=` filters so the frontend can restore persisted state on refresh.
- `CORSMiddleware` is configured via `CORS_ORIGINS` (defaults to `http://localhost:5173,http://127.0.0.1:5173`).
- `GET /summary/stream` uses `SseFormatter` to stream typed Server-Sent Events (`SseChunkEvent`, `SseDoneEvent`, `SseErrorEvent` serialized via `model_dump_json()`) and polls `request.is_disconnected()` to stop generation early when a client closes the connection.

## 6. React Dashboard (`frontend/`)
- Built with **Vite + React**, **Recharts**, and **lucide-react**, configured via `VITE_API_BASE_URL` (`frontend/.env.example`), using **Plus Jakarta Sans** / **JetBrains Mono** typography and a persisted **Light / Dark theme toggle** (`data-theme`).
- Components: `KpiCards` (coverage progress bar and contextual stats), `Charts` (Sentiment donut with center callout & percentage legend pills, gradient Issue Categories horizontal bar, Urgency Distribution bar, instant rendering & adaptive tooltips), `IngestPanel` (icon-labeled segmented tabs for all 4 adapters + `Run Analysis`), `ReviewsTable` (author initials avatars, source-tinted pills, and filterable **Analyzed Reviews** / **DLQ Records** tabs), and `SummaryStream` (Markdown-lite SSE briefing renderer with copy button and typing indicator).
