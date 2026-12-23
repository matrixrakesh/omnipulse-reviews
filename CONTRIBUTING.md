# Contributing to OmniPulse Reviews

Thank you for contributing to `omnipulse-reviews`.

## Workflow

1. Fork the repository and create a feature branch (`git checkout -b feat/your-feature`).
2. Keep platform-specific ingestion logic isolated inside `src/adapters/`.
3. Ensure every adapter returns a list of `RawReview` Pydantic objects.
4. Use type hints and `async`/`await` for all network I/O.
5. Open a pull request with a concise description of your change.
