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
from src.pipeline import BaseLLMClient, OpenAICompatibleLLMClient, ReviewPipeline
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


class SseFormatter:
    """Formats validated Pydantic models as Server-Sent Events frames."""

    @staticmethod
    def format(event: str, payload: BaseModel) -> str:
        return f"event: {event}\ndata: {payload.model_dump_json()}\n\n"


class ServiceContainer:
    """Owns the lifecycle of core OmniPulse services attached to FastAPI app.state."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or Settings()
        self.store: Optional[BaseReviewStore] = None
        self.adapter_registry: Optional[AdapterRegistry] = None
        self.llm_client: Optional[BaseLLMClient] = None
        self.pipeline: Optional[ReviewPipeline] = None

    @staticmethod
    def configure_logging(level_name: str) -> None:
        level = getattr(logging, level_name.upper(), logging.INFO)
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )

    def startup(self, app: FastAPI) -> None:
        self.configure_logging(self.settings.log_level)
        self.store = create_store(self.settings)
        self.adapter_registry = build_default_registry()
        self.llm_client = OpenAICompatibleLLMClient.from_settings(self.settings)
        self.pipeline = (
            ReviewPipeline(
                llm_client=self.llm_client,
                store=self.store,
                max_concurrency=self.settings.llm_max_concurrency,
                max_retries=self.settings.llm_max_retries,
            )
            if self.llm_client is not None
            else None
        )

        app.state.settings = self.settings
        app.state.store = self.store
        app.state.adapter_registry = self.adapter_registry
        app.state.llm_client = self.llm_client
        app.state.pipeline = self.pipeline

    async def shutdown(self) -> None:
        if self.llm_client is not None:
            await self.llm_client.aclose()
        if self.store is not None:
            self.store.close()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    container = ServiceContainer()
    container.startup(app)
    try:
        yield
    finally:
        await container.shutdown()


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


def get_llm_client(request: Request) -> Optional[BaseLLMClient]:
    if not hasattr(request.app.state, "llm_client"):
        request.app.state.llm_client = OpenAICompatibleLLMClient.from_settings(
            get_settings(request)
        )
    return request.app.state.llm_client


def get_pipeline(
    request: Request,
    settings: Settings = Depends(get_settings),
    store: BaseReviewStore = Depends(get_store),
    llm_client: Optional[BaseLLMClient] = Depends(get_llm_client),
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


@app.get("/health", response_model=HealthResponse)
async def health(
    settings: Settings = Depends(get_settings),
    store: BaseReviewStore = Depends(get_store),
    llm_client: Optional[BaseLLMClient] = Depends(get_llm_client),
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
                yield SseFormatter.format("chunk", SseChunkEvent(text=chunk))
            if await request.is_disconnected():
                logger.info("SSE client disconnected before done event")
                return
            yield SseFormatter.format(
                "done",
                SseDoneEvent(
                    analyzed_count=metrics.analyzed_count,
                    dlq_count=metrics.dlq_count,
                ),
            )
        except Exception as exc:
            logger.exception("Error while streaming summary")
            yield SseFormatter.format(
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
