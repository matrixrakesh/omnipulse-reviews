# OmniPulse — Async Multi-Source Review Analysis & Insights Engine

A generic, platform-agnostic review intelligence engine built with Python, `asyncio`, Pydantic v2, FastAPI, and LLMs. It ingests live customer reviews from multiple sources (Apple App Store, Google Play Store, YouTube, CSVs), normalizes them into a canonical schema, extracts structured multi-label insights with bounded concurrency, and serves real-time manager summaries.

## Architecture

```text
[Apple App Store]  [Google Play]  [YouTube API]  [CSV]
        \              |              /            /
         +--------------+--------------+------------+
                        v
            Canonical RawReview Schema
                        |
                        v
       Bounded Async Worker Pool (Semaphore)
                        |
                        v
       LLM Structured Extraction (Pydantic v2)
                        |
                        v
        Aggregated Analytics & SSE Streaming
```

## Project Structure

```text
omnipulse-reviews/
├── docs/
│   ├── ARCHITECTURE.md
│   └── DATA_SOURCES.md
├── src/
│   ├── __init__.py
│   ├── config.py
│   ├── schemas.py
│   ├── store.py
│   ├── pipeline.py
│   ├── main.py
│   └── adapters/
│       ├── __init__.py
│       ├── appstore.py
│       ├── playstore.py
│       └── csv_loader.py
├── tests/
│   ├── conftest.py
│   ├── test_schemas.py
│   ├── test_adapters.py
│   ├── test_pipeline.py
│   └── test_api.py
├── .env.example
├── CONTRIBUTING.md
├── requirements.txt
└── README.md
```

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Set LLM_PROVIDER, LLM_API_KEY, and LLM_MODEL
```

## Run the FastAPI Service

```bash
uvicorn src.main:app --reload
```

### API Endpoints

- `GET /health` — Service status, active store backend, provider/model config (no secrets), and stored record counts.
- `POST /ingest` — Fetches reviews from an adapter (`apple_appstore`, `google_play`, or `csv`), normalizes to `RawReview`, and deduplicates by `(source, review_id)`.
- `POST /analyze` — Runs bounded async LLM classification with retries and DLQ isolation, returning aggregated metrics, insights, and DLQ records.
- `GET /summary/stream` — Streams a stakeholder summary via Server-Sent Events (SSE).

Example requests:

```bash
# Health check (works without an LLM API key)
curl http://127.0.0.1:8000/health

# Ingest Apple App Store reviews
curl -X POST http://127.0.0.1:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"source": "apple_appstore", "params": {"app_id": "434613896", "country": "in"}}'

# Ingest Google Play reviews
curl -X POST http://127.0.0.1:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"source": "google_play", "params": {"app_id": "com.example.app", "count": 50}}'

# Ingest inline CSV content (or pass params.file_path)
curl -X POST http://127.0.0.1:8000/ingest \
  -H "Content-Type: application/json" \
  -d '{"source": "csv", "params": {"csv_content": "review_id,rating,text\n1,5,Great app!"}}'

# Analyze unanalyzed reviews in the store (requires LLM key in .env)
curl -X POST http://127.0.0.1:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"only_unanalyzed": true}'

# Stream SSE manager summary (requires LLM key in .env)
curl -N http://127.0.0.1:8000/summary/stream
```

## Run Tests (Offline)

All unit and API tests mock HTTP and LLM calls so they run offline without API keys:

```bash
python -m pytest -v
```

## Test Live App Store Ingestion (No API Key Required)

```python
import asyncio
from src.adapters.appstore import fetch_appstore_reviews

async def main():
    reviews = await fetch_appstore_reviews(app_id="434613896", country="in")
    print(f"Fetched {len(reviews)} live reviews!")

asyncio.run(main())
```
