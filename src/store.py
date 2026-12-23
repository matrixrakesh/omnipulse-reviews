from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Dict, List, Optional, Protocol, Tuple

from src.config import Settings
from src.schemas import AnalyzedReview, DeadLetterRecord, RawReview, ReviewInsight


class ReviewStore(Protocol):
    """Persistence and deduplication interface for reviews, insights, and DLQ records."""

    def save_reviews(self, reviews: List[RawReview]) -> Tuple[List[RawReview], int]:
        """Persist reviews deduplicated by (source, review_id).

        Returns (new_reviews, duplicate_count).
        """
        ...

    def list_reviews(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
        only_unanalyzed: bool = False,
    ) -> List[RawReview]:
        ...

    def save_insights(self, items: List[AnalyzedReview]) -> None:
        ...

    def list_insights(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AnalyzedReview]:
        ...

    def save_dlq(self, records: List[DeadLetterRecord]) -> None:
        ...

    def list_dlq(self, limit: Optional[int] = None) -> List[DeadLetterRecord]:
        ...

    def counts(self) -> Dict[str, int]:
        ...


class InMemoryReviewStore:
    """Thread-safe in-memory store useful for tests and ephemeral runs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reviews: Dict[Tuple[str, str], RawReview] = {}
        self._insights: Dict[Tuple[str, str], AnalyzedReview] = {}
        self._dlq: List[DeadLetterRecord] = []

    def save_reviews(self, reviews: List[RawReview]) -> Tuple[List[RawReview], int]:
        new_reviews: List[RawReview] = []
        duplicates = 0
        with self._lock:
            for review in reviews:
                key = (review.source, review.review_id)
                if key in self._reviews:
                    duplicates += 1
                    continue
                self._reviews[key] = review
                new_reviews.append(review)
        return new_reviews, duplicates

    def list_reviews(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
        only_unanalyzed: bool = False,
    ) -> List[RawReview]:
        with self._lock:
            items = list(self._reviews.values())
            if source is not None:
                items = [r for r in items if r.source == source]
            if only_unanalyzed:
                items = [r for r in items if (r.source, r.review_id) not in self._insights]
            if limit is not None:
                items = items[:limit]
            return items

    def save_insights(self, items: List[AnalyzedReview]) -> None:
        with self._lock:
            for item in items:
                key = (item.review.source, item.review.review_id)
                self._insights[key] = item

    def list_insights(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AnalyzedReview]:
        with self._lock:
            items = list(self._insights.values())
            if source is not None:
                items = [i for i in items if i.review.source == source]
            if limit is not None:
                items = items[:limit]
            return items

    def save_dlq(self, records: List[DeadLetterRecord]) -> None:
        with self._lock:
            self._dlq.extend(records)

    def list_dlq(self, limit: Optional[int] = None) -> List[DeadLetterRecord]:
        with self._lock:
            return list(self._dlq[:limit] if limit is not None else self._dlq)

    def counts(self) -> Dict[str, int]:
        with self._lock:
            return {
                "reviews": len(self._reviews),
                "insights": len(self._insights),
                "dlq": len(self._dlq),
            }


class SQLiteReviewStore:
    """SQLite-backed store with (source, review_id) deduplication."""

    def __init__(self, db_path: str | Path = "data/omnipulse.db") -> None:
        self._lock = threading.Lock()
        self._is_memory = str(db_path) == ":memory:"
        if not self._is_memory:
            path = Path(db_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            target = str(path)
        else:
            target = ":memory:"

        self._conn = sqlite3.connect(target, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            if not self._is_memory:
                self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reviews (
                    source TEXT NOT NULL,
                    review_id TEXT NOT NULL,
                    author TEXT NOT NULL,
                    rating INTEGER,
                    text TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    PRIMARY KEY (source, review_id)
                );

                CREATE TABLE IF NOT EXISTS insights (
                    source TEXT NOT NULL,
                    review_id TEXT NOT NULL,
                    insight_json TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    model TEXT NOT NULL,
                    analyzed_at TEXT NOT NULL,
                    review_json TEXT NOT NULL,
                    PRIMARY KEY (source, review_id)
                );

                CREATE TABLE IF NOT EXISTS dlq (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    review_id TEXT NOT NULL,
                    review_json TEXT NOT NULL,
                    error_type TEXT NOT NULL,
                    error_message TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    failed_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def save_reviews(self, reviews: List[RawReview]) -> Tuple[List[RawReview], int]:
        new_reviews: List[RawReview] = []
        duplicates = 0
        with self._lock:
            for review in reviews:
                cursor = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO reviews (source, review_id, author, rating, text, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        review.source,
                        review.review_id,
                        review.author,
                        review.rating,
                        review.text,
                        review.timestamp,
                    ),
                )
                if cursor.rowcount == 1:
                    new_reviews.append(review)
                else:
                    duplicates += 1
            self._conn.commit()
        return new_reviews, duplicates

    def list_reviews(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
        only_unanalyzed: bool = False,
    ) -> List[RawReview]:
        clauses: List[str] = []
        params: List[object] = []

        if source is not None:
            clauses.append("r.source = ?")
            params.append(source)
        if only_unanalyzed:
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM insights i WHERE i.source = r.source AND i.review_id = r.review_id)"
            )

        query = "SELECT r.source, r.review_id, r.author, r.rating, r.text, r.timestamp FROM reviews r"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY r.rowid ASC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        return [
            RawReview(
                source=row["source"],
                review_id=row["review_id"],
                author=row["author"],
                rating=row["rating"],
                text=row["text"],
                timestamp=row["timestamp"],
            )
            for row in rows
        ]

    def save_insights(self, items: List[AnalyzedReview]) -> None:
        with self._lock:
            for item in items:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO insights
                        (source, review_id, insight_json, latency_ms, model, analyzed_at, review_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.review.source,
                        item.review.review_id,
                        item.insight.model_dump_json(),
                        item.latency_ms,
                        item.model,
                        item.analyzed_at,
                        item.review.model_dump_json(),
                    ),
                )
            self._conn.commit()

    def list_insights(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AnalyzedReview]:
        params: List[object] = []
        query = (
            "SELECT review_json, insight_json, latency_ms, model, analyzed_at "
            "FROM insights"
        )
        if source is not None:
            query += " WHERE source = ?"
            params.append(source)
        query += " ORDER BY rowid ASC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        return [
            AnalyzedReview(
                review=RawReview.model_validate(json.loads(row["review_json"])),
                insight=ReviewInsight.model_validate(json.loads(row["insight_json"])),
                latency_ms=row["latency_ms"],
                model=row["model"],
                analyzed_at=row["analyzed_at"],
            )
            for row in rows
        ]

    def save_dlq(self, records: List[DeadLetterRecord]) -> None:
        with self._lock:
            for record in records:
                self._conn.execute(
                    """
                    INSERT INTO dlq
                        (source, review_id, review_json, error_type, error_message, attempts, failed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.review.source,
                        record.review.review_id,
                        record.review.model_dump_json(),
                        record.error_type,
                        record.error_message,
                        record.attempts,
                        record.failed_at,
                    ),
                )
            self._conn.commit()

    def list_dlq(self, limit: Optional[int] = None) -> List[DeadLetterRecord]:
        params: List[object] = []
        query = (
            "SELECT review_json, error_type, error_message, attempts, failed_at "
            "FROM dlq ORDER BY id ASC"
        )
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        return [
            DeadLetterRecord(
                review=RawReview.model_validate(json.loads(row["review_json"])),
                error_type=row["error_type"],
                error_message=row["error_message"],
                attempts=row["attempts"],
                failed_at=row["failed_at"],
            )
            for row in rows
        ]

    def counts(self) -> Dict[str, int]:
        with self._lock:
            reviews = self._conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
            insights = self._conn.execute("SELECT COUNT(*) FROM insights").fetchone()[0]
            dlq = self._conn.execute("SELECT COUNT(*) FROM dlq").fetchone()[0]
        return {"reviews": reviews, "insights": insights, "dlq": dlq}

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def create_store(settings: Settings) -> ReviewStore:
    """Create the configured ReviewStore backend."""
    if settings.store_backend == "memory":
        return InMemoryReviewStore()
    return SQLiteReviewStore(settings.sqlite_path)
