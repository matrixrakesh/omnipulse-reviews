from __future__ import annotations

import asyncio
from typing import AsyncIterator, Callable, Dict, List, Optional

import pytest

from src.pipeline import BaseLLMClient
from src.schemas import AggregatedMetrics, AnalyzedReview, RawReview, ReviewInsight
from src.store import InMemoryReviewStore


class FakeLLMClient(BaseLLMClient):
    """Offline fake LLM client for deterministic unit and API tests."""

    def __init__(
        self,
        *,
        model: str = "fake-llm-v1",
        handler: Optional[Callable[[RawReview], ReviewInsight]] = None,
        delay_seconds: float = 0.0,
        summary_chunks: Optional[List[str]] = None,
    ) -> None:
        self.model = model
        self._handler = handler or self._default_handler
        self._delay_seconds = delay_seconds
        self._summary_chunks = summary_chunks or ["Summary: ", "all clear."]
        self.calls: Dict[str, int] = {}
        self.in_flight = 0
        self.peak_in_flight = 0

    @staticmethod
    def _default_handler(review: RawReview) -> ReviewInsight:
        text_lower = review.text.lower()
        if "crash" in text_lower or "billing" in text_lower or "overcharge" in text_lower:
            return ReviewInsight(
                sentiment="negative",
                issues=["performance"] if "crash" in text_lower else ["pricing", "support"],
                urgency="high",
                requires_followup=True,
                actionable_summary=f"Follow up on urgent issue in {review.review_id}.",
            )
        if "great" in text_lower or "love" in text_lower:
            return ReviewInsight(
                sentiment="positive",
                issues=["none"],
                urgency="low",
                requires_followup=False,
                actionable_summary=f"Positive feedback noted in {review.review_id}.",
            )
        return ReviewInsight(
            sentiment="neutral",
            issues=["usability"],
            urgency="medium",
            requires_followup=False,
            actionable_summary=f"Review usability feedback in {review.review_id}.",
        )

    async def classify_review(self, review: RawReview) -> ReviewInsight:
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        self.calls[review.review_id] = self.calls.get(review.review_id, 0) + 1
        try:
            if self._delay_seconds > 0:
                await asyncio.sleep(self._delay_seconds)
            return self._handler(review)
        finally:
            self.in_flight -= 1

    async def stream_summary(
        self,
        metrics: AggregatedMetrics,
        sample_insights: List[AnalyzedReview],
    ) -> AsyncIterator[str]:
        for chunk in self._summary_chunks:
            await asyncio.sleep(0)
            yield chunk


@pytest.fixture
def sample_reviews() -> List[RawReview]:
    return [
        RawReview(
            source="apple_appstore",
            review_id="r-1",
            author="Alice",
            rating=1,
            text="Billing failed and I was overcharged twice.",
            timestamp="2026-12-01T10:00:00Z",
        ),
        RawReview(
            source="google_play",
            review_id="r-2",
            author="Bob",
            rating=5,
            text="Great product, very reliable!",
            timestamp="2026-12-01T11:00:00Z",
        ),
        RawReview(
            source="csv",
            review_id="r-3",
            author="Carol",
            rating=3,
            text="Dashboard navigation is slightly confusing.",
            timestamp="2026-12-01T12:00:00Z",
        ),
    ]


@pytest.fixture
def memory_store() -> InMemoryReviewStore:
    return InMemoryReviewStore()


@pytest.fixture
def fake_llm() -> FakeLLMClient:
    return FakeLLMClient()
