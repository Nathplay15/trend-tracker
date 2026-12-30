import json
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import ai, analysis, links, thumbs
from ..auth import get_current_user, require_role
from ..database import get_db
from ..formats import FORMATS
from ..growth import RISING_WINDOW
from ..models import AppSettings, Brief, Favorite, TrendItem, User, VideoAnalysis, VideoFeedback, VideoSnapshot, Watch
from ..redact import redact
from ..taste import rerank

router = APIRouter(prefix="/api")

_TT_ID = re.compile(r"/video/(\d+)")
_IG = re.compile(r"instagram\.com/(?:reel|reels|p)/([\w-]+)")
_BV = re.compile(r"/video/(BV\w+)")
_YT = re.compile(r"/shorts/([\w-]+)")
_DY = re.compile(r"/video/(\d+)")


def embed_url(it: TrendItem) -> str:
    """Embedded player when the platform allows it (Xiaohongshu has none)."""
    u = it.url or ""
    m = None
    if it.platform == "youtube" and (m := _YT.search(u)):
        return f"https://www.youtube.com/embed/{m.group(1)}?autoplay=1"
    if it.platform == "tiktok" and (m := _TT_ID.search(u)):
        return f"https://www.tiktok.com/embed/v2/{m.group(1)}"
    if it.platform == "instagram" and (m := _IG.search(u)):
        return f"https://www.instagram.com/reel/{m.group(1)}/embed"
    if it.platform == "bilibili" and (m := _BV.search(u)):
        return f"https://player.bilibili.com/player.html?bvid={m.group(1)}&autoplay=0&high_quality=1"
    if it.platform == "douyin" and (m := _DY.search(u)):
        return f"https://open.douyin.com/player/video?vid={m.group(1)}&autoplay=0"
    return ""


def item_dict(it: TrendItem, fav: bool = False, watch_name: str = "", vote: int = 0) -> dict:
    d = {c.name: getattr(it, c.name) for c in TrendItem.__table__.columns if c.name not in ("starred", "thumb_file")}
    if it.thumb_file:
        d["thumbnail"] = f"/thumbs/{it.thumb_file}"
    d["embed_url"] = embed_url(it)
    d["is_favorite"] = fav
    d["vote"] = vote
    d["rising"] = bool(it.rising_at and it.rising_at >= datetime.utcnow() - RISING_WINDOW)
    d["watch_name"] = watch_name
    return d


SORTS = {
    "score": func.coalesce(TrendItem.rank_score, TrendItem.score).desc(),
    "growth": TrendItem.growth_day.desc(),
    "velocity": TrendItem.views_per_day.desc(),
    "views": TrendItem.views.desc(),
    "likes": TrendItem.likes.desc(),
    "recent": TrendItem.published_at.desc(),
    "new": TrendItem.first_seen_at.desc(),
}


@router.get("/videos")
def list_videos(
    watch_id: int | None = None,
    platforms: str = "",
    source: str = "",
    days: int = 7,
    q: str = "",
    sort: str = "score",
    favorites: bool = False,
    min_views: int = 0,
    new_only: bool = False,
    rising: bool = False,
    video_format: str = "",
    offset: int = 0,
    limit: int = 48,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = db.query(TrendItem)
    if watch_id:
        base = base.filter(TrendItem.watch_id == watch_id)
    if favorites:
        base = base.join(Favorite, (Favorite.video_id == TrendItem.id) & (Favorite.user_id == user.id))
    elif days:
        # "seen in the last X days": based on when the video was last collected
        since = datetime.utcnow() - timedelta(days=days)
        base = base.filter(TrendItem.scraped_at >= since)
    if rising:
        base = base.filter(TrendItem.rising_at >= datetime.utcnow() - RISING_WINDOW)
    if new_only:
        base = base.filter(TrendItem.first_seen_at >= datetime.utcnow() - timedelta(days=1))
    if source:
        base = base.filter(TrendItem.source.in_(source.split(",")))
    else:
        base = base.filter(TrendItem.source != "own")
    if video_format in FORMATS:
        base = base.filter(TrendItem.format == video_format)
    if not favorites:  # what this user does not want to see any more
        base = base.filter(TrendItem.id.not_in(db.query(VideoFeedback.video_id).filter(
            VideoFeedback.user_id == user.id, VideoFeedback.value < 0)))
    if min_views:
        base = base.filter(or_(TrendItem.views >= min_views, TrendItem.views == 0))
    if q.strip():
        like = f"%{q.strip()}%"
        base = base.filter(or_(TrendItem.title.ilike(like), TrendItem.caption.ilike(like),
                               TrendItem.artist.ilike(like), TrendItem.sound.ilike(like)))

    # Counts per platform (before the platform filter) for the filter chips
    facets = dict(base.with_entities(TrendItem.platform, func.count()).group_by(TrendItem.platform).all())

    q2 = base
    if platforms:
        q2 = q2.filter(TrendItem.platform.in_(platforms.split(",")))
    total = q2.count()
    rows = q2.order_by(SORTS.get(sort, SORTS["score"]).nulls_last(), TrendItem.id.desc()) \
             .offset(max(offset, 0)).limit(min(max(limit, 1), 200)).all()

    ids = [r.id for r in rows]
    favs = {v for (v,) in db.query(Favorite.video_id).filter(Favorite.user_id == user.id, Favorite.video_id.in_(ids))}
    votes = dict(db.query(VideoFeedback.video_id, VideoFeedback.value).filter(
        VideoFeedback.user_id == user.id, VideoFeedback.video_id.in_(ids)).all())
    names = dict(db.query(Watch.id, Watch.name).all())
    return {
        "total": total,
        "facets": facets,
        "items": [item_dict(r, r.id in favs, names.get(r.watch_id, ""), votes.get(r.id, 0)) for r in rows],
    }


@router.get("/videos/{video_id}/history")
def history(video_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(VideoSnapshot).filter(VideoSnapshot.video_id == video_id).order_by(VideoSnapshot.at).all()
    return [{"at": s.at, "reach": s.reach, "likes": s.likes} for s in rows]


@router.post("/videos/{video_id}/favorite")
def toggle_favorite(video_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    video = db.get(TrendItem, video_id)
    if not video:
        raise HTTPException(404, "Video not found")
    fav = db.query(Favorite).filter(Favorite.user_id == user.id, Favorite.video_id == video_id).first()
    if fav:
        db.delete(fav)
        state = False
    else:
        db.add(Favorite(user_id=user.id, video_id=video_id))
        state = True
    db.commit()
    if state:
        thumbs.keep(db, [video])
    return {"is_favorite": state}


class VoteIn(BaseModel):
    value: int = Field(ge=-1, le=1)


@router.post("/videos/{video_id}/vote")
def vote(video_id: int, body: VoteIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """👍 (1), 👎 (-1) or no opinion (0). Changes the ranking of the whole watch."""
    video = db.get(TrendItem, video_id)
    if not video:
        raise HTTPException(404, "Video not found")
    row = db.query(VideoFeedback).filter(VideoFeedback.user_id == user.id, VideoFeedback.video_id == video_id).first()
    if row and not body.value:
        db.delete(row)
    elif row:
        row.value = body.value
    elif body.value:
        db.add(VideoFeedback(user_id=user.id, video_id=video_id, value=body.value))
    db.commit()
    rerank(db, video.watch_id)
    return {"vote": body.value}


class LinkIn(BaseModel):
    watch_id: int
    url: str = Field(max_length=500)


@router.post("/videos/link")
def add_by_link(body: LinkIn, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    watch = db.get(Watch, body.watch_id)
    if not watch:
        raise HTTPException(404, "Watch not found")
    try:
        video, _ = links.add(db, watch, body.url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "This video could not be read. Check the link.")
    return item_dict(video, watch_name=watch.name)


def _analysis_dict(row: VideoAnalysis | None) -> dict | None:
    return row and {"content": row.content, "pictures": row.pictures, "comments": row.comments, "created_at": row.created_at}


@router.get("/videos/{video_id}/analysis")
def get_analysis(video_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(VideoAnalysis).filter(VideoAnalysis.video_id == video_id).first()
    return {"analysis": _analysis_dict(row), "ai_ready": ai.ready(db.get(AppSettings, 1))}


@router.post("/videos/{video_id}/analysis")
def write_analysis(video_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    video, settings = db.get(TrendItem, video_id), db.get(AppSettings, 1)
    if not video:
        raise HTTPException(404, "Video not found")
    if not ai.ready(settings):
        raise HTTPException(400, "No AI is configured")
    try:
        ai.check_user(settings, user)
    except ai.AIError as e:
        raise HTTPException(403, str(e))
    watch = db.get(Watch, video.watch_id)
    try:
        row = analysis.analyse(db, settings, video, watch.language if watch else "en")
    except Exception as e:
        raise HTTPException(502, redact(e)[:300])
    return {"analysis": _analysis_dict(row), "ai_ready": True}


@router.get("/watches/{watch_id}/brief")
def latest_brief(watch_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = db.query(Brief).filter(Brief.watch_id == watch_id).order_by(Brief.id.desc()).first()
    if not b:
        return None
    return {"content": b.content, "sounds": json.loads(b.sounds_json or "[]"), "created_at": b.created_at}
