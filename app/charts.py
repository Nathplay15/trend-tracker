"""Public Chinese music charts: which Western songs are taking off in China. Free, no key.

QQ Music publishes the weekly chart of the sounds used on Douyin, and NetEase Cloud Music
the Western songs people play. The best ones are then searched on Bilibili, for free.
"""
import re
from datetime import datetime, timedelta
from urllib.parse import quote

import requests

from .models import ChartEntry
from .sources.common import clean_text

CHARTS = {  # name: (service, id, weight)
    "douyin": ("qq", 60, 1.5),
    "west_new": ("netease", 2809577409, 1.2),
    "west_hot": ("netease", 2809513713, 1.0),
    "qq_west": ("qq", 3, 1.0),
    "viral": ("netease", 6723173524, 0.8),
}
MAX_AGE = timedelta(hours=20)
KEEP = timedelta(days=60)
_ASIAN = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"}


def _netease(chart_id: int) -> list[tuple[str, str]]:
    data = requests.get("https://music.163.com/api/playlist/detail", params={"id": chart_id}, timeout=20,
                        headers={**_HEADERS, "Referer": "https://music.163.com/"}).json()
    return [(t["name"], ", ".join(a["name"] for a in t.get("artists") or [])) for t in data["result"]["tracks"]]


def _qq(chart_id: int) -> list[tuple[str, str]]:
    data = requests.get("https://c.y.qq.com/v8/fcg-bin/fcg_v8_toplist_cp.fcg", timeout=20,
                        params={"topid": chart_id, "format": "json", "type": "top", "song_num": 100, "song_begin": 0},
                        headers={**_HEADERS, "Referer": "https://y.qq.com/"}).json()
    return [(s["data"]["songname"], ", ".join(a["name"] for a in s["data"]["singer"])) for s in data["songlist"]]


_READERS = {"netease": _netease, "qq": _qq}


def is_western(title: str, artist: str) -> bool:
    """The main artist is written without Asian characters."""
    first = artist.split(",")[0]
    return bool(first.strip()) and not _ASIAN.search(first) and not _ASIAN.search(title)


def song_key(title: str, artist: str) -> str:
    """Same song across the charts, whatever the version."""
    title = re.sub(r"[\(\[（].*?[\)\]）]", "", title)
    return re.sub(r"\W+", " ", f"{title} {artist.split(',')[0]}".lower()).strip()


def search_words(title: str, artist: str) -> str:
    return re.sub(r"\s*[\(\[（].*?[\)\]）]", "", title).strip() + " " + artist.split(",")[0].strip()


def refresh(db, log=print, now: datetime | None = None, force: bool = False):
    """Reads the charts, at most once a day. A chart that fails keeps its last content."""
    now = now or datetime.utcnow()
    for chart, (service, chart_id, _) in CHARTS.items():
        rows = {e.key: e for e in db.query(ChartEntry).filter(ChartEntry.chart == chart)}
        last = max((e.seen_at for e in rows.values()), default=None)
        if last and now - last < MAX_AGE and not force:
            continue
        try:
            songs = [(clean_text(t)[:200], clean_text(a)[:200]) for t, a in _READERS[service](chart_id)]
        except Exception as e:
            log(f"Chart {chart}: ERROR {e}")
            continue
        done = set()
        for rank, (title, artist) in enumerate(songs, 1):
            key = song_key(title, artist)
            if not key or key in done or not is_western(title, artist):
                continue
            done.add(key)
            e = rows.get(key)
            if e:
                e.previous_rank = e.rank if e.seen_at == last else None
                e.rank, e.seen_at = rank, now
            else:
                # Everything looks new the first time a chart is read
                db.add(ChartEntry(chart=chart, key=key, title=title, artist=artist, rank=rank,
                                  first_seen_at=now if rows else now - timedelta(days=30), seen_at=now))
        log(f"Chart {chart}: {len(done)} Western songs")
    db.query(ChartEntry).filter(ChartEntry.seen_at < now - KEEP).delete()
    db.commit()


def songs(db, now: datetime | None = None) -> list[dict]:
    """Western songs currently in the charts, the most promising first."""
    now = now or datetime.utcnow()
    latest: dict[str, datetime] = {}
    entries = db.query(ChartEntry).all()
    for e in entries:
        latest[e.chart] = max(latest.get(e.chart, e.seen_at), e.seen_at)
    out: dict[str, dict] = {}
    for e in entries:
        if e.chart not in CHARTS or e.seen_at != latest[e.chart] or now - e.seen_at > timedelta(days=10):
            continue
        s = out.setdefault(e.key, {"key": e.key, "title": e.title, "artist": e.artist, "charts": [], "score": 0.0, "new": False})
        new = now - e.first_seen_at <= timedelta(days=7)
        rise = (e.previous_rank - e.rank) if e.previous_rank else 0
        s["charts"].append({"chart": e.chart, "rank": e.rank, "change": rise})
        s["new"] = s["new"] or new
        s["score"] += CHARTS[e.chart][2] * (max(101 - e.rank, 1) / 100 + min(max(rise, 0), 50) / 100 + (0.5 if new else 0))
    for s in out.values():
        q = quote(search_words(s["title"], s["artist"]))
        s["score"] = round(s["score"], 2)
        s["links"] = {"bilibili": f"https://search.bilibili.com/video?keyword={q}", "douyin": f"https://www.douyin.com/search/{q}"}
    return sorted(out.values(), key=lambda s: s["score"], reverse=True)
