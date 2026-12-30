"""TikTok.

- Followed artists: free through yt-dlp (public profile), with the sound used, the date,
  shares... No follower count, so each video is compared to the artist's median
  (= "this video gets 4x their usual views").
- Hashtag discovery: TikTok blocks yt-dlp on /tag/ pages, hence Apify.
"""
from datetime import datetime, timezone

import yt_dlp

from .apify import run_actor
from .common import seconds

TIKTOK_ACTOR = "clockworks~tiktok-scraper"


def _dt_from_ts(ts):
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc)
    except Exception:
        return None


def _dt_from_iso(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def profile_videos_ytdlp(artist_name: str, handle: str, count: int = 15) -> list[dict]:
    handle = handle.lstrip("@")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
        "playlist_items": f"1-{count}",
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        res = ydl.extract_info(f"https://www.tiktok.com/@{handle}", download=False)
    items = []
    for e in (res or {}).get("entries") or []:
        if not e:
            continue
        url = e.get("webpage_url") or e.get("url")
        if not url:
            continue
        desc = e.get("description") or e.get("title") or ""
        track = e.get("track") or ""
        artists = ", ".join(e.get("artists") or [])
        items.append({
            "platform": "tiktok",
            "source": "watch",
            "title": (e.get("title") or desc)[:200],
            "caption": desc[:600],
            "artist": artist_name,
            "creator_subscribers": 0,
            "likes": e.get("like_count") or 0,
            "views": e.get("view_count") or 0,
            "comments": e.get("comment_count") or 0,
            "shares": e.get("repost_count") or 0,
            "region": "",
            "url": url,
            "thumbnail": next((t["url"] for t in e.get("thumbnails") or [] if t.get("id") == "cover"), ""),
            "sound": f"{track} — {artists}" if track and artists and track.lower() != "original sound" else track,
            "published_at": _dt_from_ts(e.get("timestamp")),
            "duration": seconds(e.get("duration")),
        })
    return items


def _from_apify(d: dict, source: str, artist_name: str | None = None) -> dict | None:
    url = d.get("webVideoUrl")
    if not url or d.get("isAd") or d.get("isSponsored"):
        return None
    author = d.get("authorMeta") or {}
    music = d.get("musicMeta") or {}
    sound = music.get("musicName") or ""
    if sound and music.get("musicAuthor") and not music.get("musicOriginal"):
        sound = f"{sound} — {music['musicAuthor']}"
    text = d.get("text") or ""
    return {
        "platform": "tiktok",
        "source": source,
        "title": text[:200] or f"TikTok @{author.get('name', '')}",
        "caption": text[:600],
        "artist": artist_name or author.get("nickName") or author.get("name") or "",
        "creator_subscribers": author.get("fans") or 0,
        "likes": d.get("diggCount") or 0,
        "views": d.get("playCount") or 0,
        "comments": d.get("commentCount") or 0,
        "shares": d.get("shareCount") or 0,
        "region": "",
        "url": url,
        "thumbnail": (d.get("videoMeta") or {}).get("coverUrl") or "",
        "sound": sound,
        "published_at": _dt_from_iso(d.get("createTimeISO")) or _dt_from_ts(d.get("createTime")),
        "duration": seconds((d.get("videoMeta") or {}).get("duration")),
    }


def hashtag_videos_apify(token: str, hashtags: list[str], per_tag: int = 25) -> list[dict]:
    data = run_actor(token, TIKTOK_ACTOR, {
        "hashtags": [h.lstrip("#") for h in hashtags],
        "resultsPerPage": per_tag,
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
        "shouldDownloadAvatars": False,
        "shouldDownloadMusicCovers": False,
        "shouldDownloadSlideshowImages": False,
    })
    return [x for x in (_from_apify(d, "discovery") for d in data) if x]
