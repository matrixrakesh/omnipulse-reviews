import httpx
from typing import List
from src.schemas import RawReview


async def fetch_appstore_reviews(
    app_id: str,
    country: str = "in",
    timeout: float = 10.0,
) -> List[RawReview]:
    """Fetch live customer reviews from the public Apple App Store RSS JSON feed.

    No API key required. Returns normalized RawReview objects.
    """
    url = (
        f"https://itunes.apple.com/{country}/rss/customerreviews/"
        f"id={app_id}/sortBy=mostRecent/json"
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()

    entries = payload.get("feed", {}).get("entry", [])
    if isinstance(entries, dict):
        entries = [entries]
    reviews: List[RawReview] = []

    for entry in entries:
        # First entry in the RSS feed can be app metadata instead of a review
        if "im:rating" not in entry:
            continue

        text = str(entry["content"]["label"]).strip()
        if not text:
            continue

        reviews.append(
            RawReview(
                source="apple_appstore",
                review_id=entry["id"]["label"],
                author=entry["author"]["name"]["label"],
                rating=int(entry["im:rating"]["label"]),
                text=text,
                timestamp=entry["updated"]["label"],
            )
        )

    return reviews
