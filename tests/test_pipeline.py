import json
import logging
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from src.pipeline import (
    aggregate_insights,
    analyze_reviews,
    async_timer,
    deduplicate_reviews,
    stream_manager_summary,
)
from src.schemas import RawReview, ReviewInsight
from src.store import InMemoryReviewStore, SQLiteReviewStore
from tests.conftest import FakeLLMClient


@pytest.mark.asyncio
async def test_async_timer_logs_ok_and_error(caplog):
    @async_timer("sample_ok")
    async def ok_op(x: int) -> int:
        return x * 2

    @async_timer("sample_err")
    async def err_op() -> None:
        raise RuntimeError("boom")

    with caplog.at_level(logging.INFO, logger="omnipulse.telemetry"):
        assert await ok_op(21) == 42
        with pytest.raises(RuntimeError, match="boom"):
            await err_op()

    assert len(caplog.records) == 2
    first = json.loads(caplog.records[0].message)
    second = json.loads(caplog.records[1].message)
    assert first["operation"] == "sample_ok"
    assert first["status"] == "ok"
    assert isinstance(first["duration_ms"], float)
    assert second["operation"] == "sample_err"
    assert second["status"] == "error"
    assert second["error_type"] == "RuntimeError"


def test_deduplication_memory_and_sqlite(sample_reviews, tmp_path: Path):
    dup = sample_reviews[0].model_copy()
    same_id_diff_source = sample_reviews[0].model_copy(update={"source": "csv"})
    incoming = [*sample_reviews, dup, same_id_diff_source]

    mem_store = InMemoryReviewStore()
    new_items, dup_count = deduplicate_reviews(incoming, store=mem_store)
    assert len(new_items) == 4
    assert dup_count == 1
    second_new, second_dups = deduplicate_reviews(incoming, store=mem_store)
    assert len(second_new) == 0
    assert second_dups == 5

    db_file = tmp_path / "reviews.db"
    sql_store = SQLiteReviewStore(db_file)
    try:
        sql_new, sql_dups = deduplicate_reviews(incoming, store=sql_store)
        assert len(sql_new) == 4
        assert sql_dups == 1
        assert sql_store.counts()["reviews"] == 4
        assert len(sql_store.list_reviews(source="csv")) == 2
    finally:
        sql_store.close()


@pytest.mark.asyncio
async def test_semaphore_bounds_concurrency():
    reviews = [
        RawReview(
            source="csv",
            review_id=f"c-{i}",
            text=f"Great item {i}",
            timestamp="2026-12-01T10:00:00Z",
        )
        for i in range(10)
    ]
    client = FakeLLMClient(delay_seconds=0.02)
    result = await analyze_reviews(
        reviews,
        client,
        max_concurrency=3,
        max_retries=1,
    )
    assert result.metrics.analyzed_count == 10
    assert result.metrics.dlq_count == 0
    assert client.peak_in_flight <= 3


@pytest.mark.asyncio
async def test_retries_transient_error_and_dlq_isolates_failures(sample_reviews, memory_store):
    attempts = {"r-1": 0}

    def flaky_handler(review: RawReview) -> ReviewInsight:
        if review.review_id == "r-1":
            attempts["r-1"] += 1
            if attempts["r-1"] < 3:
                raise httpx.ReadTimeout("temporary timeout")
            return ReviewInsight(
                sentiment="negative",
                issues=["pricing", "support"],
                urgency="high",
                requires_followup=True,
                actionable_summary="Resolved after transient retries.",
            )
        if review.review_id == "r-3":
            return ReviewInsight.model_validate_json("{not valid json")
        return FakeLLMClient._default_handler(review)

    client = FakeLLMClient(handler=flaky_handler)
    result = await analyze_reviews(
        sample_reviews,
        client,
        store=memory_store,
        max_concurrency=2,
        max_retries=3,
        retry_min_wait=0.001,
        retry_max_wait=0.005,
    )

    assert attempts["r-1"] == 3
    assert result.metrics.analyzed_count == 2
    assert result.metrics.dlq_count == 1
    assert result.dlq[0].review.review_id == "r-3"
    assert result.dlq[0].error_type == ValidationError.__name__
    assert memory_store.counts()["insights"] == 2
    assert memory_store.counts()["dlq"] == 1


@pytest.mark.asyncio
async def test_aggregation_and_streaming_summary(sample_reviews, fake_llm):
    result = await analyze_reviews(sample_reviews, fake_llm, max_concurrency=2)
    metrics = aggregate_insights(result.insights, dlq=result.dlq, total_reviews=len(sample_reviews))

    assert metrics.sentiment_counts == {"negative": 1, "positive": 1, "neutral": 1}
    assert metrics.issue_counts["pricing"] == 1
    assert metrics.issue_counts["support"] == 1
    assert metrics.issue_counts["usability"] == 1
    assert len(metrics.high_urgency_items) == 1
    assert len(metrics.followup_queue) == 1

    chunks = [chunk async for chunk in stream_manager_summary(metrics, result.insights, fake_llm)]
    assert "".join(chunks) == "Summary: all clear."


@pytest.mark.asyncio
async def test_openai_compatible_client_config_and_fallback(sample_reviews, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import openai

    from src.config import Settings
    from src.pipeline import OpenAICompatibleLLMClient

    unconfigured = Settings(_env_file=None, llm_provider="groq", llm_api_key=None)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert unconfigured.resolved_base_url() == "https://api.groq.com/openai/v1"
    assert OpenAICompatibleLLMClient.from_settings(unconfigured) is None

    gemini_settings = Settings(_env_file=None, llm_provider="gemini", llm_api_key="test-key", llm_model="gemini-2.5-flash")
    assert gemini_settings.resolved_base_url() == "https://generativelanguage.googleapis.com/v1beta/openai/"
    assert gemini_settings.resolved_model() == "gemini-2.5-flash"

    groq_default = Settings(_env_file=None, llm_provider="groq", groq_api_key="gsk-test")
    assert groq_default.resolved_api_key() == "gsk-test"
    assert groq_default.resolved_model() == "llama-3.3-70b-versatile"

    client = OpenAICompatibleLLMClient(api_key="test-key", model="test-model")
    bad_req = openai.BadRequestError(
        "response_format json_schema is not supported",
        response=httpx.Response(400, request=httpx.Request("POST", "https://example.com/v1/chat/completions")),
        body={"error": {"message": "json_schema unsupported"}},
    )
    ok_json = json.dumps(
        {
            "sentiment": "positive",
            "issues": ["none"],
            "urgency": "low",
            "requires_followup": False,
            "actionable_summary": "Fallback json_object extraction succeeded.",
        }
    )
    ok_response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=ok_json))]
    )
    mock_create = AsyncMock(side_effect=[bad_req, ok_response])
    monkeypatch.setattr(client._client.chat.completions, "create", mock_create)

    insight = await client.classify_review(sample_reviews[1])
    assert insight.sentiment == "positive"
    assert mock_create.call_count == 2
    assert mock_create.call_args_list[0].kwargs["response_format"]["type"] == "json_schema"
    assert mock_create.call_args_list[1].kwargs["response_format"]["type"] == "json_object"


def test_strict_insight_schema_is_recursive():
    from src.pipeline import _strict_insight_schema

    nested_schema = {
        "type": "object",
        "properties": {
            "meta": {"$ref": "#/$defs/Meta"},
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "optional_note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    },
                },
            },
        },
        "$defs": {
            "Meta": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string"},
                    "extra": {
                        "anyOf": [
                            {
                                "type": "object",
                                "properties": {"key": {"type": "string"}},
                            },
                            {"type": "null"},
                        ]
                    },
                },
            }
        },
    }

    strict = _strict_insight_schema(nested_schema)
    assert strict["additionalProperties"] is False
    assert set(strict["required"]) == {"meta", "items"}
    assert strict["properties"]["items"]["items"]["additionalProperties"] is False
    assert set(strict["properties"]["items"]["items"]["required"]) == {"label", "optional_note"}
    assert strict["$defs"]["Meta"]["additionalProperties"] is False
    assert set(strict["$defs"]["Meta"]["required"]) == {"tag", "extra"}
    anyof_obj = strict["$defs"]["Meta"]["properties"]["extra"]["anyOf"][0]
    assert anyof_obj["additionalProperties"] is False
    assert anyof_obj["required"] == ["key"]


@pytest.mark.asyncio
async def test_client_aclose_and_token_usage_logging(sample_reviews, monkeypatch, caplog):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from src.pipeline import OpenAICompatibleLLMClient

    client = OpenAICompatibleLLMClient(api_key="test-key", model="test-model")
    ok_json = json.dumps(
        {
            "sentiment": "positive",
            "issues": ["none"],
            "urgency": "low",
            "requires_followup": False,
            "actionable_summary": "Usage logged cleanly.",
        }
    )
    ok_response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=ok_json))],
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30, total_tokens=150),
    )
    monkeypatch.setattr(client._client.chat.completions, "create", AsyncMock(return_value=ok_response))

    with caplog.at_level(logging.INFO, logger="omnipulse.telemetry"):
        insight = await client.classify_review(sample_reviews[1])

    assert insight.sentiment == "positive"
    usage_logs = [
        json.loads(rec.message)
        for rec in caplog.records
        if rec.name == "omnipulse.telemetry" and "llm_usage" in rec.message
    ]
    assert len(usage_logs) == 1
    assert usage_logs[0]["prompt_tokens"] == 120
    assert usage_logs[0]["completion_tokens"] == 30
    assert usage_logs[0]["total_tokens"] == 150

    mock_close = AsyncMock()
    monkeypatch.setattr(client._client, "close", mock_close)
    await client.aclose()
    mock_close.assert_awaited_once()


@pytest.mark.asyncio
async def test_review_pipeline_class_directly(sample_reviews, memory_store):
    from src.pipeline import ReviewPipeline

    fake = FakeLLMClient(summary_chunks=["Pipeline ", "summary."])
    pipeline = ReviewPipeline(
        llm_client=fake,
        store=memory_store,
        max_concurrency=2,
        max_retries=2,
        retry_min_wait=0.001,
        retry_max_wait=0.005,
    )

    new_items, dups = pipeline.deduplicate_reviews([*sample_reviews, sample_reviews[0]])
    assert len(new_items) == 3
    assert dups == 1

    result = await pipeline.analyze_reviews(new_items)
    assert result.metrics.analyzed_count == 3
    assert result.metrics.dlq_count == 0
    assert memory_store.counts()["insights"] == 3

    metrics = ReviewPipeline.aggregate_insights(result.insights, dlq=result.dlq)
    assert metrics.analyzed_count == 3

    chunks = [chunk async for chunk in pipeline.stream_manager_summary(metrics, result.insights)]
    assert "".join(chunks) == "Pipeline summary."


@pytest.mark.asyncio
async def test_insight_validation_conflict_routes_to_dlq(sample_reviews, memory_store):
    from src.pipeline import ReviewPipeline

    def conflicting_handler(review: RawReview) -> ReviewInsight:
        if review.review_id == "r-2":
            return ReviewInsight(
                sentiment="negative",
                issues=["none", "pricing"],
                urgency="low",
                requires_followup=False,
                actionable_summary="Conflicting issues.",
            )
        return FakeLLMClient._default_handler(review)

    pipeline = ReviewPipeline(llm_client=FakeLLMClient(handler=conflicting_handler), store=memory_store)
    result = await pipeline.analyze_reviews(sample_reviews)
    assert result.metrics.analyzed_count == 2
    assert result.metrics.dlq_count == 1
    assert result.dlq[0].review.review_id == "r-2"
    assert result.dlq[0].error_type == ValidationError.__name__


@pytest.mark.asyncio
async def test_oop_factories_and_base_llm_abc():
    from src.adapters import AdapterRegistry
    from src.config import Settings
    from src.main import ServiceContainer, SseFormatter
    from src.pipeline import BaseLLMClient, OpenAICompatibleLLMClient
    from src.schemas import SseChunkEvent
    from src.store import BaseReviewStore, InMemoryReviewStore

    with pytest.raises(TypeError):
        BaseLLMClient()  # type: ignore[abstract]

    assert issubclass(OpenAICompatibleLLMClient, BaseLLMClient)
    assert issubclass(FakeLLMClient, BaseLLMClient)

    registry = AdapterRegistry.create_default()
    assert registry.list_sources() == ["apple_appstore", "csv", "google_play", "youtube"]

    store = BaseReviewStore.from_settings(Settings(_env_file=None, store_backend="memory"))
    assert isinstance(store, InMemoryReviewStore)

    formatted = SseFormatter.format("chunk", SseChunkEvent(text="hello"))
    assert formatted == 'event: chunk\ndata: {"text":"hello"}\n\n'

    container = ServiceContainer(Settings(_env_file=None, store_backend="memory", llm_api_key=None))
    assert container.store is None
    await container.shutdown()





