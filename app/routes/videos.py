import json
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..growth import RISING_WINDOW
from ..models import Brief, Favorite, TrendItem, User, VideoSnapshot, Watch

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


def item_dict(it: TrendItem, fav: bool = False, watch_name: str = "") -> dict:
    d = {c.name: getattr(it, c.name) for c in TrendItem.__table__.columns if c.name not in ("starred",)}
    d["embed_url"] = embed_url(it)
    d["is_favorite"] = fav
    d["rising"] = bool(it.rising_at and it.rising_at >= datetime.utcnow() - RISING_WINDOW)
    d["watch_name"] = watch_name
    return d


SORTS = {
    "score": TrendItem.score.desc(),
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
    names = dict(db.query(Watch.id, Watch.name).all())
    return {
        "total": total,
        "facets": facets,
        "items": [item_dict(r, r.id in favs, names.get(r.watch_id, "")) for r in rows],
    }


@router.get("/videos/{video_id}/history")
def history(video_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(VideoSnapshot).filter(VideoSnapshot.video_id == video_id).order_by(VideoSnapshot.at).all()
    return [{"at": s.at, "reach": s.reach, "likes": s.likes} for s in rows]


@router.post("/videos/{video_id}/favorite")
def toggle_favorite(video_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.get(TrendItem, video_id):
        raise HTTPException(404, "Video not found")
    fav = db.query(Favorite).filter(Favorite.user_id == user.id, Favorite.video_id == video_id).first()
    if fav:
        db.delete(fav)
        state = False
    else:
        db.add(Favorite(user_id=user.id, video_id=video_id))
        state = True
    db.commit()
    return {"is_favorite": state}


@router.get("/watches/{watch_id}/brief")
def latest_brief(watch_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = db.query(Brief).filter(Brief.watch_id == watch_id).order_by(Brief.id.desc()).first()
    if not b:
        return None
    return {"content": b.content, "sounds": json.loads(b.sounds_json or "[]"), "created_at": b.created_at}
