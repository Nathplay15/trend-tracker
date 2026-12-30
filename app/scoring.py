"""Filters and "trend" score.

Sorting by raw likes favors big channels and compilations. Here we look for *outliers*:
videos that get far more views than the creator usually does, quickly, with good
engagement. That signal points to a format or hook that works, and can be reused.
"""
import math
import re
from datetime import datetime, timezone
from statistics import median

# A creator presenting THEIR OWN music (the format we want to learn from), not a compilation/fan page
_SELF_RE = re.compile(
    r"\b(i wrote|i made|we wrote|wrote this song|wrote my|song i wrote|my (new |first |next |own |unreleased )?"
    r"(song|single|album|ep|music|debut|track)|original (song|music)|unreleased|new music|out now|"
    r"snippet|demo|pov:? (you|i) wr|singer.?songwriter|originalsong|unreleasedmusic|newmusic|"
    r"songwriter|indieartist|upcomingartist|j'ai (écrit|composé)|ma (nouvelle )?chanson|mon (nouveau )?son)",
    re.I,
)


def split_csv(value: str) -> list[str]:
    return [p.strip() for p in (value or "").replace("\n", ",").split(",") if p.strip()]


def compile_blacklist(words: list[str]):
    words = [w.lower() for w in words if w]
    if not words:
        return None
    return re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in words) + r")(?!\w)", re.I)


def is_blacklisted(text: str, pattern) -> bool:
    return bool(pattern and pattern.search(text or ""))


def is_self_promo(text: str) -> bool:
    return bool(_SELF_RE.search(text or ""))


def age_days(published_at: datetime | None) -> float:
    if not published_at:
        return 7.0
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    return max((datetime.now(timezone.utc) - published_at).total_seconds() / 86400, 0.25)


def add_relative_to_creator(items: list[dict]) -> None:
    """vs_median = views of the video / median views of the creator's recent videos."""
    by_creator: dict[str, list[dict]] = {}
    for it in items:
        by_creator.setdefault(f'{it["platform"]}:{it["artist"].lower()}', []).append(it)
    for group in by_creator.values():
        if len(group) < 3:
            continue
        def reach(i):
            return i["views"] or (i["likes"] + i["comments"] + i.get("saves", 0)) * 20
        med = median(reach(i) for i in group) or 1
        for i in group:
            i["vs_median"] = round(reach(i) / med, 2)


def reach_of(views, likes=0, comments=0, shares=0, saves=0) -> int:
    """Views, or an estimate when the platform does not expose them."""
    # Xiaohongshu (and sometimes Douyin) hides views: ~1 interaction per 20 views on
    # average for short content
    return views or sum(n or 0 for n in (likes, comments, shares, saves)) * 20


def compute_score(it: dict) -> None:
    views = max(it.get("views") or 0, 0)
    likes, comments = it.get("likes") or 0, it.get("comments") or 0
    shares, saves = it.get("shares") or 0, it.get("saves") or 0
    days = age_days(it.get("published_at"))
    reach = reach_of(views, likes, comments, shares, saves)
    vpd = reach / days
    subs = it.get("creator_subscribers") or 0
    ratio = reach / max(subs, 500) if subs else 0
    eng = (likes + 2 * comments + 3 * shares + 2 * saves) / reach if reach else 0.0

    it["views_per_day"] = round(vpd, 1)
    it["follower_ratio"] = round(ratio, 2)
    it["engagement"] = round(eng, 4)

    # Outperformance: against the creator's usual videos when we have them
    # (followed artists), otherwise against their follower count (discovery)
    outlier = it.get("vs_median") or ratio or 1.0
    it["score"] = round(
        math.log10(vpd + 10)
        * (1 + min(math.log2(outlier + 1), 5) / 2.5)
        * (0.6 + min(eng / 0.1, 1.2)),
        3,
    )


def trending_sounds(items: list[dict], top: int = 10) -> list[dict]:
    """Sounds (non-original) used by at least 2 different creators.

    An artist using their own single on all their videos is not a trend.
    """
    agg: dict[str, dict] = {}
    for it in items:
        s = (it.get("sound") or "").strip()
        if not s or s.lower().startswith(("original sound", "son original", "original audio", "audio original")):
            continue
        a = agg.setdefault(s.lower(), {"sound": s, "count": 0, "views": 0, "creators": set(),
                                       "platforms": set(), "example": it["url"]})
        a["count"] += 1
        a["views"] += it.get("views") or 0
        a["creators"].add((it.get("artist") or "").lower())
        a["platforms"].add(it["platform"])
    out = [a for a in agg.values() if len(a["creators"]) >= 2]
    out.sort(key=lambda a: (len(a["creators"]), a["views"]), reverse=True)
    for a in out:
        a["creators"] = len(a["creators"])
        a["platforms"] = sorted(a["platforms"])
    return out[:top]
