"""Xiaohongshu / RedNote (小红书) through Apify (zen-studio/rednote-search-scraper).

No public view count: the score relies on likes + saves + comments.
"""
from .apify import run_actor
from .common import from_ts, parse_count, seconds

ACTOR = "zen-studio~rednote-search-scraper"


def _time_filter(days: int) -> str:
    if days <= 1:
        return "1d"
    if days <= 7:
        return "1w"
    return "6mo"


def _first_image(images) -> str:
    if not images:
        return ""
    img = images[0]
    return img if isinstance(img, str) else (img.get("url") or img.get("url_default") or "")


def search(token: str, keywords: list[str], source: str, max_age_days: int, per_query: int) -> list[dict]:
    data = run_actor(token, ACTOR, {
        "keywords": keywords,
        "maxResults": per_query,
        "sortType": "popularity_descending",
        "noteType": "video",
        "timeFilter": _time_filter(max_age_days),
        "topUpFromOtherSorts": False,
    })
    items = []
    for d in data:
        url = d.get("url")
        if not url or (d.get("type") and d.get("type") != "video"):
            continue
        eng = d.get("engagement") or {}
        author = d.get("author") or {}
        video = d.get("video") or {}
        title = d.get("title") or (d.get("desc") or "").split("\n")[0]
        items.append({
            "platform": "xiaohongshu",
            "source": source,
            "title": title[:200],
            "caption": (d.get("desc") or "")[:600],
            "artist": author.get("nickname") or "",
            "creator_subscribers": 0,
            "likes": parse_count(eng.get("liked_count")),
            "views": 0,
            "comments": parse_count(eng.get("comments_count")),
            "shares": parse_count(eng.get("shared_count")),
            "saves": parse_count(eng.get("collected_count")),
            "region": "CN",
            "url": url,
            "thumbnail": video.get("thumbnail") or _first_image(d.get("images")),
            "sound": "",
            "published_at": from_ts(d.get("timestamp")),
            "duration": seconds(video.get("duration")),
        })
    return items
