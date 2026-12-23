from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, List

from src.schemas import RawReview


class BaseReviewAdapter(ABC):
    """Abstract base class for all platform-specific review adapters."""

    source_name: str

    @abstractmethod
    async def fetch(self, **params: Any) -> List[RawReview]:
        """Fetch and normalize reviews from the source into canonical RawReview objects."""
