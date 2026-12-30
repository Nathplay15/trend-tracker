"""View history and take-off detection.

Every collection stores a snapshot of each video. Comparing two snapshots gives the
current pace, and a video is "taking off" when either:
- growth:   it gains views much faster now than since it was published
- breakout: it is less than 2 days old and already far above the creator's usual numbers
"""
from datetime import datetime, timedelta

from .models import TrendItem, VideoSnapshot
from .scoring import reach_of

# min_gain: views gained (growth) or reached (breakout)
# acceleration: current pace / average pace before / usual: x times the creator's usual
SENSITIVITY = {
    "high": {"min_gain": 5_000, "acceleration": 1.5, "usual": 3},
    "normal": {"min_gain": 10_000, "acceleration": 2, "usual": 5},
    "low": {"min_gain": 25_000, "acceleration": 3, "usual": 10},
}
IDEAL_GAP_H = 24   # compare with about a day ago when the history allows it
MIN_GAP_H = 0.75
MAX_GAP_H = 72
BREAKOUT_AGE_H = 48
RISING_WINDOW = timedelta(hours=26)  # stays flagged a little longer than a daily run


def _hours(delta: timedelta) -> float:
    return delta.total_seconds() / 3600


def pick_reference(snapshots: list, views: int, now: datetime):
    """Snapshot closest to 24 h ago, measured the same way (real or estimated views)."""
    usable = [s for s in snapshots
              if MIN_GAP_H <= _hours(now - s.at) <= MAX_GAP_H and bool(s.views) == bool(views)]
    return min(usable, key=lambda s: abs(_hours(now - s.at) - IDEAL_GAP_H), default=None)


def measure(reach: int, published_at: datetime | None, ref, now: datetime) -> dict:
    """Growth since the reference snapshot: gain, pace per day, acceleration."""
    if ref is None:
        return {"gain": 0, "growth_day": 0.0, "acceleration": 0.0}
    gain = max(reach - ref.reach, 0)
    per_day = gain / _hours(now - ref.at) * 24
    acceleration = 0.0
    if published_at and ref.at > published_at and ref.reach > 0:
        before = ref.reach / max(_hours(ref.at - published_at), 1) * 24
        acceleration = per_day / before
    return {"gain": gain, "growth_day": round(per_day, 1), "acceleration": round(acceleration, 2)}


def take_off_reason(m: dict, reach: int, ref_reach: int, published_at: datetime | None,
                    outlier: float, sensitivity: str, now: datetime) -> str:
    """"growth", "breakout" or "" when the video is not taking off."""
    s = SENSITIVITY.get(sensitivity, SENSITIVITY["normal"])
    if (m["gain"] >= s["min_gain"] and m["growth_day"] >= 0.5 * ref_reach
            and m["acceleration"] >= s["acceleration"]):
        return "growth"
    if (published_at and _hours(now - published_at) <= BREAKOUT_AGE_H
            and reach >= s["min_gain"] and outlier >= s["usual"]):
        return "breakout"
    return ""


def record(db, items: list[TrendItem], sensitivity: str) -> list[TrendItem]:
    """Stores a snapshot of each video, updates its growth, returns the ones taking off."""
    now = datetime.utcnow()
    ids = [it.id for it in items]
    history: dict[int, list] = {}
    for i in range(0, len(ids), 500):
        rows = db.query(VideoSnapshot).filter(
            VideoSnapshot.video_id.in_(ids[i:i + 500]),
            VideoSnapshot.at >= now - timedelta(hours=MAX_GAP_H)).all()
        for s in rows:
            history.setdefault(s.video_id, []).append(s)

    rising = []
    for it in items:
        reach = reach_of(it.views, it.likes, it.comments, it.shares, it.saves)
        ref = pick_reference(history.get(it.id, []), it.views, now)
        m = measure(reach, it.published_at, ref, now)
        it.growth_day, it.acceleration = m["growth_day"], m["acceleration"]
        reason = take_off_reason(m, reach, ref.reach if ref else 0, it.published_at,
                                 it.vs_median or it.follower_ratio or 0, sensitivity, now)
        if reason:
            it.rising_at, it.rising_reason = now, reason
            rising.append(it)
        db.add(VideoSnapshot(video_id=it.id, at=now, reach=reach, views=it.views or 0, likes=it.likes or 0))
    db.commit()
    return sorted(rising, key=lambda it: (it.growth_day or it.views_per_day or 0), reverse=True)
