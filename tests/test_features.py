"""AI providers, formats, votes, Apify budget, backups, thumbnails, links, board and results."""
import json
import os
import sqlite3
import stat
import threading
import unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace as Obj
from unittest import mock

from app import ai, backup, formats, scheduler, scraper, taste, thumbs
from app.database import SessionLocal
from app.migrations import migrate
from app.models import AppSettings, TrendItem, Watch
from app.sources import by_link, instagram_graph
from tests.test_api import ApiCase


class FakeAI(BaseHTTPRequestHandler):
    """Speaks like Ollama."""
    answer, seen = "Hello", []

    def do_GET(self):
        self.reply({"data": [{"id": "qwen"}, {"id": "llama"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append((self.path, self.headers.get("Authorization"), body))
        self.reply({"choices": [{"message": {"content": self.answer}}]})

    def reply(self, data):
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_):
        pass


class WithFakeAI:
    @classmethod
    def start_ai(cls):
        cls.fake = HTTPServer(("127.0.0.1", 0), FakeAI)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.ai_url = f"http://127.0.0.1:{cls.fake.server_port}/v1"


def settings(**kw):
    return Obj(**{"ai_provider": "openai", "ai_base_url": "http://x/v1", "ai_model": "m", "ai_api_key": "", "anthropic_api_key": "", **kw})


class AI(WithFakeAI, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start_ai()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()

    def test_local_server(self):
        s = settings(ai_base_url=self.ai_url + "/")
        with mock.patch.object(FakeAI, "answer", "<think>secret thoughts</think>\nThe idea"):
            self.assertEqual(ai.complete(s, "sys", "hi"), "The idea")
        path, auth, body = FakeAI.seen[-1]
        self.assertEqual((path, auth, body["model"]), ("/v1/chat/completions", None, "m"))
        self.assertEqual(ai.models(s), ["llama", "qwen"])

    def test_errors_are_clear(self):
        with self.assertRaisesRegex(ai.AIError, "cannot be reached"):
            ai.complete(settings(ai_base_url="http://127.0.0.1:9/v1", ai_api_key="hidden"), "", "")
        self.assertFalse(ai.ready(settings(ai_model="")))
        self.assertFalse(ai.ready(settings(ai_provider="anthropic")))

    def test_json_inside_prose(self):
        self.assertEqual(ai.parse_json_object('Sure!\n```json\n{"1": "pov"}\n```'), {"1": "pov"})
        self.assertEqual(ai.parse_json_object("no json"), {})


class Formats(unittest.TestCase):
    def test_rules(self):
        cases = {"singing for strangers in the subway": "street", "陌生人可以为我停留一分钟吗": "street", "老外唱中文": "language",
                 "POV: you hear my song": "pov", "i wrote this song about you": "songwriting", "my unreleased song": "teaser",
                 "Never Enough 翻唱": "cover", "hello": ""}
        for text, expected in cases.items():
            self.assertEqual(formats.classify(text), expected, text)

    def test_radar_and_gaps(self):
        now, n = datetime(2026, 1, 30), iter(range(1000))

        def make(name, count, days, region, score):
            return [Obj(id=next(n), format=name, published_at=now - timedelta(days=days), platform="bilibili" if region == "CN" else "tiktok",
                        region=region, score=score) for _ in range(count)]
        videos = (make("street", 12, 2, "CN", 9) + make("cover", 6, 2, "CN", 1) + make("cover", 14, 3, "", 5)
                  + make("cover", 14, 10, "", 5) + make("street", 1, 10, "CN", 9) + make("vlog", 9, 10, "", 5))
        rows = {r["format"]: r for r in formats.radar(videos, now)}
        self.assertEqual((rows["street"]["trend"], rows["vlog"]["trend"]), ("up", "down"))
        gap = formats.gaps(list(rows.values()), 37, 19)
        self.assertEqual((gap[0]["format"], gap[0]["from"], gap[0]["to"]), ("street", "cn", "west"))
        self.assertEqual(formats.gaps(list(rows.values()), 37, 5), [])


class Taste(unittest.TestCase):
    def test_votes_change_the_ranking(self):
        def v(artist, fmt, caption=""):
            return Obj(artist=artist, format=fmt, source="discovery", platform="tiktok", caption=caption)
        opinions = taste.learn([(v("A", "street", "#acoustic #fyp"), 1), (v("B", "cover"), -1), (v("C", "cover"), -1)])
        self.assertGreater(taste.multiplier(v("Z", "street"), opinions), taste.multiplier(v("Z", "cover"), opinions))
        self.assertGreater(taste.multiplier(v("Z", "", "#acoustic"), opinions), taste.multiplier(v("Z", "", "#fyp"), opinions))
        many = taste.learn([(v("A", "street"), 1)] * 50)
        self.assertLessEqual(taste.multiplier(v("A", "street"), many), 1.6)


class ApifyBudget(unittest.TestCase):
    def test_budget_lasts_all_month(self):
        s = Obj(apify_month="", apify_used=0, apify_monthly_limit=900)
        tasks, cursor, seen = list("abcdefgh"), 0, set()
        for day in range(1, 32):
            allowance = scraper.apify_allowance(s, 1, datetime(2026, 1, day))
            todo, size, cursor = scraper.plan_apify(tasks, allowance, 20, cursor)
            self.assertTrue(todo, f"nothing on day {day}")
            s.apify_used += size * len(todo)
            seen.update(todo)
        self.assertLessEqual(s.apify_used, 900)
        self.assertGreater(s.apify_used, 800)
        self.assertEqual(seen, set(tasks))  # every keyword had its turn
        scraper.apify_allowance(s, 1, datetime(2026, 2, 1))
        self.assertEqual(s.apify_used, 0)

    def test_no_limit_and_no_budget(self):
        self.assertIsNone(scraper.apify_allowance(Obj(apify_month="", apify_used=0, apify_monthly_limit=0), 1))
        self.assertEqual(scraper.plan_apify(["a", "b"], None, 20, 5), (["a", "b"], 20, 0))
        self.assertEqual(scraper.plan_apify(["a", "b"], 4, 20, 1)[0], [])


class Files(unittest.TestCase):
    def test_backups(self):
        migrate()
        with mock.patch.object(backup, "KEEP", 2):
            for n in range(4):
                with mock.patch.object(backup, "datetime", mock.Mock(now=lambda n=n: datetime(2026, 1, n + 1), utcfromtimestamp=datetime.utcfromtimestamp)):
                    backup.back_up()
        names = [b["name"] for b in backup.backups()]
        self.assertEqual(names, ["trends-20260104-000000.db", "trends-20260103-000000.db"])
        path = os.path.join(backup.FOLDER, names[0])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(sqlite3.connect(path).execute("SELECT count(*) FROM app_settings").fetchone(), (1,))

    def test_only_platform_image_servers_are_contacted(self):
        good = ["https://p16-sign.tiktokcdn-eu.com/a.jpg", "https://scontent.cdninstagram.com/x"]
        bad = ["http://p16.tiktokcdn.com/a", "https://tiktokcdn.com.evil.org/a", "https://169.254.169.254/latest", "https://127.0.0.1/a",
               "https://eviltiktokcdn.com/a", "https://p16.tiktokcdn.com:8000/a", "file:///etc/passwd", "", None]
        self.assertTrue(all(map(thumbs.allowed, good)))
        self.assertFalse(any(map(thumbs.allowed, bad)))

    def test_links(self):
        self.assertEqual(by_link.platform_of("https://www.tiktok.com/@a/video/1"), "tiktok")
        for bad in ("http://tiktok.com/x", "https://tiktok.com.evil.org/x", "https://127.0.0.1/x", "file:///etc/passwd", "x"):
            self.assertEqual(by_link.platform_of(bad), "", bad)
        self.assertEqual(by_link.canonical("youtube", "https://youtu.be/abcdefghijk?t=3"), "https://www.youtube.com/shorts/abcdefghijk")


class Instagram(unittest.TestCase):
    def test_official_api(self):
        answer = {"business_discovery": {"followers_count": 1000, "media": {"data": [
            {"media_product_type": "REELS", "caption": "My song\n#x", "like_count": 5, "comments_count": 1, "view_count": 900,
             "permalink": "https://www.instagram.com/reel/A/", "timestamp": "2026-01-01T10:00:00+0000"},
            {"media_product_type": "FEED", "media_type": "IMAGE", "permalink": "https://www.instagram.com/p/B/"}]}}}
        with mock.patch("requests.get", return_value=Obj(json=lambda: answer, status_code=200)) as get:
            items = instagram_graph.reels("tok", "42", "artist", "Artist", "watch")
        self.assertNotIn("tok", str(get.call_args.args) + str(get.call_args.kwargs["params"]))  # never in the URL
        self.assertEqual([(i["title"], i["views"], i["creator_subscribers"]) for i in items], [("My song", 900, 1000)])
        self.assertEqual(items[0]["published_at"].hour, 10)
        with self.assertRaises(ValueError):
            instagram_graph.reels("tok", "42", "a){id}", "A", "watch")


class SourceFailure(unittest.TestCase):
    def test_warns_once_on_the_second_empty_run(self):
        w = Obj(source_health="{}", telegram_chat_id="1", name="W", language="en")
        sent, s = [], Obj(telegram_bot_token="t")
        with mock.patch.object(scheduler, "send_failure", lambda *a: sent.append(a[3])):
            for raw in ([], [], [], [{"platform": "tiktok", "source": "watch"}], []):
                scheduler._watch_sources(w, s, {"tiktok"}, raw, lambda _: None)
        self.assertEqual(sent, [["tiktok"]])


class Board(WithFakeAI, ApiCase):
    """New screens, through the API."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.start_ai()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()
        super().tearDownClass()

    def videos(self, watch, **kw):
        with SessionLocal() as db:
            rows = [TrendItem(watch_id=watch, platform="tiktok", source=kw.get("source", "discovery"), title=f"V{n}", artist=f"A{n}", caption="",
                              format="cover", url=f"https://www.tiktok.com/@a{n}/video/{watch}{n}{kw.get('source', '')}", views=1000 * (n + 1), score=10 - n,
                              published_at=datetime.utcnow() - timedelta(days=n)) for n in range(3)]
            db.add_all(rows)
            db.commit()
            return [r.id for r in rows]

    def test_votes(self):
        w = self.new_watch()["id"]
        ids = self.videos(w)

        def listed(token):
            return [v["id"] for v in self.call("GET", f"/api/videos?watch_id={w}", token).json()["items"]]
        self.assertEqual(listed(self.admin), ids)
        self.assertEqual(self.call("POST", f"/api/videos/{ids[0]}/vote", self.tokens["viewer"], json={"value": -1}).status_code, 200)
        self.assertEqual(listed(self.tokens["viewer"]), ids[1:])  # hidden for them only
        self.assertIn(ids[0], listed(self.admin))
        self.assertEqual(self.call("POST", f"/api/videos/{ids[0]}/vote", self.admin, json={"value": 5}).status_code, 422)
        self.call("POST", f"/api/videos/{ids[0]}/vote", self.tokens["viewer"], json={"value": 0})
        self.assertEqual(listed(self.tokens["viewer"]), ids)

    def test_from_idea_to_result(self):
        w = self.new_watch(own={"tiktok": "@ours"})["id"]
        video, own = self.videos(w)[0], self.videos(w, source="own")
        self.assertEqual(self.call("GET", f"/api/videos?watch_id={w}", self.admin).json()["total"], 3)  # own videos stay apart
        self.assertEqual(self.call("POST", "/api/ideas", self.tokens["viewer"], json={"video_id": video}).status_code, 403)
        idea = self.call("POST", "/api/ideas", self.tokens["editor"], json={"video_id": video}).json()
        self.assertEqual(self.call("POST", "/api/ideas", self.admin, json={"video_id": video}).json()["id"], idea["id"])  # no duplicate

        self.call("PATCH", "/api/settings", self.admin, json={"ai_provider": "openai", "ai_base_url": self.ai_url, "ai_model": "m", "ai_api_key": "k-123"})
        self.assertNotIn("k-123", self.call("GET", "/api/settings", self.admin).text)
        self.assertEqual(self.call("GET", "/api/settings/ai-models", self.admin).json(), ["llama", "qwen"])
        self.assertEqual(self.call("GET", "/api/settings/ai-models", self.tokens["editor"]).status_code, 403)
        with mock.patch.object(FakeAI, "answer", "🎯 CONCEPT"):
            self.assertEqual(self.call("POST", f"/api/ideas/{idea['id']}/plan", self.tokens["editor"]).json()["plan"], "🎯 CONCEPT")

        url = self.call("GET", f"/api/videos?watch_id={w}&source=own", self.admin).json()["items"][0]["url"]
        for bad in ("javascript:alert(1)", "ftp://x/y"):
            self.assertEqual(self.call("PATCH", f"/api/ideas/{idea['id']}", self.admin, json={"result_url": bad}).status_code, 400)
        r = self.call("PATCH", f"/api/ideas/{idea['id']}", self.admin, json={"status": "published", "result_url": url + "?lang=fr"}).json()
        self.assertEqual((r["status"], r["result_url"]), ("published", url))
        results = self.call("GET", f"/api/watches/{w}/results", self.admin).json()
        self.assertEqual((results["inspired"]["count"], results["others"]["count"], len(own)), (1, 2, 3))
        self.assertEqual(self.call("DELETE", f"/api/watches/{w}", self.admin).status_code, 200)
        self.assertEqual(self.call("GET", f"/api/ideas?watch_id={w}", self.admin).json(), [])
        self.call("PATCH", "/api/settings", self.admin, json={"ai_provider": "anthropic", "ai_base_url": "", "ai_model": "", "ai_api_key": ""})

    def test_radar_and_new_watch(self):
        w = self.new_watch()
        self.assertIn("karaoke", w["blacklist_words"])  # a new watch filters compilations too
        self.assertEqual(self.call("GET", "/api/watches/defaults", self.admin).json()["blacklist_words"], w["blacklist_words"])
        self.videos(w["id"])
        r = self.call("GET", f"/api/watches/{w['id']}/radar", self.admin).json()
        self.assertEqual([f["format"] for f in r["formats"]], ["cover"])
        self.assertEqual(self.call("GET", f"/api/videos?watch_id={w['id']}&video_format=cover", self.admin).json()["total"], 3)

    def test_link_from_elsewhere_is_refused(self):
        w = self.new_watch()["id"]
        for url in ("https://evil.org/x", "http://127.0.0.1:8000/api/settings", "https://tiktok.com.evil.org/@a/video/1"):
            self.assertEqual(self.call("POST", "/api/videos/link", self.admin, json={"watch_id": w, "url": url}).status_code, 400, url)
        self.assertEqual(self.call("POST", "/api/videos/link", self.tokens["viewer"], json={"watch_id": w, "url": "x"}).status_code, 403)

    def test_known_creators_are_followed(self):
        w = self.new_watch(artists=[{"name": "A1", "tiktok": "a1"}])["id"]
        ids = self.videos(w)
        self.call("POST", f"/api/videos/{ids[2]}/vote", self.admin, json={"value": -1})
        with SessionLocal() as db:
            self.assertEqual([c["tiktok"] for c in scraper.known_creators(db.get(Watch, w), db)], ["a0"])


if __name__ == "__main__":
    unittest.main()
