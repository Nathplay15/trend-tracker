import os
import secrets
import threading
import time
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from .database import DATA_DIR, get_db
from .models import User

ROLE_LEVEL = {"viewer": 1, "editor": 2, "admin": 3}


def _load_secret() -> str:
    env = os.getenv("JWT_SECRET")
    if env:
        return env
    path = os.path.join(DATA_DIR, ".jwt_secret")
    if os.path.exists(path):
        with open(path) as f:
            return f.read().strip()
    value = secrets.token_urlsafe(48)
    with open(path, "w") as f:
        f.write(value)
    return value


SECRET_KEY = _load_secret()
ALGORITHM = "HS256"
TOKEN_DAYS = int(os.getenv("TOKEN_DAYS", "14"))
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
security = HTTPBearer(auto_error=False)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except Exception:
        return False


# Former default passwords, known to everyone: refused, and flagged if still in use
KNOWN_PASSWORDS = ("admin123", "change_moi")


def uses_known_password(user: User) -> bool:
    return any(verify_password(p, user.hashed_password) for p in KNOWN_PASSWORDS)


def validate_password(pwd: str):
    if len(pwd or "") < 8:
        raise HTTPException(400, "The password must be at least 8 characters long")
    if pwd in KNOWN_PASSWORDS:
        raise HTTPException(400, "This password is public, choose another one")


def initial_admin_password() -> tuple[str, bool]:
    """Password of the first admin account: (password, was it generated?)."""
    pwd = os.getenv("ADMIN_PASSWORD", "")
    try:
        validate_password(pwd)
        return pwd, False
    except HTTPException as e:
        if pwd:
            print(f"ADMIN_PASSWORD ignored: {e.detail}", flush=True)
        return secrets.token_urlsafe(12), True


def create_access_token(user: User) -> str:
    payload = {
        "sub": str(user.id),
        "ver": user.token_version or 0,
        "exp": datetime.utcnow() + timedelta(days=TOKEN_DAYS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(security),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(401, "Not signed in")
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
    except Exception:
        raise HTTPException(401, "Session expired, please sign in again")
    user = db.get(User, user_id)
    if not user or not user.is_active or (user.token_version or 0) != payload.get("ver", 0):
        raise HTTPException(401, "Session expired, please sign in again")
    return user


def require_role(role: str):
    def dep(user: User = Depends(get_current_user)) -> User:
        if ROLE_LEVEL.get(user.role, 0) < ROLE_LEVEL[role]:
            raise HTTPException(403, "You are not allowed to do this")
        return user
    return dep


# --- Very simple brute-force protection (in memory, per IP + username) ---
_attempts: dict[str, list[float]] = {}
_lock = threading.Lock()
MAX_ATTEMPTS, WINDOW_S = 8, 600


def check_login_rate(key: str):
    now = time.time()
    with _lock:
        hits = [t for t in _attempts.get(key, []) if now - t < WINDOW_S]
        _attempts[key] = hits
        if len(hits) >= MAX_ATTEMPTS:
            raise HTTPException(429, "Too many attempts, try again in a few minutes")


def record_failed_login(key: str):
    with _lock:
        _attempts.setdefault(key, []).append(time.time())


def clear_login_attempts(key: str):
    with _lock:
        _attempts.pop(key, None)
