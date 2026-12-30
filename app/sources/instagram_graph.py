"""Instagram through Meta's official API (Business Discovery): free, with views and followers.

Reads the public Reels of any professional account (creators and artists have one). It needs
the token of a Facebook user whose Page is linked to an Instagram professional account, with
the permissions instagram_basic, instagram_manage_insights and pages_read_engagement.
https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery
"""
import re

import requests

from .common import from_iso, parse_count

API = "https://graph.facebook.com/v27.0"
FIELDS = ("followers_count,media.limit(25){caption,comments_count,like_count,view_count,media_product_type,"
          "media_type,permalink,thumbnail_url,timestamp}")


def reels(token: str, ig_user_id: str, username: str, name: str, source: str) -> list[dict]:
    if not re.fullmatch(r"[\w.]{1,30}", username):
        raise ValueError(f"invalid Instagram username: {username}")
    r = requests.get(f"{API}/{ig_user_id}", timeout=30, headers={"Authorization": f"Bearer {token}"},
                     params={"fields": f"business_discovery.username({username}){{{FIELDS}}}"})
    data = r.json()
    if "error" in data:
        raise RuntimeError(f"Instagram API: {data['error'].get('message', r.status_code)}")
    account = data.get("business_discovery") or {}
    items = []
    for m in (account.get("media") or {}).get("data", []):
        if m.get("media_product_type") != "REELS" and m.get("media_type") != "VIDEO":
            continue
        caption = m.get("caption") or ""
        items.append({
            "platform": "instagram", "source": source, "title": caption.split("\n")[0][:200] or f"Reel @{username}",
            "caption": caption[:600], "artist": name, "creator_subscribers": parse_count(account.get("followers_count")),
            "likes": parse_count(m.get("like_count")), "views": parse_count(m.get("view_count")),
            "comments": parse_count(m.get("comments_count")), "shares": 0, "saves": 0, "region": "",
            "url": m.get("permalink") or "", "thumbnail": m.get("thumbnail_url") or "", "sound": "",
            "published_at": from_iso(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", m.get("timestamp") or "")),
        })
    return items
