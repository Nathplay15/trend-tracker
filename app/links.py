"""Adds the videos of a message or of a form to a watch."""
import re

from . import thumbs
from .formats import classify
from .models import TrendItem, Watch
from .scoring import compute_score
from .sources.by_link import fetch, platform_of
from .taste import rerank

_URL = re.compile(r"https?://[^\s<>\"'，。！）】]+")


def find(text: str) -> list[str]:
    """Links to supported platforms, in order, without duplicates."""
    urls = [re.sub(r"^http://", "https://", u) for u in _URL.findall(text or "")]
    return list(dict.fromkeys(u for u in urls if platform_of(u)))


def without(text: str) -> str:
    """The text around the links."""
    return _URL.sub(" ", text or "").strip()


def add(db, watch: Watch, url: str, shared_text: str = "") -> tuple[TrendItem, bool]:
    """Returns the video, and whether it is new in this watch."""
    d = fetch(url.strip(), shared_text)
    video = db.query(TrendItem).filter(TrendItem.watch_id == watch.id, TrendItem.url == d["url"]).first()
    if video:
        return video, False
    compute_score(d)
    video = TrendItem(watch_id=watch.id, format=classify(f"{d['title']} {d['caption']}"), **d)
    db.add(video)
    db.commit()
    thumbs.keep(db, [video])
    rerank(db, watch.id)
    return video, True
