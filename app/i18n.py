"""Backend translations (Telegram messages), sharing the interface's catalogs.

English is the source language: the English text itself is the key.
"""
import json
import os
from functools import lru_cache

CATALOGS = os.path.join(os.path.dirname(__file__), "static", "i18n")
LANGUAGES = {
    "en": "English",
    "fr": "French",
    "zh": "Simplified Chinese",
    "pt": "Brazilian Portuguese",
    "it": "Italian",
    "es": "Spanish",
}


@lru_cache(maxsize=None)
def _catalog(lang: str) -> dict:
    if lang == "en" or lang not in LANGUAGES:
        return {}
    with open(os.path.join(CATALOGS, f"{lang}.json"), encoding="utf-8") as f:
        return json.load(f)


def tr(lang: str | None, text: str, **values) -> str:
    out = _catalog(lang or "en").get(text, text)
    for k, v in values.items():
        out = out.replace("{" + k + "}", str(v))
    return out
