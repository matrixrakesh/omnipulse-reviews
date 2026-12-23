from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from src.adapters.base import BaseReviewAdapter
from src.schemas import PlayStoreIngestParams, RawReview

logger = logging.getLogger("omnipulse.adapters.playstore")


class _PlayStoreItem(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    review_id: str = Field(alias="reviewId", min_length=1)
    author: str = Field(default="Anonymous", alias="userName")
    rating: Optional[int] = Field(default=None, alias="score")
    text: str = Field(alias="content", min_length=1)
    timestamp: str = Field(default="", alias="at")

    @field_validator("review_id", "text", mode="before")
    @classmethod
    def _clean_required(cls, value: Any) -> str:
        if value is None:
            raise ValueError("required field cannot be None")
        return str(value).strip()

    @field_validator("author", mode="before")
    @classmethod
    def _clean_author(cls, value: Any) -> str:
        if value is None:
            return "Anonymous"
        cleaned = str(value).strip()
        return cleaned or "Anonymous"

    @field_validator("rating", mode="before")
    @classmethod
    def _normalize_rating(cls, value: Any) -> Optional[int]:
        if value is None:
            return None
        try:
            rating = int(value)
        except (TypeError, ValueError):
            return None
        return rating if 1 <= rating <= 5 else None

    @field_validator("timestamp", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: Any) -> str:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc).isoformat()
            return value.isoformat()
        if value is None or not str(value).strip():
            return datetime.now(timezone.utc).isoformat()
        return str(value).strip()

    def to_raw_review(self, source: str) -> RawReview:
        return RawReview(
            source=source,
            review_id=self.review_id,
            author=self.author,
            rating=self.rating,
            text=self.text,
            timestamp=self.timestamp,
        )


class PlayStoreAdapter(BaseReviewAdapter):
    """Fetches Google Play Store reviews without blocking the asyncio event loop."""

    source_name = "google_play"
    params_model = PlayStoreIngestParams

    @staticmethod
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

    async def fetch(self, **params: Any) -> List[RawReview]:
        validated: PlayStoreIngestParams = self.validate_params(params)
        raw_items = await asyncio.to_thread(
            self._fetch_sync,
            validated.app_id,
            validated.lang,
            validated.country,
            validated.count,
            validated.sort,
        )

        normalized: List[RawReview] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            try:
                parsed = _PlayStoreItem.model_validate(item)
                normalized.append(parsed.to_raw_review(self.source_name))
            except ValidationError:
                logger.warning("Skipping malformed Play Store review entry")
                continue

        return normalized


async def fetch_playstore_reviews(
    app_id: str,
    lang: str = "en",
    country: str = "in",
    count: int = 100,
    sort: str = "newest",
) -> List[RawReview]:
    """Backward-compatible wrapper around PlayStoreAdapter.fetch()."""
    return await PlayStoreAdapter().fetch(
        app_id=app_id,
        lang=lang,
        country=country,
        count=count,
        sort=sort,
    )
