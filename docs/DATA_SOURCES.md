# Data Sources & Adapters

## Apple App Store (Included)
- **Adapter:** `src/adapters/appstore.py`
- **Auth:** None required (public RSS JSON feed)
- **Endpoint:** `https://itunes.apple.com/{country}/rss/customerreviews/id={app_id}/sortBy=mostRecent/json`

## Google Play Store (Optional)
- Install `google-play-scraper` (included in `requirements.txt`) to fetch live Android reviews without an API key.

## YouTube Data API v3 (Optional)
- Create a free Google Cloud project, enable YouTube Data API v3, and query `commentThreads.list` for any video ID.

## Adding a Custom Adapter
1. Create `src/adapters/<source>.py`.
2. Implement an `async def fetch_<source>_reviews(...) -> List[RawReview]` function.
3. Map the source fields to `RawReview` (`source`, `review_id`, `author`, `rating`, `text`, `timestamp`).
