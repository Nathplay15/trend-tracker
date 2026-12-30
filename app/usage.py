"""How much the AI is used: requests and tokens per month, with an estimated cost.

Counted in memory and written every minute, so that an answer never waits for the database.
"""
import re
import threading
import time
from datetime import datetime

import requests

from .database import SessionLocal
from .models import AIUsage

PRICES_URL = "https://openrouter.ai/api/v1/models"  # public list, in dollars per token
_lock = threading.Lock()
_pending: dict[tuple, list[int]] = {}
_prices: dict[str, tuple[float, float]] = {}
_prices_until = 0.0


def add(provider: str, model: str, task: str, tokens_in: int = 0, tokens_out: int = 0):
    """provider: claude, chatgpt (included in the plan), local (free) or api."""
    with _lock:
        row = _pending.setdefault((f"{datetime.utcnow():%Y-%m}", provider, model, task), [0, 0, 0])
        for i, n in enumerate((1, tokens_in, tokens_out)):
            row[i] += n


def flush():
    with _lock:
        rows = dict(_pending)
        _pending.clear()
    if not rows:
        return
    try:
        with SessionLocal() as db:
            for (month, provider, model, task), (n, tokens_in, tokens_out) in rows.items():
                key = dict(month=month, provider=provider, model=model, task=task)
                row = db.query(AIUsage).filter_by(**key).first() or AIUsage(**key, requests=0, tokens_in=0, tokens_out=0)
                row.requests += n
                row.tokens_in += tokens_in
                row.tokens_out += tokens_out
                db.add(row)
            db.commit()
    except Exception:
        with _lock:  # next time
            for key, counts in rows.items():
                row = _pending.setdefault(key, [0, 0, 0])
                for i, n in enumerate(counts):
                    row[i] += n
        raise


def _name(model: str) -> str:
    """ "models/gemini-3.5-flash", "google/gemini-3.5-flash" and "claude-opus-4-5-20251101" -> the same writing."""
    return re.sub(r"-(\d{8}|\d{4}-\d\d-\d\d|latest)$", "", model.lower().split("/")[-1]).replace(".", "-")


def prices() -> dict[str, tuple[float, float]]:
    global _prices, _prices_until
    if time.time() > _prices_until:
        try:
            found = {}
            for m in requests.get(PRICES_URL, timeout=8).json()["data"]:
                price = float(m["pricing"]["prompt"]), float(m["pricing"]["completion"])
                if min(price) < 0:  # depends on the request
                    continue
                found[m["id"]] = price
                if ":" not in m["id"]:
                    found.setdefault(_name(m["id"]), price)
            _prices, _prices_until = found, time.time() + 86400
        except (requests.RequestException, ValueError, KeyError, TypeError):
            _prices_until = time.time() + 600
    return _prices


def _cost(row: AIUsage) -> float | None:
    """None when the price is not known."""
    if row.provider in ("local", "chatgpt"):
        return 0.0
    known = prices()
    price = known.get(row.model) or known.get(_name(row.model))
    if not price or not (row.tokens_in or row.tokens_out):
        return None
    return row.tokens_in * price[0] + row.tokens_out * price[1]


def summary(db, months: int = 3) -> list[dict]:
    """The last months, most recent first."""
    flush()
    names = [m for (m,) in db.query(AIUsage.month).distinct().order_by(AIUsage.month.desc()).limit(months)]
    out = []
    for month in names:
        rows = [(r, _cost(r)) for r in db.query(AIUsage).filter(AIUsage.month == month)]

        def group(key):
            totals: dict[str, dict] = {}
            for r, cost in rows:
                g = totals.setdefault(key(r), {"name": key(r), "provider": r.provider, "requests": 0, "tokens": 0, "cost": 0.0})
                g["requests"] += r.requests
                g["tokens"] += r.tokens_in + r.tokens_out
                g["cost"] = None if cost is None or g["cost"] is None else g["cost"] + cost
            return sorted(totals.values(), key=lambda g: g["requests"], reverse=True)

        out.append({"month": month, "requests": sum(r.requests for r, _ in rows), "tokens": sum(r.tokens_in + r.tokens_out for r, _ in rows),
                    "cost": sum(c or 0 for _, c in rows), "partial": any(c is None for _, c in rows),
                    "models": group(lambda r: r.model), "tasks": group(lambda r: r.task)})
    return out
