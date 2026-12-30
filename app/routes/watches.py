import json
import re
from datetime import datetime, timedelta
from html import escape
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import get_current_user, require_role
from ..database import get_db
from ..growth import RISING_WINDOW
from ..i18n import tr
from ..models import (
    DEFAULT_BLACKLIST, DEFAULT_CN_KEYWORDS, DEFAULT_HASHTAGS, DEFAULT_QUERIES, PLATFORMS, AppSettings, Brief, Creator, Favorite, FollowerCount,
    Idea, RunLog, TrendItem, User, VideoAnalysis, VideoFeedback, VideoSnapshot, Watch,
)
from .. import ai, weekly
from ..redact import redact
from ..scheduler import is_running, next_run, run_in_background, schedule_watch, unschedule_watch
from ..scraper import get_artists, get_own, platform_availability
from ..telegram_bot import send_message

router = APIRouter(prefix="/api")

FIELDS = ("name", "description", "yt_queries", "hashtags", "cn_keywords", "regions", "min_followers",
          "max_followers", "max_age_days", "self_promo_only", "blacklist_words", "excluded_artists", "top_n",
          "schedule_enabled", "scheduled_hour", "scheduled_minute", "telegram_chat_id", "language",
          "alerts_enabled", "alert_sensitivity", "check_hours", "follow_charts", "weekly_report", "auto_analyze")


class ArtistIn(BaseModel):
    name: str
    tiktok: str = ""
    instagram: str = ""
    youtube: str = ""
    bilibili: str = ""
    cn_keyword: str = ""


class OwnIn(BaseModel):
    """The artist's own accounts."""
    tiktok: str = ""
    instagram: str = ""
    youtube: str = ""
    bilibili: str = ""


class WatchIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""
    platforms: list[str] = PLATFORMS
    artists: list[ArtistIn] = []
    own: OwnIn = Field(default_factory=lambda: OwnIn())
    yt_queries: str = DEFAULT_QUERIES
    hashtags: str = DEFAULT_HASHTAGS
    cn_keywords: str = DEFAULT_CN_KEYWORDS
    regions: str = ""
    min_followers: int = 0
    max_followers: int = 0
    max_age_days: int = Field(14, ge=1, le=90)
    self_promo_only: bool = True
    blacklist_words: str = DEFAULT_BLACKLIST
    excluded_artists: str = ""
    top_n: int = Field(10, ge=3, le=30)
    schedule_enabled: bool = True
    scheduled_hour: int = Field(9, ge=0, le=23)
    scheduled_minute: int = Field(0, ge=0, le=59)
    telegram_chat_id: str = ""
    follow_charts: bool = True
    weekly_report: bool = True
    auto_analyze: int = Field(3, ge=0, le=10)
    alerts_enabled: bool = True
    alert_sensitivity: Literal["low", "normal", "high"] = "normal"
    check_hours: Literal[1, 2, 3, 6, 12] = 3
    language: Literal["en", "fr", "zh", "pt", "it", "es"] = "en"


def _clean_handle(v: str) -> str:
    """Accepts "@handle", "handle" or the full profile URL."""
    v = re.sub(r"^(https?://)?(www\.)?(tiktok\.com/@|instagram\.com/)", "", (v or "").strip())
    return v.split("?")[0].strip("/").lstrip("@")


def watch_dict(w: Watch, db: Session, full: bool = False) -> dict:
    owner = db.get(User, w.owner_id) if w.owner_id else None
    last = db.query(RunLog).filter(RunLog.watch_id == w.id, RunLog.kind == "run").order_by(RunLog.id.desc()).first()
    counts = dict(db.query(TrendItem.platform, func.count()).filter(TrendItem.watch_id == w.id)
                  .group_by(TrendItem.platform).all())
    nr = next_run(w.id)
    d = {
        "id": w.id, "name": w.name, "description": w.description,
        "owner": (owner.display_name or owner.username) if owner else None, "owner_id": w.owner_id,
        "platforms": [p for p in (w.platforms or "").split(",") if p],
        "artists": get_artists(w),
        "counts": counts, "total": sum(counts.values()),
        "new_24h": db.query(TrendItem).filter(TrendItem.watch_id == w.id,
                                               TrendItem.first_seen_at >= datetime.utcnow() - timedelta(days=1)).count(),
        "rising": db.query(TrendItem).filter(TrendItem.watch_id == w.id,
                                             TrendItem.rising_at >= datetime.utcnow() - RISING_WINDOW).count(),
        "last_check": db.query(func.max(VideoSnapshot.at)).join(TrendItem, TrendItem.id == VideoSnapshot.video_id)
                        .filter(TrendItem.watch_id == w.id).scalar(),
        "failing": [p for p, n in json.loads(w.source_health or "{}").items() if n >= 2],
        "running": is_running(w.id),
        "next_run": nr.isoformat() if nr else None,
        "last_run": None if not last else {
            "status": last.status, "started_at": last.started_at, "finished_at": last.finished_at,
            "found": last.found, "triggered_by": last.triggered_by,
        },
        "schedule_enabled": w.schedule_enabled, "scheduled_hour": w.scheduled_hour,
        "scheduled_minute": w.scheduled_minute,
    }
    if full:
        for f in FIELDS:
            d[f] = getattr(w, f)
        d["own"] = get_own(w)
    return d


@router.get("/platforms")
def platforms(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return platform_availability(db.get(AppSettings, 1))


@router.get("/watches")
def list_watches(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [watch_dict(w, db) for w in db.query(Watch).order_by(Watch.name).all()]


@router.get("/watches/defaults")
def watch_defaults(user: User = Depends(require_role("editor"))):
    """Starting point of a new watch."""
    return {"yt_queries": DEFAULT_QUERIES, "hashtags": DEFAULT_HASHTAGS, "cn_keywords": DEFAULT_CN_KEYWORDS,
            "blacklist_words": DEFAULT_BLACKLIST}


@router.get("/watches/{watch_id}")
def get_watch(watch_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    w = db.get(Watch, watch_id)
    if not w:
        raise HTTPException(404, "Watch not found")
    return watch_dict(w, db, full=True)


def _apply(w: Watch, body: WatchIn):
    for f in FIELDS:
        v = getattr(body, f)
        setattr(w, f, v.strip() if isinstance(v, str) else v)
    w.platforms = ",".join(p for p in body.platforms if p in PLATFORMS)
    artists = []
    for a in body.artists:
        if not a.name.strip():
            continue
        artists.append({
            "name": a.name.strip(),
            "tiktok": _clean_handle(a.tiktok),
            "instagram": _clean_handle(a.instagram),
            "youtube": a.youtube.strip(),
            "bilibili": a.bilibili.strip(),
            "cn_keyword": a.cn_keyword.strip(),
        })
    own = body.own.model_dump()
    w.own_json = json.dumps({"tiktok": _clean_handle(own["tiktok"]), "instagram": _clean_handle(own["instagram"]),
                             "youtube": own["youtube"].strip(), "bilibili": own["bilibili"].strip()}, ensure_ascii=False)
    w.artists_json = json.dumps(artists, ensure_ascii=False)
    w.updated_at = datetime.utcnow()


@router.get("/watches/{watch_id}/setup")
def setup_steps(watch_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """What is ready, for the getting started guide. Only yes or no: the settings stay with the admins."""
    w = db.get(Watch, watch_id)
    if not w:
        raise HTTPException(404, "Watch not found")
    s = db.get(AppSettings, 1)
    return {
        "description": len((w.description or "").strip()) >= 40,
        "own": bool(get_own(w)),
        "artists": len(get_artists(w)) >= 3,
        "ai": ai.ready(s),
        "bot": bool(s.telegram_bot_token),
        "chat": bool((w.telegram_chat_id or "").strip()),
        "run": w.last_run_at is not None,
    }


@router.post("/watches")
def create_watch(body: WatchIn, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    w = Watch(owner_id=user.id)
    _apply(w, body)
    db.add(w)
    db.commit()
    schedule_watch(w)
    return watch_dict(w, db, full=True)


@router.put("/watches/{watch_id}")
def update_watch(watch_id: int, body: WatchIn, user: User = Depends(require_role("editor")),
                 db: Session = Depends(get_db)):
    w = db.get(Watch, watch_id)
    if not w:
        raise HTTPException(404, "Watch not found")
    _apply(w, body)
    db.commit()
    schedule_watch(w)
    return watch_dict(w, db, full=True)


@router.post("/watches/{watch_id}/duplicate")
def duplicate_watch(watch_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    src = db.get(Watch, watch_id)
    if not src:
        raise HTTPException(404, "Watch not found")
    w = Watch(owner_id=user.id, platforms=src.platforms, artists_json=src.artists_json, own_json=src.own_json)
    for f in FIELDS:
        setattr(w, f, getattr(src, f))
    w.name = f"{src.name} (copy)"[:80]
    w.schedule_enabled = False
    w.alerts_enabled = False
    db.add(w)
    db.commit()
    return watch_dict(w, db, full=True)


@router.delete("/watches/{watch_id}")
def delete_watch(watch_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    w = db.get(Watch, watch_id)
    if not w:
        raise HTTPException(404, "Watch not found")
    if user.role != "admin" and w.owner_id != user.id:
        raise HTTPException(403, "Only the creator of the watch or an admin can delete it")
    if is_running(w.id):
        raise HTTPException(409, "Wait for the current run to finish")
    ids = [i for (i,) in db.query(TrendItem.id).filter(TrendItem.watch_id == w.id)]
    if ids:
        db.query(Favorite).filter(Favorite.video_id.in_(ids)).delete(synchronize_session=False)
        for model in (VideoSnapshot, VideoFeedback, VideoAnalysis):
            db.query(model).filter(model.video_id.in_(ids)).delete(synchronize_session=False)
    for model in (Idea, TrendItem, Brief, RunLog, Creator, FollowerCount):
        db.query(model).filter(model.watch_id == w.id).delete(synchronize_session=False)
    unschedule_watch(w.id)
    db.delete(w)
    db.commit()
    return {"ok": True}


@router.post("/watches/{watch_id}/run")
def run_now(watch_id: int, telegram: bool = True, user: User = Depends(require_role("editor")),
            db: Session = Depends(get_db)):
    if not db.get(Watch, watch_id):
        raise HTTPException(404, "Watch not found")
    if not run_in_background(watch_id, telegram, user.username):
        raise HTTPException(409, "This watch is already running")
    return {"message": "Run started"}


@router.get("/watches/{watch_id}/runs")
def runs(watch_id: int, limit: int = 10, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(RunLog).filter(RunLog.watch_id == watch_id, RunLog.kind == "run").order_by(RunLog.id.desc()).limit(min(max(limit, 1), 50))
    return {
        "running": is_running(watch_id),
        "runs": [{"id": r.id, "status": r.status, "started_at": r.started_at, "finished_at": r.finished_at,
                  "found": r.found, "triggered_by": r.triggered_by, "log": r.log} for r in rows],
    }


@router.post("/watches/{watch_id}/test-telegram")
def test_telegram(watch_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    w = db.get(Watch, watch_id)
    s = db.get(AppSettings, 1)
    if not w or not w.telegram_chat_id:
        raise HTTPException(400, "Set the watch's Telegram chat ID first")
    if not s.telegram_bot_token:
        raise HTTPException(400, "The Telegram bot token is not configured (Settings, admin)")
    try:
        send_message(s.telegram_bot_token, w.telegram_chat_id,
                     tr(w.language, "🤖 <b>Test successful</b>\nThe watch “{name}” will send its recaps here.", name=escape(w.name)))
    except Exception as e:
        raise HTTPException(400, redact(e))
    return {"message": "Test message sent"}


@router.post("/watches/{watch_id}/weekly")
def weekly_now(watch_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    w = db.get(Watch, watch_id)
    if not w or not w.telegram_chat_id:
        raise HTTPException(400, "Set the watch's Telegram chat ID first")
    s = db.get(AppSettings, 1)
    if not s.telegram_bot_token:
        raise HTTPException(400, "The Telegram bot token is not configured (Settings, admin)")
    try:
        weekly.send(db, w, s.telegram_bot_token)
    except Exception as e:
        raise HTTPException(400, redact(e)[:300])
    return {"message": "Weekly report sent"}
