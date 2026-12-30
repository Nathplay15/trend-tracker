"""Instagram Reels through Apify (the only reliable option that does not put an account at risk)."""
from datetime import datetime

from .apify import run_actor
from .common import seconds

REEL_ACTOR = "apify~instagram-reel-scraper"
HASHTAG_ACTOR = "apify~instagram-hashtag-scraper"


def _dt(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _to_item(d: dict, source: str, artist_name: str | None = None) -> dict | None:
    url = d.get("url")
    is_reel = d.get("productType") == "clips" or d.get("type") == "Video"
    if not url or not is_reel:
        return None
    music = d.get("musicInfo") or {}
    sound = ""
    if music.get("song_name") and not music.get("uses_original_audio"):
        sound = f"{music['song_name']} — {music.get('artist_name', '')}".strip(" —")
    views = d.get("videoPlayCount") or d.get("videoViewCount") or d.get("igPlayCount") or 0
    caption = d.get("caption") or ""
    likes = d.get("likesCount") or 0
    return {
        "platform": "instagram",
        "source": source,
        "title": caption.split("\n")[0][:200] or f"Reel @{d.get('ownerUsername', '')}",
        "caption": caption[:600],
        "artist": artist_name or d.get("ownerFullName") or d.get("ownerUsername") or "",
        "creator_subscribers": 0,
        "likes": max(likes, 0),  # -1 = hidden likes
        "views": views,
        "comments": d.get("commentsCount") or 0,
        "shares": d.get("sharesCount") or 0,
        "region": "",
        "url": url,
        "thumbnail": d.get("displayUrl") or "",
        "sound": sound,
        "published_at": _dt(d.get("timestamp")),
        "duration": seconds(d.get("videoDuration")),
    }


def artist_reels(token: str, handles: dict[str, str], max_age_days: int, per_profile: int = 12) -> list[dict]:
    """handles = {instagram_username: display_name}"""
    if not handles:
        return []
    data = run_actor(token, REEL_ACTOR, {
        "username": list(handles),
        "resultsLimit": per_profile,
        "onlyPostsNewerThan": f"{max(max_age_days * 3, 45)} days",
        "skipPinnedPosts": True,
    })
    items = []
    for d in data:
        name = handles.get((d.get("ownerUsername") or "").lower())
        it = _to_item(d, "watch", name)
        if it:
            items.append(it)
    return items


def hashtag_reels(token: str, hashtags: list[str], per_tag: int = 25) -> list[dict]:
    if not hashtags:
        return []
    data = run_actor(token, HASHTAG_ACTOR, {
        "hashtags": [h.lstrip("#") for h in hashtags],
        "resultsType": "reels",
        "resultsLimit": per_tag,
    })
    return [x for x in (_to_item(d, "discovery") for d in data) if x]
