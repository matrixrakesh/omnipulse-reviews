from __future__ import annotations

import asyncio
import functools
import json
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import (
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    ParamSpec,
    Tuple,
    TypeVar,
)

import httpx
import openai
from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from src.config import Settings
from src.schemas import (
    AggregatedMetrics,
    AnalysisResult,
    AnalyzedReview,
    DeadLetterRecord,
    PipelineConfig,
    RawReview,
    ReviewInsight,
    TimerTelemetryEvent,
    TokenUsageEvent,
)
from src.store import BaseReviewStore

logger = logging.getLogger("omnipulse.pipeline")
telemetry_logger = logging.getLogger("omnipulse.telemetry")

P = ParamSpec("P")
T = TypeVar("T")

TRANSIENT_EXCEPTIONS = (
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
    httpx.TransportError,
    TimeoutError,
    ConnectionError,
)

_CLASSIFY_SYSTEM_PROMPT = (
    "You are a domain-agnostic review analysis engine. "
    "Analyze the provided customer or user feedback from any product, service, or platform "
    "and return strictly valid JSON matching the ReviewInsight schema. "
    "Classify sentiment (positive, negative, neutral), all applicable issue labels "
    "(delivery, quality, pricing, usability, performance, support, missing_feature_or_item, none), "
    "urgency (high for safety, outages, billing failures, or severe frustration; otherwise medium or low), "
    "requires_followup (true if direct support or refund investigation is warranted), "
    "and a concise one-sentence actionable_summary under 180 characters."
)

_SUMMARY_SYSTEM_PROMPT = (
    "You are an operations and product insights analyst summarizing multi-source customer feedback "
    "for stakeholders. Keep the summary domain-agnostic, concise, and actionable: highlight key "
    "sentiment trends, top recurring issue categories, urgent risks, and follow-up priorities."
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TelemetryLogger:
    """Structured telemetry logger for async timing and LLM token usage events."""

    def __init__(self, target_logger: logging.Logger = telemetry_logger) -> None:
        self._logger = target_logger

    def log_timing(
        self,
        operation: str,
        duration_ms: float,
        status: str,
        error_type: Optional[str] = None,
    ) -> None:
        event = TimerTelemetryEvent(
            operation=operation,
            duration_ms=duration_ms,
            status=status,  # type: ignore[arg-type]
            error_type=error_type,
        )
        self._logger.info(
            event.model_dump_json(exclude_none=True),
            extra=event.model_dump(exclude_none=True),
        )

    def log_token_usage(self, operation: str, model: str, usage: Any) -> None:
        if usage is None:
            return
        if isinstance(usage, dict):
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            total_tokens = usage.get("total_tokens")
        else:
            prompt_tokens = getattr(usage, "prompt_tokens", None)
            completion_tokens = getattr(usage, "completion_tokens", None)
            total_tokens = getattr(usage, "total_tokens", None)

        if prompt_tokens is None and completion_tokens is None and total_tokens is None:
            return

        event = TokenUsageEvent(
            operation=operation,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )
        self._logger.info(
            event.model_dump_json(exclude_none=True),
            extra=event.model_dump(exclude_none=True),
        )


_default_telemetry = TelemetryLogger()


def async_timer(
    operation: Optional[str] = None,
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """Async-safe timing decorator using time.perf_counter() and structured logging."""

    def decorator(func: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        op_name = operation or func.__qualname__

        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            start = time.perf_counter()
            status = "ok"
            error_type: Optional[str] = None
            try:
                return await func(*args, **kwargs)
            except Exception as exc:
                status = "error"
                error_type = type(exc).__name__
                raise
            finally:
                duration_ms = round((time.perf_counter() - start) * 1000, 3)
                _default_telemetry.log_timing(
                    operation=op_name,
                    duration_ms=duration_ms,
                    status=status,
                    error_type=error_type,
                )

        return wrapper

    return decorator


class BaseLLMClient(ABC):
    """Abstract base class for provider-agnostic LLM clients."""

    model: str

    @abstractmethod
    async def classify_review(self, review: RawReview) -> ReviewInsight:
        """Extract a validated ReviewInsight from a single RawReview."""

    @abstractmethod
    def stream_summary(
        self,
        metrics: AggregatedMetrics,
        sample_insights: List[AnalyzedReview],
    ) -> AsyncIterator[str]:
        """Yield streamed stakeholder summary text chunks."""

    async def aclose(self) -> None:
        """Close any underlying async HTTP client resources (no-op by default)."""


# Backward-compatible alias for existing imports
LLMClient = BaseLLMClient


class OpenAICompatibleLLMClient(BaseLLMClient):
    """Async OpenAI-compatible client supporting OpenAI, Groq, Gemini, and local servers."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        telemetry: Optional[TelemetryLogger] = None,
    ) -> None:
        if not api_key:
            raise ValueError("LLM API key must be provided via configuration/environment variables.")
        self.model = model
        self.base_url = base_url
        self._telemetry = telemetry or _default_telemetry
        self._client = openai.AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=0,  # Retries are controlled explicitly via tenacity in the pipeline.
        )
        self._schema = self.build_strict_schema()

    @classmethod
    def _enforce_strict_schema(cls, node: Any) -> Any:
        if isinstance(node, list):
            return [cls._enforce_strict_schema(item) for item in node]
        if not isinstance(node, dict):
            return node

        result = {key: cls._enforce_strict_schema(val) for key, val in node.items()}
        properties = result.get("properties")
        if isinstance(properties, dict):
            result["additionalProperties"] = False
            result["required"] = list(properties.keys())
        elif result.get("type") == "object":
            result["additionalProperties"] = False
        return result

    @classmethod
    def build_strict_schema(cls, schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Recursively enforce additionalProperties=False and required keys for Structured Outputs."""
        base = ReviewInsight.model_json_schema() if schema is None else schema
        return cls._enforce_strict_schema(base)

    @staticmethod
    def _format_review_prompt(review: RawReview) -> str:
        rating_part = f"{review.rating}/5" if review.rating is not None else "unrated"
        return (
            f"Source: {review.source}\n"
            f"Review ID: {review.review_id}\n"
            f"Author: {review.author}\n"
            f"Rating: {rating_part}\n"
            f"Timestamp: {review.timestamp}\n"
            f"Text: {review.text}"
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> Optional["OpenAICompatibleLLMClient"]:
        """Build a client from Settings, returning None if no API key is configured."""
        api_key = settings.resolved_api_key()
        if not api_key:
            return None
        return cls(
            api_key=api_key,
            model=settings.resolved_model(),
            base_url=settings.resolved_base_url(),
            timeout=settings.llm_timeout_seconds,
        )

    async def aclose(self) -> None:
        """Close the underlying async HTTP/OpenAI client cleanly."""
        await self._client.close()

    async def classify_review(self, review: RawReview) -> ReviewInsight:
        messages = [
            {"role": "system", "content": _CLASSIFY_SYSTEM_PROMPT},
            {"role": "user", "content": self._format_review_prompt(review)},
        ]
        try:
            response = await self._client.chat.completions.create(
                model=self.model,
                messages=messages,  # type: ignore[arg-type]
                temperature=0.0,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "ReviewInsight",
                        "schema": self._schema,
                        "strict": True,
                    },
                },
            )
        except openai.BadRequestError as exc:
            err_text = str(exc).lower()
            if "json_schema" not in err_text and "response_format" not in err_text:
                raise
            schema_json = json.dumps(self._schema)
            fallback_messages = [
                {
                    "role": "system",
                    "content": f"{_CLASSIFY_SYSTEM_PROMPT}\nJSON Schema: {schema_json}",
                },
                {"role": "user", "content": self._format_review_prompt(review)},
            ]
            response = await self._client.chat.completions.create(
                model=self.model,
                messages=fallback_messages,  # type: ignore[arg-type]
                temperature=0.0,
                response_format={"type": "json_object"},
            )

        self._telemetry.log_token_usage("classify_review", self.model, getattr(response, "usage", None))
        content = response.choices[0].message.content or ""
        return ReviewInsight.model_validate_json(content)

    async def stream_summary(
        self,
        metrics: AggregatedMetrics,
        sample_insights: List[AnalyzedReview],
    ) -> AsyncIterator[str]:
        samples_payload = [
            {
                "source": item.review.source,
                "review_id": item.review.review_id,
                "rating": item.review.rating,
                "sentiment": item.insight.sentiment,
                "issues": item.insight.issues,
                "urgency": item.insight.urgency,
                "requires_followup": item.insight.requires_followup,
                "summary": item.insight.actionable_summary,
            }
            for item in sample_insights
        ]
        context = {
            "total_reviews": metrics.total_reviews,
            "analyzed_count": metrics.analyzed_count,
            "dlq_count": metrics.dlq_count,
            "sentiment_counts": metrics.sentiment_counts,
            "issue_counts": metrics.issue_counts,
            "urgency_counts": metrics.urgency_counts,
            "high_urgency_count": len(metrics.high_urgency_items),
            "followup_count": len(metrics.followup_queue),
            "representative_insights": samples_payload,
        }
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": _SUMMARY_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "Write a concise executive summary based on this review telemetry JSON:\n"
                        f"{json.dumps(context)}"
                    ),
                },
            ],
            temperature=0.2,
            stream=True,
        )
        async for chunk in stream:
            self._telemetry.log_token_usage("stream_summary", self.model, getattr(chunk, "usage", None))
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield delta.content


# Backward-compatible helper alias for existing tests/imports
_strict_insight_schema = OpenAICompatibleLLMClient.build_strict_schema


class ReviewPipeline:
    """Orchestrates deduplication, bounded async extraction, DLQ isolation, aggregation, and streaming."""

    def __init__(
        self,
        llm_client: LLMClient,
        store: Optional[BaseReviewStore] = None,
        *,
        max_concurrency: int = 5,
        max_retries: int = 3,
        retry_min_wait: float = 0.5,
        retry_max_wait: float = 8.0,
        config: Optional[PipelineConfig] = None,
    ) -> None:
        self.llm_client = llm_client
        self.store = store
        self.config = config or PipelineConfig(
            max_concurrency=max_concurrency,
            max_retries=max_retries,
            retry_min_wait=retry_min_wait,
            retry_max_wait=retry_max_wait,
        )
        self.max_concurrency = self.config.max_concurrency
        self.max_retries = self.config.max_retries
        self.retry_min_wait = self.config.retry_min_wait
        self.retry_max_wait = self.config.retry_max_wait

    @staticmethod
    def deduplicate_in_batch(reviews: List[RawReview]) -> Tuple[List[RawReview], int]:
        """Deduplicate reviews within a single list by (source, review_id)."""
        seen: set[Tuple[str, str]] = set()
        unique: List[RawReview] = []
        duplicates = 0

        for review in reviews:
            key = (review.source, review.review_id)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            unique.append(review)

        return unique, duplicates

    def deduplicate_reviews(
        self,
        reviews: List[RawReview],
        store: Optional[BaseReviewStore] = None,
    ) -> Tuple[List[RawReview], int]:
        """Deduplicate reviews by (source, review_id) in-batch and against the store."""
        unique, batch_duplicates = self.deduplicate_in_batch(reviews)
        target_store = store if store is not None else self.store
        if target_store is None:
            return unique, batch_duplicates

        new_reviews, store_duplicates = target_store.save_reviews(unique)
        return new_reviews, batch_duplicates + store_duplicates

    @staticmethod
    def aggregate_insights(
        insights: List[AnalyzedReview],
        dlq: Optional[List[DeadLetterRecord]] = None,
        total_reviews: Optional[int] = None,
    ) -> AggregatedMetrics:
        """Aggregate sentiment, issue, urgency counts, high-urgency items, and follow-up queue."""
        sentiment_counts: Dict[str, int] = {}
        issue_counts: Dict[str, int] = {}
        urgency_counts: Dict[str, int] = {}
        high_urgency_items: List[AnalyzedReview] = []
        followup_queue: List[AnalyzedReview] = []

        for item in insights:
            sentiment = item.insight.sentiment
            sentiment_counts[sentiment] = sentiment_counts.get(sentiment, 0) + 1

            urgency = item.insight.urgency
            urgency_counts[urgency] = urgency_counts.get(urgency, 0) + 1

            for issue in item.insight.issues:
                issue_counts[issue] = issue_counts.get(issue, 0) + 1

            if urgency == "high":
                high_urgency_items.append(item)
            if item.insight.requires_followup:
                followup_queue.append(item)

        dlq_list = dlq or []
        computed_total = total_reviews if total_reviews is not None else len(insights) + len(dlq_list)
        return AggregatedMetrics(
            total_reviews=computed_total,
            analyzed_count=len(insights),
            dlq_count=len(dlq_list),
            sentiment_counts=sentiment_counts,
            issue_counts=issue_counts,
            urgency_counts=urgency_counts,
            high_urgency_items=high_urgency_items,
            followup_queue=followup_queue,
        )

    @staticmethod
    def _select_sample_insights(
        insights: List[AnalyzedReview],
        max_samples: int = 15,
    ) -> List[AnalyzedReview]:
        urgency_rank = {"high": 0, "medium": 1, "low": 2}
        ordered = sorted(
            insights,
            key=lambda item: (
                urgency_rank.get(item.insight.urgency, 3),
                0 if item.insight.requires_followup else 1,
            ),
        )
        return ordered[:max_samples]

    async def stream_manager_summary(
        self,
        metrics: AggregatedMetrics,
        insights: List[AnalyzedReview],
        max_samples: int = 15,
    ) -> AsyncIterator[str]:
        """Stream a concise stakeholder summary generated from aggregated metrics."""
        samples = self._select_sample_insights(insights, max_samples=max_samples)
        async for chunk in self.llm_client.stream_summary(metrics, samples):
            if chunk:
                yield chunk

    async def _classify_one(
        self,
        review: RawReview,
        semaphore: asyncio.Semaphore,
        max_retries: int,
    ) -> Tuple[Optional[AnalyzedReview], Optional[DeadLetterRecord]]:
        async with semaphore:
            start = time.perf_counter()
            attempts = 0
            try:
                async for attempt in AsyncRetrying(
                    stop=stop_after_attempt(max_retries),
                    wait=wait_exponential_jitter(
                        multiplier=self.retry_min_wait, max=self.retry_max_wait
                    ),
                    retry=retry_if_exception_type(TRANSIENT_EXCEPTIONS),
                    reraise=True,
                ):
                    with attempt:
                        attempts += 1
                        raw_insight = await self.llm_client.classify_review(review)
                        insight = (
                            raw_insight
                            if isinstance(raw_insight, ReviewInsight)
                            else ReviewInsight.model_validate(raw_insight)
                        )
                latency_ms = round((time.perf_counter() - start) * 1000, 3)
                now = _utc_now_iso()
                analyzed = AnalyzedReview(
                    review=review,
                    insight=insight,
                    latency_ms=latency_ms,
                    model=self.llm_client.model,
                    analyzed_at=now,
                    updated_at=now,
                )
                return analyzed, None
            except (ValidationError, json.JSONDecodeError, Exception) as exc:
                error_msg = str(exc)[:500]
                now = _utc_now_iso()
                logger.warning(
                    "Review routed to DLQ",
                    extra={
                        "event": "dlq_enqueued",
                        "source": review.source,
                        "review_id": review.review_id,
                        "error_type": type(exc).__name__,
                        "attempts": max(attempts, 1),
                    },
                )
                dlq_record = DeadLetterRecord(
                    review=review,
                    error_type=type(exc).__name__,
                    error_message=error_msg,
                    last_error=error_msg,
                    attempts=max(attempts, 1),
                    failed_at=now,
                    updated_at=now,
                )
                return None, dlq_record

    @async_timer("analyze_reviews")
    async def analyze_reviews(
        self,
        reviews: List[RawReview],
        *,
        max_concurrency: Optional[int] = None,
        max_retries: Optional[int] = None,
    ) -> AnalysisResult:
        """Analyze a batch of reviews with bounded concurrency, retries, and DLQ isolation."""
        deduped_reviews, _ = self.deduplicate_in_batch(reviews)
        concurrency = max(1, max_concurrency if max_concurrency is not None else self.max_concurrency)
        retries = max(1, max_retries if max_retries is not None else self.max_retries)
        semaphore = asyncio.Semaphore(concurrency)

        tasks = [
            self._classify_one(review=review, semaphore=semaphore, max_retries=retries)
            for review in deduped_reviews
        ]
        results = await asyncio.gather(*tasks)

        insights: List[AnalyzedReview] = []
        dlq: List[DeadLetterRecord] = []
        for analyzed, dlq_record in results:
            if analyzed is not None:
                insights.append(analyzed)
            elif dlq_record is not None:
                dlq.append(dlq_record)

        if self.store is not None:
            if insights:
                self.store.save_insights(insights)
            if dlq:
                self.store.save_dlq(dlq)

        metrics = self.aggregate_insights(insights, dlq=dlq, total_reviews=len(deduped_reviews))
        return AnalysisResult(metrics=metrics, insights=insights, dlq=dlq)


# Backward-compatible module-level wrappers delegating to ReviewPipeline
def deduplicate_reviews(
    reviews: List[RawReview],
    store: Optional[BaseReviewStore] = None,
) -> Tuple[List[RawReview], int]:
    unique, batch_duplicates = ReviewPipeline.deduplicate_in_batch(reviews)
    if store is None:
        return unique, batch_duplicates
    new_reviews, store_duplicates = store.save_reviews(unique)
    return new_reviews, batch_duplicates + store_duplicates


def aggregate_insights(
    insights: List[AnalyzedReview],
    dlq: Optional[List[DeadLetterRecord]] = None,
    total_reviews: Optional[int] = None,
) -> AggregatedMetrics:
    return ReviewPipeline.aggregate_insights(insights, dlq=dlq, total_reviews=total_reviews)


async def stream_manager_summary(
    metrics: AggregatedMetrics,
    insights: List[AnalyzedReview],
    llm_client: LLMClient,
    max_samples: int = 15,
) -> AsyncIterator[str]:
    pipeline = ReviewPipeline(llm_client)
    async for chunk in pipeline.stream_manager_summary(metrics, insights, max_samples=max_samples):
        yield chunk


async def analyze_reviews(
    reviews: List[RawReview],
    llm_client: LLMClient,
    store: Optional[BaseReviewStore] = None,
    *,
    max_concurrency: int = 5,
    max_retries: int = 3,
    retry_min_wait: float = 0.5,
    retry_max_wait: float = 8.0,
) -> AnalysisResult:
    pipeline = ReviewPipeline(
        llm_client=llm_client,
        store=store,
        max_concurrency=max_concurrency,
        max_retries=max_retries,
        retry_min_wait=retry_min_wait,
        retry_max_wait=retry_max_wait,
    )
    return await pipeline.analyze_reviews(reviews)
