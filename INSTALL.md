# Installation Guide — OmniPulse Reviews

This guide covers setting up `omnipulse-reviews` locally with free-tier LLM providers (**Gemini** or **Groq**), running the FastAPI server, and verifying everything offline.

---

## 1. Prerequisites

- **Python 3.12+** (Python 3.11+ compatible)
- **Git**
- *(Optional)* A free API key for live LLM analysis & streaming summaries:
  - **Gemini (Free Tier):** [Google AI Studio](https://aistudio.google.com/)
  - **Groq (Free Tier):** [GroqCloud Console](https://console.groq.com/)
  - *(No API key is required for `/health`, `/ingest`, live App Store/Play Store/CSV ingestion, or running the offline test suite.)*

Check your Python version:

```bash
python3 --version
```

---

## 2. Clone the Repository & Create a Virtual Environment

```bash
git clone <your-repo-url> omnipulse-reviews
cd omnipulse-reviews
python3 -m venv .venv
```

Activate the virtual environment:

- **Linux / macOS:**
  ```bash
  source .venv/bin/activate
  ```
- **Windows (PowerShell):**
  ```powershell
  .venv\Scripts\Activate.ps1
  ```
- **Windows (CMD):**
  ```cmd
  .venv\Scripts\activate.bat
  ```

---

## 3. Install Dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

This installs:
- **API & Async HTTP:** `fastapi`, `uvicorn[standard]`, `httpx`
- **Validation & Settings:** `pydantic`, `pydantic-settings`, `python-dotenv`
- **LLM & Reliability:** `openai` (used for OpenAI-compatible endpoints including Gemini & Groq), `tenacity`
- **Optional Scraper:** `google-play-scraper`
- **Testing & Linting:** `pytest`, `pytest-asyncio`, `ruff`

---

## 4. Configure Environment Variables (`.env`)

Copy the template:

```bash
cp .env.example .env
```

> **Never commit `.env` to Git.** It is already ignored by `.gitignore`.

Choose one provider configuration in `.env`:

### Option A: Gemini Free Tier (Recommended Default)
```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_google_ai_studio_key
LLM_MODEL=gemini-2.5-flash
```

### Option B: Groq Free Tier
```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
LLM_MODEL=llama-3.3-70b-versatile
```

### Option C: Local Ollama / vLLM (No Cloud Key)
```env
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=llama3.2
```

### Option D: OpenAI
```env
LLM_PROVIDER=openai
OPENAI_API_KEY=your_openai_api_key
LLM_MODEL=gpt-4o-mini
```

### Optional Runtime Settings
```env
LLM_MAX_CONCURRENCY=5      # Bound concurrent LLM calls (avoid HTTP 429)
LLM_TIMEOUT_SECONDS=30.0
LLM_MAX_RETRIES=3
YOUTUBE_API_KEY=           # Optional: enables live YouTube comment ingestion
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
STORE_BACKEND=sqlite       # sqlite | memory
SQLITE_PATH=data/omnipulse.db  # Required non-empty when STORE_BACKEND=sqlite
LOG_LEVEL=INFO             # DEBUG | INFO | WARNING | ERROR | CRITICAL
```
*(When set, `LLM_BASE_URL` must start with `http://` or `https://`; blank optional values are normalized to `None`.)*

---

## 5. Verify Installation (Offline)

Run linting and the full offline test suite (all HTTP and LLM calls are mocked):

```bash
ruff check .
python -m pytest -v
```

Expected result:
- `ruff check .` → `All checks passed!`
- `pytest -v` → all unit and API tests pass with no API key required.

---

## 6. Start the FastAPI Service

```bash
uvicorn src.main:app --reload
```

Verify the server is running:

```bash
curl http://127.0.0.1:8000/health
```

Interactive OpenAPI docs are available at:
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

See [docs/API.md](docs/API.md) for endpoint payloads and SSE streaming examples.

---

## 7. Run the React Frontend (Optional)

Requires **Node.js 18+** and **npm**.

```bash
cd frontend
cp .env.example .env       # Sets VITE_API_BASE_URL=http://127.0.0.1:8000
npm install
npm run dev
```

Open `http://127.0.0.1:5173` in your browser while the FastAPI backend is running on port `8000`.

To verify a production build:
```bash
npm run build
```

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `503 Service Unavailable` on `/analyze` or `/summary/stream` | No LLM API key detected in `.env` or environment | Set `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, or `LLM_API_KEY` matching `LLM_PROVIDER`, then restart `uvicorn`. |
| `ModuleNotFoundError: No module named 'src'` | Running commands outside the project root or wrong interpreter | Run from the repo root using `python -m pytest` / `uvicorn src.main:app` inside `.venv`. |
| HTTP `429` / frequent retries on free tiers | Concurrency exceeds provider RPM quota | Lower `LLM_MAX_CONCURRENCY` (e.g., `2` or `3`) and increase `LLM_TIMEOUT_SECONDS` in `.env`. |
| `PermissionError` or SQLite error on `data/omnipulse.db` | Unwritable `SQLITE_PATH` directory | Point `SQLITE_PATH` to a writable path or set `STORE_BACKEND=memory` for ephemeral runs. |
| PowerShell blocks `Activate.ps1` | Windows script execution policy | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` or invoke `.venv\Scripts\python.exe` directly. |
| `ruff: command not found` | Virtual environment not activated | Activate `.venv` or run `.venv/bin/ruff check .`. |
| `npm install` stalls on Ubuntu / Node 18 | IPv6 resolution stall with `npm@9` | Run from inside `frontend/` with `NODE_OPTIONS=--dns-result-order=ipv4first npm install`. |
