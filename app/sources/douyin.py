"""Douyin (抖音) through Apify (zen-studio/douyin-search-scraper), ~$5 / 1,000 results."""
from .apify import run_actor
from .common import from_iso, from_ts, parse_count, seconds

ACTOR = "zen-studio~douyin-search-scraper"


def _publish_time(days: int) -> str:
    if days <= 1:
        return "one_day"
    if days <= 7:
        return "one_week"
    return "half_year"


def search(token: str, keywords: list[str], source: str, max_age_days: int, per_query: int) -> list[dict]:
    data = run_actor(token, ACTOR, {
        "keywords": keywords,
        "maxResultsPerQuery": per_query,
        "sort": "most_liked",
        "publishTime": _publish_time(max_age_days),
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
    })
    items = []
    for d in data:
        url = d.get("url") or d.get("shareUrl")
        if not url:
            continue
        st = d.get("statistics") or {}
        author = d.get("authorMeta") or {}
        music = d.get("musicMeta") or {}
        text = d.get("text") or d.get("caption") or d.get("itemTitle") or ""
        sound = " — ".join(x for x in (music.get("title"), music.get("author")) if x)
        items.append({
            "platform": "douyin",
            "source": source,
            "title": (d.get("itemTitle") or text)[:200],
            "caption": text[:600],
            "artist": author.get("name") or author.get("username") or "",
            "creator_subscribers": parse_count(author.get("followersCount")),
            "likes": parse_count(st.get("diggCount")),
            "views": parse_count(st.get("playCount")),
            "comments": parse_count(st.get("commentCount")),
            "shares": parse_count(st.get("shareCount")),
            "saves": parse_count(st.get("collectCount")),
            "region": "CN",
            "url": url,
            "thumbnail": (d.get("videoMeta") or {}).get("cover") or "",
            "sound": sound,
            "published_at": from_ts(d.get("createTime")) or from_iso(d.get("createDate")),
            "duration": seconds((d.get("videoMeta") or {}).get("duration")),
        })
    return items
