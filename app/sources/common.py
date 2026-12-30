import html
import re
from datetime import datetime, timezone

_TAG_RE = re.compile(r"<[^>]+>")


def parse_count(v) -> int:
    """Converts 1234, "1,234", "1.2万", "3.4w", "1.1亿", "10+" to an integer."""
    if v is None:
        return 0
    if isinstance(v, (int, float)):
        return max(int(v), 0)
    s = str(v).strip().lower().replace(",", "").replace("+", "")
    mult = 1
    for suffix, m in (("亿", 100_000_000), ("万", 10_000), ("w", 10_000), ("k", 1_000), ("m", 1_000_000)):
        if s.endswith(suffix):
            s, mult = s[: -len(suffix)], m
            break
    try:
        return max(int(float(s) * mult), 0)
    except ValueError:
        return 0


def seconds(v) -> int:
    """Converts 15, 15.6, "1:05", "1:02:03" or milliseconds to seconds."""
    try:
        if isinstance(v, str) and ":" in v:
            total = 0
            for part in v.split(":"):
                total = total * 60 + int(part)
            return total
        n = float(v or 0)
        return round(n / 1000 if n >= 10_000 else n)
    except ValueError:
        return 0


def clean_text(s: str) -> str:
    return html.unescape(_TAG_RE.sub("", s or "")).strip()


def from_ts(ts):
    try:
        ts = int(ts)
        if ts > 10**12:  # milliseconds
            ts //= 1000
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except Exception:
        return None


def from_iso(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def https(url: str) -> str:
    if url and url.startswith("//"):
        return "https:" + url
    if url and url.startswith("http://"):
        return "https://" + url[7:]
    return url or ""
