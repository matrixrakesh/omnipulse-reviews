# Architecture Overview

## 1. Canonical Data Layer
All platform adapters normalize incoming feedback into `RawReview` (`src/schemas.py`). Downstream LLM analysis never depends on source-specific payloads.

## 2. Structured Extraction (Pydantic v2)
Each review is classified into `ReviewInsight` with:
- `sentiment`: `positive` | `negative` | `neutral`
- `issues`: Multi-label list (`delivery`, `quality`, `pricing`, `usability`, `performance`, `support`, `missing_feature_or_item`, `none`)
- `urgency`: `high` | `medium` | `low`
- `requires_followup`: boolean flag
- `actionable_summary`: concise one-sentence summary

## 3. Concurrency & Reliability
- Bound outbound LLM requests with `asyncio.Semaphore` to avoid HTTP 429 rate limits.
- Apply exponential backoff retries (`tenacity`) for transient API errors.
- Route unparseable responses to a Dead Letter Queue (DLQ) rather than failing the batch.
- Deduplicate reviews by `review_id` before sending them to the LLM.
