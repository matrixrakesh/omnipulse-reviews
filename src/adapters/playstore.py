from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, List, Optional

from src.schemas import RawReview


def _normalize_rating(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        rating = int(value)
    except (TypeError, ValueError):
        return None
    return rating if 1 <= rating <= 5 else None


def _normalize_timestamp(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc).isoformat()
        return value.isoformat()
    if value is None:
        return datetime.now(timezone.utc).isoformat()
    return str(value)


def _fetch_sync(
    app_id: str,
    lang: str,
    country: str,
    count: int,
    sort: str,
) -> List[dict[str, Any]]:
    from google_play_scraper import Sort, reviews  # type: ignore[import-untyped]

    sort_map = {
        "newest": Sort.NEWEST,
        "most_relevant": Sort.MOST_RELEVANT,
        "rating": Sort.RATING,
    }
    sort_enum = sort_map.get(sort.lower(), Sort.NEWEST)

    result, _ = reviews(
        app_id,
        lang=lang,
        country=country,
        sort=sort_enum,
        count=count,
    )
    return list(result)


async def fetch_playstore_reviews(
    app_id: str,
    lang: str = "en",
    country: str = "in",
    count: int = 100,
    sort: str = "newest",
) -> List[RawReview]:
    """Fetch Google Play Store reviews without blocking the asyncio event loop.

    Wraps the synchronous `google-play-scraper` call via `asyncio.to_thread`
    and returns normalized `RawReview` objects.
    """
    raw_items = await asyncio.to_thread(_fetch_sync, app_id, lang, country, count, sort)

    normalized: List[RawReview] = []
    for item in raw_items:
        text = str(item.get("content") or "").strip()
        if not text:
            continue

        review_id = str(item.get("reviewId") or "").strip()
        if not review_id:
            continue

        author = str(item.get("userName") or "").strip() or "Anonymous"
        normalized.append(
            RawReview(
                source="google_play",
                review_id=review_id,
                author=author,
                rating=_normalize_rating(item.get("score")),
                text=text,
                timestamp=_normalize_timestamp(item.get("at")),
            )
        )

    return normalized
