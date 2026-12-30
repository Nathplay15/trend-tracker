"""Collection, filtering and selection for a watch.

Three kinds of results (`source` field):
- watch     : videos posted by the followed artists
- song      : videos by other creators who use / mention the artist or their song
              (that is how Chris James' "Not Angry" blew up on Douyin)
- discovery : new creators found through keywords / hashtags
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .models import AppSettings, TrendItem, Watch
from .scoring import (
    add_relative_to_creator, age_days, compile_blacklist, compute_score, is_blacklisted,
    is_self_promo, split_csv,
)
from .sources import douyin, instagram, tiktok, xiaohongshu
from .sources.bilibili import BilibiliSource
from .sources.youtube import YouTubeSource

WESTERN = {"tiktok", "instagram", "youtube"}


def get_artists(watch: Watch) -> list[dict]:
    try:
        return [a for a in json.loads(watch.artists_json or "[]") if a.get("name")]
    except json.JSONDecodeError:
        return []


def enabled_platforms(watch: Watch) -> set[str]:
    return set(split_csv(watch.platforms))


def platform_availability(settings: AppSettings) -> dict[str, dict]:
    """What can run with the configured keys (shown in the interface)."""
    apify = bool(settings.apify_token)
    return {
        "tiktok": {"ok": True, "note": "Free profiles + hashtags (Apify)" if apify else "Free profiles — hashtags need an Apify token"},
        "instagram": {"ok": apify, "note": "Apify" if apify else "Apify token required (Instagram blocks scraping without an account)"},
        "youtube": {"ok": bool(settings.youtube_api_key), "note": "YouTube API" if settings.youtube_api_key else "YouTube API key required"},
        "bilibili": {"ok": True, "note": "Free"},
        "douyin": {"ok": apify, "note": "Apify" if apify else "Apify token required"},
        "xiaohongshu": {"ok": apify, "note": "Apify" if apify else "Apify token required"},
    }


def _tiktok_profiles(artists: list[dict], log) -> list[dict]:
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
                out.extend(res)
    return out


def collect_light(watch: Watch, settings: AppSettings, db, log) -> tuple[list[dict], dict[str, dict]]:
    """Cheap collection between two runs: no search quota, no paid scraper.

    Returns the latest videos of the followed artists, and fresh numbers {url: stats} for
    the recent YouTube and Bilibili videos already known.
    """
    artists, plats = get_artists(watch), enabled_platforms(watch)
    raw: list[dict] = []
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


def collect(watch: Watch, settings: AppSettings, db, log) -> list[dict]:
    artists = get_artists(watch)
    plats = enabled_platforms(watch)
    avail = platform_availability(settings)
    max_age = watch.max_age_days or 14
    per_q = settings.apify_max_per_query or 20
    queries = split_csv(watch.yt_queries)
    hashtags = split_csv(watch.hashtags)
    cn_kw = split_csv(watch.cn_keywords)
    raw: list[dict] = []

    for p in sorted(plats):
        if not avail[p]["ok"]:
            log(f"{p}: skipped — {avail[p]['note']}")

    def safe(label, fn):
        try:
            got = fn()
            log(f"{label}: {len(got)} videos")
            raw.extend(got)
        except Exception as e:
            log(f"{label}: ERROR {e}")

    # ---------- YouTube ----------
    if "youtube" in plats and avail["youtube"]["ok"]:
        try:
            yt = YouTubeSource(settings.youtube_api_key, db, log)
            for a in artists:
                safe(f"YouTube · {a['name']}", lambda a=a: yt.artist_shorts(a["name"], a.get("youtube", ""), max_age))
            regions = [r.upper() for r in split_csv(watch.regions)][:2]
            safe("YouTube · discovery", lambda: yt.discovery(queries, regions, max_age))
        except Exception as e:
            log(f"YouTube: ERROR {e}")

    # ---------- TikTok profiles (free, in parallel) ----------
    if "tiktok" in plats:
        raw.extend(_tiktok_profiles(artists, log))

    # ---------- Bilibili (free) ----------
    if "bilibili" in plats:
        try:
            bili = BilibiliSource(log)
            for a in artists:
                if a.get("bilibili"):
                    safe(f"Bilibili · account {a['bilibili']}", lambda a=a: bili.artist_uploads(a["name"], a["bilibili"]))
                kw = a.get("cn_keyword") or ""
                if kw:
                    safe(f"Bilibili · \"{kw}\"", lambda kw=kw: bili.keyword(kw, "song", max_age * 2))
            for kw in cn_kw[:5]:
                safe(f"Bilibili · discovery \"{kw}\"", lambda kw=kw: bili.keyword(kw, "discovery", max_age))
        except Exception as e:
            log(f"Bilibili: ERROR {e}")

    # ---------- Apify (paid) ----------
    if settings.apify_token:
        tok = settings.apify_token
        song_kw = [a["cn_keyword"] for a in artists if a.get("cn_keyword")][:5]
        if "douyin" in plats:
            if song_kw:
                safe("Douyin · song usage", lambda: douyin.search(tok, song_kw, "song", max_age * 2, per_q))
            if cn_kw:
                safe("Douyin · discovery", lambda: douyin.search(tok, cn_kw[:5], "discovery", max_age, per_q))
        if "xiaohongshu" in plats:
            if song_kw:
                safe("Xiaohongshu · song usage", lambda: xiaohongshu.search(tok, song_kw, "song", max_age * 2, per_q))
            if cn_kw:
                safe("Xiaohongshu · discovery", lambda: xiaohongshu.search(tok, cn_kw[:5], "discovery", max_age, per_q))
        if "tiktok" in plats and hashtags:
            safe("TikTok · hashtags", lambda: tiktok.hashtag_videos_apify(tok, hashtags[:6], per_q))
        if "instagram" in plats:
            ig = {a["instagram"].lstrip("@").lower(): a["name"] for a in artists if a.get("instagram")}
            if ig:
                safe("Instagram · artists", lambda: instagram.artist_reels(tok, ig, max_age, per_q))
            elif not hashtags:
                log("Instagram: no Instagram account or hashtag set in this watch")
            if hashtags:
                safe("Instagram · hashtags", lambda: instagram.hashtag_reels(tok, hashtags[:6], per_q))
    return raw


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
