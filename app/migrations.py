"""Automatic database upgrade at startup (older versions included)."""
import json

from sqlalchemy import inspect, text

from .auth import get_password_hash, initial_admin_password
from .backup import back_up
from .database import Base, SessionLocal, engine
from .models import DEFAULT_BLACKLIST, DEFAULT_HASHTAGS, DEFAULT_QUERIES, AppSettings, User, Watch
from .redact import redact

# Wrong handles inherited from the very first version (e.g. "chrisjamesmusic" is another
# Chris James, a country singer from Maine): replaced with the known correct accounts.
LEGACY_FIXES = {
    "chris james": {"tiktok": "", "bilibili": "ChrisJames_", "cn_keyword": "Chris James Not Angry"},
}
LEGACY_TIKTOK = {
    "henry moodie": "henrymoodie",
    "vaultboy": "vaultboymusic",
    "alexander stewart": "alexanderstewart",
    "cian ducrot": "cianducrot",
    "david kushner": "davidkushner",
    "benson boone": "bensonboone",
    "jvke": "jvke",
    "clinton kane": "clintonkane",
}


def _add_missing_columns():
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                coltype = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and col.default.is_scalar:
                    val = col.default.arg
                    if isinstance(val, bool):
                        val = "TRUE" if val else "FALSE"
                        if engine.dialect.name == "sqlite":
                            val = "1" if val == "TRUE" else "0"
                    elif isinstance(val, str):
                        val = "'" + val.replace("'", "''") + "'"
                    default = f" DEFAULT {val}"
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {coltype}{default}'))


def _legacy_config(conn) -> dict | None:
    if "config_settings" not in inspect(engine).get_table_names():
        return None
    row = conn.execute(text("SELECT * FROM config_settings LIMIT 1")).mappings().first()
    return dict(row) if row else None


def _legacy_artists(cfg: dict) -> list[dict]:
    artists = []
    try:
        artists = json.loads(cfg.get("artists_json") or "[]")
    except json.JSONDecodeError:
        pass
    if not artists:
        artists = [{"name": n.strip()} for n in (cfg.get("included_artists") or "").split(",") if n.strip()]
    out = []
    for a in artists:
        key = a["name"].strip().lower()
        row = {
            "name": a["name"].strip(),
            "tiktok": a.get("tiktok") or LEGACY_TIKTOK.get(key, ""),
            "instagram": a.get("instagram", ""),
            "youtube": a.get("youtube", ""),
            "bilibili": a.get("bilibili", ""),
            "cn_keyword": a.get("cn_keyword", ""),
        }
        if key in LEGACY_FIXES and row["tiktok"] in ("", "chrisjamesmusic"):
            row.update(LEGACY_FIXES[key])
        out.append(row)
    return out


def migrate():
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if tables and (set(Base.metadata.tables) - tables or any(
            {c.name for c in t.columns} - {c["name"] for c in insp.get_columns(t.name)} for t in Base.metadata.sorted_tables)):
        print(f"[backup] before the upgrade: {back_up()}", flush=True)
    # Versions before the "language" field were in French only: keep their recaps in French
    was_french = "watches" in insp.get_table_names() and "language" not in {
        c["name"] for c in insp.get_columns("watches")}
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
    if was_french:
        with engine.begin() as conn:
            conn.execute(text("UPDATE watches SET language = 'fr'"))

    db = SessionLocal()
    try:
        conn = db.connection()
        legacy = _legacy_config(conn)

        # Roles: every account used to be an admin
        for u in db.query(User).all():
            if u.is_admin and u.role != "admin":
                u.role = "admin"
            if u.role not in ("admin", "editor", "viewer"):
                u.role = "viewer"
        generated = None
        if not db.query(User).first():
            pwd, is_random = initial_admin_password()
            generated = pwd if is_random else None
            db.add(User(username="admin", display_name="Admin", role="admin",
                        hashed_password=get_password_hash(pwd)))
        db.flush()

        settings = db.get(AppSettings, 1)
        if not settings:
            settings = AppSettings(id=1)
            if legacy:
                settings.youtube_api_key = legacy.get("youtube_api_key") or ""
                settings.apify_token = legacy.get("apify_token") or ""
                settings.anthropic_api_key = legacy.get("anthropic_api_key") or ""
                settings.telegram_bot_token = legacy.get("telegram_bot_token") or ""
            db.add(settings)

        if not db.query(Watch).first():
            admin = db.query(User).filter(User.role == "admin").first()
            w = Watch(name="My watch", owner_id=admin.id if admin else None)
            if legacy:
                w.language = "fr"
                w.description = legacy.get("artist_profile") or ""
                w.artists_json = json.dumps(_legacy_artists(legacy), ensure_ascii=False)
                w.yt_queries = legacy.get("search_queries") or DEFAULT_QUERIES
                w.hashtags = legacy.get("hashtags") or DEFAULT_HASHTAGS
                w.regions = legacy.get("regions") or "US,GB"
                w.min_followers = legacy.get("min_followers") or 0
                w.max_followers = legacy.get("max_followers") or 1000000
                w.max_age_days = legacy.get("max_age_days") or 14
                w.excluded_artists = legacy.get("excluded_artists") or ""
                w.blacklist_words = legacy.get("blacklist_words") or DEFAULT_BLACKLIST
                w.top_n = legacy.get("top_n") or 10
                w.scheduled_hour = legacy.get("scheduled_hour") or 9
                w.scheduled_minute = legacy.get("scheduled_minute") or 0
                w.telegram_chat_id = legacy.get("telegram_chat_id") or ""
            db.add(w)
            db.flush()
            db.execute(text("UPDATE trend_items SET watch_id = :w WHERE watch_id IS NULL"), {"w": w.id})
            db.execute(text("UPDATE briefs SET watch_id = :w WHERE watch_id IS NULL"), {"w": w.id})
            db.execute(text("UPDATE run_logs SET watch_id = :w WHERE watch_id IS NULL"), {"w": w.id})

        # Older versions: duplicate URLs and global favorites
        db.execute(text(
            "DELETE FROM trend_items WHERE id NOT IN "
            "(SELECT MAX(id) FROM trend_items GROUP BY watch_id, url)"
        ))
        db.execute(text("UPDATE trend_items SET first_seen_at = scraped_at WHERE first_seen_at IS NULL"))
        db.execute(text("UPDATE run_logs SET status = 'error' WHERE status = 'running'"))
        db.commit()
        if generated:
            print("=" * 60 + "\n  Account created: admin\n  Password: " + generated
                  + "\n  Shown only once. Change it under \"My account\".\n" + "=" * 60, flush=True)

        admin = db.query(User).filter(User.role == "admin").first()
        if admin:
            db.execute(text(
                "INSERT INTO favorites (user_id, video_id, created_at) "
                "SELECT :u, id, scraped_at FROM trend_items WHERE starred = :t "
                "AND id NOT IN (SELECT video_id FROM favorites WHERE user_id = :u)"
            ), {"u": admin.id, "t": True})
            db.execute(text("UPDATE trend_items SET starred = :f"), {"f": False})
        # Older versions could write API keys to the logs
        rows = db.execute(text("SELECT id, log FROM run_logs WHERE log LIKE '%key=%' OR log LIKE '%token=%' OR log LIKE '%/bot%'"))
        for rid, log in rows.all():
            db.execute(text("UPDATE run_logs SET log = :l WHERE id = :i"), {"l": redact(log), "i": rid})
        db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_trend_watch_url ON trend_items (watch_id, url)"))
        db.commit()
    finally:
        db.close()
