from __future__ import annotations

import logging
from typing import Any, List, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from src.adapters.base import BaseReviewAdapter
from src.schemas import AppStoreIngestParams, RawReview

logger = logging.getLogger("omnipulse.adapters.appstore")


class _AppStoreLabel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = Field(..., min_length=1)

    @field_validator("label", mode="before")
    @classmethod
    def _clean_label(cls, value: Any) -> str:
        if value is None:
            raise ValueError("label cannot be None")
        return str(value).strip()


class _AppStoreAuthor(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Optional[_AppStoreLabel] = None


class _AppStoreEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: _AppStoreLabel
    author: Optional[_AppStoreAuthor] = None
    rating: _AppStoreLabel = Field(alias="im:rating")
    content: _AppStoreLabel
    updated: _AppStoreLabel

    @property
    def numeric_rating(self) -> int:
        parsed = int(self.rating.label)
        if not (1 <= parsed <= 5):
            raise ValueError("rating out of range 1..5")
        return parsed

    @property
    def author_name(self) -> str:
        if self.author and self.author.name:
            return self.author.name.label
        return "Anonymous"

    def to_raw_review(self, source: str) -> RawReview:
        return RawReview(
            source=source,
            review_id=self.id.label,
            author=self.author_name,
            rating=self.numeric_rating,
            text=self.content.label,
            timestamp=self.updated.label,
        )


class AppStoreAdapter(BaseReviewAdapter):
    """Fetches customer reviews from the public Apple App Store RSS JSON feed."""

    source_name = "apple_appstore"
    params_model = AppStoreIngestParams

    async def fetch(self, **params: Any) -> List[RawReview]:
        validated: AppStoreIngestParams = self.validate_params(params)
        url = (
            f"https://itunes.apple.com/{validated.country}/rss/customerreviews/"
            f"id={validated.app_id}/sortBy=mostRecent/json"
        )
        async with httpx.AsyncClient(timeout=validated.timeout) as client:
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
            # First entry in the RSS feed can be app metadata without im:rating
            if "im:rating" not in entry:
                continue
            try:
                parsed = _AppStoreEntry.model_validate(entry)
                reviews.append(parsed.to_raw_review(self.source_name))
            except (ValidationError, ValueError):
                logger.warning("Skipping malformed App Store RSS entry")
                continue

        return reviews


async def fetch_appstore_reviews(
    app_id: str,
    country: str = "in",
    timeout: float = 10.0,
) -> List[RawReview]:
    """Backward-compatible wrapper around AppStoreAdapter.fetch()."""
    return await AppStoreAdapter().fetch(app_id=app_id, country=country, timeout=timeout)
