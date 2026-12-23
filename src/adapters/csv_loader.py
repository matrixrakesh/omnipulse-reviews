from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from src.adapters.base import BaseReviewAdapter
from src.schemas import CsvIngestParams, RawReview

logger = logging.getLogger("omnipulse.adapters.csv")


class CsvReviewAdapter(BaseReviewAdapter):
    """Loads and normalizes generic CSV reviews with alias matching and fallback IDs."""

    source_name = "csv"
    params_model = CsvIngestParams

    DEFAULT_ALIASES: Dict[str, Tuple[str, ...]] = {
        "review_id": ("review_id", "id", "reviewid"),
        "author": ("author", "user", "username", "reviewer", "name"),
        "rating": ("rating", "score", "stars"),
        "text": ("text", "review", "content", "comment", "body", "feedback"),
        "timestamp": ("timestamp", "date", "created_at", "updated_at", "at"),
    }

    def __init__(self) -> None:
        self.last_skipped_rows: List[Dict[str, Any]] = []

    @classmethod
    def _resolve_columns(
        cls,
        headers: List[str],
        column_map: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Optional[str]]:
        lower_to_actual = {h.lstrip("\ufeff").strip().lower(): h for h in headers if h}
        resolved: Dict[str, Optional[str]] = {}

        for canonical, aliases in cls.DEFAULT_ALIASES.items():
            if column_map and canonical in column_map:
                target = column_map[canonical].strip().lower()
                resolved[canonical] = lower_to_actual.get(target)
                continue

            match: Optional[str] = None
            for alias in aliases:
                if alias in lower_to_actual:
                    match = lower_to_actual[alias]
                    break
            resolved[canonical] = match

        return resolved

    @staticmethod
    def _parse_rating(raw_value: Optional[str]) -> Optional[int]:
        if raw_value is None:
            return None
        cleaned = raw_value.strip()
        if not cleaned:
            return None
        try:
            numeric = int(round(float(cleaned)))
        except ValueError:
            return None
        return numeric if 1 <= numeric <= 5 else None

    @staticmethod
    def _fallback_review_id(source: str, author: str, timestamp: str, text: str) -> str:
        digest = hashlib.sha256(f"{source}|{author}|{timestamp}|{text}".encode("utf-8")).hexdigest()
        return digest[:16]

    @staticmethod
    def _read_text(path: Path, encoding: str) -> str:
        return path.read_text(encoding=encoding)

    def parse_with_report(
        self,
        content: str,
        source: str = "csv",
        column_map: Optional[Dict[str, str]] = None,
    ) -> Tuple[List[RawReview], List[Dict[str, Any]]]:
        """Parse CSV text into normalized RawReview objects and collect skipped invalid rows."""
        self.last_skipped_rows = []
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
        if not reader.fieldnames:
            return [], []

        cols = self._resolve_columns(list(reader.fieldnames), column_map)
        text_col = cols["text"]
        if not text_col:
            raise ValueError(
                "CSV must contain a text column (e.g. text, review, content, comment) "
                "or specify column_map['text']."
            )

        reviews: List[RawReview] = []
        skipped: List[Dict[str, Any]] = []
        default_ts = datetime.now(timezone.utc).isoformat()

        for row_num, row in enumerate(reader, start=2):
            text = str(row.get(text_col) or "").strip()
            if not text:
                skipped.append({"row": row_num, "reason": "empty text"})
                continue

            author_col = cols["author"]
            author = str(row.get(author_col) or "").strip() if author_col else ""
            author = author or "Anonymous"

            ts_col = cols["timestamp"]
            timestamp = str(row.get(ts_col) or "").strip() if ts_col else ""
            timestamp = timestamp or default_ts

            id_col = cols["review_id"]
            review_id = str(row.get(id_col) or "").strip() if id_col else ""
            if not review_id:
                review_id = self._fallback_review_id(source, author, timestamp, text)

            rating_col = cols["rating"]
            rating = self._parse_rating(row.get(rating_col)) if rating_col else None

            try:
                reviews.append(
                    RawReview(
                        source=source,
                        review_id=review_id,
                        author=author,
                        rating=rating,
                        text=text,
                        timestamp=timestamp,
                    )
                )
            except ValidationError as exc:
                skipped.append({"row": row_num, "reason": str(exc)})
                continue

        self.last_skipped_rows = skipped
        if skipped:
            logger.warning(
                "Skipped %d invalid CSV row(s)",
                len(skipped),
                extra={"source": source, "skipped_count": len(skipped)},
            )
        return reviews, skipped

    def parse(
        self,
        content: str,
        source: str = "csv",
        column_map: Optional[Dict[str, str]] = None,
    ) -> List[RawReview]:
        """Parse raw CSV text into normalized `RawReview` objects."""
        reviews, _ = self.parse_with_report(content, source=source, column_map=column_map)
        return reviews

    async def load_file(
        self,
        file_path: str | Path,
        source: str = "csv",
        column_map: Optional[Dict[str, str]] = None,
        encoding: str = "utf-8",
    ) -> List[RawReview]:
        """Load and normalize reviews from a CSV file without blocking the event loop."""
        path = Path(file_path)
        content = await asyncio.to_thread(self._read_text, path, encoding)
        return self.parse(content, source=source, column_map=column_map)

    async def fetch(self, **params: Any) -> List[RawReview]:
        validated: CsvIngestParams = self.validate_params(params)
        if validated.csv_content is not None:
            return self.parse(
                validated.csv_content,
                source=validated.source_label,
                column_map=validated.column_map,
            )
        return await self.load_file(
            file_path=str(validated.file_path),
            source=validated.source_label,
            column_map=validated.column_map,
            encoding=validated.encoding,
        )


def parse_csv_reviews(
    content: str,
    source: str = "csv",
    column_map: Optional[Dict[str, str]] = None,
) -> List[RawReview]:
    """Backward-compatible wrapper around CsvReviewAdapter.parse()."""
    return CsvReviewAdapter().parse(content, source=source, column_map=column_map)


async def load_csv_reviews(
    file_path: str | Path,
    source: str = "csv",
    column_map: Optional[Dict[str, str]] = None,
    encoding: str = "utf-8",
) -> List[RawReview]:
    """Backward-compatible wrapper around CsvReviewAdapter.load_file()."""
    return await CsvReviewAdapter().load_file(
        file_path=file_path,
        source=source,
        column_map=column_map,
        encoding=encoding,
    )
