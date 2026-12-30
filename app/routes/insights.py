"""Format radar, China <-> West gaps, and results of the artist."""
from datetime import datetime, timedelta
from statistics import median

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import charts, timing
from ..auth import get_current_user
from ..database import get_db
from ..formats import classify, gaps, radar
from ..models import ChartEntry, Idea, TrendItem, User, Watch
from ..scoring import reach_of
from ..scraper import get_own
from .videos import item_dict

router = APIRouter(prefix="/api")


@router.get("/charts")
def chart_songs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Western songs in the Chinese charts."""
    updated = db.query(func.max(ChartEntry.seen_at)).scalar()
    return {"songs": charts.songs(db)[:40], "updated_at": updated}


def _watch(db: Session, watch_id: int) -> Watch:
    w = db.get(Watch, watch_id)
    if not w:
        raise HTTPException(404, "Watch not found")
    return w


@router.get("/watches/{watch_id}/radar")
def format_radar(watch_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    watch = _watch(db, watch_id)
    since = datetime.utcnow() - timedelta(days=30)
    videos = db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.source != "own",
                                        TrendItem.published_at >= since).all()
    for v in videos:
        if not v.format:  # collected before the formats existed
            v.format = classify(f"{v.title} {v.caption}")
    db.commit()
    rows = radar(videos)
    older = db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.source != "own",
                                       TrendItem.published_at >= datetime.utcnow() - timedelta(days=120)).all()
    known = [v for v in videos if v.format and v.format != "other"]
    n_cn = sum(v.region == "CN" for v in known)
    found = gaps(rows, len(known) - n_cn, n_cn)
    ids = {i for r in [*rows, *found] for i in r["examples"]}
    return {"formats": rows, "timing": timing.best_slots(older, watch.regions), "gaps": found, "total": len(videos), "classified": len(known),
            "west": len(known) - n_cn, "china": n_cn, "videos": {v.id: item_dict(v) for v in videos if v.id in ids}}


@router.get("/watches/{watch_id}/results")
def results(watch_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The artist's videos: those inspired by an idea of the board against the others."""
    w = _watch(db, watch_id)
    videos = db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.source == "own") \
               .order_by(TrendItem.published_at.desc()).limit(200).all()
    ideas = {i.result_url: i for i in db.query(Idea).filter(Idea.watch_id == watch_id, Idea.result_url != "")}
    reach = {v.id: reach_of(v.views, v.likes, v.comments, v.shares, v.saves) for v in videos}
    usual = {p: median(reach[v.id] for v in videos if v.platform == p) or 1 for p in {v.platform for v in videos}}
    items, groups = [], {True: [], False: []}
    for v in videos:
        idea, ratio = ideas.get(v.url), round(reach[v.id] / usual[v.platform], 2)
        groups[idea is not None].append(ratio)
        items.append({**item_dict(v), "ratio": ratio, "idea_id": idea.id if idea else None,
                      "idea_title": idea.title if idea else None})
    return {
        "configured": bool(get_own(w)), "items": items,
        "inspired": {"count": len(groups[True]), "median": round(median(groups[True]), 2) if groups[True] else None},
        "others": {"count": len(groups[False]), "median": round(median(groups[False]), 2) if groups[False] else None},
    }
