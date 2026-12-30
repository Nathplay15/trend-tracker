"""Collection, filtering and selection for a watch.

Kinds of results (`source` field):
- watch     : videos posted by the followed artists
- song      : videos by other creators who use / mention the artist or their song
              (that is how Chris James' "Not Angry" blew up on Douyin)
- discovery : new creators found through keywords / hashtags
- manual    : added by its link
- own       : posted by the team's artist, kept apart from the trends
"""
import json
import re
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from itertools import zip_longest

from sqlalchemy import func

from .models import AppSettings, TrendItem, Watch
from .scoring import (
    add_relative_to_creator, age_days, compile_blacklist, compute_score, is_blacklisted,
    is_self_promo, split_csv,
)
from .sources import douyin, instagram, instagram_graph, tiktok, xiaohongshu
from .sources.bilibili import BilibiliSource
from .sources.youtube import YouTubeSource
from .taste import disliked

WESTERN = {"tiktok", "instagram", "youtube"}


def get_artists(watch: Watch) -> list[dict]:
    try:
        return [a for a in json.loads(watch.artists_json or "[]") if a.get("name")]
    except json.JSONDecodeError:
        return []


def enabled_platforms(watch: Watch) -> set[str]:
    return set(split_csv(watch.platforms))


def has_instagram_api(settings: AppSettings) -> bool:
    return bool(settings.instagram_token and settings.instagram_user_id)


def _instagram_availability(settings: AppSettings, apify: bool) -> dict:
    if has_instagram_api(settings):
        return {"ok": True, "note": "Official API + hashtags (Apify)" if apify else "Official API — hashtags need an Apify token"}
    return {"ok": apify, "note": "Apify" if apify else "Instagram API or Apify token required"}


def get_own(watch: Watch) -> dict:
    """The artist's own accounts, or {} when none is set."""
    try:
        own = json.loads(watch.own_json or "{}")
    except json.JSONDecodeError:
        return {}
    return own if any(own.get(p) for p in ("tiktok", "instagram", "youtube", "bilibili")) else {}


def platform_availability(settings: AppSettings) -> dict[str, dict]:
    """What can run with the configured keys (shown in the interface)."""
    apify = bool(settings.apify_token)
    return {
        "tiktok": {"ok": True, "note": "Free profiles + hashtags (Apify)" if apify else "Free profiles — hashtags need an Apify token"},
        "instagram": _instagram_availability(settings, apify),
        "youtube": {"ok": bool(settings.youtube_api_key), "note": "YouTube API" if settings.youtube_api_key else "YouTube API key required"},
        "bilibili": {"ok": True, "note": "Free"},
        "douyin": {"ok": apify, "note": "Apify" if apify else "Apify token required"},
        "xiaohongshu": {"ok": apify, "note": "Apify" if apify else "Apify token required"},
    }


MAX_CREATORS = 25  # TikTok creators remembered and followed for free, per run


def _tiktok_profiles(artists: list[dict], log, source: str = "watch") -> list[dict]:
    def fetch(a):
        try:
            return a, tiktok.profile_videos_ytdlp(a["name"], a["tiktok"])
        except Exception as e:
            return a, e

    out = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for a, res in pool.map(fetch, [a for a in artists if a.get("tiktok")]):
            if isinstance(res, Exception):
                log(f"TikTok · @{a['tiktok']}: ERROR {res}")
            else:
                log(f"TikTok · @{a['tiktok']}: {len(res)} videos" + (" (empty account or wrong handle?)" if not res else ""))
                out.extend({**it, "source": source} for it in res)
    return out


def known_creators(watch: Watch, db) -> list[dict]:
    """TikTok creators already found (hashtags, links): their profile is then read for free."""
    skip = {(a.get("tiktok") or "").lower() for a in [*get_artists(watch), get_own(watch)]}
    unwanted = {(it.artist or "").lower() for it in db.query(TrendItem).filter(TrendItem.id.in_(disliked(db, watch.id)))}
    rows = db.query(TrendItem.url, TrendItem.artist).filter(
        TrendItem.watch_id == watch.id, TrendItem.platform == "tiktok", TrendItem.source.in_(("discovery", "manual")),
    ).order_by(func.coalesce(TrendItem.rank_score, TrendItem.score).desc()).limit(500)
    out: dict[str, dict] = {}
    for url, artist in rows:
        m = re.match(r"https://(?:www\.)?tiktok\.com/@([\w.]+)/", url or "")
        if m and m.group(1).lower() not in skip and (artist or "").lower() not in unwanted:
            out.setdefault(m.group(1).lower(), {"name": artist or m.group(1), "tiktok": m.group(1)})
    return list(out.values())[:MAX_CREATORS]


def _instagram_accounts(artists: list[dict], settings: AppSettings, log, source: str = "watch") -> list[dict]:
    out = []
    for a in artists:
        if a.get("instagram"):
            try:
                got = instagram_graph.reels(settings.instagram_token, settings.instagram_user_id, a["instagram"], a["name"], source)
                log(f"Instagram · @{a['instagram']}: {len(got)} videos")
                out.extend(got)
            except Exception as e:
                log(f"Instagram · @{a['instagram']}: ERROR {e}")
    return out


def collect_own(watch: Watch, settings: AppSettings, db, log) -> list[dict]:
    """The artist's own videos (free sources only)."""
    own = get_own(watch)
    if not own:
        return []
    own = {"name": watch.name, **{k: v for k, v in own.items() if v}}
    raw = _tiktok_profiles([own], log, "own")
    if has_instagram_api(settings):
        raw += _instagram_accounts([own], settings, log, "own")
    try:
        if own.get("youtube") and settings.youtube_api_key:
            raw += [{**it, "source": "own"} for it in
                    YouTubeSource(settings.youtube_api_key, db, log).artist_shorts(own["name"], own["youtube"], 30)]
        if own.get("bilibili"):
            raw += [{**it, "source": "own"} for it in BilibiliSource(log).artist_uploads(own["name"], own["bilibili"])]
    except Exception as e:
        log(f"Own accounts: ERROR {e}")
    return raw


def collect_light(watch: Watch, settings: AppSettings, db, log) -> tuple[list[dict], dict[str, dict]]:
    """Cheap collection between two runs: no search quota, no paid scraper.

    Returns the latest videos of the followed artists and known creators, and fresh numbers
    {url: stats} for the recent YouTube and Bilibili videos already known.
    """
    artists, plats = get_artists(watch), enabled_platforms(watch)
    raw: list[dict] = collect_own(watch, settings, db, log)
    fresh: dict[str, dict] = {}

    def known(platform: str, limit: int) -> list[str]:
        seen = {it["url"] for it in raw}
        since = datetime.utcnow() - timedelta(days=watch.max_age_days or 14)
        rows = db.query(TrendItem.url).filter(
            TrendItem.watch_id == watch.id, TrendItem.platform == platform, TrendItem.published_at >= since,
        ).order_by(TrendItem.score.desc()).limit(limit)
        return [u for (u,) in rows if u not in seen]

    if "tiktok" in plats:
        raw.extend(_tiktok_profiles(artists, log))
        raw.extend(_tiktok_profiles(known_creators(watch, db), log, "discovery"))

    if "instagram" in plats and has_instagram_api(settings):
        raw.extend(_instagram_accounts(artists, settings, log))

    if "youtube" in plats and settings.youtube_api_key:
        try:
            yt = YouTubeSource(settings.youtube_api_key, db, log)
            for a in artists:
                raw.extend(yt.artist_shorts(a["name"], a.get("youtube", ""), watch.max_age_days or 14))
            fresh.update(yt.stats(known("youtube", 150)))
            log("YouTube: up to date")
        except Exception as e:
            log(f"YouTube: ERROR {e}")

    if "bilibili" in plats:
        try:
            bili = BilibiliSource(log)
            for a in artists:
                if a.get("bilibili"):
                    raw.extend(bili.artist_uploads(a["name"], a["bilibili"]))
            fresh.update(bili.stats(known("bilibili", 40)))
            log("Bilibili: up to date")
        except Exception as e:
            log(f"Bilibili: ERROR {e}")
    return raw, fresh


def apify_allowance(settings: AppSettings, active_watches: int, now: datetime | None = None) -> int | None:
    """Results this run may ask Apify for, so that the budget lasts all month (None = no limit)."""
    now = now or datetime.utcnow()
    month = f"{now:%Y-%m}"
    if settings.apify_month != month:
        settings.apify_month, settings.apify_used = month, 0
    if not settings.apify_monthly_limit:
        return None
    left = max(settings.apify_monthly_limit - (settings.apify_used or 0), 0)
    days = monthrange(now.year, now.month)[1] - now.day + 1
    return int(left / days / max(active_watches, 1))


def plan_apify(tasks: list, allowance: int | None, per_query: int, cursor: int) -> tuple[list, int, int]:
    """Tasks to run now, results per task, next position in the rotation."""
    if not tasks:
        return [], 0, cursor
    if allowance is None:
        return tasks, per_query, 0
    size = per_query if allowance >= 3 * per_query else min(10, per_query)
    count = min(allowance // size, len(tasks))
    start = cursor % len(tasks)
    return (tasks[start:] + tasks[:start])[:count], size, (start + count) % len(tasks)


def _apify_tasks(watch: Watch, settings: AppSettings, artists: list[dict], plats: set[str]) -> list[tuple]:
    """(platform, label, function(max results)), one keyword each, platforms alternating."""
    tok, max_age = settings.apify_token, watch.max_age_days or 14
    songs = [a["cn_keyword"] for a in artists if a.get("cn_keyword")][:5]
    cn, tags = split_csv(watch.cn_keywords)[:5], split_csv(watch.hashtags)[:6]
    lanes: list[list[tuple]] = []
    for name, module in (("douyin", douyin), ("xiaohongshu", xiaohongshu)):
        if name in plats:
            lanes.append(
                [(name, f'{name.title()} · "{k}"', lambda n, k=k, m=module: m.search(tok, [k], "song", max_age * 2, n)) for k in songs]
                + [(name, f'{name.title()} · discovery "{k}"', lambda n, k=k, m=module: m.search(tok, [k], "discovery", max_age, n)) for k in cn])
    if "tiktok" in plats:
        lanes.append([("tiktok", f"TikTok · #{h}", lambda n, h=h: tiktok.hashtag_videos_apify(tok, [h], n)) for h in tags])
    if "instagram" in plats:
        accounts = [] if has_instagram_api(settings) else [a for a in artists if a.get("instagram")]
        lanes.append(
            [("instagram", f"Instagram · @{a['instagram']}", lambda n, a=a: instagram.artist_reels(
                tok, {a["instagram"].lower(): a["name"]}, max_age, n)) for a in accounts]
            + [("instagram", f"Instagram · #{h}", lambda n, h=h: instagram.hashtag_reels(tok, [h], n)) for h in tags])
    return [t for group in zip_longest(*lanes) for t in group if t]


def collect(watch: Watch, settings: AppSettings, db, log) -> tuple[list[dict], set[str]]:
    """Full collection. Returns the videos and the platforms that should have given some."""
    artists = get_artists(watch)
    plats = enabled_platforms(watch)
    avail = platform_availability(settings)
    max_age = watch.max_age_days or 14
    raw: list[dict] = collect_own(watch, settings, db, log)
    asked: set[str] = set()

    for p in sorted(plats):
        if not avail[p]["ok"]:
            log(f"{p}: skipped — {avail[p]['note']}")

    def safe(platform, label, fn):
        asked.add(platform)
        try:
            got = fn()
            log(f"{label}: {len(got)} videos")
            raw.extend(got)
        except Exception as e:
            log(f"{label}: ERROR {e}")

    # ---------- YouTube ----------
    queries = split_csv(watch.yt_queries)
    if "youtube" in plats and avail["youtube"]["ok"] and (artists or queries):
        asked.add("youtube")
        try:
            yt = YouTubeSource(settings.youtube_api_key, db, log)
            for a in artists:
                safe("youtube", f"YouTube · {a['name']}", lambda a=a: yt.artist_shorts(a["name"], a.get("youtube", ""), max_age))
            regions = [r.upper() for r in split_csv(watch.regions)][:2]
            safe("youtube", "YouTube · discovery", lambda: yt.discovery(queries, regions, max_age))
        except Exception as e:
            log(f"YouTube: ERROR {e}")

    # ---------- TikTok profiles (free, in parallel) ----------
    if "tiktok" in plats:
        creators = known_creators(watch, db)
        if creators or any(a.get("tiktok") for a in artists):
            asked.add("tiktok")
        raw.extend(_tiktok_profiles(artists, log))
        raw.extend(_tiktok_profiles(creators, log, "discovery"))

    # ---------- Instagram official API (free) ----------
    if "instagram" in plats and has_instagram_api(settings) and any(a.get("instagram") for a in artists):
        asked.add("instagram")
        raw.extend(_instagram_accounts(artists, settings, log))

    # ---------- Bilibili (free) ----------
    if "bilibili" in plats:
        try:
            bili = BilibiliSource(log)
            for a in artists:
                if a.get("bilibili"):
                    safe("bilibili", f"Bilibili · account {a['bilibili']}", lambda a=a: bili.artist_uploads(a["name"], a["bilibili"]))
                kw = a.get("cn_keyword") or ""
                if kw:
                    safe("bilibili", f"Bilibili · \"{kw}\"", lambda kw=kw: bili.keyword(kw, "song", max_age * 2))
            for kw in split_csv(watch.cn_keywords)[:5]:
                safe("bilibili", f"Bilibili · discovery \"{kw}\"", lambda kw=kw: bili.keyword(kw, "discovery", max_age))
        except Exception as e:
            asked.add("bilibili")
            log(f"Bilibili: ERROR {e}")

    # ---------- Apify (paid, within the monthly budget) ----------
    if settings.apify_token:
        tasks = _apify_tasks(watch, settings, artists, plats)
        active = db.query(Watch).filter(Watch.schedule_enabled.is_(True)).count()
        allowance = apify_allowance(settings, active)
        todo, size, watch.apify_cursor = plan_apify(tasks, allowance, settings.apify_max_per_query or 20, watch.apify_cursor or 0)
        if tasks and allowance is not None:
            log(f"Apify: {settings.apify_used} of {settings.apify_monthly_limit} results used this month, "
                f"{len(todo)} of {len(tasks)} searches today")
        for platform, label, fn in todo:
            safe(platform, label, lambda fn=fn: fn(size))
            settings.apify_used = (settings.apify_used or 0) + size
            db.commit()
    return raw, asked


OWN_DAYS = 120  # history kept for the artist's own videos


def filter_and_score(raw: list[dict], watch: Watch, log) -> list[dict]:
    excluded = compile_blacklist([a.lower() for a in split_csv(watch.excluded_artists)])
    blacklist = compile_blacklist(split_csv(watch.blacklist_words))
    max_age = watch.max_age_days or 14
    min_subs, max_subs = watch.min_followers or 0, watch.max_followers or 0

    # First occurrence wins: an artist's own video stays "watch" even if it also
    # comes up when searching for their song
    by_url: dict[str, dict] = {}
    for it in raw:
        if str(it["url"]).startswith(("https://", "http://")):
            by_url.setdefault(it["url"], it)
    unique = list(by_url.values())
    add_relative_to_creator(unique)

    kept, dropped = [], {}

    def drop(reason):
        dropped[reason] = dropped.get(reason, 0) + 1

    for it in unique:
        if it["source"] == "own":
            if age_days(it.get("published_at")) > OWN_DAYS:
                drop("too old"); continue
            compute_score(it)
            kept.append(it)
            continue
        text = f'{it["title"]} {it["caption"]}'
        if it["source"] != "watch" and is_blacklisted(f'{it["artist"]} {text}', excluded):
            drop("excluded artist"); continue
        if is_blacklisted(text, blacklist):
            drop("blocked word"); continue
        limit = max_age if it["source"] == "discovery" else max_age * 2
        if age_days(it.get("published_at")) > limit:
            drop("too old"); continue
        if it["source"] == "discovery":
            if watch.self_promo_only and it["platform"] in WESTERN and not is_self_promo(text):
                drop("not an artist presenting their own music"); continue
            subs = it["creator_subscribers"]
            if subs and min_subs and subs < min_subs:
                drop("creator too small"); continue
            if subs and max_subs and subs > max_subs:
                drop("creator too big"); continue
            if it["views"] and it["views"] < 3000:
                drop("under 3k views"); continue
        compute_score(it)
        kept.append(it)

    log(f"Filtering: {len(kept)} kept out of {len(unique)} — dropped: {dropped or 'none'}")
    kept.sort(key=lambda x: x["score"], reverse=True)
    return kept


def pick_digest(items: list, n: int, key=lambda x: x) -> list:
    """Varied top n: at most 1 video per creator, alternating platform × source."""
    buckets: dict[str, list] = {}
    for it in items:
        d = key(it)
        buckets.setdefault(f'{d["platform"]}:{d["source"]}', []).append(it)
    queues = sorted(buckets.values(), key=lambda b: key(b[0])["score"], reverse=True)
    out, seen = [], set()
    while len(out) < n and any(queues):
        for q in queues:
            while q:
                it = q.pop(0)
                a = (key(it)["artist"] or "").strip().lower()
                if a not in seen:
                    seen.add(a)
                    out.append(it)
                    break
            if len(out) >= n:
                break
    return out
