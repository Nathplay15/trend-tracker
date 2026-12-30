"""Adds a video from its link. Numbers are read when the platform allows it for free."""
import re
from urllib.parse import urljoin, urlsplit

import requests
import yt_dlp

from .common import from_ts, seconds

# Only these sites are ever contacted, whatever the user pastes
HOSTS = {
    "tiktok.com": "tiktok", "vm.tiktok.com": "tiktok", "vt.tiktok.com": "tiktok", "m.tiktok.com": "tiktok",
    "youtube.com": "youtube", "youtu.be": "youtube", "m.youtube.com": "youtube",
    "bilibili.com": "bilibili", "m.bilibili.com": "bilibili",
    "instagram.com": "instagram", "douyin.com": "douyin", "v.douyin.com": "douyin", "iesdouyin.com": "douyin",
    "xiaohongshu.com": "xiaohongshu", "xhslink.com": "xiaohongshu", "b23.tv": "bilibili",
}
READABLE = {"tiktok", "youtube", "bilibili"}
SHORT = {"v.douyin.com", "xhslink.com", "b23.tv"}  # links given by the "Share" button of the apps


def platform_of(url: str) -> str:
    parts = urlsplit(url)
    return HOSTS.get((parts.hostname or "").lower().removeprefix("www."), "") if parts.scheme == "https" else ""


def expand(url: str) -> str:
    """Follows a short link, without ever leaving its platform."""
    platform = platform_of(url)
    for _ in range(4):
        if (urlsplit(url).hostname or "") not in SHORT:
            break
        try:
            r = requests.get(url, timeout=10, allow_redirects=False, stream=True, headers={"User-Agent": "Mozilla/5.0"})
            r.close()
        except requests.RequestException:
            break
        target = re.sub(r"^http://", "https://", urljoin(url, r.headers.get("location", "")))
        if target == url or platform_of(target) != platform or "/login" in target:
            break
        url = target
    return url


def shared_text(text: str) -> tuple[str, str]:
    """(title, creator) from the text the Douyin and Xiaohongshu apps add to a shared link."""
    text = re.sub(r"https?://\S+.*", "", text or "", flags=re.S)
    artist = ""
    if m := re.search(r"【(.+?)的(?:作品|图文作品)】", text):
        artist, text = m.group(1), text[m.end():]
    elif m := re.search(r"【(.+?) - (.+?) \| 小红书.*?】", text):
        text, artist = m.group(1), m.group(2)
    return re.sub(r"\s+", " ", text).strip()[:200], artist[:80]


def canonical(platform: str, url: str) -> str:
    """Same address as the automatic collection, so that a video is never stored twice."""
    if platform == "youtube" and (m := re.search(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})", url)):
        return f"https://www.youtube.com/shorts/{m.group(1)}"
    if platform == "bilibili" and (m := re.search(r"(BV\w{10})", url)):
        return f"https://www.bilibili.com/video/{m.group(1)}"
    if platform == "douyin" and (m := re.search(r"(?:/video/|modal_id=)(\d{10,})", url)):
        return f"https://www.douyin.com/video/{m.group(1)}"
    return url.split("?")[0].rstrip("/") if platform != "xiaohongshu" else url


def fetch(url: str, text: str = "") -> dict:
    """text: what the app wrote around the link, when it was shared."""
    url = re.sub(r"^http://", "https://", url)
    platform = platform_of(url)
    if not platform:
        raise ValueError("This link is not from a supported platform")
    url = expand(url)
    item = {"platform": platform, "source": "manual", "url": canonical(platform, url), "title": "", "caption": "",
            "artist": "", "creator_subscribers": 0, "likes": 0, "views": 0, "comments": 0, "shares": 0, "saves": 0,
            "region": "CN" if platform in ("douyin", "xiaohongshu", "bilibili") else "", "thumbnail": "", "sound": "",
            "published_at": None, "duration": 0}
    if platform in READABLE:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
                               "socket_timeout": 20}) as ydl:
            d = ydl.extract_info(url, download=False, process=False)
            if d.get("_type") in ("url", "url_transparent"):  # short link
                if platform_of(d["url"]) != platform:
                    raise ValueError("This link is not from a supported platform")
                d = ydl.extract_info(d["url"], download=False, process=False)
        text = d.get("description") or d.get("title") or ""
        covers = {t.get("id"): t.get("url") for t in d.get("thumbnails") or []}
        item.update(
            url=canonical(platform, d.get("webpage_url") or url), title=(d.get("title") or text)[:200], caption=text[:600],
            artist=d.get("channel") or d.get("uploader") or "", creator_subscribers=d.get("channel_follower_count") or 0,
            likes=d.get("like_count") or 0, views=d.get("view_count") or 0, comments=d.get("comment_count") or 0,
            shares=d.get("repost_count") or 0, saves=d.get("save_count") or 0,
            thumbnail=covers.get("cover") or d.get("thumbnail") or "", sound=d.get("track") or "",
            published_at=from_ts(d.get("timestamp")), duration=seconds(d.get("duration")))
    else:
        item["title"], item["artist"] = shared_text(text)
        item["caption"] = item["title"]
    item["title"] = item["title"] or item["url"]
    return item
