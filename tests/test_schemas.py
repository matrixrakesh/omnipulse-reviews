import pytest
from pydantic import ValidationError

from src.schemas import (
    AggregatedMetrics,
    AnalyzedReview,
    DeadLetterRecord,
    RawReview,
    ReviewInsight,
)


def test_raw_review_valid_and_defaults():
    review = RawReview(
        source="apple_appstore",
        review_id="r-1",
        text="Great experience overall.",
        timestamp="2026-12-01T10:00:00Z",
    )
    assert review.author == "Anonymous"
    assert review.rating is None


def test_raw_review_constraints():
    with pytest.raises(ValidationError):
        RawReview(
            source="csv",
            review_id="r-2",
            rating=6,
            text="Invalid rating above 5",
            timestamp="2026-12-01T10:00:00Z",
        )

    with pytest.raises(ValidationError):
        RawReview(
            source="csv",
            review_id="r-3",
            text="",
            timestamp="2026-12-01T10:00:00Z",
        )


def test_review_insight_multilabel_and_validation():
    insight = ReviewInsight(
        sentiment="negative",
        issues=["pricing", "support", "missing_feature_or_item"],
        urgency="high",
        requires_followup=True,
        actionable_summary="Investigate billing overcharge and missing export feature.",
    )
    assert len(insight.issues) == 3

    with pytest.raises(ValidationError):
        ReviewInsight(
            sentiment="negative",
            issues=["unknown_issue"],  # type: ignore[list-item]
            urgency="low",
            requires_followup=False,
            actionable_summary="Invalid issue label.",
        )

    with pytest.raises(ValidationError):
        ReviewInsight(
            sentiment="neutral",
            issues=["none"],
            urgency="low",
            requires_followup=False,
            actionable_summary="x" * 181,
        )


def test_dlq_and_metrics_models():
    review = RawReview(
        source="google_play",
        review_id="gp-1",
        rating=2,
        text="App crashes on login.",
        timestamp="2026-12-02T12:00:00Z",
    )
    dlq = DeadLetterRecord(
        review=review,
        error_type="ValidationError",
        error_message="Bad JSON output",
        attempts=3,
        failed_at="2026-12-02T12:05:00Z",
    )
    assert dlq.attempts == 3

    insight = ReviewInsight(
        sentiment="negative",
        issues=["performance"],
        urgency="high",
        requires_followup=True,
        actionable_summary="Fix crash on login flow.",
    )
    analyzed = AnalyzedReview(
        review=review,
        insight=insight,
        latency_ms=42.5,
        model="fake-model",
        analyzed_at="2026-12-02T12:05:00Z",
    )
    metrics = AggregatedMetrics(
        total_reviews=1,
        analyzed_count=1,
        dlq_count=0,
        sentiment_counts={"negative": 1},
        issue_counts={"performance": 1},
        urgency_counts={"high": 1},
        high_urgency_items=[analyzed],
        followup_queue=[analyzed],
    )
    assert metrics.analyzed_count == 1
