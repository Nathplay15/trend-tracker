import re
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import ai, chatgpt, usage
from ..auth import (
    check_login_rate, clear_login_attempts, create_access_token, get_current_user, get_password_hash,
    record_failed_login, require_role, unlock_login, uses_known_password, validate_password,
    verify_login, verify_password,
)
from ..backup import back_up, backups
from ..database import IS_SQLITE, get_db
from ..models import ROLES, AppSettings, User
from ..redact import redact

router = APIRouter(prefix="/api")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,32}$")


def user_dict(u: User) -> dict:
    return {
        "id": u.id, "username": u.username, "display_name": u.display_name or u.username,
        "role": u.role, "is_active": u.is_active, "created_at": u.created_at, "last_login_at": u.last_login_at,
    }


def _check_username(db: Session, username: str, exclude_id: int | None = None):
    if not USERNAME_RE.fullmatch(username or ""):
        raise HTTPException(400, "Username: 3 to 32 characters, letters, digits, . _ -")
    q = db.query(User).filter(User.username == username)
    if exclude_id:
        q = q.filter(User.id != exclude_id)
    if q.first():
        raise HTTPException(400, "This username is already taken")


# ---------- Auth ----------
class LoginReq(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


@router.post("/login")
def login(req: LoginReq, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    check_login_rate(ip, req.username)
    user = db.query(User).filter(User.username == req.username).first()
    if not verify_login(user, req.password):
        record_failed_login(ip, req.username)
        raise HTTPException(400, "Incorrect username or password")
    clear_login_attempts(ip, req.username)
    user.last_login_at = datetime.utcnow()
    db.commit()
    return {"access_token": create_access_token(user), "user": user_dict(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = user_dict(user)
    data["default_password"] = uses_known_password(user)
    return data


class MeUpdate(BaseModel):
    username: str | None = None
    display_name: str | None = None
    current_password: str | None = Field(None, max_length=256)
    new_password: str | None = Field(None, max_length=256)


@router.patch("/me")
def update_me(body: MeUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.username is not None and body.username != user.username:
        _check_username(db, body.username, user.id)
        user.username = body.username
    if body.display_name is not None:
        user.display_name = body.display_name.strip()[:60]
    token = None
    if body.new_password:
        if not verify_password(body.current_password or "", user.hashed_password):
            raise HTTPException(400, "Current password is incorrect")
        validate_password(body.new_password)
        user.hashed_password = get_password_hash(body.new_password)
        user.token_version = (user.token_version or 0) + 1  # signs out the other devices
        token = create_access_token(user)
    db.commit()
    return {"user": user_dict(user), "access_token": token}


# ---------- User management (admin) ----------
class UserCreate(BaseModel):
    username: str
    display_name: str = ""
    password: str = Field(max_length=256)
    role: str = "viewer"


class UserUpdate(BaseModel):
    username: str | None = None
    display_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(None, max_length=256)


@router.get("/users")
def list_users(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return [user_dict(u) for u in db.query(User).order_by(User.created_at).all()]


@router.post("/users")
def create_user(body: UserCreate, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    _check_username(db, body.username)
    validate_password(body.password)
    if body.role not in ROLES:
        raise HTTPException(400, "Unknown role")
    u = User(username=body.username, display_name=body.display_name.strip(), role=body.role,
             hashed_password=get_password_hash(body.password))
    db.add(u)
    db.commit()
    return user_dict(u)


def _admins_left(db: Session, excluding: int) -> int:
    return db.query(User).filter(User.role == "admin", User.is_active.is_(True), User.id != excluding).count()


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, user: User = Depends(require_role("admin")),
                db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    losing_admin = (body.role is not None and body.role != "admin") or body.is_active is False
    if u.role == "admin" and losing_admin and _admins_left(db, u.id) == 0:
        raise HTTPException(400, "At least one active administrator is required")
    if body.username is not None and body.username != u.username:
        _check_username(db, body.username, u.id)
        u.username = body.username
    if body.display_name is not None:
        u.display_name = body.display_name.strip()[:60]
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(400, "Unknown role")
        u.role = body.role
    if body.is_active is not None:
        u.is_active = body.is_active
        if not body.is_active:
            u.token_version = (u.token_version or 0) + 1
    if body.password:
        validate_password(body.password)
        u.hashed_password = get_password_hash(body.password)
        u.token_version = (u.token_version or 0) + 1
        unlock_login(u.username)
    db.commit()
    return user_dict(u)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == user.id:
        raise HTTPException(400, "You cannot delete your own account")
    if u.role == "admin" and _admins_left(db, u.id) == 0:
        raise HTTPException(400, "At least one active administrator is required")
    from ..models import Favorite, Idea, VideoFeedback, Watch
    db.query(VideoFeedback).filter(VideoFeedback.user_id == u.id).delete()
    db.query(Idea).filter(Idea.assignee_id == u.id).update({"assignee_id": None})
    db.query(Idea).filter(Idea.created_by == u.id).update({"created_by": None})
    db.query(Favorite).filter(Favorite.user_id == u.id).delete()
    db.query(Watch).filter(Watch.owner_id == u.id).update({"owner_id": user.id})
    db.delete(u)
    db.commit()
    return {"ok": True}


# ---------- Global settings (admin) ----------
SECRET_FIELDS = ("youtube_api_key", "apify_token", "anthropic_api_key", "telegram_bot_token", "instagram_token", "ai_api_key")
PLAIN_FIELDS = ("apify_max_per_query", "apify_monthly_limit", "instagram_user_id", "ai_provider", "ai_base_url", "ai_model", "ai_backup_model", "telegram_inbox", "questions_per_day")


def _mask(v: str) -> dict:
    return {"set": bool(v), "hint": ("…" + v[-4:]) if v and len(v) > 8 else ""}


@router.get("/settings")
def get_settings(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    s = db.get(AppSettings, 1)
    data = {f: _mask(getattr(s, f) or "") for f in SECRET_FIELDS}
    data.update({f: getattr(s, f) for f in PLAIN_FIELDS})
    data["apify_used"] = s.apify_used if s.apify_month == f"{datetime.utcnow():%Y-%m}" else 0
    data["ai_ready"] = ai.ready(s)
    data["chatgpt"] = chatgpt.status()
    data["backups"] = backups()
    data["backup_supported"] = IS_SQLITE
    return data


class SettingsUpdate(BaseModel):
    # None = unchanged, "" = clear
    youtube_api_key: str | None = None
    apify_token: str | None = None
    anthropic_api_key: str | None = None
    telegram_bot_token: str | None = None
    instagram_token: str | None = None
    ai_api_key: str | None = None
    apify_max_per_query: int | None = Field(None, ge=5, le=200)
    apify_monthly_limit: int | None = Field(None, ge=0, le=1_000_000)
    instagram_user_id: str | None = Field(None, pattern=r"^\s*\d{0,30}\s*$")
    ai_provider: Literal["anthropic", "openai", "chatgpt"] | None = None
    ai_base_url: str | None = Field(None, max_length=300, pattern=r"^\s*(https?://\S+)?\s*$")
    ai_model: str | None = Field(None, max_length=120)
    ai_backup_model: str | None = Field(None, max_length=120)
    telegram_inbox: bool | None = None
    questions_per_day: int | None = Field(None, ge=0, le=1000)


@router.patch("/settings")
def update_settings(body: SettingsUpdate, user: User = Depends(require_role("admin")),
                    db: Session = Depends(get_db)):
    s = db.get(AppSettings, 1)
    for f in SECRET_FIELDS:
        v = getattr(body, f)
        if v is not None:
            setattr(s, f, v.strip())
    for f in PLAIN_FIELDS:
        v = getattr(body, f)
        if v is not None:
            setattr(s, f, v.strip() if isinstance(v, str) else v)
    db.commit()
    return get_settings(user, db)


@router.get("/settings/ai-models")
def ai_models(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    s = db.get(AppSettings, 1)
    if s.ai_provider == "anthropic" or (s.ai_provider == "openai" and not s.ai_base_url):
        raise HTTPException(400, "Save the server address first")
    try:
        ai.check_user(s, user)
        return ai.models(s)
    except (ai.AIError, chatgpt.ChatGPTError) as e:
        raise HTTPException(502, redact(e))


@router.post("/settings/ai-test")
def ai_test(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    s = db.get(AppSettings, 1)
    try:
        ai.check_user(s, user)
        ai.complete(s, "Answer in one short sentence.", "Say hello.", task="test", model=s.ai_model or "")
    except Exception as e:
        raise HTTPException(502, redact(e)[:300])
    if s.ai_provider == "openai" and s.ai_backup_model and s.ai_backup_model != s.ai_model:
        try:
            ai.complete(s, "Answer in one short sentence.", "Say hello.", task="test", model=s.ai_backup_model)
        except Exception as e:
            print(f"[ai] backup model: {redact(e)[:300]}", flush=True)
            raise HTTPException(502, "The model answers, but not the backup one: check its name, or try again later")
    return {"message": "The AI answers correctly"}


@router.get("/settings/ai-usage")
def ai_usage(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return usage.summary(db)


class ChatGPTStart(BaseModel):
    other_account: bool = False


class ChatGPTFinish(BaseModel):
    address: str = Field(max_length=8000)


@router.post("/settings/chatgpt/start")
def chatgpt_start(body: ChatGPTStart, user: User = Depends(require_role("admin"))):
    return {"url": chatgpt.start(user.id, body.other_account)}


@router.post("/settings/chatgpt/finish")
def chatgpt_finish(body: ChatGPTFinish, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    try:
        chatgpt.finish(body.address, user.id)
    except chatgpt.ChatGPTError as e:
        raise HTTPException(400, redact(e)[:300])
    s = db.get(AppSettings, 1)
    if s.ai_provider != "chatgpt":
        s.ai_provider, s.ai_model = "chatgpt", ""
    db.commit()
    return {"message": "ChatGPT is connected"}


@router.delete("/settings/chatgpt")
def chatgpt_disconnect(user: User = Depends(require_role("admin"))):
    if chatgpt.disconnect():
        return {"message": "ChatGPT is disconnected"}
    return {"message": "Disconnected here, but OpenAI did not confirm: also remove Trend Tracker in the ChatGPT settings"}


@router.post("/settings/backup")
def backup_now(user: User = Depends(require_role("admin"))):
    if not back_up():
        raise HTTPException(400, "Use your PostgreSQL server's own backups")
    return {"message": "Backup created"}
