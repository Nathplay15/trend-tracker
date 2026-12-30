"""When to post and how long a video should be, from the videos already collected.

A slot is only recommended when its videos beat the median of their platform clearly more
often than chance would explain. This shows what goes together, not what causes success.
"""
from collections import defaultdict
from datetime import datetime, timezone
from math import sqrt
from statistics import median
from zoneinfo import ZoneInfo

CHINESE = {"douyin", "xiaohongshu", "bilibili"}
ZONES = {"US": "America/New_York", "GB": "Europe/London", "FR": "Europe/Paris", "BR": "America/Sao_Paulo", "ES": "Europe/Madrid",
         "IT": "Europe/Rome", "DE": "Europe/Berlin", "CA": "America/Toronto", "AU": "Australia/Sydney", "MX": "America/Mexico_City",
         "JP": "Asia/Tokyo", "KR": "Asia/Seoul", "TW": "Asia/Taipei", "HK": "Asia/Hong_Kong", "SG": "Asia/Singapore"}
MIN_VIDEOS, MIN_SLOT = 20, 10
MIN_CREATORS = 4  # otherwise it only shows the habits of one successful artist
LENGTHS = ((0, 15), (15, 30), (30, 60), (60, 180), (180, 0))  # seconds, 0 = no limit


def _sure(hits: int, n: int) -> float:
    """Lower bound of the success rate (Wilson, 95% one-sided)."""
    z, p = 1.64, hits / n
    return (p + z * z / (2 * n) - z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def _best(slots: dict) -> dict | None:
    rows = []
    for key, videos in slots.items():
        hits = [hit for hit, _ in videos]
        if len(hits) >= MIN_SLOT and len({artist for _, artist in videos}) >= MIN_CREATORS:
            rows.append((_sure(sum(hits), len(hits)), key, hits))
    sure, key, hits = max(rows, key=lambda r: r[0], default=(0, None, []))
    return {"slot": key, "rate": round(sum(hits) / len(hits), 2), "count": len(hits)} if sure > 0.5 else None


def best_slots(videos: list, regions: str) -> list[dict]:
    """videos: rows with platform, artist, score, published_at (UTC) and duration."""
    west = ZONES.get((regions or "").split(",")[0].strip().upper(), "America/New_York")
    by_platform = defaultdict(list)
    for v in videos:
        if v.published_at:
            by_platform[v.platform].append(v)
    out = []
    for platform, group in by_platform.items():
        zone = "Asia/Shanghai" if platform in CHINESE else west
        row = {"platform": platform, "zone": zone, "total": len(group), "day": None, "hour": None, "length": None}
        if len(group) >= MIN_VIDEOS:
            usual = median(v.score or 0 for v in group)
            days, hours, lengths = defaultdict(list), defaultdict(list), defaultdict(list)
            for v in group:
                hit = ((v.score or 0) > usual, (v.artist or "").lower())
                local = v.published_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
                days[local.weekday()].append(hit)
                hours[local.hour // 3 * 3].append(hit)
                if v.duration:
                    lengths[next(i for i, (_, top) in enumerate(LENGTHS) if not top or v.duration <= top)].append(hit)
            row.update(day=_best(days), hour=_best(hours), length=_best(lengths))
            if row["length"]:
                row["length"]["slot"] = list(LENGTHS[row["length"]["slot"]])
        out.append(row)
    return sorted(out, key=lambda r: r["total"], reverse=True)
