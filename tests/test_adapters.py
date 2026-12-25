import sys
import types
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from src.adapters import (
    fetch_appstore_reviews,
    fetch_playstore_reviews,
    load_csv_reviews,
    parse_csv_reviews,
)


@pytest.mark.asyncio
async def test_appstore_adapter_skips_metadata_and_handles_single_entry():
    payload = {
        "feed": {
            "entry": [
                {"id": {"label": "app-meta"}, "title": {"label": "My App"}},
                {
                    "id": {"label": "rev-1"},
                    "author": {"name": {"label": "Alice"}},
                    "im:rating": {"label": "5"},
                    "content": {"label": "Fast and reliable!"},
                    "updated": {"label": "2026-12-01T08:00:00Z"},
                },
                {
                    "id": {"label": "rev-blank"},
                    "author": {"name": {"label": "Bob"}},
                    "im:rating": {"label": "1"},
                    "content": {"label": "   "},
                    "updated": {"label": "2026-12-01T09:00:00Z"},
                },
            ]
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert "itunes.apple.com/in/rss/customerreviews/id=12345" in str(request.url)
        return httpx.Response(200, json=payload)

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    with patch("src.adapters.appstore.httpx.AsyncClient", lambda **kw: real_client(transport=transport, **kw)):
        reviews = await fetch_appstore_reviews(app_id="12345", country="in")

    assert len(reviews) == 1
    assert reviews[0].source == "apple_appstore"
    assert reviews[0].review_id == "rev-1"
    assert reviews[0].rating == 5

    single_payload = {"feed": {"entry": payload["feed"]["entry"][1]}}
    single_transport = httpx.MockTransport(lambda req: httpx.Response(200, json=single_payload))
    with patch(
        "src.adapters.appstore.httpx.AsyncClient",
        lambda **kw: real_client(transport=single_transport, **kw),
    ):
        single = await fetch_appstore_reviews(app_id="12345")
    assert len(single) == 1
    assert single[0].review_id == "rev-1"


@pytest.mark.asyncio
async def test_appstore_adapter_skips_malformed_entries():
    payload = {
        "feed": {
            "entry": [
                "not-a-dict",
                {
                    "im:rating": {"label": "5"},
                    "content": {"label": "Missing id"},
                    "updated": {"label": "2026-12-01T08:00:00Z"},
                },
                {
                    "id": {"label": "rev-bad-rating"},
                    "im:rating": {"label": "not-a-number"},
                    "content": {"label": "Bad rating"},
                    "updated": {"label": "2026-12-01T08:00:00Z"},
                },
                {
                    "id": {"label": "rev-out-of-range"},
                    "im:rating": {"label": "9"},
                    "content": {"label": "Rating out of range"},
                    "updated": {"label": "2026-12-01T08:00:00Z"},
                },
                {
                    "id": {"label": "rev-missing-updated"},
                    "im:rating": {"label": "4"},
                    "content": {"label": "Missing timestamp"},
                },
                {
                    "id": {"label": "rev-valid-no-author"},
                    "author": {},
                    "im:rating": {"label": "4"},
                    "content": {"label": "Works well without author name."},
                    "updated": {"label": "2026-12-01T10:00:00Z"},
                },
            ]
        }
    }

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
    with patch(
        "src.adapters.appstore.httpx.AsyncClient",
        lambda **kw: real_client(transport=transport, **kw),
    ):
        reviews = await fetch_appstore_reviews(app_id="12345")

    assert len(reviews) == 1
    assert reviews[0].review_id == "rev-valid-no-author"
    assert reviews[0].author == "Anonymous"
    assert reviews[0].rating == 4


@pytest.mark.asyncio
async def test_playstore_adapter_normalizes_and_skips_blank(monkeypatch):
    fake_module = types.ModuleType("google_play_scraper")

    class FakeSort:
        NEWEST = "NEWEST"
        MOST_RELEVANT = "MOST_RELEVANT"
        RATING = "RATING"

    def fake_reviews(app_id, lang, country, sort, count):
        assert app_id == "com.example.app"
        assert sort == FakeSort.NEWEST
        return (
            [
                {
                    "reviewId": "gp-1",
                    "userName": "Priya",
                    "score": 2,
                    "content": "Billing failed twice.",
                    "at": datetime(2026, 12, 10, 12, 30, tzinfo=timezone.utc),
                },
                {
                    "reviewId": "gp-2",
                    "userName": "Empty",
                    "score": 4,
                    "content": "   ",
                    "at": datetime(2026, 12, 10, 12, 35, tzinfo=timezone.utc),
                },
                {
                    "reviewId": "gp-3",
                    "userName": "",
                    "score": 99,
                    "content": "Great UI, smooth search.",
                    "at": None,
                },
            ],
            None,
        )

    fake_module.Sort = FakeSort  # type: ignore[attr-defined]
    fake_module.reviews = fake_reviews  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google_play_scraper", fake_module)

    reviews = await fetch_playstore_reviews("com.example.app", count=10)
    assert len(reviews) == 2
    assert reviews[0].source == "google_play"
    assert reviews[0].review_id == "gp-1"
    assert reviews[0].rating == 2
    assert reviews[1].author == "Anonymous"
    assert reviews[1].rating is None


def test_csv_parse_aliases_and_fallback_hash():
    csv_text = (
        "\ufeffUser,Stars,Comment,Date\n"
        "Sam,4,Works great for tracking expenses.,2026-12-01\n"
        "Alex,bad,   ,2026-12-02\n"
        "Jordan,2.0,Support never replied.,2026-12-03\n"
    )
    first = parse_csv_reviews(csv_text, source="support_csv")
    second = parse_csv_reviews(csv_text, source="support_csv")
    assert len(first) == 2
    assert first[0].rating == 4
    assert first[1].rating == 2
    assert first[0].review_id == second[0].review_id
    assert first[0].review_id != first[1].review_id


@pytest.mark.asyncio
async def test_csv_load_file_with_column_map(tmp_path: Path):
    csv_file = tmp_path / "feedback.csv"
    csv_file.write_text(
        "ticket_id,customer,body_text,created\n"
        "T-100,Maya,Export button is missing.,2026-12-11T09:00:00Z\n",
        encoding="utf-8",
    )
    reviews = await load_csv_reviews(
        csv_file,
        source="tickets",
        column_map={
            "review_id": "ticket_id",
            "author": "customer",
            "text": "body_text",
            "timestamp": "created",
        },
    )
    assert len(reviews) == 1
    assert reviews[0].review_id == "T-100"
    assert reviews[0].author == "Maya"
    assert reviews[0].source == "tickets"


def test_csv_missing_text_column_raises():
    with pytest.raises(ValueError, match="text column"):
        parse_csv_reviews("id,author\n1,Jane\n")


@pytest.mark.asyncio
async def test_adapter_subclasses_and_registry():
    from src.adapters import (
        AdapterRegistry,
        AppStoreAdapter,
        BaseReviewAdapter,
        CsvReviewAdapter,
        PlayStoreAdapter,
        build_default_registry,
    )

    registry = build_default_registry()
    assert registry.list_sources() == ["apple_appstore", "csv", "google_play", "youtube"]
    assert isinstance(registry.get("apple_appstore"), (BaseReviewAdapter, AppStoreAdapter))
    assert isinstance(registry.get("google_play"), (BaseReviewAdapter, PlayStoreAdapter))
    assert isinstance(registry.get("csv"), (BaseReviewAdapter, CsvReviewAdapter))

    csv_reviews = await registry.fetch(
        "csv",
        csv_content="review_id,rating,text\nreg-1,5,Registry dispatch works!\n",
    )
    assert len(csv_reviews) == 1
    assert csv_reviews[0].review_id == "reg-1"

    custom = AdapterRegistry()
    with pytest.raises(ValueError, match="Unsupported source"):
        custom.get("unknown")

    with pytest.raises(ValueError, match="app_id"):
        await AppStoreAdapter().fetch()

    with pytest.raises(ValueError, match="app_id"):
        await PlayStoreAdapter().fetch()

    with pytest.raises(ValueError, match="csv_content or params.file_path"):
        await CsvReviewAdapter().fetch()


@pytest.mark.asyncio
async def test_playstore_skips_malformed_and_csv_reports_skipped(monkeypatch):
    from src.adapters import CsvReviewAdapter

    fake_module = types.ModuleType("google_play_scraper")

    class FakeSort:
        NEWEST = "NEWEST"
        MOST_RELEVANT = "MOST_RELEVANT"
        RATING = "RATING"

    def fake_reviews(app_id, lang, country, sort, count):
        return (
            [
                "not-a-dict",
                {"userName": "NoId", "content": "Missing id"},
                {"reviewId": "gp-empty", "userName": "Blank", "content": "   "},
                {"reviewId": "gp-ok", "userName": "Dana", "score": 5, "content": "Solid!", "at": None},
            ],
            None,
        )

    fake_module.Sort = FakeSort  # type: ignore[attr-defined]
    fake_module.reviews = fake_reviews  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google_play_scraper", fake_module)

    ps_reviews = await fetch_playstore_reviews("com.example.app")
    assert len(ps_reviews) == 1
    assert ps_reviews[0].review_id == "gp-ok"

    csv_adapter = CsvReviewAdapter()
    reviews, skipped = csv_adapter.parse_with_report(
        "review_id,text\n"
        "1,Valid row\n"
        "2,   \n"
        "3,Another valid row\n"
    )
    assert len(reviews) == 2
    assert len(skipped) == 1
    assert skipped[0]["row"] == 3
    assert skipped[0]["reason"] == "empty text"
    assert csv_adapter.last_skipped_rows == skipped


@pytest.mark.asyncio
async def test_youtube_adapter_pagination_normalization_and_errors():
    from src.adapters import YouTubeAdapter, fetch_youtube_reviews

    pages = [
        {
            "nextPageToken": "page-2",
            "items": [
                {
                    "id": "thread-1",
                    "snippet": {
                        "topLevelComment": {
                            "id": "yt-1",
                            "snippet": {
                                "authorDisplayName": "Asha",
                                "textOriginal": "Really clear walkthrough!",
                                "publishedAt": "2026-12-20T10:00:00Z",
                            },
                        }
                    },
                },
                {
                    "id": "thread-blank",
                    "snippet": {
                        "topLevelComment": {
                            "id": "yt-blank",
                            "snippet": {
                                "authorDisplayName": "Ghost",
                                "textOriginal": "   ",
                                "publishedAt": "2026-12-20T10:01:00Z",
                            },
                        }
                    },
                },
                {
                    "id": "thread-no-author",
                    "snippet": {
                        "topLevelComment": {
                            "id": "yt-2",
                            "snippet": {
                                "textDisplay": "Audio cuts out at 04:12",
                                "updatedAt": "2026-12-20T10:02:00Z",
                            },
                        }
                    },
                },
            ],
        },
        {
            "items": [
                {
                    "id": "thread-3",
                    "snippet": {
                        "topLevelComment": {
                            "snippet": {
                                "authorDisplayName": "Dev",
                                "textOriginal": "Fallback to thread ID works.",
                            }
                        }
                    },
                },
                {
                    "id": "thread-4",
                    "snippet": {
                        "topLevelComment": {
                            "id": "yt-4",
                            "snippet": {
                                "authorDisplayName": "Extra",
                                "textOriginal": "Should be truncated by max_results=3",
                            },
                        }
                    },
                },
            ]
        },
    ]
    seen_tokens = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/youtube/v3/commentThreads"
        assert request.url.params["videoId"] == "vid-123"
        assert request.url.params["key"] == "secret-yt-key"
        token = request.url.params.get("pageToken")
        seen_tokens.append(token)
        return httpx.Response(200, json=pages[0] if token is None else pages[1])

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)
    with patch(
        "src.adapters.youtube.httpx.AsyncClient",
        lambda **kw: real_client(transport=transport, **kw),
    ):
        reviews = await fetch_youtube_reviews(
            video_id="vid-123",
            api_key="secret-yt-key",
            max_results=3,
        )

    assert seen_tokens == [None, "page-2"]
    assert len(reviews) == 3
    assert [r.review_id for r in reviews] == ["yt-1", "yt-2", "thread-3"]
    assert all(r.source == "youtube" and r.rating is None for r in reviews)
    assert reviews[1].author == "Anonymous"
    assert reviews[1].text == "Audio cuts out at 04:12"
    assert reviews[1].timestamp == "2026-12-20T10:02:00Z"
    assert reviews[2].timestamp  # ISO fallback populated

    # Missing API key raises ValueError
    with pytest.raises(ValueError, match="api_key is required"):
        await YouTubeAdapter().fetch(video_id="vid-123")

    # API error sanitizes api_key from raised message
    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"message": "Bad key secret-yt-key"}},
        )

    err_transport = httpx.MockTransport(err_handler)
    with patch(
        "src.adapters.youtube.httpx.AsyncClient",
        lambda **kw: real_client(transport=err_transport, **kw),
    ):
        with pytest.raises(RuntimeError) as exc_info:
            await fetch_youtube_reviews(video_id="vid-123", api_key="secret-yt-key")
    assert "secret-yt-key" not in str(exc_info.value)
    assert "403" in str(exc_info.value)



