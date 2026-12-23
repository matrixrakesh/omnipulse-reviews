# Architecture Overview

OmniPulse is designed as a domain-agnostic review analysis pipeline that separates platform ingestion, persistence/deduplication, bounded LLM extraction, and HTTP/SSE delivery.

## Data Flow

```mermaid
flowchart LR
    A[App Store Adapter] --> N[RawReview]
    B[Play Store Adapter] --> N
    C[CSV Loader Adapter] --> N
    N --> D["ReviewStore\n(source, review_id) dedup"]
    D --> P["Pipeline\nSemaphore + tenacity"]
    P --> L["OpenAICompatibleLLMClient\nstrict JSON Schema / fallback"]
    L -->|Valid ReviewInsight| I["Insights Store\n(updated_at DESC)"]
    L -->|Parse / Exhausted Retry| Q["DLQ Store\n(upsert + resolved_at)"]
    I --> M[AggregatedMetrics]
    Q --> M
    M --> S["FastAPI + SSE\n/health /ingest /analyze /summary/stream"]
```

## 1. Canonical Data Layer (`src/schemas.py`)
All platform adapters normalize incoming feedback into `RawReview`. Downstream LLM analysis never depends on source-specific payloads.

Core extraction output (`ReviewInsight`):
- `sentiment`: `positive` | `negative` | `neutral`
- `issues`: multi-label list (`delivery`, `quality`, `pricing`, `usability`, `performance`, `support`, `missing_feature_or_item`, `none`)
- `urgency`: `high` | `medium` | `low`
- `requires_followup`: boolean flag
- `actionable_summary`: concise one-sentence summary (`max_length=180`)

## 2. Deduplication & Persistence (`src/store.py`)
`InMemoryReviewStore` and `SQLiteReviewStore` (WAL mode with automatic legacy schema migration) inherit from `BaseReviewStore(ABC)` (`ReviewStore` alias preserved for typing compatibility):
- **Reviews:** deduplicated by composite key `(source, review_id)`.
- **Insights:** upserted by `(source, review_id)` with `updated_at` (ISO-8601 UTC) and queried deterministically via `ORDER BY updated_at DESC`.
- **Dead Letter Queue (DLQ):** deduplicated by `(source, review_id)` via upsert that accumulates `attempts`, records `last_error` and `updated_at`, preserves `failed_at`, and automatically sets `resolved_at` when a later analysis succeeds.

## 3. Adapters & Registry (`src/adapters/`)
- `BaseReviewAdapter(ABC)` (`src/adapters/base.py`) defines `source_name` and `async def fetch(**params) -> list[RawReview]`.
- Concrete subclasses: `AppStoreAdapter`, `PlayStoreAdapter`, and `CsvReviewAdapter` (with module-level wrapper functions preserved for backward compatibility).
- `AdapterRegistry` (`src/adapters/registry.py`) maps canonical source names to adapter instances so `POST /ingest` dispatches dynamically without `if/elif` chains.

## 4. Pipeline & LLM Abstraction (`src/pipeline.py`)
- **`ReviewPipeline`** encapsulates deduplication (`deduplicate_in_batch`, `deduplicate_reviews`), bounded async classification (`_classify_one`, `analyze_reviews`), metric aggregation (`@staticmethod aggregate_insights`), and summary streaming (`stream_manager_summary`). Module-level wrapper functions delegate to `ReviewPipeline`.
- **Bounded concurrency:** `asyncio.Semaphore` caps in-flight outbound LLM requests to stay within rate limits.
- **Retries:** `tenacity.AsyncRetrying` applies exponential backoff with jitter only for transient network/429/5xx errors.
- **Schema enforcement:** `_strict_insight_schema()` recursively enforces `additionalProperties: False` and complete `required` lists across nested objects, arrays, `anyOf`, and `$defs`. If a provider rejects `json_schema`, `OpenAICompatibleLLMClient` falls back to `json_object` mode with strict Pydantic validation.
- **DLQ isolation:** validation errors, malformed JSON, and exhausted retries are routed to the DLQ per review so a single failure never aborts a batch.
- **Provider-agnostic:** works with Gemini, Groq, OpenAI, or any OpenAI-compatible endpoint via `src/config.py` / `.env`.
- **Observability:** `async_timer` logs operation duration/status using `time.perf_counter()`, and `_log_token_usage()` emits structured `llm_usage` JSON logs when providers return token counts.

## 5. API & Streaming Lifecycle (`src/main.py`)
- FastAPI `lifespan` initializes `Settings`, `BaseReviewStore`, `AdapterRegistry`, optional `OpenAICompatibleLLMClient`, and `ReviewPipeline` on `app.state`, and cleanly awaits `llm_client.aclose()` before closing the store on shutdown.
- Dependencies (`get_settings`, `get_store`, `get_adapter_registry`, `get_llm_client`, `get_pipeline`) are injected via `Depends(...)` so endpoints stay thin and easy to override in tests.
- `GET /summary/stream` streams Server-Sent Events (`chunk`, `done`, `error`) and polls `request.is_disconnected()` to stop generation early when a client closes the connection.
