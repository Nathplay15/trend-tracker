"""Puts a video on the production board, from the app or from Telegram."""
from . import thumbs
from .models import Idea, TrendItem


def add_video(db, video: TrendItem, **fields) -> tuple[Idea, bool]:
    """The idea inspired by this video, and whether it is new: one card per video."""
    if existing := db.query(Idea).filter(Idea.video_id == video.id).first():
        return existing, False
    idea = Idea(**{"watch_id": video.watch_id, "video_id": video.id, "title": f"{video.artist}: {video.title}"[:200], **fields})
    db.add(idea)
    db.commit()
    thumbs.keep(db, [video])
    return idea, True
