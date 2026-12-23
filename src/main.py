from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError

from src.adapters import AdapterRegistry, build_default_registry
from src.config import Settings
from src.pipeline import LLMClient, OpenAICompatibleLLMClient, ReviewPipeline
from src.schemas import (
    AnalysisResult,
    AnalyzeRequest,
    HealthResponse,
    IngestionResult,
    IngestRequest,
    SseChunkEvent,
    SseDoneEvent,
    SseErrorEvent,
)
from src.store import BaseReviewStore, create_store

logger = logging.getLogger("omnipulse.api")


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    _configure_logging(settings.log_level)
    store = create_store(settings)
    adapter_registry = build_default_registry()
    llm_client = OpenAICompatibleLLMClient.from_settings(settings)
    pipeline = (
        ReviewPipeline(
            llm_client=llm_client,
            store=store,
            max_concurrency=settings.llm_max_concurrency,
            max_retries=settings.llm_max_retries,
        )
        if llm_client is not None
        else None
    )

    app.state.settings = settings
    app.state.store = store
    app.state.adapter_registry = adapter_registry
    app.state.llm_client = llm_client
    app.state.pipeline = pipeline
    try:
        yield
    finally:
        aclose_fn = getattr(llm_client, "aclose", None)
        if callable(aclose_fn):
            await aclose_fn()
        close_fn = getattr(store, "close", None)
        if callable(close_fn):
            close_fn()


app = FastAPI(
    title="OmniPulse Reviews API",
    description="Domain-agnostic async multi-source review analysis and insights engine.",
    version="0.1.0",
    lifespan=lifespan,
)


def get_settings(request: Request) -> Settings:
    settings: Optional[Settings] = getattr(request.app.state, "settings", None)
    if settings is None:
        settings = Settings()
        request.app.state.settings = settings
    return settings


def get_store(request: Request) -> BaseReviewStore:
    store: Optional[BaseReviewStore] = getattr(request.app.state, "store", None)
    if store is None:
        store = create_store(get_settings(request))
        request.app.state.store = store
    return store


def get_adapter_registry(request: Request) -> AdapterRegistry:
    registry: Optional[AdapterRegistry] = getattr(request.app.state, "adapter_registry", None)
    if registry is None:
        registry = build_default_registry()
        request.app.state.adapter_registry = registry
    return registry


def get_llm_client(request: Request) -> Optional[LLMClient]:
    if not hasattr(request.app.state, "llm_client"):
        request.app.state.llm_client = OpenAICompatibleLLMClient.from_settings(
            get_settings(request)
        )
    return request.app.state.llm_client


def get_pipeline(
    request: Request,
    settings: Settings = Depends(get_settings),
    store: BaseReviewStore = Depends(get_store),
    llm_client: Optional[LLMClient] = Depends(get_llm_client),
) -> Optional[ReviewPipeline]:
    if llm_client is None:
        return None
    state_pipeline: Optional[ReviewPipeline] = getattr(request.app.state, "pipeline", None)
    if (
        state_pipeline is not None
        and state_pipeline.llm_client is llm_client
        and state_pipeline.store is store
        and state_pipeline.max_concurrency == settings.llm_max_concurrency
        and state_pipeline.max_retries == settings.llm_max_retries
    ):
        return state_pipeline
    return ReviewPipeline(
        llm_client=llm_client,
        store=store,
        max_concurrency=settings.llm_max_concurrency,
        max_retries=settings.llm_max_retries,
    )


def _sse_event(event: str, payload: BaseModel) -> str:
    return f"event: {event}\ndata: {payload.model_dump_json()}\n\n"


@app.get("/health", response_model=HealthResponse)
async def health(
    settings: Settings = Depends(get_settings),
    store: BaseReviewStore = Depends(get_store),
    llm_client: Optional[LLMClient] = Depends(get_llm_client),
) -> HealthResponse:
    """Return service health, backend info, and stored record counts."""
    return HealthResponse(
        status="ok",
        store_backend=settings.store_backend,
        llm_provider=settings.llm_provider,
        llm_model=llm_client.model if llm_client is not None else settings.resolved_model(),
        llm_configured=llm_client is not None,
        counts=store.counts(),
    )


@app.post("/ingest", response_model=IngestionResult)
async def ingest(
    payload: IngestRequest,
    store: BaseReviewStore = Depends(get_store),
    registry: AdapterRegistry = Depends(get_adapter_registry),
) -> IngestionResult:
    """Fetch reviews from a registered adapter, normalize to RawReview, and deduplicate."""
    try:
        fetched = await registry.fetch(payload.source, **payload.params.model_dump())
    except ValidationError as exc:
        errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", "Invalid parameter"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors(include_url=False)
        ]
        raise HTTPException(status_code=400, detail=errors) from exc
    except (ValueError, TypeError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Upstream fetch failed: {exc}") from exc
    except Exception as exc:
        logger.exception("Adapter fetch failed", extra={"source": payload.source})
        raise HTTPException(status_code=502, detail=f"Adapter error: {exc}") from exc

    unique, batch_duplicates = ReviewPipeline.deduplicate_in_batch(fetched)
    new_reviews, store_duplicates = store.save_reviews(unique)
    return IngestionResult(
        source=payload.source,
        fetched_count=len(fetched),
        new_count=len(new_reviews),
        duplicate_count=batch_duplicates + store_duplicates,
        reviews=new_reviews,
    )


@app.post("/analyze", response_model=AnalysisResult)
async def analyze(
    payload: AnalyzeRequest,
    store: BaseReviewStore = Depends(get_store),
    pipeline: Optional[ReviewPipeline] = Depends(get_pipeline),
) -> AnalysisResult:
    """Run bounded async LLM classification and return aggregated metrics and insights."""
    if pipeline is None:
        raise HTTPException(
            status_code=503,
            detail="LLM API key is not configured. Set LLM_API_KEY (or provider key) in .env.",
        )

    target_reviews = (
        payload.reviews
        if payload.reviews is not None
        else store.list_reviews(
            source=payload.source,
            limit=payload.limit,
            only_unanalyzed=payload.only_unanalyzed,
        )
    )
    return await pipeline.analyze_reviews(
        target_reviews,
        max_concurrency=payload.max_concurrency,
    )


@app.get("/summary/stream")
async def summary_stream(
    request: Request,
    source: Optional[str] = Query(default=None),
    store: BaseReviewStore = Depends(get_store),
    pipeline: Optional[ReviewPipeline] = Depends(get_pipeline),
) -> StreamingResponse:
    """Stream a stakeholder summary via Server-Sent Events (SSE)."""
    if pipeline is None:
        raise HTTPException(
            status_code=503,
            detail="LLM API key is not configured. Set LLM_API_KEY (or provider key) in .env.",
        )

    source_filter = source.strip() or None if source is not None else None
    insights = store.list_insights(source=source_filter)
    dlq = store.list_dlq(include_resolved=False)
    if source_filter is not None:
        dlq = [record for record in dlq if record.review.source == source_filter]
    metrics = pipeline.aggregate_insights(insights, dlq=dlq)

    async def event_generator() -> AsyncIterator[str]:
        try:
            async for chunk in pipeline.stream_manager_summary(metrics, insights):
                if await request.is_disconnected():
                    logger.info("SSE client disconnected during summary stream")
                    return
                yield _sse_event("chunk", SseChunkEvent(text=chunk))
            if await request.is_disconnected():
                logger.info("SSE client disconnected before done event")
                return
            yield _sse_event(
                "done",
                SseDoneEvent(
                    analyzed_count=metrics.analyzed_count,
                    dlq_count=metrics.dlq_count,
                ),
            )
        except Exception as exc:
            logger.exception("Error while streaming summary")
            yield _sse_event(
                "error",
                SseErrorEvent(error_type=type(exc).__name__, message=str(exc)),
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
