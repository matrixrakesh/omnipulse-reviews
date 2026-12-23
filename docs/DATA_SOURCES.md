# Data Sources & Adapters

All adapters live under `src/adapters/`, use `async`/`await` (or wrap blocking calls via `asyncio.to_thread`), and return `list[RawReview]`.

## Status Summary

| Source | Adapter | Auth | Status |
| --- | --- | --- | --- |
| `apple_appstore` | `src/adapters/appstore.py` | None (public RSS JSON feed) | Implemented |
| `google_play` | `src/adapters/playstore.py` | None (`google-play-scraper`) | Implemented |
| `csv` | `src/adapters/csv_loader.py` | None (local file or inline string) | Implemented |
| `youtube` | — | YouTube Data API v3 key | Planned (not yet implemented) |

## Apple App Store (Implemented)
- **Adapter:** `src/adapters/appstore.py` (`AppStoreAdapter`; wrapper: `fetch_appstore_reviews`)
- **Auth:** None required
- **Endpoint:** `https://itunes.apple.com/{country}/rss/customerreviews/id={app_id}/sortBy=mostRecent/json`
- **Resilience:** Uses `httpx.AsyncClient` and defensive `.get()` parsing; handles single-entry dict payloads, skips app metadata/malformed entries, and defaults missing authors to `"Anonymous"`.
- **Parameters (`POST /ingest`):** `app_id` *(required)*, `country` (default `"in"`), `timeout` (default `10.0`).

## Google Play Store (Implemented)
- **Adapter:** `src/adapters/playstore.py` (`PlayStoreAdapter`; wrapper: `fetch_playstore_reviews`)
- **Auth:** None required
- **Implementation:** Wraps synchronous `google-play-scraper` calls via `asyncio.to_thread` to keep the event loop non-blocking.
- **Parameters (`POST /ingest`):** `app_id` *(required)*, `lang` (`"en"`), `country` (`"in"`), `count` (`100`), `sort` (`"newest"` | `"most_relevant"` | `"rating"`).

## CSV Loader (Implemented)
- **Adapter:** `src/adapters/csv_loader.py` (`CsvReviewAdapter`; wrappers: `load_csv_reviews`, `parse_csv_reviews`)
- **Auth:** None required
- **Features:** Case-insensitive header alias matching (`id`/`review_id`, `author`/`user`/`reviewer`, `rating`/`score`/`stars`, `text`/`review`/`content`/`comment`/`body`, `timestamp`/`date`/`created_at`), custom `column_map` overrides, UTF-8 BOM handling, and deterministic SHA-256 fallback IDs when no ID column is present.
- **Parameters (`POST /ingest`):** `csv_content` **or** `file_path` *(one required)*, `source_label` (`"csv"`), `column_map` (dict), `encoding` (`"utf-8"`).

## YouTube Data API v3 (Planned — Not Yet Implemented)
- Planned adapter for ingesting video comments via `commentThreads.list`.
- Will require a Google Cloud project with YouTube Data API v3 enabled and an API key.

## Adding a Custom Adapter
1. Create `src/adapters/<source>.py`.
2. Subclass `BaseReviewAdapter` (`src/adapters/base.py`), set `source_name`, and implement `async def fetch(self, **params) -> list[RawReview]`, mapping fields to `RawReview` (`source`, `review_id`, `author`, `rating`, `text`, `timestamp`).
3. Wrap any blocking I/O in `asyncio.to_thread`.
4. Export the adapter class from `src/adapters/__init__.py` and register it in `build_default_registry()` (`src/adapters/registry.py`).
5. Add the new source name to `IngestRequest.source` (`src/schemas.py`).
6. Add mocked offline unit tests in `tests/test_adapters.py`.
