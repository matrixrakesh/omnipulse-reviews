# OmniPulse — Async Multi-Source Review Analysis & Insights Engine

A generic, platform-agnostic review intelligence engine built with Python, `asyncio`, Pydantic v2, FastAPI, and LLMs. It ingests live customer reviews from multiple sources (Apple App Store, Google Play Store, CSVs, and YouTube Data API v3), normalizes them into a canonical schema, extracts structured multi-label insights with bounded concurrency, and serves real-time manager summaries.

## Screenshots

### Dashboard Overview (KPIs, Ingest & Analyze, SSE Summary, Charts)
![OmniPulse Dashboard Overview](docs/screenshots/dashboard-overview.png)

### Full Dashboard & Analyzed Reviews Table
![OmniPulse Full Dashboard](docs/screenshots/dashboard-full.png)

### FastAPI Interactive OpenAPI Docs (`/docs`)
![OmniPulse API Docs](docs/screenshots/api-docs.png)

## Documentation

- [INSTALL.md](INSTALL.md) — Step-by-step installation, free-tier Gemini/Groq setup, and troubleshooting
- [docs/API.md](docs/API.md) — Full endpoint reference, request/response schemas, and SSE event format
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System design, deduplication, concurrency, and reliability model
- [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) — Adapter status, parameters, and custom adapter guide
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development workflow and PR checks

## Architecture

```text
[Apple App Store]  [Google Play]  [CSV]  [YouTube API]
        \              |           /         /
         +-------------+----------+---------+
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
├── .github/
│   └── workflows/
│       └── ci.yml
├── docs/
│   ├── API.md
│   ├── ARCHITECTURE.md
│   ├── DATA_SOURCES.md
│   └── screenshots/
│       ├── api-docs.png
│       ├── dashboard-full.png
│       └── dashboard-overview.png
├── frontend/
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── api/
│       │   └── client.js
│       ├── components/
│       │   ├── Charts.jsx
│       │   ├── IngestPanel.jsx
│       │   ├── KpiCards.jsx
│       │   ├── ReviewsTable.jsx
│       │   └── SummaryStream.jsx
│       ├── App.jsx
│       ├── index.css
│       └── main.jsx
├── src/
│   ├── __init__.py
│   ├── config.py
│   ├── schemas.py
│   ├── store.py
│   ├── pipeline.py
│   ├── main.py
│   └── adapters/
│       ├── __init__.py
│       ├── base.py
│       ├── registry.py
│       ├── appstore.py
│       ├── playstore.py
│       ├── csv_loader.py
│       └── youtube.py
├── tests/
│   ├── conftest.py
│   ├── test_schemas.py
│   ├── test_adapters.py
│   ├── test_store.py
│   ├── test_pipeline.py
│   └── test_api.py
├── .env.example
├── CONTRIBUTING.md
├── INSTALL.md
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Quick Start

For full OS-specific instructions and troubleshooting, see [INSTALL.md](INSTALL.md).

```bash
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Add GEMINI_API_KEY (default) or GROQ_API_KEY
```

## Run the FastAPI Service

```bash
uvicorn src.main:app --reload
```

Interactive Swagger docs: `http://127.0.0.1:8000/docs`

## Run the React Frontend

```bash
cd frontend
cp .env.example .env       # Points VITE_API_BASE_URL to http://127.0.0.1:8000
npm install
npm run dev
```

Open `http://127.0.0.1:5173` in your browser (CORS is preconfigured for `localhost:5173` and `127.0.0.1:5173` via `CORS_ORIGINS`). Includes Light/Dark theme toggle, KPI coverage cards, segmented multi-source ingest tabs, instant Recharts visualizations, filterable Reviews/DLQ tables, and a live Markdown-formatted SSE executive summary with copy support.

### API Endpoints

- `GET /health` — Service status, active store backend, provider/model config (no secrets), and stored record counts.
- `GET /dashboard` — Aggregated metrics, analyzed reviews, DLQ records, and registered sources for the dashboard (optional `?source=` and `?include_resolved=` filters).
- `POST /ingest` — Fetches reviews from an adapter (`apple_appstore`, `google_play`, `csv`, or `youtube`), validates strictly via discriminated Pydantic v2 request schemas (`extra="forbid"`, returning `422` on invalid/unknown fields), normalizes to `RawReview`, and deduplicates by `(source, review_id)`.
- `POST /analyze` — Runs bounded async LLM classification with retries and DLQ isolation, returning aggregated metrics, insights, and DLQ records.
- `GET /summary/stream` — Streams a stakeholder summary via Server-Sent Events (SSE) with disconnect handling.

See [docs/API.md](docs/API.md) for complete payload schemas and status codes.

## Run Tests & Linting (Offline)

All unit and API tests mock HTTP and LLM calls so they run offline without API keys:

```bash
ruff check .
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
