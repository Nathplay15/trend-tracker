import json
import os
import re
import threading
import traceback
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from .ai_brief import generate_brief
from .database import SessionLocal
from .models import AppSettings, Brief, RunLog, TrendItem, Watch
from .scoring import trending_sounds
from .scraper import collect, filter_and_score, pick_digest
from .telegram_bot import send_digest

TZ = os.getenv("TZ", "Europe/Paris")
# HTTP errors sometimes contain the API key in the URL: never in the visible logs
_SECRET_RE = re.compile(r"((?:key|token|access_token)=)[^&\s\"'>]+", re.I)
scheduler = BackgroundScheduler(timezone=TZ)

# One run at a time (API quotas + load), but we know which ones are waiting
_global_lock = threading.Lock()
_state_lock = threading.Lock()
_active: set[int] = set()  # watches running or queued

UPDATABLE = ("source", "title", "likes", "views", "comments", "shares", "saves", "creator_subscribers",
             "views_per_day", "follower_ratio", "vs_median", "engagement", "score", "thumbnail",
             "sound", "caption")


def is_running(watch_id: int) -> bool:
    with _state_lock:
        return watch_id in _active


def running_ids() -> list[int]:
    with _state_lock:
        return sorted(_active)


def _upsert(db, watch_id: int, d: dict) -> TrendItem:
    item = db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.url == d["url"]).first()
    if item:
        for k in UPDATABLE:
            if k in d:
                setattr(item, k, d[k])
        item.scraped_at = datetime.utcnow()
    else:
        item = TrendItem(watch_id=watch_id, **{k: v for k, v in d.items() if hasattr(TrendItem, k)})
        db.add(item)
    return item


def run_watch(watch_id: int, send_telegram: bool = True, triggered_by: str = "auto") -> dict:
    with _state_lock:
        if watch_id in _active:
            return {"status": "busy"}
        _active.add(watch_id)
    return _guarded(watch_id, send_telegram, triggered_by)


def _guarded(watch_id: int, send_telegram: bool, triggered_by: str) -> dict:
    try:
        with _global_lock:
            return _run(watch_id, send_telegram, triggered_by)
    finally:
        with _state_lock:
            _active.discard(watch_id)


def _run(watch_id: int, send_telegram: bool, triggered_by: str) -> dict:
    db = SessionLocal()
    watch = db.get(Watch, watch_id)
    if not watch:
        db.close()
        return {"status": "missing"}
    run = RunLog(watch_id=watch_id, status="running", log="", triggered_by=triggered_by)
    db.add(run)
    db.commit()

    def log(msg: str):
        msg = _SECRET_RE.sub(r"\1***", str(msg))
        if len(msg) > 600:
            msg = msg[:600] + "…"
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        print(f"[watch {watch_id}] {line}", flush=True)
        run.log = (run.log or "") + line + "\n"
        db.commit()

    try:
        settings = db.get(AppSettings, 1)
        log(f"Starting \"{watch.name}\"")
        raw = collect(watch, settings, db, log)
        scored = filter_and_score(raw, watch, log)

        saved = [_upsert(db, watch_id, d) for d in scored]
        db.commit()

        cutoff = datetime.utcnow() - timedelta(days=14)
        fresh = [it for it in saved if not it.sent_at or it.sent_at < cutoff]
        digest = pick_digest(fresh, watch.top_n or 10, key=lambda it: {
            "platform": it.platform, "source": it.source, "artist": it.artist, "score": it.score})
        sounds = trending_sounds(scored)
        log(f"Selection: {len(digest)} videos for the recap, {len(sounds)} sounds used by several creators")

        brief_text = None
        if settings.anthropic_api_key and scored:
            try:
                brief_text = generate_brief(settings.anthropic_api_key, watch.name, watch.description or "",
                                            scored[:30], sounds, watch.language or "en")
                log("Video ideas generated")
            except Exception as e:
                log(f"AI ideas: ERROR {e}")
        db.add(Brief(watch_id=watch_id, content=brief_text or "",
                     sounds_json=json.dumps(sounds, ensure_ascii=False)))

        if send_telegram and settings.telegram_bot_token and watch.telegram_chat_id and digest:
            try:
                send_digest(settings.telegram_bot_token, watch.telegram_chat_id, watch.name, digest, sounds,
                            brief_text, watch.language or "en")
                now = datetime.utcnow()
                for it in digest:
                    it.sent_at = now
                log("Recap sent on Telegram")
            except Exception as e:
                log(f"Telegram: ERROR {e}")

        run.status = "ok"
        run.found = len(scored)
        watch.last_run_at = datetime.utcnow()
        return {"status": "ok", "found": len(scored), "sent": len(digest)}
    except Exception as e:
        log(f"ERROR: {e}\n{traceback.format_exc()}")
        run.status = "error"
        return {"status": "error", "error": str(e)}
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def run_in_background(watch_id: int, send_telegram: bool, triggered_by: str) -> bool:
    with _state_lock:
        if watch_id in _active:
            return False
        _active.add(watch_id)
    threading.Thread(target=_guarded, args=(watch_id, send_telegram, triggered_by), daemon=True).start()
    return True


def schedule_watch(w: Watch):
    job_id = f"watch_{w.id}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    if w.schedule_enabled:
        scheduler.add_job(run_watch, "cron", args=[w.id], hour=w.scheduled_hour, minute=w.scheduled_minute,
                          id=job_id, misfire_grace_time=3600, coalesce=True, max_instances=1)


def unschedule_watch(watch_id: int):
    if scheduler.get_job(f"watch_{watch_id}"):
        scheduler.remove_job(f"watch_{watch_id}")


def next_run(watch_id: int):
    job = scheduler.get_job(f"watch_{watch_id}")
    return job.next_run_time if job else None


def schedule_all():
    db = SessionLocal()
    try:
        for w in db.query(Watch).all():
            schedule_watch(w)
    finally:
        db.close()
