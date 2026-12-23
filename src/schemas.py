from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class RawReview(BaseModel):
    """Canonical platform-agnostic review schema."""
    source: str = Field(..., description="Origin platform, e.g., apple_appstore, google_play, youtube, csv")
    review_id: str = Field(..., description="Unique identifier from the source platform for deduplication")
    author: str = Field(default="Anonymous")
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    text: str = Field(..., min_length=1)
    timestamp: str = Field(..., description="ISO-8601 timestamp or source date string")


IssueCategory = Literal[
    "delivery",
    "quality",
    "pricing",
    "usability",
    "performance",
    "support",
    "missing_feature_or_item",
    "none",
]


class ReviewInsight(BaseModel):
    """Structured LLM extraction output for any review domain."""
    sentiment: Literal["positive", "negative", "neutral"]
    issues: List[IssueCategory] = Field(
        default_factory=list,
        description="All distinct issues mentioned in the review.",
    )
    urgency: Literal["high", "medium", "low"] = Field(
        description="High for safety, outages, billing failures, or severe user frustration.",
    )
    requires_followup: bool = Field(
        description="True if the review warrants direct support or refund investigation.",
    )
    actionable_summary: str = Field(
        max_length=180,
        description="Concise one-sentence summary for stakeholders.",
    )


class DeadLetterRecord(BaseModel):
    """Captures a review that failed structured extraction after retries."""
    review: RawReview
    error_type: str
    error_message: str
    last_error: Optional[str] = Field(default=None, description="Most recent failure message")
    attempts: int = Field(ge=1)
    failed_at: str = Field(..., description="ISO-8601 UTC timestamp of first failure")
    updated_at: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp of latest failure")
    resolved_at: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp when later succeeded")


class AnalyzedReview(BaseModel):
    """Pairs a canonical review with its extracted insight and execution metadata."""
    review: RawReview
    insight: ReviewInsight
    latency_ms: float = Field(ge=0.0)
    model: str
    analyzed_at: str = Field(..., description="ISO-8601 UTC timestamp")
    updated_at: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp of latest analysis")


class AggregatedMetrics(BaseModel):
    """Aggregated analytics across a batch or store of analyzed reviews."""
    total_reviews: int = Field(default=0, ge=0)
    analyzed_count: int = Field(default=0, ge=0)
    dlq_count: int = Field(default=0, ge=0)
    sentiment_counts: Dict[str, int] = Field(default_factory=dict)
    issue_counts: Dict[str, int] = Field(default_factory=dict)
    urgency_counts: Dict[str, int] = Field(default_factory=dict)
    high_urgency_items: List[AnalyzedReview] = Field(default_factory=list)
    followup_queue: List[AnalyzedReview] = Field(default_factory=list)


class IngestionResult(BaseModel):
    """Outcome of an adapter fetch + normalization + deduplication pass."""
    source: str
    fetched_count: int = Field(ge=0)
    new_count: int = Field(ge=0)
    duplicate_count: int = Field(ge=0)
    reviews: List[RawReview] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    """Outcome of running the async analysis pipeline on a batch of reviews."""
    metrics: AggregatedMetrics
    insights: List[AnalyzedReview] = Field(default_factory=list)
    dlq: List[DeadLetterRecord] = Field(default_factory=list)


class HealthResponse(BaseModel):
    """Service health check response (never exposes secrets)."""
    status: Literal["ok"] = "ok"
    store_backend: str
    llm_provider: str
    llm_model: str
    llm_configured: bool
    counts: Dict[str, int] = Field(default_factory=dict)


class IngestRequest(BaseModel):
    """Request body for POST /ingest."""
    source: Literal["apple_appstore", "google_play", "csv"]
    params: Dict[str, Any] = Field(default_factory=dict)


class AnalyzeRequest(BaseModel):
    """Request body for POST /analyze."""
    reviews: Optional[List[RawReview]] = None
    source: Optional[str] = None
    limit: Optional[int] = Field(default=None, ge=1, le=1000)
    only_unanalyzed: bool = True
    max_concurrency: Optional[int] = Field(default=None, ge=1, le=100)
