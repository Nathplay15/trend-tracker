"""Minimal Apify client (hosted TikTok / Instagram scrapers, pay as you go).

Instagram blocks scraping without an account (instaloader and yt-dlp fail), and scraping
with your own account risks a ban. Apify handles that for you. Free account:
https://console.apify.com -> Settings -> API & Integrations -> Personal API token.
"""
import requests

API = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"


def run_actor(token: str, actor: str, payload: dict, timeout_s: int = 280) -> list[dict]:
    r = requests.post(
        API.format(actor=actor),
        params={"timeout": timeout_s},
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
        timeout=timeout_s + 30,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Apify {actor} HTTP {r.status_code}: {r.text[:300]}")
    data = r.json()
    return [d for d in data if isinstance(d, dict) and not d.get("error")]
