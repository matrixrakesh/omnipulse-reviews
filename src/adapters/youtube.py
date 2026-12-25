from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, List, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.adapters.base import BaseReviewAdapter
from src.schemas import RawReview, YouTubeIngestParams

logger = logging.getLogger("omnipulse.adapters.youtube")

YOUTUBE_COMMENT_THREADS_URL = "https://www.googleapis.com/youtube/v3/commentThreads"


class _YouTubeCommentSnippet(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    author_display_name: Optional[str] = Field(default=None, alias="authorDisplayName")
    text_original: Optional[str] = Field(default=None, alias="textOriginal")
    text_display: Optional[str] = Field(default=None, alias="textDisplay")
    published_at: Optional[str] = Field(default=None, alias="publishedAt")
    updated_at: Optional[str] = Field(default=None, alias="updatedAt")


class _YouTubeTopLevelComment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = None
    snippet: Optional[_YouTubeCommentSnippet] = None


class _YouTubeThreadSnippet(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    top_level_comment: Optional[_YouTubeTopLevelComment] = Field(
        default=None,
        alias="topLevelComment",
    )


class _YouTubeCommentThread(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Optional[str] = None
    snippet: Optional[_YouTubeThreadSnippet] = None

    def to_raw_review(self, source: str) -> Optional[RawReview]:
        top_comment = self.snippet.top_level_comment if self.snippet else None
        comment_snippet = top_comment.snippet if top_comment else None
        if comment_snippet is None:
            return None

        review_id = str((top_comment.id if top_comment else None) or self.id or "").strip()
        if not review_id:
            return None

        text = str(comment_snippet.text_original or comment_snippet.text_display or "").strip()
        if not text:
            return None

        author = str(comment_snippet.author_display_name or "").strip() or "Anonymous"
        timestamp = (
            str(comment_snippet.published_at or comment_snippet.updated_at or "").strip()
            or datetime.now(timezone.utc).isoformat()
        )

        return RawReview(
            source=source,
            review_id=review_id,
            author=author,
            rating=None,
            text=text,
            timestamp=timestamp,
        )


class YouTubeAdapter(BaseReviewAdapter):
    """Fetches top-level video comments from YouTube Data API v3 commentThreads.list."""

    source_name = "youtube"
    params_model = YouTubeIngestParams

    @staticmethod
    def _extract_error_message(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return f"YouTube API returned HTTP {response.status_code}."
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                message = err.get("message")
                if message:
                    return f"YouTube API error ({response.status_code}): {message}"
        return f"YouTube API returned HTTP {response.status_code}."

    @staticmethod
    def _sanitize_error(message: str, api_key: str) -> str:
        if api_key:
            return message.replace(api_key, "***")
        return message

    async def fetch(self, **params: Any) -> List[RawReview]:
        validated: YouTubeIngestParams = self.validate_params(params)
        if not validated.api_key:
            raise ValueError("api_key is required for youtube ingestion.")

        reviews: List[RawReview] = []
        page_token: Optional[str] = None
        seen_tokens: set[str] = set()

        async with httpx.AsyncClient(timeout=validated.timeout) as client:
            while len(reviews) < validated.max_results:
                remaining = validated.max_results - len(reviews)
                query: dict[str, Any] = {
                    "part": "snippet",
                    "videoId": validated.video_id,
                    "maxResults": min(100, remaining),
                    "order": validated.order,
                    "textFormat": "plainText",
                    "key": validated.api_key,
                }
                if page_token:
                    query["pageToken"] = page_token

                try:
                    response = await client.get(YOUTUBE_COMMENT_THREADS_URL, params=query)
                except httpx.HTTPError as exc:
                    raise RuntimeError(
                        self._sanitize_error(f"YouTube request failed: {exc}", validated.api_key)
                    ) from None

                if response.status_code >= 400:
                    raise RuntimeError(
                        self._sanitize_error(
                            self._extract_error_message(response),
                            validated.api_key,
                        )
                    )

                payload = response.json()
                if not isinstance(payload, dict):
                    break

                items = payload.get("items", [])
                if not isinstance(items, list) or not items:
                    break

                for item in items:
                    if not isinstance(item, dict):
                        continue
                    try:
                        thread = _YouTubeCommentThread.model_validate(item)
                        review = thread.to_raw_review(self.source_name)
                    except ValidationError:
                        logger.warning("Skipping malformed YouTube comment thread entry")
                        continue
                    if review is not None:
                        reviews.append(review)
                        if len(reviews) >= validated.max_results:
                            break

                next_token = payload.get("nextPageToken")
                if not isinstance(next_token, str) or not next_token or next_token in seen_tokens:
                    break
                seen_tokens.add(next_token)
                page_token = next_token

        return reviews


async def fetch_youtube_reviews(
    video_id: str,
    api_key: str,
    max_results: int = 100,
    order: str = "time",
    timeout: float = 10.0,
) -> List[RawReview]:
    """Backward-compatible wrapper around YouTubeAdapter.fetch()."""
    return await YouTubeAdapter().fetch(
        video_id=video_id,
        api_key=api_key,
        max_results=max_results,
        order=order,
        timeout=timeout,
    )
