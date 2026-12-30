"""Messages sent to the Telegram bot: a video link joins the watch, a question gets an answer from the AI,
and the buttons under the videos put them on the board or rate them.

Who can use it: the groups of the watches, and in private the members of those groups
(for a channel, only its admins: anyone can subscribe to one).
"""
import re
import threading
from html import escape

import requests

from . import ai, analysis, assistant, board, links, taste
from .database import SessionLocal
from .i18n import tr
from .models import AppSettings, TrendItem, VideoAnalysis, VideoFeedback, Watch
from .redact import redact
from .telegram_bot import BADGES, _fmt_num, buttons

API = "https://api.telegram.org"
MAX_LINKS = 10
PART = 3000  # Telegram: 4096 characters per message, links included
_stop = threading.Event()


class TelegramError(RuntimeError):
    def __init__(self, code: int, text: str):
        super().__init__(f"Telegram {code}: {text}")
        self.code = code


def caller(token: str):
    def call(method: str, wait: int = 0, **params):
        data = requests.post(f"{API}/bot{token}/{method}", json=params, timeout=wait + 20).json()
        if not data.get("ok"):
            raise TelegramError(data.get("error_code") or 0, data.get("description") or "")
        return data["result"]
    call.bot_id = int(token.split(":")[0]) if token.split(":")[0].isdigit() else 0
    return call


def _belongs(call, chat_id: str, user_id: int) -> bool:
    try:
        status = call("getChatMember", chat_id=chat_id, user_id=user_id)["status"]
        if status in ("creator", "administrator"):
            return True
        return status == "member" and call("getChat", chat_id=chat_id)["type"] != "channel"
    except TelegramError:
        return False


def allowed_watches(db, call, chat: dict, user_id: int) -> list[Watch]:
    watches = [w for w in db.query(Watch).order_by(Watch.id) if (w.telegram_chat_id or "").strip()]
    direct = [w for w in watches if w.telegram_chat_id.strip() == str(chat["id"])]
    if direct or chat["type"] != "private":
        return direct
    member = {c: _belongs(call, c, user_id) for c in {w.telegram_chat_id.strip() for w in watches}}
    return [w for w in watches if member[w.telegram_chat_id.strip()]]


def handle(db, call, message: dict) -> None:
    chat, text = message["chat"], message.get("text") or message.get("caption") or ""
    private = chat["type"] == "private"
    sender = message.get("from") or {}

    def reply(content: str, **extra):
        call("sendMessage", chat_id=chat["id"], text=content, parse_mode="HTML", disable_web_page_preview=True,
             reply_parameters={"message_id": message["message_id"], "allow_sending_without_reply": True}, **extra)

    lang = (sender.get("language_code") or "en")[:2]
    command = re.split(r"[@\s]", text, maxsplit=1)[0]
    if command in ("/start", "/id", "/help") or re.fullmatch(r"/ask(@\w+)?", text.strip()):
        reply(tr(lang, "Send me the link of a video: I add it to the watch.") + "\n"
              + tr(lang, "ID of this chat: {id}", id=f"<code>{chat['id']}</code>") + "\n"
              + tr(lang, "You can also ask me a question about the trends. In a group, start with /ask or reply to one of my messages."))
        return
    hidden = [e["url"] for e in (message.get("entities") or message.get("caption_entities") or []) if e.get("url")]
    urls = links.find("\n".join([text, *hidden]))
    question, quoted = _question(call, message, text, private)
    s = db.get(AppSettings, 1)
    if question and not urls and ((s.questions_per_day and ai.ready(s)) or command == "/ask"):
        _answer(db, call, s, message, question, quoted, lang)
        return
    if not urls:
        if private:
            reply(tr(lang, "I found no video link. Supported: TikTok, Instagram, YouTube, Douyin, Xiaohongshu, Bilibili."))
        return
    watches = allowed_watches(db, call, chat, sender.get("id") or 0)
    if not watches:
        if private:
            reply(_stranger(lang, chat))
        return
    # With several watches, the message can name the right one
    watch = next((w for w in watches if len(watches) > 1 and w.name.lower() in text.lower()), watches[0])
    lang = watch.language or "en"
    lines, video = [], None
    for url in urls[:MAX_LINKS]:
        try:
            video, new = links.add(db, watch, url, text if len(urls) == 1 else "")
            title = escape((video.title or video.url)[:80])
            views = f" · 👁 {_fmt_num(video.views)}" if video.views else ""
            lines.append(f"✅ {title}{views}" if new else f"☑️ {title} — {tr(lang, 'already there')}")
        except Exception as e:
            db.rollback()
            print(f"[telegram] link not added: {redact(e)[:200]}", flush=True)
            lines.append(f"⚠️ {tr(lang, 'This video could not be read. Check the link.')}")
    reply(f"<b>{escape(watch.name)}</b>\n" + "\n".join(lines),
          **({"reply_markup": buttons([(1, video.id)], lang)} if video and len(urls) == 1 else {}))
    # "Why does it work? <link>"
    asked = links.without(question)
    if video and len(urls) == 1 and re.search(r"[?？]\s*$", asked) and s.questions_per_day and ai.ready(s):
        _answer(db, call, s, message, asked, quoted, lang, watch, video)


def _stranger(lang: str, chat: dict) -> str:
    return tr(lang, "You are not in the Telegram group of a watch yet. To use this chat, put its ID in the watch: {id}",
              id=f"<code>{chat['id']}</code>")


def _question(call, message: dict, text: str, private: bool) -> tuple[str, str]:
    """The question, and the bot's message it replies to. In groups: only /ask and replies to the bot."""
    replied = message.get("reply_to_message") or {}
    to_bot = bool((replied.get("from") or {}).get("id")) and replied["from"]["id"] == getattr(call, "bot_id", 0)
    command = re.match(r"/ask(@\w+)?(\s+|$)", text)
    if command:
        text = text[command.end():]
    elif text.startswith("/") or not (private or to_bot):
        return "", ""
    return text.strip(), (replied.get("text") or replied.get("caption") or "") if to_bot or command else ""


def _answer(db, call, s: AppSettings, message: dict, question: str, quoted: str, lang: str,
            watch: Watch | None = None, video: TrendItem | None = None) -> None:
    chat, user = message["chat"], (message.get("from") or {}).get("id") or 0

    def reply(content: str, first: bool = True, **extra):
        call("sendMessage", chat_id=chat["id"], text=content, parse_mode="HTML", disable_web_page_preview=True,
             **({"reply_parameters": {"message_id": message["message_id"], "allow_sending_without_reply": True}} if first else {}), **extra)

    watches = [watch] if watch else allowed_watches(db, call, chat, user)
    if not watches:
        if chat["type"] == "private":
            reply(_stranger(lang, chat))
        return
    talk = assistant.recall((chat["id"], user))
    if not watch:
        # Named in the question, or the one of the conversation, or the first one
        watch = next((w for w in watches if len(watches) > 1 and w.name.lower() in question.lower()), None) \
            or next((w for w in watches if w.id == talk["watch"]), watches[0])
    if not ai.ready(s):
        return reply(tr(lang, "No AI is configured"))
    if not ai.may_use(s, None):
        return reply(tr(lang, "A ChatGPT plan only serves its owner, and I cannot check who writes here. Choose another AI in the settings to ask questions."))
    if not assistant.allowed_today(db, s):
        return reply(tr(lang, "The limit of questions for today is reached ({n}). It can be changed in the settings.", n=s.questions_per_day or 0))
    try:
        call("sendChatAction", chat_id=chat["id"], action="typing")
        if video and not db.query(VideoAnalysis.id).filter(VideoAnalysis.video_id == video.id).first():
            analysis.analyse(db, s, video, watch.language or "en")
        text, cited = assistant.answer(db, s, watch, question, talk["turns"] if talk["watch"] == watch.id else (), quoted, video)
    except Exception as e:
        db.rollback()
        print(f"[telegram] question not answered: {redact(e)[:300]}", flush=True)
        reason = f"\n{escape(redact(tr(lang, str(e))), quote=False)}" if isinstance(e, ai.AIError) else ""
        return reply(tr(lang, "I could not answer. Try again later.") + reason)
    assistant.remember((chat["id"], user), watch.id, question, text)
    parts = _parts(text)
    if cited:
        parts[-1] += "\n\n" + "\n".join(
            f"[{n}] {BADGES.get(v.platform, '🎵')} · <a href=\"{escape(v.url, quote=True)}\">{escape((v.artist or v.title or '')[:40])}</a>"
            for n, v in sorted(cited.items())[:12])
    if len(watches) > 1:
        parts[0] = f"<b>{escape(watch.name)}</b>\n{parts[0]}"
    for i, part in enumerate(parts):
        videos = [(n, v.id) for n, v in sorted(cited.items())[:12]] if i == len(parts) - 1 else []
        reply(part, first=i == 0, **({"reply_markup": buttons(videos, watch.language or "en")} if videos else {}))


def handle_button(db, call, query: dict) -> None:
    """A button under a video: s = choose this video, b = board, u = 👍, d = 👎."""
    message, user = query.get("message") or {}, query["from"]["id"]
    chat = message.get("chat") or {}
    asked = re.fullmatch(r"([sbud]):(\d{1,12})", query.get("data") or "")
    video = db.get(TrendItem, int(asked[2])) if asked else None
    watch = db.get(Watch, video.watch_id) if video else None
    lang = (query["from"].get("language_code") or (watch.language if watch else "") or "en")[:2]

    def pressed() -> str:
        if not watch:
            return tr(lang, "This video is no longer in Trend Tracker")
        own_chat = (watch.telegram_chat_id or "").strip()
        inside = str(chat.get("id")) == own_chat and chat.get("type") != "channel"
        if not own_chat or not (inside or _belongs(call, own_chat, user)):
            return tr(lang, "Only the members of the watch's Telegram group can do this")
        if asked[1] == "s":
            shown = [b for row in (message.get("reply_markup") or {}).get("inline_keyboard", []) for b in row
                     if re.fullmatch(r"s:\d+", b.get("callback_data") or "")]
            opened = any(b["callback_data"] == asked[0] and not b["text"].isdigit() for b in shown)
            videos = [(int(re.sub(r"\D", "", b["text"]) or 0), int(b["callback_data"][2:])) for b in shown]
            if videos:
                call("editMessageReplyMarkup", chat_id=chat["id"], message_id=message["message_id"],
                     reply_markup=buttons(videos, watch.language or "en", 0 if opened else video.id))
            return ""
        if asked[1] == "b":
            _, new = board.add_video(db, video)
            return "📌 " + (tr(lang, "Added to the production board") if new else tr(lang, "Already on the production board"))
        value, who = 1 if asked[1] == "u" else -1, str(user)
        before = db.query(VideoFeedback.value).filter(VideoFeedback.telegram_user == who, VideoFeedback.video_id == video.id).scalar()
        taste.vote(db, video, 0 if before == value else value, telegram_user=who)
        if before == value:
            return tr(lang, "Vote removed")
        return ("👍 " + tr(lang, "Noted: similar videos will rank higher")) if value > 0 else ("👎 " + tr(lang, "Noted: similar videos will rank lower"))

    try:
        text = pressed()
    except Exception as e:
        db.rollback()
        print(f"[telegram] button: {redact(e)[:200]}", flush=True)
        text = tr(lang, "This did not work. Try again.")
    try:
        call("answerCallbackQuery", callback_query_id=query["id"], text=text[:190])
    except TelegramError as e:  # pressed too long ago: the action is done anyway
        print(f"[telegram] {redact(e)[:200]}", flush=True)


def _parts(text: str) -> list[str]:
    """Cut between two lines, so that each message is accepted. The last one keeps room for the links."""
    parts = [""]
    for line in text.splitlines():
        for piece in [line[i:i + 1000] for i in range(0, len(line), 1000)] or [""]:
            if len(parts[-1]) + len(piece) > PART:
                parts.append("")
            parts[-1] += piece + "\n"
    return [escape(p.strip(), quote=False) for p in parts if p.strip()]


def _settings():
    with SessionLocal() as db:
        s = db.get(AppSettings, 1)
        return (s.telegram_bot_token or "").strip() if s and s.telegram_inbox else ""


def _listen():
    token, offset = "", 0
    while not _stop.is_set():
        try:
            current = _settings()
            if current != token:
                token, offset = current, 0
            if not token:
                _stop.wait(20)
                continue
            call = caller(token)
            for update in call("getUpdates", wait=25, timeout=25, offset=offset, allowed_updates=["message", "callback_query"]):
                offset = update["update_id"] + 1  # never read twice, even if it fails
                if "message" in update:
                    with SessionLocal() as db:
                        handle(db, call, update["message"])
                elif "callback_query" in update:
                    with SessionLocal() as db:
                        handle_button(db, call, update["callback_query"])
        except TelegramError as e:
            # 409: another program already reads this bot; 401: wrong token
            print(f"[telegram] {redact(e)}", flush=True)
            _stop.wait(300 if e.code in (401, 404, 409) else 30)
        except Exception as e:
            print(f"[telegram] {redact(e)[:300]}", flush=True)
            _stop.wait(30)


def start():
    _stop.clear()
    threading.Thread(target=_listen, daemon=True, name="telegram-inbox").start()


def stop():
    _stop.set()
