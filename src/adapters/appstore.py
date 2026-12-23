from __future__ import annotations

from typing import Any, List, Optional

import httpx

from src.adapters.base import BaseReviewAdapter
from src.schemas import RawReview


class AppStoreAdapter(BaseReviewAdapter):
    """Fetches customer reviews from the public Apple App Store RSS JSON feed."""

    source_name = "apple_appstore"

    @staticmethod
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

    @staticmethod
    def _parse_rating(raw_rating: Optional[str]) -> Optional[int]:
        if raw_rating is None:
            return None
        try:
            rating = int(raw_rating)
        except (TypeError, ValueError):
            return None
        return rating if 1 <= rating <= 5 else None

    async def fetch(self, **params: Any) -> List[RawReview]:
        app_id = params.get("app_id")
        if not app_id:
            raise ValueError("params.app_id is required for apple_appstore ingestion.")
        country = str(params.get("country", "in"))
        timeout = float(params.get("timeout", 10.0))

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
            rating = self._parse_rating(self._get_nested_label(entry, "im:rating", "label"))
            if rating is None:
                continue

            review_id = self._get_nested_label(entry, "id", "label")
            text = self._get_nested_label(entry, "content", "label")
            timestamp = self._get_nested_label(entry, "updated", "label")
            if not review_id or not text or not timestamp:
                continue

            author = self._get_nested_label(entry, "author", "name", "label") or "Anonymous"
            reviews.append(
                RawReview(
                    source=self.source_name,
                    review_id=review_id,
                    author=author,
                    rating=rating,
                    text=text,
                    timestamp=timestamp,
                )
            )

        return reviews


async def fetch_appstore_reviews(
    app_id: str,
    country: str = "in",
    timeout: float = 10.0,
) -> List[RawReview]:
    """Backward-compatible wrapper around AppStoreAdapter.fetch()."""
    return await AppStoreAdapter().fetch(app_id=app_id, country=country, timeout=timeout)
