import json
import os
import threading
import traceback
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from .ai_brief import generate_brief
from . import ai, analysis, charts, thumbs, usage, weekly
from .backup import back_up
from .database import SessionLocal
from .formats import classify_new
from .growth import record
from .models import AppSettings, Brief, RunLog, TrendItem, User, VideoSnapshot, Watch
from .redact import redact
from .results import lessons, record_followers
from .scoring import compute_score, trending_sounds
from .scraper import collect, collect_light, filter_and_score, learn_yield, pick_digest
from .taste import disliked, rerank
from .telegram_bot import send_alert, send_digest, send_failure

TZ = os.getenv("TZ", "Europe/Paris")
scheduler = BackgroundScheduler(timezone=TZ)

# One run at a time (API quotas + load), but we know which ones are waiting
_global_lock = threading.Lock()
_state_lock = threading.Lock()
_active: set[int] = set()    # watches running or queued
_checking: set[int] = set()  # watches in a light check
MAX_ALERTS = 5  # videos per alert message

UPDATABLE = ("source", "title", "likes", "views", "comments", "shares", "saves", "creator_subscribers",
             "views_per_day", "follower_ratio", "vs_median", "engagement", "score", "thumbnail",
             "sound", "caption", "duration")


def is_running(watch_id: int) -> bool:
    with _state_lock:
        return watch_id in _active


def running_ids() -> list[int]:
    with _state_lock:
        return sorted(_active)


def _web_url(url) -> str:
    """Collected links end up in the page: keep only real web addresses."""
    return url if str(url or "").startswith(("https://", "http://")) else ""


def _upsert(db, watch_id: int, d: dict) -> TrendItem:
    d["thumbnail"] = _web_url(d.get("thumbnail"))
    item = db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.url == d["url"]).first()
    if item:
        for k in UPDATABLE:
            if k in d and not (k == "source" and item.source == "manual") and not (k == "duration" and not d[k]):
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


def _logger(db, run: RunLog):
    def log(msg: str):
        msg = redact(msg)  # HTTP errors sometimes contain a key in the URL
        if len(msg) > 600:
            msg = msg[:600] + "…"
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        print(f"[watch {run.watch_id}] {line}", flush=True)
        run.log = (run.log or "") + line + "\n"
        db.commit()
    return log


def _send_alerts(db, watch: Watch, settings: AppSettings, rising: list[TrendItem], log):
    """One alert per video, ever."""
    new = [it for it in rising if not it.alerted_at][:MAX_ALERTS]
    if not (new and watch.alerts_enabled and settings.telegram_bot_token and watch.telegram_chat_id):
        return
    try:
        send_alert(settings.telegram_bot_token, watch.telegram_chat_id, watch.name, new, watch.language or "en", bool(settings.telegram_inbox))
        for it in new:
            it.alerted_at = datetime.utcnow()
        log(f"Alert sent on Telegram: {len(new)} videos taking off")
    except Exception as e:
        log(f"Telegram: ERROR {e}")


def _watch_sources(watch: Watch, settings: AppSettings, asked: set[str], raw: list[dict], log):
    """Warns when a platform gives nothing two runs in a row (blocked, expired key...)."""
    got = {it["platform"] for it in raw if it["source"] != "own"}
    health = json.loads(watch.source_health or "{}")
    broken = []
    for p in asked:
        health[p] = 0 if p in got else health.get(p, 0) + 1
        if health[p] == 2:
            broken.append(p)
    watch.source_health = json.dumps({p: n for p, n in health.items() if n})
    if not broken:
        return
    log(f"No result two runs in a row: {', '.join(broken)}")
    if settings.telegram_bot_token and watch.telegram_chat_id:
        try:
            send_failure(settings.telegram_bot_token, watch.telegram_chat_id, watch.name, broken, watch.language or "en")
        except Exception as e:
            log(f"Telegram: ERROR {e}")


def _refresh(it: TrendItem, stats: dict):
    """Applies fresh numbers to a known video and recomputes its score."""
    d = {c.name: getattr(it, c.name) for c in TrendItem.__table__.columns}
    if it.views and it.vs_median:
        d["vs_median"] = round(it.vs_median * stats["views"] / it.views, 2)
    d.update(stats)
    compute_score(d)
    for k in (*stats, "vs_median", "views_per_day", "follower_ratio", "engagement", "score"):
        setattr(it, k, d[k])
    it.scraped_at = datetime.utcnow()


def check_watch(watch_id: int) -> dict:
    """Light check between two runs: refreshes the numbers and alerts on take-offs."""
    with _state_lock:
        if watch_id in _active or watch_id in _checking:
            return {"status": "busy"}
        _checking.add(watch_id)
    try:
        with _global_lock:
            return _check(watch_id)
    finally:
        with _state_lock:
            _checking.discard(watch_id)


def _check(watch_id: int) -> dict:
    db = SessionLocal()
    watch = db.get(Watch, watch_id)
    if not watch:
        db.close()
        return {"status": "missing"}
    run = RunLog(watch_id=watch_id, status="running", log="", kind="check")
    db.add(run)
    db.commit()
    log = _logger(db, run)
    try:
        settings = db.get(AppSettings, 1)
        raw, fresh = collect_light(watch, settings, db, log)
        seen = [_upsert(db, watch_id, d) for d in filter_and_score(raw, watch, log)]
        db.commit()
        done = {it.url for it in seen}
        urls = [u for u in fresh if u not in done]
        for i in range(0, len(urls), 500):
            for it in db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.url.in_(urls[i:i + 500])):
                _refresh(it, fresh[it.url])
                seen.append(it)
        db.commit()

        classify_new(db, None, seen, log)
        rerank(db, watch_id)
        rising = record(db, seen, watch.alert_sensitivity)
        thumbs.keep(db, rising)
        log(f"{len(seen)} videos checked, {len(rising)} taking off")
        _send_alerts(db, watch, settings, rising, log)

        now = datetime.utcnow()
        db.query(RunLog).filter(RunLog.kind == "check", RunLog.started_at < now - timedelta(days=7)).delete()
        db.query(VideoSnapshot).filter(VideoSnapshot.at < now - timedelta(days=90)).delete()
        run.status, run.found = "ok", len(rising)
        return {"status": "ok", "checked": len(seen), "rising": len(rising)}
    except Exception as e:
        db.rollback()
        log(f"ERROR: {e}\n{traceback.format_exc()}")
        run.status = "error"
        return {"status": "error", "error": str(e)}
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def _run(watch_id: int, send_telegram: bool, triggered_by: str) -> dict:
    db = SessionLocal()
    watch = db.get(Watch, watch_id)
    if not watch:
        db.close()
        return {"status": "missing"}
    run = RunLog(watch_id=watch_id, status="running", log="", triggered_by=triggered_by)
    db.add(run)
    db.commit()

    log = _logger(db, run)

    try:
        settings = db.get(AppSettings, 1)
        person = None if triggered_by == "auto" else db.query(User.id).filter(User.username == triggered_by).scalar()
        use_ai = ai.ready(settings) and (triggered_by == "auto" or ai.may_use(settings, person))
        log(f"Starting \"{watch.name}\"")
        raw, asked, searches = collect(watch, settings, db, log)
        _watch_sources(watch, settings, asked, raw, log)
        scored = filter_and_score(raw, watch, log)

        known = {u for (u,) in db.query(TrendItem.url).filter(TrendItem.watch_id == watch_id)}
        learn_yield(watch, searches, {d["url"] for d in scored} - known)
        saved = [_upsert(db, watch_id, d) for d in scored]
        db.commit()
        rising = record(db, saved, watch.alert_sensitivity)
        log(f"{len(rising)} videos taking off")
        classify_new(db, settings if use_ai else None, saved, log)
        record_followers(db, watch_id, saved)
        rerank(db, watch_id)
        saved.sort(key=lambda it: it.rank_score or 0, reverse=True)
        thumbs.keep(db, saved[:60] + rising)

        cutoff = datetime.utcnow() - timedelta(days=14)
        unwanted = disliked(db, watch_id)
        fresh = [it for it in saved if it.source != "own" and it.id not in unwanted and (not it.sent_at or it.sent_at < cutoff)]
        digest = pick_digest(fresh, watch.top_n or 10, key=lambda it: {
            "platform": it.platform, "source": it.source, "artist": it.artist, "score": it.rank_score or 0})
        others = [d for d in scored if d["source"] != "own"]
        sounds = trending_sounds(others)
        log(f"Selection: {len(digest)} videos for the recap, {len(sounds)} sounds used by several creators")

        if n := analysis.analyse_best(db, settings, fresh, watch.auto_analyze or 0 if use_ai else 0, watch.language or "en", log):
            log(f"Videos explained by the AI: {n}")

        brief_text = None
        if use_ai and fresh:
            try:
                brief_text = generate_brief(settings, watch.name, watch.description or "",
                                            fresh[:30], sounds, watch.language or "en", lessons(db, watch))
                log("Video ideas generated")
            except Exception as e:
                log(f"AI ideas: ERROR {e}")
        db.add(Brief(watch_id=watch_id, content=brief_text or "",
                     sounds_json=json.dumps(sounds, ensure_ascii=False)))

        if send_telegram and settings.telegram_bot_token and watch.telegram_chat_id and digest:
            try:
                send_digest(settings.telegram_bot_token, watch.telegram_chat_id, watch.name, digest, sounds,
                            brief_text, watch.language or "en", bool(settings.telegram_inbox))
                now = datetime.utcnow()
                for it in digest:
                    it.sent_at = now
                    if it in rising:
                        it.alerted_at = it.alerted_at or now  # already in the recap
                log("Recap sent on Telegram")
            except Exception as e:
                log(f"Telegram: ERROR {e}")
        if send_telegram:
            _send_alerts(db, watch, settings, rising, log)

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

    weekly_id = f"weekly_{w.id}"
    if scheduler.get_job(weekly_id):
        scheduler.remove_job(weekly_id)
    if w.weekly_report:
        # One hour after the daily run, so that the report has fresh numbers
        scheduler.add_job(send_weekly, "cron", args=[w.id], day_of_week="mon", hour=min(w.scheduled_hour + 1, 23), minute=w.scheduled_minute,
                          id=weekly_id, misfire_grace_time=6 * 3600, coalesce=True, max_instances=1)

    check_id = f"check_{w.id}"
    if scheduler.get_job(check_id):
        scheduler.remove_job(check_id)
    if w.alerts_enabled:
        # The minute depends on the watch, so that they do not all start together
        scheduler.add_job(check_watch, "cron", args=[w.id], hour=f"*/{w.check_hours or 3}", minute=(w.id * 7 + 13) % 60,
                          id=check_id, misfire_grace_time=1800, coalesce=True, max_instances=1)


def unschedule_watch(watch_id: int):
    for job_id in (f"watch_{watch_id}", f"check_{watch_id}", f"weekly_{watch_id}"):
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)


def send_weekly(watch_id: int):
    db = SessionLocal()
    try:
        watch, settings = db.get(Watch, watch_id), db.get(AppSettings, 1)
        if watch and settings.telegram_bot_token and watch.telegram_chat_id:
            weekly.send(db, watch, settings.telegram_bot_token)
    except Exception as e:
        print(f"[weekly {watch_id}] {redact(e)}", flush=True)
    finally:
        db.close()


def next_run(watch_id: int):
    job = scheduler.get_job(f"watch_{watch_id}")
    return job.next_run_time if job else None


def nightly():
    """Backup, then removal of the thumbnails nobody needs any more."""
    print(f"[backup] {back_up() or 'nothing to back up'}", flush=True)
    db = SessionLocal()
    try:
        thumbs.clean(db)
    finally:
        db.close()


def read_charts():
    db = SessionLocal()
    try:
        charts.refresh(db, lambda m: print(f"[charts] {m}", flush=True))
    finally:
        db.close()


def schedule_all():
    # Every morning, and right after the start (does nothing when the charts are recent)
    scheduler.add_job(read_charts, "cron", hour=6, minute=10, id="charts", replace_existing=True, misfire_grace_time=6 * 3600)
    scheduler.add_job(read_charts, id="charts_start", replace_existing=True)
    scheduler.add_job(nightly, "cron", hour=3, minute=30, id="nightly", replace_existing=True, misfire_grace_time=6 * 3600)
    scheduler.add_job(usage.flush, "interval", minutes=1, id="ai_usage", replace_existing=True, coalesce=True)
    db = SessionLocal()
    try:
        for w in db.query(Watch).all():
            schedule_watch(w)
    finally:
        db.close()
