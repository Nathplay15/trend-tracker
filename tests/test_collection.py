"""Filters, score, recap selection, alerts and upgrade of older databases."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from app import scheduler, telegram_bot
from app.database import SessionLocal
from app.migrations import migrate
from app.models import AppSettings, TrendItem, Watch
from app.scoring import compute_score, trending_sounds
from app.scraper import filter_and_score, pick_digest
from app.sources.common import parse_count

WATCH = SimpleNamespace(excluded_artists="mega star", blacklist_words="karaoke", max_age_days=14, min_followers=1000,
                        max_followers=100_000, self_promo_only=True)


def video(n, **kw):
    return {"platform": "tiktok", "source": "discovery", "url": f"https://example.com/{n}", "title": "i wrote this song",
            "caption": "", "artist": f"Artist {n}", "creator_subscribers": 5000, "views": 50_000, "likes": 5000,
            "comments": 100, "shares": 50, "saves": 0, "sound": "", "thumbnail": "",
            "published_at": datetime.now(timezone.utc) - timedelta(days=2), **kw}


class Filters(unittest.TestCase):
    def kept(self, **kw):
        return len(filter_and_score([video(1, **kw)], WATCH, lambda _: None)) == 1

    def test_discovery_rules(self):
        self.assertTrue(self.kept())
        self.assertFalse(self.kept(title="i wrote this song karaoke"))
        self.assertFalse(self.kept(artist="Mega Star"))
        self.assertFalse(self.kept(title="top songs of the year"))
        self.assertFalse(self.kept(creator_subscribers=10))
        self.assertFalse(self.kept(creator_subscribers=5_000_000))
        self.assertFalse(self.kept(views=100))
        self.assertFalse(self.kept(published_at=datetime.now(timezone.utc) - timedelta(days=30)))
        self.assertFalse(self.kept(url="javascript:alert(1)"))

    def test_followed_artists_skip_discovery_rules(self):
        self.assertTrue(self.kept(source="watch", title="tour vlog", creator_subscribers=5_000_000, views=100))

    def test_artist_video_wins_over_song_search(self):
        out = filter_and_score([video(1, source="watch"), video(1, source="song")], WATCH, lambda _: None)
        self.assertEqual([v["source"] for v in out], ["watch"])


class Score(unittest.TestCase):
    def test_small_creator_exploding_beats_big_channel(self):
        small, big = video(1, creator_subscribers=2000, views=200_000), video(2, creator_subscribers=5_000_000, views=300_000)
        compute_score(small), compute_score(big)
        self.assertGreater(small["score"], big["score"])

    def test_hidden_views_are_estimated(self):
        v = video(1, views=0, likes=1000, comments=0, shares=0)
        compute_score(v)
        self.assertAlmostEqual(v["views_per_day"], 10_000, delta=50)

    def test_counts(self):
        cases = {"1.2万": 12_000, "3.4w": 34_000, "1.1亿": 110_000_000, "10+": 10, "1,234": 1234, None: 0, "n/a": 0}
        for text, expected in cases.items():
            self.assertEqual(parse_count(text), expected, text)

    def test_sound_needs_two_creators(self):
        a = [video(1, sound="Hit"), video(2, sound="Hit"), video(3, sound="Own"), video(4, sound="original sound")]
        self.assertEqual([s["sound"] for s in trending_sounds(a)], ["Hit"])

    def test_recap_has_one_video_per_creator(self):
        items = [video(n, artist="Same", score=9 - n) for n in range(3)] + [video(9, artist="Other", score=1)]
        self.assertEqual([v["artist"] for v in pick_digest(items, 10)], ["Same", "Other"])


class Alerts(unittest.TestCase):
    def test_one_alert_per_video(self):
        migrate()
        with SessionLocal() as db:
            db.get(AppSettings, 1).telegram_bot_token = "token"
            w = Watch(name="Alerts <b>", telegram_chat_id="1", language="fr")
            db.add(w)
            db.commit()
            watch_id = w.id
        hot = video(1, source="watch", platform="tiktok", artist="A", views=90_000,
                    published_at=datetime.now(timezone.utc) - timedelta(hours=10))
        usual = [video(n, source="watch", artist="A", views=5_000) for n in range(2, 6)]
        sent = []
        with mock.patch.object(scheduler, "collect_light", lambda *_: ([dict(hot), *map(dict, usual)], {})), \
                mock.patch.object(telegram_bot, "send_message", lambda _t, _c, text, **_: sent.append(text)):
            self.assertEqual(scheduler.check_watch(watch_id), {"status": "ok", "checked": 5, "rising": 1})
            scheduler.check_watch(watch_id)
        self.assertEqual(len(sent), 1)
        self.assertIn("Alerts &lt;b&gt; — ça décolle maintenant", sent[0])
        with SessionLocal() as db:
            self.assertEqual(db.query(TrendItem).filter(TrendItem.watch_id == watch_id, TrendItem.alerted_at.isnot(None)).count(), 1)
            db.get(AppSettings, 1).telegram_bot_token = ""
            db.commit()


class Upgrade(unittest.TestCase):
    def test_first_version_database(self):
        folder = tempfile.mkdtemp()
        db = sqlite3.connect(f"{folder}/trends.db")
        db.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR, hashed_password VARCHAR, is_admin BOOLEAN);
            INSERT INTO users VALUES (1, 'admin', 'x', 1);
            CREATE TABLE config_settings (id INTEGER PRIMARY KEY, regions VARCHAR, search_queries TEXT, excluded_artists TEXT,
                included_artists TEXT, min_followers INTEGER, max_followers INTEGER, scheduled_hour INTEGER,
                scheduled_minute INTEGER, telegram_bot_token VARCHAR, telegram_chat_id VARCHAR, youtube_api_key VARCHAR);
            INSERT INTO config_settings VALUES (1, 'US', 'q', '', 'Some Artist, JVKE', 10, 20, 7, 30, 'bot', 'chat', 'key');
            CREATE TABLE trend_items (id INTEGER PRIMARY KEY, platform VARCHAR, title VARCHAR, artist VARCHAR,
                creator_subscribers INTEGER, likes INTEGER, views INTEGER, region VARCHAR, url VARCHAR, scraped_at DATETIME);
            INSERT INTO trend_items VALUES (1,'tiktok','t','a',0,1,2,'','https://e.com/1','2026-01-01 00:00:00.000000'),
                                           (2,'tiktok','t','a',0,1,3,'','https://e.com/1','2026-01-02 00:00:00.000000');
        """)
        db.commit()
        for _ in range(2):  # a second start must change nothing
            r = subprocess.run([sys.executable, "-c", "from app.migrations import migrate; migrate()"],
                               env={**os.environ, "DATA_DIR": folder}, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(db.execute("SELECT role, hashed_password FROM users").fetchall(), [("admin", "x")])
        self.assertEqual(db.execute("SELECT youtube_api_key, telegram_bot_token FROM app_settings").fetchall(), [("key", "bot")])
        self.assertEqual(db.execute("SELECT scheduled_hour, telegram_chat_id, language, alerts_enabled FROM watches").fetchall(),
                         [(7, "chat", "fr", 1)])
        self.assertEqual(db.execute("SELECT views, watch_id FROM trend_items").fetchall(), [(3, 1)])


if __name__ == "__main__":
    unittest.main()
