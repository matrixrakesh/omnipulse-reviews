from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from src.adapters import (
    fetch_appstore_reviews,
    fetch_playstore_reviews,
    load_csv_reviews,
    parse_csv_reviews,
)
from src.config import Settings
from src.pipeline import (
    LLMClient,
    OpenAICompatibleLLMClient,
    aggregate_insights,
    analyze_reviews,
    deduplicate_reviews,
    stream_manager_summary,
)
from src.schemas import (
    AnalysisResult,
    AnalyzeRequest,
    HealthResponse,
    IngestionResult,
    IngestRequest,
)
from src.store import ReviewStore, create_store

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
    llm_client = OpenAICompatibleLLMClient.from_settings(settings)

    app.state.settings = settings
    app.state.store = store
    app.state.llm_client = llm_client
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


def get_store(request: Request) -> ReviewStore:
    store: Optional[ReviewStore] = getattr(request.app.state, "store", None)
    if store is None:
        store = create_store(get_settings(request))
        request.app.state.store = store
    return store


def get_llm_client(request: Request) -> Optional[LLMClient]:
    if not hasattr(request.app.state, "llm_client"):
        request.app.state.llm_client = OpenAICompatibleLLMClient.from_settings(
            get_settings(request)
        )
    return request.app.state.llm_client


def _sse_event(event: str, payload: Dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


@app.get("/health", response_model=HealthResponse)
async def health(
    settings: Settings = Depends(get_settings),
    store: ReviewStore = Depends(get_store),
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
    store: ReviewStore = Depends(get_store),
) -> IngestionResult:
    """Fetch reviews from a configured adapter, normalize to RawReview, and deduplicate."""
    params = payload.params
    try:
        if payload.source == "apple_appstore":
            app_id = params.get("app_id")
            if not app_id:
                raise ValueError("params.app_id is required for apple_appstore ingestion.")
            fetched = await fetch_appstore_reviews(
                app_id=str(app_id),
                country=str(params.get("country", "in")),
                timeout=float(params.get("timeout", 10.0)),
            )
        elif payload.source == "google_play":
            app_id = params.get("app_id")
            if not app_id:
                raise ValueError("params.app_id is required for google_play ingestion.")
            fetched = await fetch_playstore_reviews(
                app_id=str(app_id),
                lang=str(params.get("lang", "en")),
                country=str(params.get("country", "in")),
                count=int(params.get("count", 100)),
                sort=str(params.get("sort", "newest")),
            )
        elif payload.source == "csv":
            csv_content = params.get("csv_content")
            file_path = params.get("file_path")
            source_label = str(params.get("source_label", "csv"))
            column_map = params.get("column_map")
            if column_map is not None and not isinstance(column_map, dict):
                raise ValueError("params.column_map must be a JSON object.")

            if csv_content is not None:
                fetched = parse_csv_reviews(
                    str(csv_content),
                    source=source_label,
                    column_map=column_map,
                )
            elif file_path is not None:
                fetched = await load_csv_reviews(
                    file_path=str(file_path),
                    source=source_label,
                    column_map=column_map,
                    encoding=str(params.get("encoding", "utf-8")),
                )
            else:
                raise ValueError("CSV ingestion requires params.csv_content or params.file_path.")
        else:
            raise ValueError(f"Unsupported source: {payload.source}")
    except (ValueError, TypeError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Upstream fetch failed: {exc}") from exc
    except Exception as exc:
        logger.exception("Adapter fetch failed", extra={"source": payload.source})
        raise HTTPException(status_code=502, detail=f"Adapter error: {exc}") from exc

    new_reviews, duplicate_count = deduplicate_reviews(fetched, store=store)
    return IngestionResult(
        source=payload.source,
        fetched_count=len(fetched),
        new_count=len(new_reviews),
        duplicate_count=duplicate_count,
        reviews=new_reviews,
    )


@app.post("/analyze", response_model=AnalysisResult)
async def analyze(
    payload: AnalyzeRequest,
    settings: Settings = Depends(get_settings),
    store: ReviewStore = Depends(get_store),
    llm_client: Optional[LLMClient] = Depends(get_llm_client),
) -> AnalysisResult:
    """Run bounded async LLM classification and return aggregated metrics and insights."""
    if llm_client is None:
        raise HTTPException(
            status_code=503,
            detail="LLM API key is not configured. Set LLM_API_KEY (or provider key) in .env.",
        )

    if payload.reviews is not None:
        target_reviews = payload.reviews
    else:
        target_reviews = store.list_reviews(
            source=payload.source,
            limit=payload.limit,
            only_unanalyzed=payload.only_unanalyzed,
        )

    max_concurrency = payload.max_concurrency or settings.llm_max_concurrency
    return await analyze_reviews(
        target_reviews,
        llm_client,
        store=store,
        max_concurrency=max_concurrency,
        max_retries=settings.llm_max_retries,
    )


@app.get("/summary/stream")
async def summary_stream(
    request: Request,
    source: Optional[str] = Query(default=None),
    store: ReviewStore = Depends(get_store),
    llm_client: Optional[LLMClient] = Depends(get_llm_client),
) -> StreamingResponse:
    """Stream a stakeholder summary via Server-Sent Events (SSE)."""
    if llm_client is None:
        raise HTTPException(
            status_code=503,
            detail="LLM API key is not configured. Set LLM_API_KEY (or provider key) in .env.",
        )

    insights = store.list_insights(source=source)
    dlq = store.list_dlq(include_resolved=False)
    if source is not None:
        dlq = [record for record in dlq if record.review.source == source]
    metrics = aggregate_insights(insights, dlq=dlq)

    async def event_generator() -> AsyncIterator[str]:
        try:
            async for chunk in stream_manager_summary(metrics, insights, llm_client):
                if await request.is_disconnected():
                    logger.info("SSE client disconnected during summary stream")
                    return
                yield _sse_event("chunk", {"text": chunk})
            if await request.is_disconnected():
                logger.info("SSE client disconnected before done event")
                return
            yield _sse_event(
                "done",
                {
                    "analyzed_count": metrics.analyzed_count,
                    "dlq_count": metrics.dlq_count,
                },
            )
        except Exception as exc:
            logger.exception("Error while streaming summary")
            yield _sse_event(
                "error",
                {"error_type": type(exc).__name__, "message": str(exc)},
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
