"""Results of the artist: what worked, what the AI and the ranking can learn from it, and how similar artists do."""
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

from .formats import classify
from .models import FollowerCount, Idea, TrendItem, Watch
from .scoring import reach_of

SETTLED = timedelta(days=3)  # younger videos are still gaining views
GOOD, WEAK = 1.5, 0.6        # against the usual views of the artist
MIN_VIDEOS = 5
PERIOD_DAYS = 28


def reach(v: TrendItem) -> int:
    return reach_of(v.views, v.likes, v.comments, v.shares, v.saves)


def own_videos(db, watch_id: int) -> list[dict]:
    """The artist's videos, most recent first: {video, ratio to the usual views, idea of the board}."""
    videos = db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.source == "own") \
               .order_by(TrendItem.published_at.desc()).limit(200).all()
    ideas = {i.result_url: i for i in db.query(Idea).filter(Idea.watch_id == watch_id, Idea.result_url != "")}
    usual = {p: median(reach(v) for v in videos if v.platform == p) or 1 for p in {v.platform for v in videos}}
    return [{"video": v, "ratio": round(reach(v) / usual[v.platform], 2), "idea": ideas.get(v.url)} for v in videos]


def settled(rows: list[dict], now: datetime | None = None) -> list[dict]:
    limit = (now or datetime.utcnow()) - SETTLED
    return [r for r in rows if r["video"].published_at and r["video"].published_at <= limit]


def by_format(rows: list[dict]) -> list[dict]:
    """The formats the artist used at least twice, best first."""
    ratios = defaultdict(list)
    for r in rows:
        name = r["video"].format or classify(f"{r['video'].title} {r['video'].caption}")
        if name and name != "other":
            ratios[name].append(r["ratio"])
    found = [{"format": f, "count": len(v), "ratio": round(median(v), 2)} for f, v in ratios.items() if len(v) >= 2]
    return sorted(found, key=lambda f: f["ratio"], reverse=True)


def lessons(db, watch: Watch, now: datetime | None = None) -> str:
    """For the AI. Empty when there are too few videos to conclude anything."""
    rows = settled(own_videos(db, watch.id), now)
    if len(rows) < MIN_VIDEOS:
        return ""
    inspirations = {v.id: v for v in db.query(TrendItem).filter(
        TrendItem.id.in_([r["idea"].video_id for r in rows if r["idea"] and r["idea"].video_id]))}

    def line(r: dict) -> str:
        v, idea = r["video"], r["idea"]
        source = inspirations.get(idea.video_id) if idea else None
        text = (v.caption or v.title or "").replace("\n", " ")[:160]
        return (f"- {r['ratio']}x | {v.platform} | {v.format or 'format unknown'} | \"{text}\""
                + (f" | idea of the team: {idea.title[:80]}" if idea else "")
                + (f" | inspired by a {source.format or 'video'} of {source.artist}" if source else ""))

    ranked = sorted(rows, key=lambda r: r["ratio"], reverse=True)
    good, weak = [r for r in ranked if r["ratio"] >= GOOD][:5], [r for r in reversed(ranked) if r["ratio"] <= WEAK][:3]
    parts = [f"{len(rows)} videos of the artist, compared with their usual views (1x = usual)."]
    if good:
        parts.append("Worked best:\n" + "\n".join(map(line, good)))
    if weak:
        parts.append("Worked least:\n" + "\n".join(map(line, weak)))
    if formats := by_format(rows):
        parts.append("Per format:\n" + "\n".join(f"- {f['format']}: {f['ratio']}x over {f['count']} videos" for f in formats))
    return "\n".join(parts)


def inspiration_votes(db, watch_id: int) -> list[tuple[TrendItem, int]]:
    """A published idea says more than an opinion: its inspiration gets two votes, for or against."""
    rows = [r for r in settled(own_videos(db, watch_id)) if r["idea"] and r["idea"].video_id]
    videos = {v.id: v for v in db.query(TrendItem).filter(TrendItem.id.in_([r["idea"].video_id for r in rows]))}
    return [(videos[r["idea"].video_id], 1 if r["ratio"] >= GOOD else -1) for r in rows
            if r["idea"].video_id in videos and (r["ratio"] >= GOOD or r["ratio"] <= WEAK) for _ in range(2)]


# ---------- Similar artists ----------
def record_followers(db, watch_id: int, items: list[TrendItem], now: datetime | None = None):
    """Once per day and per account, to measure the progression."""
    day = f"{now or datetime.utcnow():%Y-%m-%d}"
    counts: dict[tuple, int] = {}
    for it in items:
        if it.source in ("own", "watch") and it.creator_subscribers and it.artist:
            key = (it.platform, "" if it.source == "own" else it.artist)
            counts[key] = max(counts.get(key, 0), it.creator_subscribers)
    for (platform, artist), n in counts.items():
        key = dict(watch_id=watch_id, platform=platform, artist=artist, day=day)
        row = db.query(FollowerCount).filter_by(**key).first() or FollowerCount(**key)
        row.followers = n
        db.add(row)
    db.commit()


def _growth(rows: list[FollowerCount]) -> dict | None:
    first, last = rows[0], rows[-1]
    days = (datetime.fromisoformat(last.day) - datetime.fromisoformat(first.day)).days
    return {"rate": last.followers / first.followers - 1, "days": days} if days >= 6 and first.followers else None


def compare(db, watch: Watch, now: datetime | None = None) -> dict[str, list[dict]]:
    """Per platform, the artist and the followed ones over 4 weeks. The artist has an empty name."""
    now = now or datetime.utcnow()
    videos = db.query(TrendItem).filter(TrendItem.watch_id == watch.id, TrendItem.source.in_(("own", "watch")),
                                        TrendItem.published_at >= now - timedelta(days=PERIOD_DAYS)).all()
    groups = defaultdict(list)
    for v in videos:
        groups[v.platform, "" if v.source == "own" else (v.artist or "")].append(v)
    history = defaultdict(list)
    for f in db.query(FollowerCount).filter(FollowerCount.watch_id == watch.id,
                                            FollowerCount.day >= f"{now - timedelta(days=35):%Y-%m-%d}").order_by(FollowerCount.day):
        history[f.platform, f.artist].append(f)
    # A new watch only knows the videos of its first collection
    known = max((watch.max_age_days or 14) * 2, (now - (watch.created_at or now)).days)
    out = defaultdict(list)
    for (platform, artist), found in groups.items():
        own = found[0].source == "own"
        if not own and not artist:
            continue
        weeks = PERIOD_DAYS / 7 if own else max(min(PERIOD_DAYS, known), 7) / 7
        per_format = defaultdict(list)
        for v in found:
            if v.format and v.format != "other":
                per_format[v.format].append(reach(v))
        best = max(((median(r), f) for f, r in per_format.items() if len(r) >= 2), default=(0, ""))[1]
        past = history.get((platform, artist))
        out[platform].append({
            "artist": artist, "own": own, "videos": len(found), "per_week": round(len(found) / weeks, 1),
            "reach": round(median(map(reach, found))), "format": best,
            "followers": past[-1].followers if past else max((v.creator_subscribers or 0 for v in found), default=0),
            "growth": _growth(past) if past else None})
    return {p: sorted(rows, key=lambda r: r["reach"], reverse=True) for p, rows in out.items()}


def comparison_text(db, watch: Watch, now: datetime | None = None) -> str:
    return "\n".join(
        f"- {platform} | {'OUR ARTIST' if r['own'] else r['artist']} | {r['per_week']} videos per week | {r['reach']:,} views (median)"
        + (f" | {r['followers']:,} followers" if r["followers"] else "") + (f" | best format: {r['format']}" if r["format"] else "")
        for platform, rows in compare(db, watch, now).items() for r in rows[:12])
