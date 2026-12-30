"""Production board: ideas, from the inspiration to the published video."""
from datetime import date, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import ai, events, thumbs
from ..ai_brief import shooting_plan
from ..auth import get_current_user, require_role
from ..database import get_db
from ..models import AppSettings, Idea, TrendItem, User, VideoAnalysis, Watch
from ..redact import redact
from ..results import lessons
from ..sources.by_link import canonical, platform_of
from .videos import item_dict

router = APIRouter(prefix="/api")


class IdeaIn(BaseModel):
    watch_id: int | None = None
    video_id: int | None = None
    title: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=5000)
    plan: str | None = Field(None, max_length=10000)
    status: Literal["idea", "to_shoot", "shot", "published"] | None = None
    assignee_id: int | None = None
    result_url: str | None = Field(None, max_length=500)
    shoot_on: date | Literal[""] | None = None  # "" = no date
    publish_on: date | Literal[""] | None = None


def _result_url(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    if platform := platform_of(url):
        return canonical(platform, url)
    if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
        raise HTTPException(400, "Paste a full link, starting with https://")
    return url


def _dicts(db: Session, ideas: list[Idea]) -> list[dict]:
    videos = {v.id: v for v in db.query(TrendItem).filter(TrendItem.id.in_([i.video_id for i in ideas if i.video_id]))}
    names = {u.id: u.display_name or u.username for u in db.query(User)}
    return [{
        **{c.name: getattr(i, c.name) for c in Idea.__table__.columns},
        "assignee": names.get(i.assignee_id), "video": item_dict(videos[i.video_id]) if i.video_id in videos else None,
    } for i in ideas]


@router.get("/team")
def team(user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    """Names only, to assign ideas."""
    return [{"id": u.id, "name": u.display_name or u.username} for u in db.query(User).filter(User.is_active.is_(True))]


@router.get("/ideas")
def list_ideas(watch_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Idea)
    if watch_id:
        q = q.filter(Idea.watch_id == watch_id)
    return _dicts(db, q.order_by(Idea.updated_at.desc()).limit(500).all())


@router.post("/ideas")
def create_idea(body: IdeaIn, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    video = db.get(TrendItem, body.video_id) if body.video_id else None
    if body.video_id and not video:
        raise HTTPException(404, "Video not found")
    watch = db.get(Watch, video.watch_id if video else body.watch_id or 0)
    if not watch:
        raise HTTPException(404, "Watch not found")
    if video and (existing := db.query(Idea).filter(Idea.video_id == video.id).first()):
        return _dicts(db, [existing])[0]
    title = (body.title or "").strip() or (f"{video.artist}: {video.title}"[:200] if video else "")
    if not title:
        raise HTTPException(400, "Give the idea a title")
    idea = Idea(watch_id=watch.id, video_id=video.id if video else None, title=title, notes=body.notes or "",
                status=body.status or "idea", created_by=user.id,
                shoot_on=str(body.shoot_on or ""), publish_on=str(body.publish_on or ""))
    db.add(idea)
    db.commit()
    if video:
        thumbs.keep(db, [video])
    return _dicts(db, [idea])[0]


def _idea(db: Session, idea_id: int) -> Idea:
    idea = db.get(Idea, idea_id)
    if not idea:
        raise HTTPException(404, "Idea not found")
    return idea


@router.patch("/ideas/{idea_id}")
def update_idea(idea_id: int, body: IdeaIn, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    idea = _idea(db, idea_id)
    sent = body.model_dump(exclude_unset=True, exclude={"watch_id", "video_id"})
    if "title" in sent and not (sent["title"] or "").strip():
        raise HTTPException(400, "Give the idea a title")
    if sent.get("assignee_id") and not db.get(User, sent["assignee_id"]):
        raise HTTPException(404, "User not found")
    if "result_url" in sent:
        sent["result_url"] = _result_url(sent["result_url"] or "")
    for k in ("shoot_on", "publish_on"):
        if sent.get(k) is not None:
            sent[k] = str(sent[k])
    for k, v in sent.items():
        if v is not None or k == "assignee_id":
            setattr(idea, k, v)
    idea.updated_at = datetime.utcnow()
    db.commit()
    return _dicts(db, [idea])[0]


@router.delete("/ideas/{idea_id}")
def delete_idea(idea_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    db.delete(_idea(db, idea_id))
    db.commit()
    return {"ok": True}


@router.post("/ideas/{idea_id}/plan")
def write_plan(idea_id: int, user: User = Depends(require_role("editor")), db: Session = Depends(get_db)):
    idea = _idea(db, idea_id)
    settings, watch = db.get(AppSettings, 1), db.get(Watch, idea.watch_id)
    if not ai.ready(settings):
        raise HTTPException(400, "No AI is configured")
    try:
        ai.check_user(settings, user)
    except ai.AIError as e:
        raise HTTPException(403, str(e))
    video = db.get(TrendItem, idea.video_id) if idea.video_id else None
    why = db.query(VideoAnalysis.content).filter(VideoAnalysis.video_id == idea.video_id).scalar() if video else ""
    try:
        plan = shooting_plan(settings, watch, idea.title, idea.notes, video, why or "", lessons(db, watch))
    except Exception as e:
        raise HTTPException(502, redact(e)[:300])
    idea.plan, idea.updated_at = plan[:10000], datetime.utcnow()
    db.commit()
    return _dicts(db, [idea])[0]


@router.get("/events")
def list_events(start: date, end: date, user: User = Depends(get_current_user)):
    """Holidays worth a video, for the calendar."""
    if not start <= end <= start + timedelta(days=400):
        raise HTTPException(400, "Choose a period of one year at most")
    return events.between(start, end)
