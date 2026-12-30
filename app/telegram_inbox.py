"""Links sent to the Telegram bot: share a video from the phone, it joins the watch.

Who can add videos: the groups of the watches, and in private the members of those groups
(for a channel, only its admins: anyone can subscribe to one).
"""
import threading
from html import escape

import requests

from . import links
from .database import SessionLocal
from .i18n import tr
from .models import AppSettings, Watch
from .redact import redact
from .telegram_bot import _fmt_num

API = "https://api.telegram.org"
MAX_LINKS = 10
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

    def reply(content: str):
        call("sendMessage", chat_id=chat["id"], text=content, parse_mode="HTML", disable_web_page_preview=True,
             reply_parameters={"message_id": message["message_id"], "allow_sending_without_reply": True})

    lang = (sender.get("language_code") or "en")[:2]
    command = text.split("@")[0].split(" ")[0]
    if command in ("/start", "/id", "/help"):
        reply(tr(lang, "Send me the link of a video: I add it to the watch.") + "\n"
              + tr(lang, "ID of this chat: {id}", id=f"<code>{chat['id']}</code>"))
        return
    hidden = [e["url"] for e in (message.get("entities") or message.get("caption_entities") or []) if e.get("url")]
    urls = links.find("\n".join([text, *hidden]))
    if not urls:
        if private:
            reply(tr(lang, "I found no video link. Supported: TikTok, Instagram, YouTube, Douyin, Xiaohongshu, Bilibili."))
        return
    watches = allowed_watches(db, call, chat, sender.get("id") or 0)
    if not watches:
        if private:
            reply(tr(lang, "You are not in the Telegram group of a watch yet. To use this chat, put its ID in the watch: {id}",
                     id=f"<code>{chat['id']}</code>"))
        return
    # With several watches, the message can name the right one
    watch = next((w for w in watches if len(watches) > 1 and w.name.lower() in text.lower()), watches[0])
    lang = watch.language or "en"
    lines = []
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
    reply(f"<b>{escape(watch.name)}</b>\n" + "\n".join(lines))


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
            for update in call("getUpdates", wait=25, timeout=25, offset=offset, allowed_updates=["message"]):
                offset = update["update_id"] + 1  # never read twice, even if it fails
                if "message" in update:
                    with SessionLocal() as db:
                        handle(db, call, update["message"])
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
