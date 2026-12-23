# API Reference

Base URL (local development): `http://127.0.0.1:8000`  
Interactive Swagger UI: `http://127.0.0.1:8000/docs`

---

## `GET /health`

Returns service status, active storage backend, configured provider/model (never secrets), and stored record counts. Works without an LLM API key.

**Response `200 OK`:**
```json
{
  "status": "ok",
  "store_backend": "sqlite",
  "llm_provider": "gemini",
  "llm_model": "gemini-2.5-flash",
  "llm_configured": true,
  "counts": {
    "reviews": 12,
    "insights": 10,
    "dlq": 1
  }
}
```

> `counts.dlq` reports the number of **unresolved** DLQ records (`resolved_at IS NULL`).

---

## `POST /ingest`

Fetches reviews from a supported adapter, normalizes them into `RawReview`, and deduplicates by `(source, review_id)`.

**Request Body:**
```json
{
  "source": "apple_appstore | google_play | csv",
  "params": {}
}
```

### Adapter Parameters

| `source` | Required `params` | Optional `params` |
| --- | --- | --- |
| `apple_appstore` | `app_id` (str) | `country` (default `"in"`), `timeout` (float, default `10.0`) |
| `google_play` | `app_id` (str) | `lang` (`"en"`), `country` (`"in"`), `count` (`100`), `sort` (`"newest"` \| `"most_relevant"` \| `"rating"`) |
| `csv` | `csv_content` (str) **or** `file_path` (str) | `source_label` (`"csv"`), `column_map` (object mapping canonical field → CSV column), `encoding` (`"utf-8"`) |

**Example (CSV inline):**
```bash
curl -X POST http://127.0.0.1:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "source": "csv",
    "params": {
      "csv_content": "review_id,author,rating,text,timestamp\nr-1,Alice,1,Payment failed twice.,2026-12-20T10:00:00Z"
    }
  }'
```

**Response `200 OK`:**
```json
{
  "source": "csv",
  "fetched_count": 1,
  "new_count": 1,
  "duplicate_count": 0,
  "reviews": [
    {
      "source": "csv",
      "review_id": "r-1",
      "author": "Alice",
      "rating": 1,
      "text": "Payment failed twice.",
      "timestamp": "2026-12-20T10:00:00Z"
    }
  ]
}
```

**Error Responses:**
- `422 Unprocessable Entity` — unsupported `source`, missing/invalid `params` (e.g., missing `app_id`, empty CSV input, `count` out of `1..1000`), or unknown extra fields (`extra="forbid"`).
- `400 Bad Request` — runtime adapter errors (e.g., missing CSV text column or unreadable `file_path`).
- `502 Bad Gateway` — upstream HTTP or scraper failure.

---

## `POST /analyze`

Runs bounded async LLM classification (`asyncio.Semaphore` + `tenacity` retries) with per-review DLQ isolation.

**Request Body (all fields optional):**
```json
{
  "reviews": null,
  "source": "csv",
  "limit": 50,
  "only_unanalyzed": true,
  "max_concurrency": 5
}
```
- When `reviews` is provided, analyzes that inline list directly and persists results.
- When `reviews` is omitted/`null`, queries stored reviews using `source`, `limit`, and `only_unanalyzed`.

**Response `200 OK`:**
```json
{
  "metrics": {
    "total_reviews": 1,
    "analyzed_count": 1,
    "dlq_count": 0,
    "sentiment_counts": { "negative": 1 },
    "issue_counts": { "pricing": 1 },
    "urgency_counts": { "high": 1 },
    "high_urgency_items": [],
    "followup_queue": []
  },
  "insights": [],
  "dlq": []
}
```

**Error Responses:**
- `503 Service Unavailable` — no LLM API key configured.
- `422 Unprocessable Entity` — invalid request schema (e.g., `limit` out of `1..1000` or unknown extra fields).

---

## `GET /summary/stream`

Streams a concise stakeholder summary generated from stored insights using **Server-Sent Events (SSE)**. Stops streaming early if the client disconnects.

**Query Parameters:**
- `source` *(optional)* — filter insights and unresolved DLQ items to a single source.

**Example:**
```bash
curl -N "http://127.0.0.1:8000/summary/stream?source=csv"
```

**SSE Events (serialized via typed `SseChunkEvent`, `SseDoneEvent`, and `SseErrorEvent` models):**
- `event: chunk` — partial summary text:
  ```text
  event: chunk
  data: {"text": "Key sentiment trends..."}
  ```
- `event: done` — emitted after completion:
  ```text
  event: done
  data: {"analyzed_count": 10, "dlq_count": 1}
  ```
- `event: error` — emitted if the LLM stream raises an exception:
  ```text
  event: error
  data: {"error_type": "APIConnectionError", "message": "Connection error."}
  ```

**Error Responses:**
- `503 Service Unavailable` — no LLM API key configured.
