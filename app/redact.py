"""Removes credentials from messages shown to users or written to the logs."""
import re

_PATTERNS = (
    (re.compile(r"((?:key|token|access_token)=)[^&\s\"'>]+", re.I), r"\1***"),   # ?key=... in URLs
    (re.compile(r"(\bbot)?\d{6,}:[\w-]{20,}"), r"\1***"),                     # Telegram bot token
    (re.compile(r"\b(?:apify_api_|sk-ant-|AIza)[\w-]{8,}"), "***"),              # raw API keys
    (re.compile(r"(Bearer\s+)[\w.-]+", re.I), r"\1***"),
)


def redact(text) -> str:
    out = str(text)
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    return out
