import os
import secrets
import threading
import time
from datetime import datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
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
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass  # file owned by another user
        with open(path) as f:
            return f.read().strip()
    value = secrets.token_urlsafe(48)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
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


# Checked when the username does not exist, so that response times do not reveal valid names
_DUMMY_HASH = pwd_context.hash(secrets.token_urlsafe(16))


def verify_login(user: User | None, password: str) -> bool:
    ok = verify_password(password, user.hashed_password if user else _DUMMY_HASH)
    return bool(user and user.is_active and ok)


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
MAX_ATTEMPTS_IP = 40  # all usernames together, against password spraying


def check_login_rate(ip: str, username: str):
    now = time.time()
    with _lock:
        for key in [k for k, hits in _attempts.items() if now - hits[-1] >= WINDOW_S]:
            del _attempts[key]
        for key, limit in ((f"{ip}:{username.lower()}", MAX_ATTEMPTS), (ip, MAX_ATTEMPTS_IP)):
            if sum(now - t < WINDOW_S for t in _attempts.get(key, [])) >= limit:
                raise HTTPException(429, "Too many attempts, try again in a few minutes")


def record_failed_login(ip: str, username: str):
    with _lock:
        for key in (f"{ip}:{username.lower()}", ip):
            _attempts.setdefault(key, []).append(time.time())


def clear_login_attempts(ip: str, username: str):
    with _lock:
        _attempts.pop(f"{ip}:{username.lower()}", None)


def unlock_login(username: str):
    """After a password reset: forget the failed attempts on this account, from any address."""
    with _lock:
        for key in [k for k in _attempts if k.endswith(f":{username.lower()}")]:
            del _attempts[key]
