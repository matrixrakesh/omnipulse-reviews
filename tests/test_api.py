import json
from typing import Any, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from src.adapters import AdapterRegistry, BaseReviewAdapter, CsvReviewAdapter
from src.config import Settings
from src.main import (
    app,
    get_adapter_registry,
    get_llm_client,
    get_pipeline,
    get_settings,
    get_store,
)
from src.pipeline import ReviewPipeline
from src.schemas import RawReview, ReviewInsight
from src.store import InMemoryReviewStore
from tests.conftest import FakeLLMClient


class FakeAppStoreAdapter(BaseReviewAdapter):
    source_name = "apple_appstore"

    def __init__(self, reviews: List[RawReview] | None = None, exc: Exception | None = None) -> None:
        self._reviews = reviews or []
        self._exc = exc

    async def fetch(self, **params: Any) -> List[RawReview]:
        if self._exc is not None:
            raise self._exc
        return list(self._reviews)


@pytest.fixture
def api_settings() -> Settings:
    return Settings(
        _env_file=None,
        llm_provider="openai_compatible",
        llm_api_key=None,
        llm_model="test-model",
        store_backend="memory",
        llm_max_concurrency=2,
        llm_max_retries=2,
    )


@pytest.fixture(autouse=True)
def clear_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_endpoint(api_settings: Settings, memory_store: InMemoryReviewStore):
    app.dependency_overrides[get_settings] = lambda: api_settings
    app.dependency_overrides[get_store] = lambda: memory_store
    app.dependency_overrides[get_llm_client] = lambda: None

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["llm_configured"] is False
    assert body["store_backend"] == "memory"
    assert body["counts"] == {"reviews": 0, "insights": 0, "dlq": 0}


@pytest.mark.asyncio
async def test_ingest_csv_deduplicates_and_validates(api_settings: Settings, memory_store: InMemoryReviewStore):
    registry = AdapterRegistry()
    registry.register(CsvReviewAdapter())
    app.dependency_overrides[get_settings] = lambda: api_settings
    app.dependency_overrides[get_store] = lambda: memory_store
    app.dependency_overrides[get_adapter_registry] = lambda: registry

    csv_data = (
        "review_id,author,rating,text,timestamp\n"
        "c-1,Alice,5,Great onboarding experience.,2026-12-01T10:00:00Z\n"
        "c-1,Alice,5,Great onboarding experience.,2026-12-01T10:00:00Z\n"
        "c-2,Bob,1,App crashed during checkout.,2026-12-01T11:00:00Z\n"
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await client.post("/ingest", json={"source": "csv", "params": {"csv_content": csv_data}})
        second = await client.post("/ingest", json={"source": "csv", "params": {"csv_content": csv_data}})
        bad = await client.post("/ingest", json={"source": "csv", "params": {}})
        unsupported = await client.post("/ingest", json={"source": "unknown", "params": {}})

    assert first.status_code == 200
    assert first.json()["fetched_count"] == 3
    assert first.json()["new_count"] == 2
    assert first.json()["duplicate_count"] == 1

    assert second.status_code == 200
    assert second.json()["new_count"] == 0
    assert second.json()["duplicate_count"] == 3

    assert bad.status_code == 422
    assert unsupported.status_code == 422

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        missing_app_id = await client.post("/ingest", json={"source": "apple_appstore", "params": {}})
        bad_count = await client.post(
            "/ingest",
            json={"source": "google_play", "params": {"app_id": "com.example.app", "count": 5000}},
        )
        extra_field = await client.post(
            "/ingest",
            json={"source": "csv", "params": {"csv_content": "text\nhi", "typo_field": 1}},
        )
    assert missing_app_id.status_code == 422
    assert bad_count.status_code == 422
    assert extra_field.status_code == 422


@pytest.mark.asyncio
async def test_ingest_appstore_and_upstream_error(api_settings: Settings, memory_store: InMemoryReviewStore):
    app.dependency_overrides[get_settings] = lambda: api_settings
    app.dependency_overrides[get_store] = lambda: memory_store

    fake_review = RawReview(
        source="apple_appstore",
        review_id="as-1",
        rating=4,
        text="Clean interface.",
        timestamp="2026-12-05T10:00:00Z",
    )

    ok_registry = AdapterRegistry()
    ok_registry.register(FakeAppStoreAdapter(reviews=[fake_review]))
    app.dependency_overrides[get_adapter_registry] = lambda: ok_registry

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ok = await client.post(
            "/ingest",
            json={"source": "apple_appstore", "params": {"app_id": "123456"}},
        )
        assert ok.status_code == 200
        assert ok.json()["new_count"] == 1

        err_registry = AdapterRegistry()
        err_registry.register(FakeAppStoreAdapter(exc=httpx.ConnectError("network down")))
        app.dependency_overrides[get_adapter_registry] = lambda: err_registry

        err = await client.post(
            "/ingest",
            json={"source": "apple_appstore", "params": {"app_id": "123456"}},
        )
        assert err.status_code == 502


@pytest.mark.asyncio
async def test_analyze_and_sse_stream_with_pipeline_override(
    api_settings: Settings,
    memory_store: InMemoryReviewStore,
    sample_reviews,
):
    app.dependency_overrides[get_settings] = lambda: api_settings
    app.dependency_overrides[get_store] = lambda: memory_store
    app.dependency_overrides[get_llm_client] = lambda: None

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        unconf_analyze = await client.post("/analyze", json={})
        unconf_stream = await client.get("/summary/stream")
    assert unconf_analyze.status_code == 503
    assert unconf_stream.status_code == 503

    memory_store.save_reviews(sample_reviews)

    def handler(review: RawReview) -> ReviewInsight:
        if review.review_id == "r-3":
            return ReviewInsight.model_validate_json("invalid")
        return FakeLLMClient._default_handler(review)

    fake = FakeLLMClient(handler=handler, summary_chunks=["Two reviews analyzed. ", "One urgent issue."])
    fake_pipeline = ReviewPipeline(llm_client=fake, store=memory_store, max_concurrency=2, max_retries=2)
    app.dependency_overrides[get_pipeline] = lambda: fake_pipeline

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        analyze_resp = await client.post("/analyze", json={"only_unanalyzed": True})
        assert analyze_resp.status_code == 200
        data = analyze_resp.json()
        assert data["metrics"]["analyzed_count"] == 2
        assert data["metrics"]["dlq_count"] == 1
        assert len(data["metrics"]["high_urgency_items"]) == 1

        bad_analyze = await client.post("/analyze", json={"unknown_param": True})
        assert bad_analyze.status_code == 422

        stream_resp = await client.get("/summary/stream")
        assert stream_resp.status_code == 200
        assert stream_resp.headers["content-type"].startswith("text/event-stream")
        raw_sse = stream_resp.text

    events = []
    for block in raw_sse.strip().split("\n\n"):
        lines = block.splitlines()
        event_name = lines[0].split("event: ", 1)[1]
        payload = json.loads(lines[1].split("data: ", 1)[1])
        events.append((event_name, payload))

    assert [e[0] for e in events] == ["chunk", "chunk", "done"]
    assert "".join(e[1]["text"] for e in events if e[0] == "chunk") == "Two reviews analyzed. One urgent issue."
    assert events[-1][1]["analyzed_count"] == 2
    assert events[-1][1]["dlq_count"] == 1


@pytest.mark.asyncio
async def test_lifespan_awaits_llm_client_aclose():
    from src.main import lifespan

    fake_llm = FakeLLMClient()
    fake_llm.aclose = AsyncMock()  # type: ignore[attr-defined]
    fake_store = InMemoryReviewStore()

    with (
        patch("src.main.create_store", return_value=fake_store),
        patch("src.main.OpenAICompatibleLLMClient.from_settings", return_value=fake_llm),
    ):
        async with lifespan(app):
            assert app.state.adapter_registry is not None
            assert app.state.pipeline is not None

    fake_llm.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_summary_stream_stops_when_client_disconnects(memory_store: InMemoryReviewStore):
    from src.main import summary_stream

    fake_llm = FakeLLMClient(summary_chunks=["first ", "second ", "third"])
    fake_pipeline = ReviewPipeline(llm_client=fake_llm, store=memory_store)
    calls = {"count": 0}

    class FakeRequest:
        async def is_disconnected(self) -> bool:
            calls["count"] += 1
            return calls["count"] >= 2

    response = await summary_stream(
        request=FakeRequest(),  # type: ignore[arg-type]
        source=None,
        store=memory_store,
        pipeline=fake_pipeline,
    )
    emitted = [chunk async for chunk in response.body_iterator]
    assert len(emitted) == 1
    assert "first " in emitted[0]
