# Contributing to OmniPulse Reviews

Thank you for contributing to `omnipulse-reviews`.

## Setup

Follow [INSTALL.md](INSTALL.md) to set up a Python virtual environment, install dependencies, and configure `.env`.

## Workflow

1. Fork the repository and create a feature branch (`git checkout -b feat/your-feature`).
2. Keep platform-specific ingestion logic isolated inside `src/adapters/` by subclassing `BaseReviewAdapter` and registering in `AdapterRegistry.create_default()`.
3. Ensure every adapter returns `list[RawReview]` and uses `async`/`await` for network I/O (wrap blocking libraries with `asyncio.to_thread`).
4. Keep prompts, schemas, and tests **domain-agnostic** (do not hardcode a single company or vertical).
5. Use Pydantic v2 idioms only (`ConfigDict`, `@field_validator`, `@model_validator`, `model_validate`, `model_validate_json`, `model_dump_json`), set `extra="forbid"` on API request models, and preserve backward compatibility on `RawReview` and `ReviewInsight`.
6. Never commit `.env` files, real API keys, or local SQLite databases.
7. Add offline unit tests mocking HTTP and LLM calls under `tests/`.

## Checks Before Opening a PR

CI (`.github/workflows/ci.yml`) runs both linting and offline tests on Python 3.12:

```bash
ruff check .
python -m pytest -v

# If modifying frontend/
cd frontend && npm run build
```

Open a pull request with a concise summary of your change and test results.
