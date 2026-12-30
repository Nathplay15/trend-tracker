"""Daily copies of the SQLite database, in data/backups (the 7 most recent are kept)."""
import os
import sqlite3
from datetime import datetime

from .database import DATA_DIR, IS_SQLITE

FOLDER = os.path.join(DATA_DIR, "backups")
KEEP = 7


def backups() -> list[dict]:
    if not os.path.isdir(FOLDER):
        return []
    files = sorted((f for f in os.listdir(FOLDER) if f.startswith("trends-") and f.endswith(".db")), reverse=True)
    out = []
    for name in files:
        st = os.stat(os.path.join(FOLDER, name))
        out.append({"name": name, "size": st.st_size, "at": datetime.utcfromtimestamp(st.st_mtime)})
    return out


def back_up() -> str | None:
    """Consistent copy, even while the app is writing. PostgreSQL has its own tools."""
    source = os.path.join(DATA_DIR, "trends.db")
    if not IS_SQLITE or not os.path.exists(source):
        return None
    os.makedirs(FOLDER, mode=0o700, exist_ok=True)
    name = f"trends-{datetime.now():%Y%m%d-%H%M%S}.db"
    path = os.path.join(FOLDER, name)
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))  # holds the API keys
    src, dst = sqlite3.connect(source), sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for old in backups()[KEEP:]:
        os.remove(os.path.join(FOLDER, old["name"]))
    return name
