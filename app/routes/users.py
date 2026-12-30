import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import (
    check_login_rate, clear_login_attempts, create_access_token, get_current_user, get_password_hash,
    record_failed_login, require_role, unlock_login, uses_known_password, validate_password,
    verify_login, verify_password,
)
from ..database import get_db
from ..models import ROLES, AppSettings, User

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
    from ..models import Favorite, Watch
    db.query(Favorite).filter(Favorite.user_id == u.id).delete()
    db.query(Watch).filter(Watch.owner_id == u.id).update({"owner_id": user.id})
    db.delete(u)
    db.commit()
    return {"ok": True}


# ---------- Global settings (admin) ----------
SECRET_FIELDS = ("youtube_api_key", "apify_token", "anthropic_api_key", "telegram_bot_token")


def _mask(v: str) -> dict:
    return {"set": bool(v), "hint": ("…" + v[-4:]) if v and len(v) > 8 else ""}


@router.get("/settings")
def get_settings(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    s = db.get(AppSettings, 1)
    data = {f: _mask(getattr(s, f) or "") for f in SECRET_FIELDS}
    data["apify_max_per_query"] = s.apify_max_per_query
    return data


class SettingsUpdate(BaseModel):
    # None = unchanged, "" = clear
    youtube_api_key: str | None = None
    apify_token: str | None = None
    anthropic_api_key: str | None = None
    telegram_bot_token: str | None = None
    apify_max_per_query: int | None = None


@router.patch("/settings")
def update_settings(body: SettingsUpdate, user: User = Depends(require_role("admin")),
                    db: Session = Depends(get_db)):
    s = db.get(AppSettings, 1)
    for f in SECRET_FIELDS:
        v = getattr(body, f)
        if v is not None:
            setattr(s, f, v.strip())
    if body.apify_max_per_query is not None:
        s.apify_max_per_query = min(max(body.apify_max_per_query, 5), 200)
    db.commit()
    return get_settings(user, db)
