from __future__ import annotations

import asyncio
import csv
import hashlib
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.schemas import RawReview

_DEFAULT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "review_id": ("review_id", "id", "reviewid"),
    "author": ("author", "user", "username", "reviewer", "name"),
    "rating": ("rating", "score", "stars"),
    "text": ("text", "review", "content", "comment", "body", "feedback"),
    "timestamp": ("timestamp", "date", "created_at", "updated_at", "at"),
}


def _resolve_columns(
    headers: List[str],
    column_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Optional[str]]:
    lower_to_actual = {h.lstrip("\ufeff").strip().lower(): h for h in headers if h}
    resolved: Dict[str, Optional[str]] = {}

    for canonical, aliases in _DEFAULT_ALIASES.items():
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


def _fallback_review_id(source: str, author: str, timestamp: str, text: str) -> str:
    digest = hashlib.sha256(f"{source}|{author}|{timestamp}|{text}".encode("utf-8")).hexdigest()
    return digest[:16]


def parse_csv_reviews(
    content: str,
    source: str = "csv",
    column_map: Optional[Dict[str, str]] = None,
) -> List[RawReview]:
    """Parse raw CSV text into normalized `RawReview` objects.

    Supports flexible header aliases, optional `column_map` overrides
    (`canonical_field -> csv_column_name`), and deterministic SHA-256 fallback IDs
    when an ID column is missing or blank.
    """
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not reader.fieldnames:
        return []

    cols = _resolve_columns(list(reader.fieldnames), column_map)
    text_col = cols["text"]
    if not text_col:
        raise ValueError(
            "CSV must contain a text column (e.g. text, review, content, comment) "
            "or specify column_map['text']."
        )

    reviews: List[RawReview] = []
    default_ts = datetime.now(timezone.utc).isoformat()

    for row in reader:
        text = str(row.get(text_col) or "").strip()
        if not text:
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
            review_id = _fallback_review_id(source, author, timestamp, text)

        rating_col = cols["rating"]
        rating = _parse_rating(row.get(rating_col)) if rating_col else None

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

    return reviews


def _read_text(path: Path, encoding: str) -> str:
    return path.read_text(encoding=encoding)


async def load_csv_reviews(
    file_path: str | Path,
    source: str = "csv",
    column_map: Optional[Dict[str, str]] = None,
    encoding: str = "utf-8",
) -> List[RawReview]:
    """Load and normalize reviews from a CSV file without blocking the event loop."""
    path = Path(file_path)
    content = await asyncio.to_thread(_read_text, path, encoding)
    return parse_csv_reviews(content, source=source, column_map=column_map)
