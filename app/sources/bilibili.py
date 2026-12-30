"""Bilibili (B站) through its public search API: free, no account needed."""
import time

import requests

from .common import clean_text, from_ts, https, parse_count, seconds

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
SEARCH = "https://api.bilibili.com/x/web-interface/search/type"
VIEW = "https://api.bilibili.com/x/web-interface/view"
REPLIES = "https://api.bilibili.com/x/v2/reply"


class BilibiliSource:
    def __init__(self, log):
        self.log = log
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Referer": "https://www.bilibili.com/"})
        self.s.get("https://www.bilibili.com/", timeout=15)  # buvid3 cookie required

    def _search(self, keyword: str, order: str, max_age_days: int | None, pages: int = 1) -> list[dict]:
        out = []
        for page in range(1, pages + 1):
            params = {"search_type": "video", "keyword": keyword, "order": order, "page": page}
            if max_age_days:
                now = int(time.time())
                params.update(pubtime_begin_s=now - max_age_days * 86400, pubtime_end_s=now)
            r = self.s.get(SEARCH, params=params, timeout=20)
            data = r.json()
            if data.get("code") != 0:
                raise RuntimeError(f"Bilibili code {data.get('code')}: {data.get('message')}")
            out += (data.get("data") or {}).get("result") or []
            time.sleep(0.8)  # the API cuts us off (-412) when called too fast
        return out

    @staticmethod
    def _to_item(v: dict, source: str, artist: str | None = None) -> dict:
        title = clean_text(v.get("title"))
        return {
            "platform": "bilibili",
            "source": source,
            "title": title[:200],
            "caption": clean_text(v.get("description"))[:600],
            "artist": artist or v.get("author") or "",
            "creator_subscribers": 0,
            "likes": parse_count(v.get("like")),
            "views": parse_count(v.get("play")),
            "comments": parse_count(v.get("review")),
            "shares": 0,
            "saves": parse_count(v.get("favorites")),
            "region": "CN",
            "url": f"https://www.bilibili.com/video/{v.get('bvid')}",
            "thumbnail": https(v.get("pic")),
            "sound": "",
            "published_at": from_ts(v.get("pubdate")),
            "duration": seconds(v.get("duration")),
        }

    def artist_uploads(self, name: str, account: str) -> list[dict]:
        """Videos posted by the artist's Bilibili account (uploader name or numeric UID)."""
        acc = account.strip()
        results = self._search(acc, "pubdate", None)
        mine = [v for v in results if (acc.isdigit() and str(v.get("mid")) == acc)
                or v.get("author", "").lower() == acc.lower()]
        return [self._to_item(v, "watch", name) for v in mine]

    def keyword(self, keyword: str, source: str, max_age_days: int) -> list[dict]:
        """Most viewed recent videos for a keyword (an artist's song or a theme)."""
        results = self._search(keyword, "click", max_age_days)
        return [self._to_item(v, source) for v in results if v.get("bvid")]

    def comments(self, url: str) -> list[str]:
        """The first comments (without an account, Bilibili only shows about three)."""
        data = self.s.get(VIEW, params={"bvid": url.rsplit("/", 1)[-1]}, timeout=20).json().get("data") or {}
        if not data.get("aid"):
            return []
        r = self.s.get(REPLIES, params={"type": 1, "oid": data["aid"], "sort": 2, "ps": 20}, timeout=20).json()
        return [c["content"]["message"] for c in (r.get("data") or {}).get("replies") or []]

    def stats(self, urls: list[str]) -> dict[str, dict]:
        """Fresh numbers for known videos."""
        out = {}
        for url in urls:
            data = self.s.get(VIEW, params={"bvid": url.rsplit("/", 1)[-1]}, timeout=20).json()
            if data.get("code") == -412:
                self.log(f"Bilibili: rate limited after {len(out)} videos")
                break
            st = (data.get("data") or {}).get("stat")
            if st:
                out[url] = {"views": parse_count(st.get("view")), "likes": parse_count(st.get("like")),
                            "comments": parse_count(st.get("reply")), "shares": parse_count(st.get("share")),
                            "saves": parse_count(st.get("favorite"))}
            time.sleep(0.4)
        return out
