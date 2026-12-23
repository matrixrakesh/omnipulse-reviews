import sqlite3
from pathlib import Path

import pytest

from src.schemas import AnalyzedReview, DeadLetterRecord, RawReview, ReviewInsight
from src.store import BaseReviewStore, InMemoryReviewStore, SQLiteReviewStore


def _make_review(source: str, review_id: str, text: str = "Sample review") -> RawReview:
    return RawReview(
        source=source,
        review_id=review_id,
        author="User",
        rating=2,
        text=text,
        timestamp="2026-12-01T10:00:00Z",
    )


def _make_insight(review: RawReview, summary: str, analyzed_at: str, updated_at: str | None = None) -> AnalyzedReview:
    return AnalyzedReview(
        review=review,
        insight=ReviewInsight(
            sentiment="neutral",
            issues=["usability"],
            urgency="medium",
            requires_followup=False,
            actionable_summary=summary,
        ),
        latency_ms=12.5,
        model="fake-model",
        analyzed_at=analyzed_at,
        updated_at=updated_at,
    )


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_dlq_deduplicates_upserts_and_marks_resolved(backend: str, tmp_path: Path):
    store = InMemoryReviewStore() if backend == "memory" else SQLiteReviewStore(tmp_path / "dlq.db")
    review = _make_review("csv", "r-10")
    try:
        first_fail = DeadLetterRecord(
            review=review,
            error_type="ValidationError",
            error_message="first error",
            attempts=2,
            failed_at="2026-12-01T10:00:00+00:00",
        )
        second_fail = DeadLetterRecord(
            review=review,
            error_type="TimeoutError",
            error_message="second error",
            last_error="second error detail",
            attempts=3,
            failed_at="2026-12-01T11:00:00+00:00",
            updated_at="2026-12-01T11:00:00+00:00",
        )

        store.save_dlq([first_fail])
        store.save_dlq([second_fail])

        dlq_items = store.list_dlq()
        assert len(dlq_items) == 1
        assert dlq_items[0].attempts == 5
        assert dlq_items[0].error_type == "TimeoutError"
        assert dlq_items[0].last_error == "second error detail"
        assert dlq_items[0].failed_at == "2026-12-01T10:00:00+00:00"
        assert dlq_items[0].updated_at == "2026-12-01T11:00:00+00:00"
        assert dlq_items[0].resolved_at is None
        assert store.counts()["dlq"] == 1

        # Resolving via successful insight marks resolved_at and excludes from unresolved counts
        store.save_insights([_make_insight(review, "Fixed on retry", "2026-12-01T12:00:00+00:00")])
        assert store.counts()["dlq"] == 0
        assert store.list_dlq(include_resolved=False) == []
        resolved_items = store.list_dlq(include_resolved=True)
        assert len(resolved_items) == 1
        assert resolved_items[0].resolved_at == "2026-12-01T12:00:00+00:00"

        # A subsequent failure re-opens the DLQ entry
        store.save_dlq(
            [
                DeadLetterRecord(
                    review=review,
                    error_type="ValueError",
                    error_message="third error",
                    attempts=1,
                    failed_at="2026-12-01T13:00:00+00:00",
                    updated_at="2026-12-01T13:00:00+00:00",
                )
            ]
        )
        assert store.counts()["dlq"] == 1
        reopened = store.list_dlq()[0]
        assert reopened.resolved_at is None
        assert reopened.attempts == 6
    finally:
        if isinstance(store, SQLiteReviewStore):
            store.close()


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_insights_updated_at_ordering_on_reanalysis(backend: str, tmp_path: Path):
    store = InMemoryReviewStore() if backend == "memory" else SQLiteReviewStore(tmp_path / "insights.db")
    r1 = _make_review("apple_appstore", "r-1")
    r2 = _make_review("apple_appstore", "r-2")
    try:
        store.save_insights(
            [
                _make_insight(r1, "r1 initial", "2026-12-01T10:00:00+00:00", "2026-12-01T10:00:00+00:00"),
                _make_insight(r2, "r2 initial", "2026-12-01T11:00:00+00:00", "2026-12-01T11:00:00+00:00"),
            ]
        )
        initial = store.list_insights()
        assert [i.review.review_id for i in initial] == ["r-2", "r-1"]

        # Re-analyze r1 with a newer updated_at — it must move to the top
        store.save_insights(
            [_make_insight(r1, "r1 updated", "2026-12-01T12:00:00+00:00", "2026-12-01T12:00:00+00:00")]
        )
        updated = store.list_insights()
        assert [i.review.review_id for i in updated] == ["r-1", "r-2"]
        assert updated[0].insight.actionable_summary == "r1 updated"
        assert updated[0].updated_at == "2026-12-01T12:00:00+00:00"
    finally:
        if isinstance(store, SQLiteReviewStore):
            store.close()


def test_sqlite_legacy_schema_migration(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    review = _make_review("csv", "leg-1")
    insight = ReviewInsight(
        sentiment="positive",
        issues=["none"],
        urgency="low",
        requires_followup=False,
        actionable_summary="Legacy insight.",
    )

    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE reviews (
            source TEXT NOT NULL,
            review_id TEXT NOT NULL,
            author TEXT NOT NULL,
            rating INTEGER,
            text TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            PRIMARY KEY (source, review_id)
        );
        CREATE TABLE insights (
            source TEXT NOT NULL,
            review_id TEXT NOT NULL,
            insight_json TEXT NOT NULL,
            latency_ms REAL NOT NULL,
            model TEXT NOT NULL,
            analyzed_at TEXT NOT NULL,
            review_json TEXT NOT NULL,
            PRIMARY KEY (source, review_id)
        );
        CREATE TABLE dlq (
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
    conn.execute(
        "INSERT INTO insights VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            review.source,
            review.review_id,
            insight.model_dump_json(),
            10.0,
            "old-model",
            "2026-12-01T08:00:00+00:00",
            review.model_dump_json(),
        ),
    )
    conn.execute(
        "INSERT INTO dlq (source, review_id, review_json, error_type, error_message, attempts, failed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (review.source, review.review_id, review.model_dump_json(), "Err1", "first", 1, "2026-12-01T08:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO dlq (source, review_id, review_json, error_type, error_message, attempts, failed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (review.source, review.review_id, review.model_dump_json(), "Err2", "second", 2, "2026-12-01T09:00:00+00:00"),
    )
    conn.commit()
    conn.close()

    store = SQLiteReviewStore(db_path)
    try:
        insights = store.list_insights()
        assert len(insights) == 1
        assert insights[0].updated_at == "2026-12-01T08:00:00+00:00"

        dlq_items = store.list_dlq()
        assert len(dlq_items) == 1
        assert dlq_items[0].attempts == 3
        assert dlq_items[0].error_type == "Err2"
        assert dlq_items[0].last_error == "second"
        assert dlq_items[0].failed_at == "2026-12-01T08:00:00+00:00"
        assert dlq_items[0].updated_at == "2026-12-01T09:00:00+00:00"
    finally:
        store.close()


def test_store_abc_contract(tmp_path: Path):
    with pytest.raises(TypeError):
        BaseReviewStore()  # type: ignore[abstract]

    mem = InMemoryReviewStore()
    sql = SQLiteReviewStore(tmp_path / "abc.db")
    try:
        assert isinstance(mem, BaseReviewStore)
        assert isinstance(sql, BaseReviewStore)
    finally:
        sql.close()


def test_sqlite_raises_validation_error_on_corrupted_json(tmp_path: Path):
    from pydantic import ValidationError

    db_path = tmp_path / "corrupt.db"
    store = SQLiteReviewStore(db_path)
    try:
        review = _make_review("csv", "bad-json-1")
        store.save_insights([_make_insight(review, "Valid initially", "2026-12-01T10:00:00+00:00")])

        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE insights SET insight_json = ? WHERE review_id = ?", ("{bad json", "bad-json-1"))
        conn.commit()
        conn.close()

        with pytest.raises(ValidationError):
            store.list_insights()
    finally:
        store.close()

