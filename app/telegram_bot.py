from html import escape

import requests

from .i18n import tr

BADGES = {"youtube": "🔴 Shorts", "instagram": "🟣 Reels", "tiktok": "⚫ TikTok",
          "douyin": "🎶 Douyin", "xiaohongshu": "📕 Xiaohongshu", "bilibili": "📺 Bilibili"}
SOURCES = {"watch": "👀 artist", "song": "🔁 song usage", "discovery": "✨ discovery"}
MAX_LEN = 4000  # Telegram limit: 4096 characters per message


def send_message(token: str, chat_id: str, text: str) -> None:
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram: {data.get('description')}")


def _send_chunks(token: str, chat_id: str, blocks: list[str]) -> None:
    buf = ""
    for b in blocks:
        if len(buf) + len(b) > MAX_LEN and buf:
            send_message(token, chat_id, buf)
            buf = ""
        buf += b
    if buf:
        send_message(token, chat_id, buf)


def _fmt_num(n) -> str:
    n = n or 0
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(n)


def send_digest(token: str, chat_id: str, watch_name: str, items: list, sounds: list[dict],
                brief: str | None, language: str = "en") -> None:
    def t(text: str, **values) -> str:
        return tr(language, text, **values)

    title = t("{name} — today's top {n}", name=escape(watch_name), n=len(items))
    blocks = [f"🔥 <b>{title}</b>\n<i>{t('Ranked by outperformance, not by likes')}</i>\n\n"]
    for i, it in enumerate(items, 1):
        badge = BADGES.get(it.platform, "🎵")
        tag = t(SOURCES[it.source]) if it.source in SOURCES else ""
        perf = []
        if it.follower_ratio:
            perf.append(t("{n}× their followers", n=f"{it.follower_ratio:g}"))
        if it.vs_median and it.vs_median != 1:
            perf.append(t("{n}× their usual", n=f"{it.vs_median:g}"))
        line = (
            f"{i}. {badge} · {tag} · <b>{escape(it.artist or '')}</b>\n"
            f"   {escape((it.title or '')[:90])}\n"
            + (f"   👁 {_fmt_num(it.views)} · ⚡ {t('{n}/day', n=_fmt_num(round(it.views_per_day or 0)))}" if it.views
               else f"   ❤️ {_fmt_num(it.likes)} · 🔖 {_fmt_num(it.saves)}")
            + (f" · 🚀 {' · '.join(perf)}" if perf else "")
            + "\n"
        )
        if it.sound and not it.sound.lower().startswith("original sound"):
            line += f"   🎵 {escape(it.sound[:70])}\n"
        line += f"   🔗 <a href=\"{escape(it.url, quote=True)}\">{t('Watch the video')}</a>\n\n"
        blocks.append(line)

    if sounds:
        blocks.append(f"🎧 <b>{t('RECURRING SOUNDS')}</b>\n")
        for s in sounds[:5]:
            stats = t("{creators} creators, {videos} videos, {views} views",
                      creators=s["creators"], videos=s["count"], views=_fmt_num(s["views"]))
            blocks.append(f"• {escape(s['sound'][:70])} — {stats}\n")
        blocks.append("\n")

    _send_chunks(token, chat_id, blocks)

    if brief:
        paras = [escape(p) + "\n\n" for p in brief.split("\n\n")]
        _send_chunks(token, chat_id, [f"💡 <b>{t('VIDEO IDEAS')}</b>\n\n"] + paras)
