from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _strip_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class RawReview(BaseModel):
    """Canonical platform-agnostic review schema."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source: str = Field(
        ...,
        min_length=1,
        description="Origin platform, e.g., apple_appstore, google_play, youtube, csv",
    )
    review_id: str = Field(
        ...,
        min_length=1,
        description="Unique identifier from the source platform for deduplication",
    )
    author: str = Field(default="Anonymous")
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    text: str = Field(..., min_length=1)
    timestamp: str = Field(..., min_length=1, description="ISO-8601 timestamp or source date string")

    @field_validator("author", mode="before")
    @classmethod
    def _default_blank_author(cls, value: Any) -> str:
        if value is None:
            return "Anonymous"
        cleaned = str(value).strip()
        return cleaned or "Anonymous"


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

    model_config = ConfigDict(str_strip_whitespace=True)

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
        min_length=1,
        max_length=180,
        description="Concise one-sentence summary for stakeholders.",
    )

    @field_validator("issues")
    @classmethod
    def _deduplicate_issues(cls, values: List[IssueCategory]) -> List[IssueCategory]:
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def _validate_none_exclusivity(self) -> "ReviewInsight":
        if "none" in self.issues and len(self.issues) > 1:
            raise ValueError("issues cannot combine 'none' with other issue categories.")
        return self


class DeadLetterRecord(BaseModel):
    """Captures a review that failed structured extraction after retries."""

    model_config = ConfigDict(str_strip_whitespace=True)

    review: RawReview
    error_type: str = Field(..., min_length=1)
    error_message: str
    last_error: Optional[str] = Field(default=None, description="Most recent failure message")
    attempts: int = Field(ge=1)
    failed_at: str = Field(..., min_length=1, description="ISO-8601 UTC timestamp of first failure")
    updated_at: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp of latest failure")
    resolved_at: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp when later succeeded")


class AnalyzedReview(BaseModel):
    """Pairs a canonical review with its extracted insight and execution metadata."""

    model_config = ConfigDict(str_strip_whitespace=True)

    review: RawReview
    insight: ReviewInsight
    latency_ms: float = Field(ge=0.0)
    model: str = Field(..., min_length=1)
    analyzed_at: str = Field(..., min_length=1, description="ISO-8601 UTC timestamp")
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

    source: str = Field(..., min_length=1)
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


class DashboardResponse(BaseModel):
    """Aggregated historical snapshot for the React dashboard."""

    metrics: AggregatedMetrics
    insights: List[AnalyzedReview] = Field(default_factory=list)
    dlq: List[DeadLetterRecord] = Field(default_factory=list)
    counts: Dict[str, int] = Field(default_factory=dict)
    sources: List[str] = Field(default_factory=list)


class AppStoreIngestParams(BaseModel):
    """Validated parameters for Apple App Store ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    app_id: str = Field(..., min_length=1)
    country: str = Field(default="in", min_length=2, max_length=2)
    timeout: float = Field(default=10.0, gt=0, le=120.0)

    @field_validator("app_id", mode="before")
    @classmethod
    def _coerce_app_id(cls, value: Any) -> str:
        if value is None:
            raise ValueError("params.app_id is required for apple_appstore ingestion.")
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("params.app_id is required for apple_appstore ingestion.")
        return cleaned

    @field_validator("country")
    @classmethod
    def _normalize_country(cls, value: str) -> str:
        return value.lower()


class PlayStoreIngestParams(BaseModel):
    """Validated parameters for Google Play Store ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    app_id: str = Field(..., min_length=1)
    lang: str = Field(default="en", min_length=2, max_length=10)
    country: str = Field(default="in", min_length=2, max_length=2)
    count: int = Field(default=100, ge=1, le=1000)
    sort: Literal["newest", "most_relevant", "rating"] = "newest"

    @field_validator("app_id", mode="before")
    @classmethod
    def _coerce_app_id(cls, value: Any) -> str:
        if value is None:
            raise ValueError("params.app_id is required for google_play ingestion.")
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("params.app_id is required for google_play ingestion.")
        return cleaned

    @field_validator("country", "lang")
    @classmethod
    def _lowercase_locale(cls, value: str) -> str:
        return value.lower()

    @field_validator("sort", mode="before")
    @classmethod
    def _normalize_sort(cls, value: Any) -> str:
        return str(value).strip().lower()


class CsvIngestParams(BaseModel):
    """Validated parameters for CSV ingestion."""

    model_config = ConfigDict(extra="forbid")

    csv_content: Optional[str] = None
    file_path: Optional[str] = None
    source_label: str = Field(default="csv", min_length=1)
    column_map: Optional[Dict[str, str]] = None
    encoding: str = Field(default="utf-8", min_length=1)

    @field_validator("file_path", mode="before")
    @classmethod
    def _strip_file_path(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _strip_optional(str(value))

    @field_validator("source_label", "encoding", mode="before")
    @classmethod
    def _strip_required_str(cls, value: Any) -> str:
        return str(value).strip()

    @model_validator(mode="after")
    def _require_input(self) -> "CsvIngestParams":
        if self.csv_content is None and not self.file_path:
            raise ValueError("CSV ingestion requires params.csv_content or params.file_path.")
        return self


class YouTubeIngestParams(BaseModel):
    """Validated parameters for YouTube Data API v3 comment ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    video_id: str = Field(..., min_length=1)
    api_key: Optional[str] = Field(default=None)
    max_results: int = Field(default=100, ge=1, le=500)
    order: Literal["time", "relevance"] = "time"
    timeout: float = Field(default=10.0, gt=0, le=120.0)

    @field_validator("api_key", mode="before")
    @classmethod
    def _empty_key_to_none(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _strip_optional(str(value))

    @field_validator("order", mode="before")
    @classmethod
    def _normalize_order(cls, value: Any) -> str:
        return str(value).strip().lower()


class AppStoreIngestRequest(BaseModel):
    """Request body for Apple App Store ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    source: Literal["apple_appstore"]
    params: AppStoreIngestParams


class PlayStoreIngestRequest(BaseModel):
    """Request body for Google Play Store ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    source: Literal["google_play"]
    params: PlayStoreIngestParams


class CsvIngestRequest(BaseModel):
    """Request body for CSV ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    source: Literal["csv"]
    params: CsvIngestParams


class YouTubeIngestRequest(BaseModel):
    """Request body for YouTube comment ingestion."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    source: Literal["youtube"]
    params: YouTubeIngestParams


IngestRequest = Annotated[
    Union[AppStoreIngestRequest, PlayStoreIngestRequest, CsvIngestRequest, YouTubeIngestRequest],
    Field(discriminator="source"),
]


class AnalyzeRequest(BaseModel):
    """Request body for POST /analyze."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    reviews: Optional[List[RawReview]] = None
    source: Optional[str] = None
    limit: Optional[int] = Field(default=None, ge=1, le=1000)
    only_unanalyzed: bool = True
    max_concurrency: Optional[int] = Field(default=None, ge=1, le=100)

    @field_validator("source", mode="before")
    @classmethod
    def _normalize_source(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        return _strip_optional(str(value))


class PipelineConfig(BaseModel):
    """Validated execution tuning for ReviewPipeline."""

    max_concurrency: int = Field(default=5, ge=1, le=100)
    max_retries: int = Field(default=3, ge=1, le=10)
    retry_min_wait: float = Field(default=0.5, ge=0.0, le=60.0)
    retry_max_wait: float = Field(default=8.0, gt=0.0, le=300.0)

    @model_validator(mode="after")
    def _validate_wait_bounds(self) -> "PipelineConfig":
        if self.retry_max_wait < self.retry_min_wait:
            raise ValueError("retry_max_wait must be greater than or equal to retry_min_wait.")
        return self


class TimerTelemetryEvent(BaseModel):
    """Structured telemetry event emitted by async_timer."""

    event: Literal["async_timer"] = "async_timer"
    operation: str = Field(..., min_length=1)
    duration_ms: float = Field(..., ge=0.0)
    status: Literal["ok", "error"]
    error_type: Optional[str] = None


class TokenUsageEvent(BaseModel):
    """Structured telemetry event logging LLM token consumption."""

    event: Literal["llm_usage"] = "llm_usage"
    operation: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    prompt_tokens: Optional[int] = Field(default=None, ge=0)
    completion_tokens: Optional[int] = Field(default=None, ge=0)
    total_tokens: Optional[int] = Field(default=None, ge=0)


class SseChunkEvent(BaseModel):
    """Typed SSE event carrying a streamed summary chunk."""

    model_config = ConfigDict(extra="forbid")

    text: str


class SseDoneEvent(BaseModel):
    """Typed SSE event emitted when streaming finishes."""

    model_config = ConfigDict(extra="forbid")

    analyzed_count: int = Field(ge=0)
    dlq_count: int = Field(ge=0)


class SseErrorEvent(BaseModel):
    """Typed SSE event emitted on streaming errors."""

    model_config = ConfigDict(extra="forbid")

    error_type: str = Field(..., min_length=1)
    message: str
