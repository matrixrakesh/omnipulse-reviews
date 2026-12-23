from typing import Any, List, Optional

import httpx

from src.schemas import RawReview


def _get_nested_label(entry: dict[str, Any], *keys: str) -> Optional[str]:
    current: Any = entry
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    if current is None:
        return None
    text = str(current).strip()
    return text or None


def _parse_rating(raw_rating: Optional[str]) -> Optional[int]:
    if raw_rating is None:
        return None
    try:
        rating = int(raw_rating)
    except (TypeError, ValueError):
        return None
    return rating if 1 <= rating <= 5 else None


async def fetch_appstore_reviews(
    app_id: str,
    country: str = "in",
    timeout: float = 10.0,
) -> List[RawReview]:
    """Fetch live customer reviews from the public Apple App Store RSS JSON feed.

    No API key required. Returns normalized RawReview objects and safely skips
    metadata or malformed feed entries.
    """
    url = (
        f"https://itunes.apple.com/{country}/rss/customerreviews/"
        f"id={app_id}/sortBy=mostRecent/json"
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()

    feed = payload.get("feed") if isinstance(payload, dict) else None
    entries = feed.get("entry", []) if isinstance(feed, dict) else []
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        return []

    reviews: List[RawReview] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue

        # First entry in the RSS feed can be app metadata instead of a review
        rating = _parse_rating(_get_nested_label(entry, "im:rating", "label"))
        if rating is None:
            continue

        review_id = _get_nested_label(entry, "id", "label")
        text = _get_nested_label(entry, "content", "label")
        timestamp = _get_nested_label(entry, "updated", "label")
        if not review_id or not text or not timestamp:
            continue

        author = _get_nested_label(entry, "author", "name", "label") or "Anonymous"

        reviews.append(
            RawReview(
                source="apple_appstore",
                review_id=review_id,
                author=author,
                rating=rating,
                text=text,
                timestamp=timestamp,
            )
        )

    return reviews
