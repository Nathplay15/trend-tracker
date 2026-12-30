"""Every text of the app exists in every language, with the same variables."""
import json
import re
import unittest
from pathlib import Path

from app.events import FIXED, LUNAR
from app.i18n import LANGUAGES, tr
from app.weekly import FORMAT_NAMES

APP = Path(__file__).resolve().parent.parent / "app"
STRING = r'"((?:[^"\\]|\\.)*)"'


def used_texts() -> set[str]:
    texts = set()
    for path in (APP / "static/js").rglob("*.js"):
        source = path.read_text(encoding="utf-8")
        texts.update(re.findall(r"\bt\(" + STRING, source))
        for pair in re.findall(r"\btn\(" + STRING + ", " + STRING, source):
            texts.update(pair)
    for path in [APP / "auth.py", *(APP / "routes").glob("*.py")]:
        source = path.read_text(encoding="utf-8")
        texts.update(re.findall(r"HTTPException\(\d+, " + STRING, source))
        texts.update(re.findall(r'"message": ' + STRING, source))
    for name, call in (("ai.py", "AIError"), ("chatgpt.py", "ChatGPTError"), ("sources/by_link.py", "ValueError"), ("telegram_bot.py", "tr\\(language, ")):
        pattern = (call if call.startswith("tr") else rf"\b{call}\(") + STRING
        texts.update(re.findall(pattern, (APP / name).read_text(encoding="utf-8")))
    for name in ("telegram_inbox.py", "weekly.py"):
        source = (APP / name).read_text(encoding="utf-8")
        texts.update(b for _, b in re.findall(r"""\btr?\((?:lang, )?(["'])(.*?)\1""", source))
    texts.update({*LUNAR, *FIXED, *FORMAT_NAMES.values()})
    return {json.loads(f'"{t}"') for t in texts}


class Translations(unittest.TestCase):
    def test_catalogs(self):
        texts = used_texts()
        self.assertGreater(len(texts), 300)
        for lang in set(LANGUAGES) - {"en"}:
            catalog = json.loads((APP / f"static/i18n/{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(texts - set(catalog), set(), f"missing in {lang}")
            for text, translated in catalog.items():
                self.assertTrue(translated.strip(), f"{lang}: {text}")
                self.assertEqual(set(re.findall(r"\{\w+\}", text)), set(re.findall(r"\{\w+\}", translated)), f"{lang}: {text}")
                self.assertNotIn('"', translated, f"{lang}: {text}")  # would break HTML attributes

    def test_fallback(self):
        self.assertEqual(tr("fr", "Unknown text {n}", n=3), "Unknown text 3")
        self.assertEqual(tr(None, "Watch"), "Watch")


if __name__ == "__main__":
    unittest.main()
