from html import escape

import requests

from .i18n import tr

BADGES = {"youtube": "🔴 Shorts", "instagram": "🟣 Reels", "tiktok": "⚫ TikTok",
          "douyin": "🎶 Douyin", "xiaohongshu": "📕 Xiaohongshu", "bilibili": "📺 Bilibili"}
SOURCES = {"watch": "👀 artist", "song": "🔁 song usage", "discovery": "✨ discovery",
           "manual": "📌 picked by the team", "own": "⭐ our artist"}
MAX_LEN = 4000  # Telegram limit: 4096 characters per message


def buttons(videos: list[tuple[int, int]], language: str = "en", chosen: int = 0) -> dict:
    """Under a message: [(number shown, video id)]. A number opens the actions of its video."""
    keep = tr(language, "To the board")

    def action(code: str, label: str, video_id: int) -> dict:
        return {"text": label, "callback_data": f"{code}:{video_id}"}

    def actions(video_id: int) -> list[dict]:
        return [action("b", f"📌 {keep}", video_id), action("u", "👍", video_id), action("d", "👎", video_id)]

    if len(videos) == 1:
        return {"inline_keyboard": [actions(videos[0][1])]}
    numbers = [action("s", f"▸ {n}" if v == chosen else str(n), v) for n, v in videos]
    rows = [numbers[i:i + 8] for i in range(0, len(numbers), 8)]
    return {"inline_keyboard": [*rows, actions(chosen)] if chosen else rows}


def send_message(token: str, chat_id: str, text: str, keyboard: dict | None = None) -> None:
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True,
              **({"reply_markup": keyboard} if keyboard else {})},
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram: {data.get('description')}")


def _send_chunks(token: str, chat_id: str, blocks: list, language: str = "en") -> None:
    """A block is a text, or (text, number, video id) to get the buttons of the video under the message."""
    buf, videos = "", []

    def send():
        if buf:
            send_message(token, chat_id, buf, **({"keyboard": buttons(videos, language)} if videos else {}))

    for b in blocks:
        text, *video = b if isinstance(b, tuple) else (b,)
        if len(buf) + len(text) > MAX_LEN and buf:
            send()
            buf, videos = "", []
        buf += text
        if video:
            videos.append(tuple(video))
    send()


def _fmt_num(n) -> str:
    n = n or 0
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}k"
    return str(n)


def _video_line(it, t, prefix: str = "") -> str:
    """Platform, type, artist, title."""
    tag = t(SOURCES[it.source]) if it.source in SOURCES else ""
    return (f"{prefix}{BADGES.get(it.platform, '🎵')} · {tag} · <b>{escape(it.artist or '')}</b>\n"
            f"   {escape((it.title or '')[:90])}\n")


def _link(it, t) -> str:
    return f"   🔗 <a href=\"{escape(it.url, quote=True)}\">{t('Watch the video')}</a>\n\n"


def send_alert(token: str, chat_id: str, watch_name: str, items: list, language: str = "en", actions: bool = False) -> None:
    """actions: buttons under the message (only when the app reads the bot)."""
    def t(text: str, **values) -> str:
        return tr(language, text, **values)

    blocks = [f"🚨 <b>{t('{name} — taking off right now', name=escape(watch_name))}</b>\n\n"]
    for i, it in enumerate(items, 1):
        facts = []
        if it.views:
            facts.append(f"👁 {_fmt_num(it.views)}")
        if it.growth_day:
            facts.append(f"📈 +{t('{n}/day', n=_fmt_num(round(it.growth_day)))}")
        if it.rising_reason == "growth" and it.acceleration:
            facts.append(t("{n}× faster than before", n=f"{it.acceleration:.1f}"))
        if it.vs_median and it.vs_median >= 1.5:
            facts.append(t("{n}× their usual", n=f"{it.vs_median:.1f}"))
        elif it.follower_ratio and it.follower_ratio >= 0.5:
            facts.append(t("{n}× their followers", n=f"{it.follower_ratio:.1f}"))
        text = _video_line(it, t, f"{i}. " if len(items) > 1 else "") + f"   {' · '.join(facts)}\n" + _link(it, t)
        blocks.append((text, i, it.id) if actions else text)
    _send_chunks(token, chat_id, blocks, language)


def send_failure(token: str, chat_id: str, watch_name: str, platforms: list[str], language: str = "en") -> None:
    names = ", ".join(BADGES.get(p, p).split(" ", 1)[-1] for p in platforms)
    title = tr(language, "{name} — a source has stopped working", name=escape(watch_name))
    text = tr(language, "No video from {platforms} for two runs in a row. Check the keys and the accounts, or the run log.",
              platforms=names)
    send_message(token, chat_id, f"⚠️ <b>{title}</b>\n{text}")


def send_digest(token: str, chat_id: str, watch_name: str, items: list, sounds: list[dict],
                brief: str | None, language: str = "en", actions: bool = False) -> None:
    def t(text: str, **values) -> str:
        return tr(language, text, **values)

    title = t("{name} — today's top {n}", name=escape(watch_name), n=len(items))
    blocks = [f"🔥 <b>{title}</b>\n<i>{t('Ranked by outperformance, not by likes')}</i>\n"
              + (f"<i>{t('Tap the number of a video to keep it or rate it')}</i>\n" if actions else "") + "\n"]
    for i, it in enumerate(items, 1):
        perf = []
        if it.follower_ratio:
            perf.append(t("{n}× their followers", n=f"{it.follower_ratio:g}"))
        if it.vs_median and it.vs_median != 1:
            perf.append(t("{n}× their usual", n=f"{it.vs_median:g}"))
        line = (
            _video_line(it, t, f"{i}. ")
            + (f"   👁 {_fmt_num(it.views)} · ⚡ {t('{n}/day', n=_fmt_num(round(it.views_per_day or 0)))}" if it.views
               else f"   ❤️ {_fmt_num(it.likes)} · 🔖 {_fmt_num(it.saves)}")
            + (f" · 🚀 {' · '.join(perf)}" if perf else "")
            + (f"\n   📈 +{t('{n}/day', n=_fmt_num(round(it.growth_day)))}" if it.growth_day and it.rising_reason == "growth" else "")
            + "\n"
        )
        if it.sound and not it.sound.lower().startswith("original sound"):
            line += f"   🎵 {escape(it.sound[:70])}\n"
        line += _link(it, t)
        blocks.append((line, i, it.id) if actions else line)

    if sounds:
        blocks.append(f"🎧 <b>{t('RECURRING SOUNDS')}</b>\n")
        for s in sounds[:5]:
            stats = t("{creators} creators, {videos} videos, {views} views",
                      creators=s["creators"], videos=s["count"], views=_fmt_num(s["views"]))
            blocks.append(f"• {escape(s['sound'][:70])} — {stats}\n")
        blocks.append("\n")

    _send_chunks(token, chat_id, blocks, language)

    if brief:
        paras = [escape(p) + "\n\n" for p in brief.split("\n\n")]
        _send_chunks(token, chat_id, [f"💡 <b>{t('VIDEO IDEAS')}</b>\n\n"] + paras)
