"""Learns from the team's 👍 / 👎, and from the results of its published ideas, to rank the videos of each watch.

Each vote counts for the creator, format, type, platform and hashtags of the video. The
ranking score is the outperformance score, raised or lowered by up to 60 %.
"""
import re

from sqlalchemy import func

from .models import TrendItem, VideoFeedback
from .results import inspiration_votes

WEIGHTS = {"artist": 1.0, "format": 0.8, "tag": 0.5, "source": 0.4, "platform": 0.3}
MAX_EFFECT = 0.6
_TAG_RE = re.compile(r"#(\w{3,40})")
GENERIC_TAGS = {"fyp", "foryou", "foryoupage", "viral", "music", "shorts", "short", "trending", "xyzbca", "pourtoi"}


def features(it) -> list[tuple[str, str]]:
    tags = {t.lower() for t in _TAG_RE.findall(it.caption or "")} - GENERIC_TAGS
    out = [("artist", (it.artist or "").lower()), ("format", it.format or ""), ("source", it.source or ""),
           ("platform", it.platform or ""), *(("tag", t) for t in sorted(tags)[:10])]
    return [(k, v) for k, v in out if v and v != "other"]


def vote(db, video: TrendItem, value: int, user_id: int | None = None, telegram_user: str = "") -> None:
    """👍 (1), 👎 (-1) or no opinion (0), once per person."""
    row = db.query(VideoFeedback).filter(VideoFeedback.user_id == user_id, VideoFeedback.telegram_user == telegram_user,
                                         VideoFeedback.video_id == video.id).first()
    if row and not value:
        db.delete(row)
    elif row:
        row.value = value
    elif value:
        db.add(VideoFeedback(user_id=user_id, telegram_user=telegram_user, video_id=video.id, value=value))
    db.commit()
    rerank(db, video.watch_id)


def learn(votes: list[tuple]) -> dict[tuple[str, str], float]:
    """votes = [(video, +1 or -1)] -> opinion between -1 and 1 for each feature."""
    counts: dict[tuple[str, str], list[int]] = {}
    for it, value in votes:
        for f in features(it):
            c = counts.setdefault(f, [0, 0])
            c[0 if value > 0 else 1] += 1
    # +2: a single vote only has a moderate effect
    return {f: (up - down) / (up + down + 2) for f, (up, down) in counts.items()}


def multiplier(it, opinions: dict) -> float:
    total = sum(WEIGHTS[k] * opinions.get((k, v), 0) for k, v in features(it))
    return 1 + max(-MAX_EFFECT, min(MAX_EFFECT, total))


def rerank(db, watch_id: int):
    """Updates the ranking score of every video of a watch."""
    votes = db.query(TrendItem, VideoFeedback.value).join(VideoFeedback, VideoFeedback.video_id == TrendItem.id) \
              .filter(TrendItem.watch_id == watch_id).all()
    opinions = learn([*votes, *inspiration_votes(db, watch_id)])
    for it in db.query(TrendItem).filter(TrendItem.watch_id == watch_id):
        rank = round((it.score or 0) * (multiplier(it, opinions) if opinions else 1), 3)
        if it.rank_score != rank:
            it.rank_score = rank
    db.commit()


def disliked(db, watch_id: int) -> set[int]:
    """Videos with more 👎 than 👍."""
    rows = db.query(VideoFeedback.video_id).join(TrendItem, TrendItem.id == VideoFeedback.video_id) \
             .filter(TrendItem.watch_id == watch_id).group_by(VideoFeedback.video_id) \
             .having(func.sum(VideoFeedback.value) < 0)
    return {v for (v,) in rows}
