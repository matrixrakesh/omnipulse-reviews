# Data Sources & Adapters

All adapters live under `src/adapters/`, use `async`/`await` (or wrap blocking calls via `asyncio.to_thread`), and return `list[RawReview]`.

## Status Summary

| Source | Adapter | Auth | Status |
| --- | --- | --- | --- |
| `apple_appstore` | `src/adapters/appstore.py` | None (public RSS JSON feed) | Implemented |
| `google_play` | `src/adapters/playstore.py` | None (`google-play-scraper`) | Implemented |
| `csv` | `src/adapters/csv_loader.py` | None (local file or inline string) | Implemented |
| `youtube` | `src/adapters/youtube.py` | YouTube Data API v3 key | Implemented |

## Apple App Store (Implemented)
- **Adapter:** `src/adapters/appstore.py` (`AppStoreAdapter`; wrapper: `fetch_appstore_reviews`)
- **Auth:** None required
- **Endpoint:** `https://itunes.apple.com/{country}/rss/customerreviews/id={app_id}/sortBy=mostRecent/json`
- **Resilience:** Uses `httpx.AsyncClient` and internal Pydantic v2 models (`_AppStoreLabel`, `_AppStoreAuthor`, `_AppStoreEntry`); handles single-entry dict payloads, skips app metadata/malformed entries with warning logs, and defaults missing authors to `"Anonymous"`.
- **Parameters (`AppStoreIngestParams`, `extra="forbid"`):** `app_id` *(required)*, `country` (2-char code, default `"in"`), `timeout` (`0 < timeout <= 120`, default `10.0`).

## Google Play Store (Implemented)
- **Adapter:** `src/adapters/playstore.py` (`PlayStoreAdapter`; wrapper: `fetch_playstore_reviews`)
- **Auth:** None required
- **Implementation:** Wraps synchronous `google-play-scraper` calls via `asyncio.to_thread` and validates scraper dicts via `_PlayStoreItem` before mapping to `RawReview` (skipping malformed items safely).
- **Parameters (`PlayStoreIngestParams`, `extra="forbid"`):** `app_id` *(required)*, `lang` (`"en"`), `country` (`"in"`), `count` (`1..1000`, default `100`), `sort` (`"newest"` | `"most_relevant"` | `"rating"`).

## CSV Loader (Implemented)
- **Adapter:** `src/adapters/csv_loader.py` (`CsvReviewAdapter`; wrappers: `load_csv_reviews`, `parse_csv_reviews`)
- **Auth:** None required
- **Features:** Case-insensitive header alias matching (`id`/`review_id`, `author`/`user`/`reviewer`, `rating`/`score`/`stars`, `text`/`review`/`content`/`comment`/`body`, `timestamp`/`date`/`created_at`), custom `column_map` overrides, UTF-8 BOM handling, deterministic SHA-256 fallback IDs when no ID column is present, and skipped-row reporting via `parse_with_report()` / `last_skipped_rows`.
- **Parameters (`CsvIngestParams`, `extra="forbid"`):** `csv_content` **or** `file_path` *(at least one required)*, `source_label` (`"csv"`), `column_map` (dict), `encoding` (`"utf-8"`).

## YouTube Data API v3 (Implemented)
- **Adapter:** `src/adapters/youtube.py` (`YouTubeAdapter`; wrapper: `fetch_youtube_reviews`)
- **Auth:** Requires a Google Cloud YouTube Data API v3 key (`YOUTUBE_API_KEY` in `.env`, or passed per request as `params.api_key`).
- **Endpoint:** `https://www.googleapis.com/youtube/v3/commentThreads` (`part=snippet`, `textFormat=plainText`)
- **Resilience & Pagination:** Uses `httpx.AsyncClient` and internal Pydantic v2 models (`_YouTubeCommentThread`, `_YouTubeThreadSnippet`, `_YouTubeTopLevelComment`, `_YouTubeCommentSnippet`); paginates via `nextPageToken` up to `max_results`, skips blank IDs/text safely, sets `rating=None`, defaults missing authors to `"Anonymous"`, and redacts `api_key` from errors.
- **Parameters (`YouTubeIngestParams`, `extra="forbid"`):** `video_id` *(required)*, `api_key` *(optional override for `YOUTUBE_API_KEY`)*, `max_results` (`1..500`, default `100`), `order` (`"time"` | `"relevance"`, default `"time"`), `timeout` (`0 < timeout <= 120`, default `10.0`).

## Adding a Custom Adapter
1. Create `src/adapters/<source>.py`.
2. Subclass `BaseReviewAdapter` (`src/adapters/base.py`), set `source_name`, and implement `async def fetch(self, **params) -> list[RawReview]`, mapping fields to `RawReview` (`source`, `review_id`, `author`, `rating`, `text`, `timestamp`).
3. Wrap any blocking I/O in `asyncio.to_thread`.
4. Export the adapter class from `src/adapters/__init__.py` and register it in `AdapterRegistry.create_default()` (`src/adapters/registry.py`).
5. Add the new source name and typed param/request model to the discriminated `IngestRequest` union in `src/schemas.py`.
6. Add mocked offline unit tests in `tests/test_adapters.py`.
