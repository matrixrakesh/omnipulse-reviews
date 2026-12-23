from __future__ import annotations

import sqlite3
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.config import Settings
from src.schemas import AnalyzedReview, DeadLetterRecord, RawReview, ReviewInsight


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class BaseReviewStore(ABC):
    """Abstract persistence and deduplication interface for reviews, insights, and DLQ records."""

    @abstractmethod
    def save_reviews(self, reviews: List[RawReview]) -> Tuple[List[RawReview], int]:
        """Persist reviews deduplicated by (source, review_id).

        Returns (new_reviews, duplicate_count).
        """

    @abstractmethod
    def list_reviews(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
        only_unanalyzed: bool = False,
    ) -> List[RawReview]:
        """List stored reviews with optional source, limit, and unanalyzed filters."""

    @abstractmethod
    def save_insights(self, items: List[AnalyzedReview]) -> None:
        """Upsert analyzed review insights and mark matching open DLQ records resolved."""

    @abstractmethod
    def list_insights(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AnalyzedReview]:
        """List stored insights ordered deterministically by updated_at descending."""

    @abstractmethod
    def save_dlq(self, records: List[DeadLetterRecord]) -> None:
        """Upsert dead-letter records deduplicated by (source, review_id)."""

    @abstractmethod
    def list_dlq(
        self,
        limit: Optional[int] = None,
        include_resolved: bool = True,
    ) -> List[DeadLetterRecord]:
        """List dead-letter records ordered by updated_at descending."""

    @abstractmethod
    def counts(self) -> Dict[str, int]:
        """Return counts of reviews, insights, and unresolved DLQ records."""

    def close(self) -> None:
        """Release any underlying store resources (no-op by default)."""

    @classmethod
    def from_settings(cls, settings: Settings) -> "BaseReviewStore":
        """Factory creating the configured concrete BaseReviewStore subclass."""
        if settings.store_backend == "memory":
            return InMemoryReviewStore()
        return SQLiteReviewStore(settings.sqlite_path)


# Backward-compatible type alias for existing imports
ReviewStore = BaseReviewStore


class InMemoryReviewStore(BaseReviewStore):
    """Thread-safe in-memory store useful for tests and ephemeral runs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._reviews: Dict[Tuple[str, str], RawReview] = {}
        self._insights: Dict[Tuple[str, str], Tuple[AnalyzedReview, int]] = {}
        self._dlq: Dict[Tuple[str, str], Tuple[DeadLetterRecord, int]] = {}

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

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
                updated_at = item.updated_at or item.analyzed_at or _utc_now_iso()
                stored = item.model_copy(update={"updated_at": updated_at})
                self._insights[key] = (stored, self._next_seq())

                if key in self._dlq:
                    dlq_rec, dlq_seq = self._dlq[key]
                    if dlq_rec.resolved_at is None:
                        resolved = dlq_rec.model_copy(
                            update={"resolved_at": updated_at, "updated_at": updated_at}
                        )
                        self._dlq[key] = (resolved, dlq_seq)

    def list_insights(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AnalyzedReview]:
        with self._lock:
            entries = list(self._insights.values())
            if source is not None:
                entries = [entry for entry in entries if entry[0].review.source == source]
            entries.sort(key=lambda entry: (entry[0].updated_at or entry[0].analyzed_at, entry[1]), reverse=True)
            items = [entry[0] for entry in entries]
            if limit is not None:
                items = items[:limit]
            return items

    def save_dlq(self, records: List[DeadLetterRecord]) -> None:
        with self._lock:
            for record in records:
                key = (record.review.source, record.review.review_id)
                last_error = record.last_error if record.last_error is not None else record.error_message
                updated_at = record.updated_at or record.failed_at or _utc_now_iso()

                if key in self._dlq:
                    existing, _ = self._dlq[key]
                    merged = existing.model_copy(
                        update={
                            "review": record.review,
                            "error_type": record.error_type,
                            "error_message": record.error_message,
                            "last_error": last_error,
                            "attempts": existing.attempts + record.attempts,
                            "updated_at": updated_at,
                            "resolved_at": None,
                        }
                    )
                    self._dlq[key] = (merged, self._next_seq())
                else:
                    created = record.model_copy(
                        update={
                            "last_error": last_error,
                            "updated_at": updated_at,
                        }
                    )
                    self._dlq[key] = (created, self._next_seq())

    def list_dlq(
        self,
        limit: Optional[int] = None,
        include_resolved: bool = True,
    ) -> List[DeadLetterRecord]:
        with self._lock:
            entries = list(self._dlq.values())
            if not include_resolved:
                entries = [entry for entry in entries if entry[0].resolved_at is None]
            entries.sort(
                key=lambda entry: (entry[0].updated_at or entry[0].failed_at, entry[1]),
                reverse=True,
            )
            items = [entry[0] for entry in entries]
            if limit is not None:
                items = items[:limit]
            return items

    def counts(self) -> Dict[str, int]:
        with self._lock:
            unresolved_dlq = sum(1 for rec, _ in self._dlq.values() if rec.resolved_at is None)
            return {
                "reviews": len(self._reviews),
                "insights": len(self._insights),
                "dlq": unresolved_dlq,
            }


class SQLiteReviewStore(BaseReviewStore):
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

    def _table_columns(self, table_name: str) -> set[str]:
        rows = self._conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        return {str(row["name"]) for row in rows}

    def _migrate_insights_if_needed(self) -> None:
        cols = self._table_columns("insights")
        if cols and "updated_at" not in cols:
            self._conn.execute("ALTER TABLE insights ADD COLUMN updated_at TEXT")
            self._conn.execute("UPDATE insights SET updated_at = analyzed_at WHERE updated_at IS NULL")

    def _migrate_dlq_if_needed(self) -> None:
        cols = self._table_columns("dlq")
        if not cols or {"last_error", "updated_at", "resolved_at"}.issubset(cols):
            return

        legacy_rows = self._conn.execute(
            "SELECT source, review_id, review_json, error_type, error_message, attempts, failed_at "
            "FROM dlq ORDER BY id ASC"
        ).fetchall()
        self._conn.execute("ALTER TABLE dlq RENAME TO dlq_legacy")
        self._conn.execute(
            """
            CREATE TABLE dlq (
                source TEXT NOT NULL,
                review_id TEXT NOT NULL,
                review_json TEXT NOT NULL,
                error_type TEXT NOT NULL,
                error_message TEXT NOT NULL,
                last_error TEXT,
                attempts INTEGER NOT NULL,
                failed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                resolved_at TEXT,
                PRIMARY KEY (source, review_id)
            )
            """
        )
        for row in legacy_rows:
            self._conn.execute(
                """
                INSERT INTO dlq
                    (source, review_id, review_json, error_type, error_message, last_error, attempts, failed_at, updated_at, resolved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(source, review_id) DO UPDATE SET
                    review_json = excluded.review_json,
                    error_type = excluded.error_type,
                    error_message = excluded.error_message,
                    last_error = excluded.last_error,
                    attempts = dlq.attempts + excluded.attempts,
                    updated_at = excluded.updated_at,
                    resolved_at = NULL
                """,
                (
                    row["source"],
                    row["review_id"],
                    row["review_json"],
                    row["error_type"],
                    row["error_message"],
                    row["error_message"],
                    row["attempts"],
                    row["failed_at"],
                    row["failed_at"],
                ),
            )
        self._conn.execute("DROP TABLE dlq_legacy")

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
                    updated_at TEXT NOT NULL,
                    review_json TEXT NOT NULL,
                    PRIMARY KEY (source, review_id)
                );

                CREATE TABLE IF NOT EXISTS dlq (
                    source TEXT NOT NULL,
                    review_id TEXT NOT NULL,
                    review_json TEXT NOT NULL,
                    error_type TEXT NOT NULL,
                    error_message TEXT NOT NULL,
                    last_error TEXT,
                    attempts INTEGER NOT NULL,
                    failed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    resolved_at TEXT,
                    PRIMARY KEY (source, review_id)
                );
                """
            )
            self._migrate_insights_if_needed()
            self._migrate_dlq_if_needed()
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
                updated_at = item.updated_at or item.analyzed_at or _utc_now_iso()
                self._conn.execute(
                    """
                    INSERT INTO insights
                        (source, review_id, insight_json, latency_ms, model, analyzed_at, updated_at, review_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, review_id) DO UPDATE SET
                        insight_json = excluded.insight_json,
                        latency_ms = excluded.latency_ms,
                        model = excluded.model,
                        analyzed_at = excluded.analyzed_at,
                        updated_at = excluded.updated_at,
                        review_json = excluded.review_json
                    """,
                    (
                        item.review.source,
                        item.review.review_id,
                        item.insight.model_dump_json(),
                        item.latency_ms,
                        item.model,
                        item.analyzed_at,
                        updated_at,
                        item.review.model_dump_json(),
                    ),
                )
                self._conn.execute(
                    """
                    UPDATE dlq
                    SET resolved_at = ?, updated_at = ?
                    WHERE source = ? AND review_id = ? AND resolved_at IS NULL
                    """,
                    (updated_at, updated_at, item.review.source, item.review.review_id),
                )
            self._conn.commit()

    def list_insights(
        self,
        source: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[AnalyzedReview]:
        params: List[object] = []
        query = (
            "SELECT review_json, insight_json, latency_ms, model, analyzed_at, updated_at "
            "FROM insights"
        )
        if source is not None:
            query += " WHERE source = ?"
            params.append(source)
        query += " ORDER BY updated_at DESC, rowid DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        return [
            AnalyzedReview(
                review=RawReview.model_validate_json(row["review_json"]),
                insight=ReviewInsight.model_validate_json(row["insight_json"]),
                latency_ms=row["latency_ms"],
                model=row["model"],
                analyzed_at=row["analyzed_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def save_dlq(self, records: List[DeadLetterRecord]) -> None:
        with self._lock:
            for record in records:
                last_error = record.last_error if record.last_error is not None else record.error_message
                updated_at = record.updated_at or record.failed_at or _utc_now_iso()
                self._conn.execute(
                    """
                    INSERT INTO dlq
                        (source, review_id, review_json, error_type, error_message, last_error, attempts, failed_at, updated_at, resolved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, review_id) DO UPDATE SET
                        review_json = excluded.review_json,
                        error_type = excluded.error_type,
                        error_message = excluded.error_message,
                        last_error = excluded.last_error,
                        attempts = dlq.attempts + excluded.attempts,
                        updated_at = excluded.updated_at,
                        resolved_at = NULL
                    """,
                    (
                        record.review.source,
                        record.review.review_id,
                        record.review.model_dump_json(),
                        record.error_type,
                        record.error_message,
                        last_error,
                        record.attempts,
                        record.failed_at,
                        updated_at,
                        record.resolved_at,
                    ),
                )
            self._conn.commit()

    def list_dlq(
        self,
        limit: Optional[int] = None,
        include_resolved: bool = True,
    ) -> List[DeadLetterRecord]:
        params: List[object] = []
        query = (
            "SELECT review_json, error_type, error_message, last_error, attempts, failed_at, updated_at, resolved_at "
            "FROM dlq"
        )
        if not include_resolved:
            query += " WHERE resolved_at IS NULL"
        query += " ORDER BY updated_at DESC, rowid DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        return [
            DeadLetterRecord(
                review=RawReview.model_validate_json(row["review_json"]),
                error_type=row["error_type"],
                error_message=row["error_message"],
                last_error=row["last_error"],
                attempts=row["attempts"],
                failed_at=row["failed_at"],
                updated_at=row["updated_at"],
                resolved_at=row["resolved_at"],
            )
            for row in rows
        ]

    def counts(self) -> Dict[str, int]:
        with self._lock:
            reviews = self._conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
            insights = self._conn.execute("SELECT COUNT(*) FROM insights").fetchone()[0]
            dlq = self._conn.execute(
                "SELECT COUNT(*) FROM dlq WHERE resolved_at IS NULL"
            ).fetchone()[0]
        return {"reviews": reviews, "insights": insights, "dlq": dlq}

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def create_store(settings: Settings) -> BaseReviewStore:
    """Backward-compatible wrapper around BaseReviewStore.from_settings()."""
    return BaseReviewStore.from_settings(settings)
