"""Keeps a copy of the thumbnails that expire (TikTok, Instagram, Douyin, Xiaohongshu)."""
import os
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import requests

from .database import DATA_DIR
from .models import Favorite, Idea, TrendItem

FOLDER = os.path.join(DATA_DIR, "thumbs")
NAME_RE = re.compile(r"[0-9a-f]{32}\.(jpg|png|webp)")
TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
# The addresses come from collected data: only the platforms' image servers are contacted
HOSTS = ("tiktokcdn.com", "tiktokcdn-eu.com", "tiktokcdn-us.com", "cdninstagram.com", "fbcdn.net",
         "douyinpic.com", "xhscdn.com")
MAX_BYTES = 3_000_000
KEEP_DAYS = 60


def allowed(url: str) -> bool:
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and parts.port in (None, 443) and any(
        host == h or host.endswith("." + h) for h in HOSTS)


def _download(url: str) -> str:
    """File name, or "" when the image cannot be fetched."""
    try:
        with requests.get(url, timeout=10, stream=True, allow_redirects=False) as r:
            ext = TYPES.get(r.headers.get("content-type", "").split(";")[0].strip())
            if r.status_code != 200 or not ext:
                return ""
            data = r.raw.read(MAX_BYTES + 1, decode_content=True)
    except (requests.RequestException, OSError):
        return ""
    if not data or len(data) > MAX_BYTES:
        return ""
    name = f"{secrets.token_hex(16)}.{ext}"
    with open(os.path.join(FOLDER, name), "wb") as f:
        f.write(data)
    return name


def read(it: TrendItem) -> bytes:
    """The thumbnail itself: the local copy, else the platform's image server."""
    try:
        if it.thumb_file and NAME_RE.fullmatch(it.thumb_file):
            with open(os.path.join(FOLDER, it.thumb_file), "rb") as f:
                return f.read()
        parts = urlsplit(it.thumbnail or "")
        if allowed(it.thumbnail) or (parts.scheme == "https" and (parts.hostname or "").endswith((".ytimg.com", ".hdslb.com"))):
            r = requests.get(it.thumbnail, timeout=10, allow_redirects=False)
            if r.status_code == 200 and r.headers.get("content-type", "").split(";")[0] in TYPES and len(r.content) <= MAX_BYTES:
                return r.content
    except (requests.RequestException, OSError):
        pass
    return b""


def keep(db, items: list[TrendItem]) -> int:
    todo = [it for it in items if not it.thumb_file and allowed(it.thumbnail)]
    if not todo:
        return 0
    os.makedirs(FOLDER, exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        names = list(pool.map(_download, [it.thumbnail for it in todo]))
    for it, name in zip(todo, names):
        it.thumb_file = name
    db.commit()
    return sum(map(bool, names))


def clean(db):
    """Removes the copies of old videos nobody kept, and orphan files."""
    kept = {v for (v,) in db.query(Favorite.video_id)} | {v for (v,) in db.query(Idea.video_id) if v}
    limit = datetime.utcnow() - timedelta(days=KEEP_DAYS)
    for it in db.query(TrendItem).filter(TrendItem.thumb_file != "", TrendItem.scraped_at < limit):
        if it.id not in kept:
            it.thumb_file = ""
    db.commit()
    used = {f for (f,) in db.query(TrendItem.thumb_file).filter(TrendItem.thumb_file != "")}
    if os.path.isdir(FOLDER):
        for name in os.listdir(FOLDER):
            if NAME_RE.fullmatch(name) and name not in used:
                os.remove(os.path.join(FOLDER, name))
