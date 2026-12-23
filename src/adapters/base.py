from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, List, Optional

from pydantic import BaseModel

from src.schemas import RawReview


class BaseReviewAdapter(ABC):
    """Abstract base class for all platform-specific review adapters."""

    source_name: str
    params_model: ClassVar[Optional[type[BaseModel]]] = None

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> Any:
        """Validate incoming adapter parameters via the subclass params_model when defined."""
        if cls.params_model is None:
            return params
        return cls.params_model.model_validate(params)

    @abstractmethod
    async def fetch(self, **params: Any) -> List[RawReview]:
        """Fetch and normalize reviews from the source into canonical RawReview objects."""
