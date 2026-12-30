"""Weekly report on Telegram: what is rising, how the artist did, what is planned."""
from datetime import date, datetime, timedelta
from html import escape
from statistics import median

from . import events
from .formats import radar
from .i18n import tr
from .models import Idea, TrendItem, Watch
from .scoring import reach_of
from .taste import disliked
from .telegram_bot import BADGES, _fmt_num, _send_chunks

FORMAT_NAMES = {  # same texts as the interface
    "street": "Street performance", "duet": "Duet or collaboration", "language": "Audience's language", "reaction": "Reaction",
    "pov": "POV", "songwriting": "Song presentation", "teaser": "Teaser", "cover": "Cover", "live": "Concert",
    "vlog": "Vlog, behind the scenes", "lyrics": "Lyrics on screen", "clip": "Music video", "acoustic": "Acoustic session",
    "humor": "Humor"}


def _reach(v: TrendItem) -> int:
    return reach_of(v.views, v.likes, v.comments, v.shares, v.saves)


def _day(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}"


def report(db, watch: Watch, now: datetime | None = None) -> list[str]:
    now = now or datetime.utcnow()
    week, lang = now - timedelta(days=7), watch.language or "en"

    def t(text: str, **values) -> str:
        return tr(lang, text, **values)

    def line(v: TrendItem, extra: str = "") -> str:
        numbers = f"👁 {_fmt_num(v.views)}" if v.views else f"❤️ {_fmt_num(v.likes)}"
        return (f"• {BADGES.get(v.platform, '🎵')} · <a href=\"{escape(v.url, quote=True)}\">{escape((v.artist or '')[:40])}</a> · "
                f"{numbers}{extra}\n   {escape((v.title or '')[:80])}\n")

    blocks = [f"🗓 <b>{t('{name} — the week', name=escape(watch.name))}</b>\n\n"]
    videos = db.query(TrendItem).filter(TrendItem.watch_id == watch.id, TrendItem.source != "own",
                                        TrendItem.published_at >= now - timedelta(days=30)).all()
    rising = [r for r in radar(videos, now) if r["trend"] == "up"][:3]
    if rising:
        blocks.append(f"📈 <b>{t('Formats on the rise')}</b>\n" + "".join(
            f"• {t(FORMAT_NAMES.get(r['format'], r['format']))} ({r['before']} → {r['recent']})\n" for r in rising) + "\n")

    unwanted = disliked(db, watch.id)
    best = sorted((v for v in videos if v.published_at >= week and v.id not in unwanted),
                  key=lambda v: v.rank_score or v.score or 0, reverse=True)[:5]
    if best:
        blocks.append(f"🔥 <b>{t('Best videos of the week')}</b>\n")
        blocks += [line(v) for v in best] + ["\n"]

    own = db.query(TrendItem).filter(TrendItem.watch_id == watch.id, TrendItem.source == "own").all()
    recent = sorted((v for v in own if v.published_at and v.published_at >= week), key=_reach, reverse=True)
    if own:
        blocks.append(f"⭐ <b>{t('Our artist')}</b>\n")
        for v in recent[:5]:
            others = [_reach(o) for o in own if o.platform == v.platform and o.id != v.id]
            usual = median(others) if len(others) >= 3 else 0
            blocks.append(line(v, f" · {t('{n}× their usual', n=f'{_reach(v) / usual:.1f}')}" if usual else ""))
        blocks.append("\n" if recent else t("No new video this week.") + "\n\n")

    today, soon = now.date().isoformat(), (now.date() + timedelta(days=7)).isoformat()
    plans = []
    for i in db.query(Idea).filter(Idea.watch_id == watch.id, Idea.status != "published"):
        if i.status in ("idea", "to_shoot") and i.shoot_on and i.shoot_on <= soon:
            plans.append((i.shoot_on, f"🎬 {t('Shoot')}", i.title))
        if i.publish_on and i.publish_on <= soon:
            plans.append((i.publish_on, f"📤 {t('Publish')}", i.title))
    if plans:
        blocks.append(f"✅ <b>{t('To do in the next 7 days')}</b>\n" + "".join(
            f"• {_day(d)}{' ⏰ ' + t('late') if d < today else ''} · {what}: {escape(title[:80])}\n" for d, what, title in sorted(plans)) + "\n")
    if dates := events.upcoming(45, now.date()):
        blocks.append(f"🎉 <b>{t('Coming up')}</b>\n" + "".join(
            f"• {_day(e['date'])} · {t(e['name'])} ({t('in {n} days', n=(date.fromisoformat(e['date']) - now.date()).days)})\n" for e in dates))
    return blocks


def send(db, watch: Watch, token: str) -> None:
    _send_chunks(token, watch.telegram_chat_id, report(db, watch))
