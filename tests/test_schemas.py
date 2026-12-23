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


def test_raw_review_and_insight_validators():
    review = RawReview(
        source="  csv  ",
        review_id="  id-1  ",
        author="   ",
        rating=4,
        text="  Helpful product.  ",
        timestamp="  2026-12-01T10:00:00Z  ",
    )
    assert review.source == "csv"
    assert review.review_id == "id-1"
    assert review.author == "Anonymous"
    assert review.text == "Helpful product."
    assert review.timestamp == "2026-12-01T10:00:00Z"

    with pytest.raises(ValidationError):
        RawReview(
            source="csv",
            review_id="id-2",
            text="   ",
            timestamp="2026-12-01T10:00:00Z",
        )

    insight = ReviewInsight(
        sentiment="negative",
        issues=["pricing", "support", "pricing"],
        urgency="high",
        requires_followup=True,
        actionable_summary="  Check duplicate charge.  ",
    )
    assert insight.issues == ["pricing", "support"]
    assert insight.actionable_summary == "Check duplicate charge."

    with pytest.raises(ValidationError):
        ReviewInsight(
            sentiment="neutral",
            issues=["none"],
            urgency="low",
            requires_followup=False,
            actionable_summary="   ",
        )


def test_ingest_params_settings_and_pipeline_config_validation():
    from src.config import Settings
    from src.schemas import (
        AppStoreIngestParams,
        CsvIngestParams,
        PipelineConfig,
        PlayStoreIngestParams,
    )

    as_params = AppStoreIngestParams(app_id=434613896, country="IN", timeout=15)  # type: ignore[arg-type]
    assert as_params.app_id == "434613896"
    assert as_params.country == "in"

    with pytest.raises(ValidationError):
        AppStoreIngestParams(app_id="123", country="india")

    ps_params = PlayStoreIngestParams(app_id="com.example.app", sort="NEWEST", count=50)  # type: ignore[arg-type]
    assert ps_params.sort == "newest"

    with pytest.raises(ValidationError):
        PlayStoreIngestParams(app_id="com.example.app", count=0)

    with pytest.raises(ValidationError):
        CsvIngestParams()

    csv_ok = CsvIngestParams(csv_content="text\nhello")
    assert csv_ok.source_label == "csv"

    settings = Settings(_env_file=None, llm_api_key="   ", llm_base_url="", log_level="debug")  # type: ignore[arg-type]
    assert settings.llm_api_key is None
    assert settings.llm_base_url is None
    assert settings.log_level == "DEBUG"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_base_url="ftp://invalid.local")

    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="VERBOSE")  # type: ignore[arg-type]

    cfg = PipelineConfig(max_concurrency=3, max_retries=2, retry_min_wait=0.1, retry_max_wait=1.0)
    assert cfg.max_concurrency == 3

    with pytest.raises(ValidationError):
        PipelineConfig(retry_min_wait=5.0, retry_max_wait=1.0)


def test_discriminated_ingest_request_strict_validation():
    from pydantic import TypeAdapter

    from src.config import Settings
    from src.schemas import (
        AnalyzeRequest,
        IngestRequest,
        SseChunkEvent,
        SseDoneEvent,
        SseErrorEvent,
    )

    adapter = TypeAdapter(IngestRequest)
    as_req = adapter.validate_python(
        {"source": "apple_appstore", "params": {"app_id": "12345", "country": "US"}}
    )
    assert as_req.source == "apple_appstore"
    assert as_req.params.country == "us"

    ps_req = adapter.validate_python(
        {"source": "google_play", "params": {"app_id": "com.example.app", "count": 25}}
    )
    assert ps_req.source == "google_play"
    assert ps_req.params.count == 25

    csv_req = adapter.validate_python(
        {"source": "csv", "params": {"csv_content": "text\nhello"}}
    )
    assert csv_req.source == "csv"

    # Unknown field rejected (extra="forbid")
    with pytest.raises(ValidationError):
        adapter.validate_python(
            {"source": "apple_appstore", "params": {"app_id": "123", "typo": True}}
        )

    # Missing app_id rejected
    with pytest.raises(ValidationError):
        adapter.validate_python({"source": "google_play", "params": {}})

    # Empty CSV params rejected
    with pytest.raises(ValidationError):
        adapter.validate_python({"source": "csv", "params": {}})

    # AnalyzeRequest forbids unknown keys
    with pytest.raises(ValidationError):
        AnalyzeRequest.model_validate({"unknown_flag": True})

    # ReviewInsight rejects mixing "none" with other issues
    with pytest.raises(ValidationError, match="cannot combine 'none'"):
        ReviewInsight(
            sentiment="negative",
            issues=["none", "pricing"],
            urgency="low",
            requires_followup=False,
            actionable_summary="Conflicting issue categories.",
        )

    # Empty issues list stays valid
    empty_issues = ReviewInsight(
        sentiment="neutral",
        issues=[],
        urgency="low",
        requires_followup=False,
        actionable_summary="General comment with no issue category.",
    )
    assert empty_issues.issues == []

    # Settings sqlite_path rule
    with pytest.raises(ValidationError, match="SQLITE_PATH"):
        Settings(_env_file=None, store_backend="sqlite", sqlite_path="   ")
    mem_settings = Settings(_env_file=None, store_backend="memory", sqlite_path="")
    assert mem_settings.store_backend == "memory"

    # Typed SSE events serialize cleanly via model_dump_json()
    assert SseChunkEvent(text="hi").model_dump_json() == '{"text":"hi"}'
    assert (
        SseDoneEvent(analyzed_count=2, dlq_count=1).model_dump_json()
        == '{"analyzed_count":2,"dlq_count":1}'
    )
    assert (
        SseErrorEvent(error_type="RuntimeError", message="boom").model_dump_json()
        == '{"error_type":"RuntimeError","message":"boom"}'
    )


