from __future__ import annotations

from typing import Any, Dict, List

from src.adapters.appstore import AppStoreAdapter
from src.adapters.base import BaseReviewAdapter
from src.adapters.csv_loader import CsvReviewAdapter
from src.adapters.playstore import PlayStoreAdapter
from src.adapters.youtube import YouTubeAdapter
from src.schemas import RawReview


class AdapterRegistry:
    """Maps canonical source names to BaseReviewAdapter instances."""

    def __init__(self) -> None:
        self._adapters: Dict[str, BaseReviewAdapter] = {}

    def register(self, adapter: BaseReviewAdapter) -> None:
        if not isinstance(adapter, BaseReviewAdapter):
            raise TypeError("Adapter must be an instance of BaseReviewAdapter.")
        if not adapter.source_name or not adapter.source_name.strip():
            raise ValueError("Adapter must define a non-empty source_name.")
        self._adapters[adapter.source_name] = adapter

    def get(self, source_name: str) -> BaseReviewAdapter:
        adapter = self._adapters.get(source_name)
        if adapter is None:
            raise ValueError(f"Unsupported source: {source_name}")
        return adapter

    def list_sources(self) -> List[str]:
        return sorted(self._adapters.keys())

    async def fetch(self, source_name: str, **params: Any) -> List[RawReview]:
        adapter = self.get(source_name)
        return await adapter.fetch(**params)

    @classmethod
    def create_default(cls) -> "AdapterRegistry":
        """Create an AdapterRegistry populated with all built-in review adapters."""
        registry = cls()
        registry.register(AppStoreAdapter())
        registry.register(PlayStoreAdapter())
        registry.register(CsvReviewAdapter())
        registry.register(YouTubeAdapter())
        return registry


def build_default_registry() -> AdapterRegistry:
    """Backward-compatible wrapper around AdapterRegistry.create_default()."""
    return AdapterRegistry.create_default()
