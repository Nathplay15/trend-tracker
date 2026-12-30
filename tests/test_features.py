"""AI providers, formats, votes, Apify budget, backups, thumbnails, links, board and results."""
import json
import os
import sqlite3
import stat
import threading
import unittest
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace as Obj
from unittest import mock

from app import ai, ai_brief, analysis, assistant, backup, charts, events, formats, links, results, scheduler, scraper, taste, telegram_bot, telegram_inbox, thumbs, timing, usage, weekly
from app.database import SessionLocal
from app.migrations import migrate
from app.models import AIUsage, AppSettings, ChartEntry, FollowerCount, Idea, TrendItem, VideoFeedback, Watch
from app.sources import by_link, instagram_graph
import requests

from tests.test_api import ApiCase


class FakeAI(BaseHTTPRequestHandler):
    """Speaks like Ollama."""
    answer, seen, fails = "Hello", [], {}

    def do_GET(self):
        self.reply({"data": [{"id": "qwen"}, {"id": "llama"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append((self.path, self.headers.get("Authorization"), body))
        if status := self.fails.get(body["model"]):
            return self.reply({"error": {"message": "busy"}}, status)
        self.reply({"choices": [{"message": {"content": self.answer}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1500}})

    def reply(self, data, status=200):
        raw = json.dumps(data).encode()
        self.send_response(status)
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

    def test_only_text_models(self):
        names = ["models/antigravity-preview-05-2026", "models/gemini-3.8-flash", "models/gemini-2.5-flash-image", "models/gemini-embedding-2",
                 "models/gemini-3.8-flash-preview-tts", "models/imagen-4", "models/gemini-3.8-live", "olive:7b", "llava:13b"]
        with mock.patch.object(ai, "_request", return_value=mock.Mock(json=lambda: {"data": [{"id": n} for n in names]})):
            self.assertEqual(ai.models(settings()), ["gemini-3.8-flash", "llava:13b", "olive:7b"])

    def test_busy_server(self):
        busy, fine = mock.Mock(status_code=503, text="high demand"), mock.Mock(status_code=200, json=lambda: {"data": [{"id": "m"}]})
        limit = mock.Mock(status_code=429, text="quota")
        for answers, message, waits in (([busy, fine], None, 1), ([busy] * 3, "overloaded", 2), ([limit], "usage limit", 0)):
            with mock.patch.object(ai.requests, "request", side_effect=answers), mock.patch.object(ai.time, "sleep") as sleep:
                if message:
                    with self.assertRaisesRegex(ai.AIError, message):
                        ai.models(settings())
                else:
                    self.assertEqual(ai.models(settings()), ["m"])
                self.assertEqual(sleep.call_count, waits)

    def test_error_messages(self):
        def reply(status, data):
            r = requests.Response()
            r.status_code, r._content = status, json.dumps(data).encode()
            return r
        google = [{"error": {"code": 400, "message": "Please pass a valid API key", "status": "INVALID_ARGUMENT"}}]
        for answer, message in ((reply(400, google), "key is not valid"), (reply(400, [{"error": {"message": "Invalid Auth key."}}]), "key is not valid"), (reply(401, {"error": "no"}), "key is not valid"),
                                (reply(404, {"error": {"message": "unknown model"}}), "HTTP 404: unknown model$"),
                                (requests.Timeout(), "too long"), (requests.ConnectionError("Temporary failure in name resolution"), "not found"),
                                (requests.exceptions.InvalidHeader(), "key is not valid")):
            for ask in (lambda: ai.models(settings()), lambda: ai.complete(settings(), "", "hi")):
                with mock.patch.object(ai.requests, "request", side_effect=[answer]), self.assertRaisesRegex(ai.AIError, message):
                    ask()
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


    def test_useless_searches_are_spaced_out(self):
        yields = {"bad": (100, 1), "good": (100, 20), "young": (20, 0)}
        tried = {k: sum(scraper.worth_it(yields, k, day) for day in range(28)) for k in (*yields, "never")}
        self.assertEqual(tried, {"bad": 7, "good": 28, "young": 28, "never": 28})
        w = Obj(apify_yield="{}")
        scraper.learn_yield(w, {"s": (20, {"a", "b"})}, {"a", "z"})
        self.assertEqual(json.loads(w.apify_yield), {"s": [20, 1]})

    def test_a_search_is_paid_once_a_day_for_all_watches(self):
        migrate()
        scraper._apify_cache.clear()
        paid = []
        found = {"platform": "douyin", "source": "discovery", "url": "https://www.douyin.com/video/1"}
        task = ("douyin", "Douyin · x", lambda n: paid.append(n) or [dict(found)])
        with SessionLocal() as db, mock.patch.object(scraper, "_apify_tasks", lambda *_: [task]):
            s = db.get(AppSettings, 1)
            s.apify_token, s.apify_monthly_limit = "t", 0
            for name in ("one", "two"):
                w = Watch(name=name, platforms="douyin", schedule_enabled=False)
                db.add(w)
                db.commit()
                raw, _, searches = scraper.collect(w, s, db, lambda _: None)
                self.assertEqual([v["url"] for v in raw], [found["url"]])
            s.apify_token, s.apify_monthly_limit = "", 900
            db.commit()
        self.assertEqual((len(paid), searches), (1, {}))


class Charts(unittest.TestCase):
    def test_a_song_title_is_not_a_format(self):
        self.assertEqual(formats.classify("Snoop Dogg - STRANGER THAN HEAVEN"), "")
        self.assertEqual(formats.classify("VOGUE (feat. Tame Impala)"), "")
        self.assertEqual(formats.classify("Singing my song to strangers"), "street")
        self.assertEqual(formats.classify("Live On The Street reaction", {"Live On The Street"}), "reaction")

    def test_western_songs(self):
        for title, artist, western in (("My Song", "Some Artist", True), ("晴天", "周杰伦", False), ("DEPENDS", "XG", True),
                                       ("Hello (feat. 王菲)", "X", False), ("Song", "Ado, 藤原聡", True), ("x", "", False)):
            self.assertEqual(charts.is_western(title, artist), western, title)
        self.assertEqual(charts.search_words("VOGUE (feat. X) [Live]", "Don Toliver, X"), "VOGUE Don Toliver")
        self.assertEqual(charts.song_key("Lean (Theme Song)", "OneRepublic, X"), charts.song_key("Lean", "OneRepublic"))

    def test_new_and_rising_songs_come_first(self):
        migrate()
        content = {"qq": [("Old", "A"), ("Rise", "B"), ("歌", "周")], "netease": []}
        readers = {k: (lambda _id, k=k: content[k]) for k in content}
        with SessionLocal() as db, mock.patch.object(charts, "_READERS", readers), \
                mock.patch.object(charts, "CHARTS", {"douyin": ("qq", 1, 1.0), "broken": ("none", 1, 1.0)}):
            db.query(ChartEntry).delete()
            quiet = lambda _: None  # noqa: E731
            charts.refresh(db, quiet, datetime(2026, 1, 1))
            self.assertFalse(any(s["new"] for s in charts.songs(db, datetime(2026, 1, 1))))  # first reading: nothing is "new"
            charts.refresh(db, quiet, datetime(2026, 1, 1, 5))  # too early: not read again
            content["qq"] = [("Rise", "B"), ("Fresh", "C"), ("Old", "A")]
            charts.refresh(db, quiet, datetime(2026, 1, 2))
            songs = charts.songs(db, datetime(2026, 1, 2))
            self.assertEqual([(s["title"], s["new"], s["charts"][0]["change"]) for s in songs],
                             [("Fresh", True, 0), ("Rise", False, 1), ("Old", False, -2)])
            self.assertIn("Fresh%20C", songs[0]["links"]["bilibili"])
            db.query(ChartEntry).delete()
            db.commit()

    def test_creators_linked_from_youtube(self):
        from app.sources.youtube import YouTubeSource
        yt = YouTubeSource.__new__(YouTubeSource)
        yt.links = {}
        yt._note_links("Follow me: https://www.tiktok.com/@My.Name?lang=en, instagram.com/myname/ https://instagram.com/p/xyz", "Me")
        self.assertEqual(yt.links, {("tiktok", "my.name"): "Me", ("instagram", "myname"): "Me"})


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


class SharedLinks(unittest.TestCase):
    def test_text_of_the_apps(self):
        douyin = "7.43 复制打开抖音，看看【小明的作品】街头唱歌 # 原创 https://v.douyin.com/abc123/ aBc:/ 12/30"
        self.assertEqual(links.find(douyin), ["https://v.douyin.com/abc123/"])
        self.assertEqual(by_link.shared_text(douyin), ("街头唱歌 # 原创", "小明"))
        rednote = "【我写的歌 - Anna | 小红书 - 你的生活兴趣社区】 http://xhslink.com/a/xyz，复制本条信息"
        self.assertEqual(links.find(rednote), ["https://xhslink.com/a/xyz"])
        self.assertEqual(by_link.shared_text(rednote), ("我写的歌", "Anna"))
        self.assertEqual(links.find("https://evil.org/x http://127.0.0.1/ https://youtu.be/abcdefghijk https://youtu.be/abcdefghijk"),
                         ["https://youtu.be/abcdefghijk"])

    def test_short_links_stay_on_their_platform(self):
        def hop(target):
            return lambda *a, **k: Obj(headers={"location": target}, close=lambda: None)
        with mock.patch.object(by_link.requests, "get", hop("https://www.iesdouyin.com/share/video/7300000000000000001/?x=1")):
            self.assertEqual(by_link.canonical("douyin", by_link.expand("https://v.douyin.com/a/")), "https://www.douyin.com/video/7300000000000000001")
        for target in ("http://127.0.0.1:8000/", "https://evil.org/", "https://www.tiktok.com/@a/video/1", ""):
            with mock.patch.object(by_link.requests, "get", hop(target)):
                self.assertEqual(by_link.expand("https://v.douyin.com/a/"), "https://v.douyin.com/a/", target)


class Inbox(unittest.TestCase):
    """Links sent to the bot, with a fake Telegram."""
    def setUp(self):
        migrate()
        self.sent, self.members, self.kind = [], {}, "supergroup"
        with SessionLocal() as db:
            db.query(Watch).update({"telegram_chat_id": ""})
            w = Watch(name="Inbox <1>", telegram_chat_id="-100", schedule_enabled=False)
            db.add(w)
            db.commit()
            self.watch = w.id

    def tearDown(self):
        with SessionLocal() as db:
            db.query(TrendItem).filter(TrendItem.watch_id == self.watch).delete()
            db.query(Watch).filter(Watch.id == self.watch).delete()
            db.commit()

    def tell(self, chat, text, user=7, kind="private"):
        def call(method, **p):
            if method == "getChatMember":
                return {"status": self.members.get(p["user_id"], "left")}
            if method == "getChat":
                return {"type": self.kind}
            self.sent.append(p["text"])
        with SessionLocal() as db:
            telegram_inbox.handle(db, call, {"message_id": 1, "chat": {"id": chat, "type": kind}, "from": {"id": user}, "text": text})
            return db.query(TrendItem).filter(TrendItem.watch_id == self.watch).count()

    def test_who_can_add(self):
        link = "看看【小明的作品】唱歌 https://www.douyin.com/video/7300000000000000001"
        self.assertEqual(self.tell(5, link), 0)  # a stranger, in private
        self.assertIn("<code>5</code>", self.sent[-1])
        self.assertEqual(self.tell(-200, link, kind="group"), 0)  # another group: no answer
        self.assertEqual(len(self.sent), 1)
        self.members[7] = "member"
        self.kind = "channel"  # anyone can subscribe to a channel
        self.assertEqual(self.tell(5, link), 0)
        self.kind = "supergroup"
        self.assertEqual(self.tell(5, link), 1)
        self.assertIn("Inbox &lt;1&gt;", self.sent[-1])
        self.assertIn("唱歌", self.sent[-1])
        self.assertEqual(self.tell(-100, link, kind="supergroup"), 1)  # the watch's group, same video
        self.assertIn("already there", self.sent[-1])

    def test_other_messages(self):
        self.tell(-100, "hello", kind="supergroup")
        self.assertEqual(self.sent, [])  # quiet in groups
        self.tell(5, "/start")
        self.assertIn("<code>5</code>", self.sent[-1])


class Backup(WithFakeAI, unittest.TestCase):
    """The backup model, and the count of what is used."""
    @classmethod
    def setUpClass(cls):
        cls.start_ai()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()

    def ask(self, fails, backup="spare", **kw):
        FakeAI.seen.clear()
        s = settings(ai_provider="openai", ai_base_url=self.ai_url, ai_model="main", ai_backup_model=backup)
        with mock.patch.object(FakeAI, "fails", fails), mock.patch("app.ai.time.sleep"):
            try:
                ai.complete(s, "s", "p", **kw)
            except ai.AIError as e:
                return [body["model"] for _, _, body in FakeAI.seen], str(e)
        return [body["model"] for _, _, body in FakeAI.seen], ""

    def test_backup_model(self):
        self.assertEqual(self.ask({}), (["main"], ""))
        self.assertEqual(self.ask({"main": 503}), (["main", "main", "spare"], ""))
        self.assertEqual(self.ask({"main": 429}), (["main", "spare"], ""))
        self.assertEqual(self.ask({"main": 401})[0], ["main"])  # the same key would fail again
        self.assertEqual(self.ask({"main": 400})[0], ["main"])  # pictures refused: asked again without them
        asked, error = self.ask({"main": 429}, backup="")
        self.assertEqual(asked, ["main"])
        self.assertIn("limit", error)
        self.assertEqual(self.ask({"main": 429}, model="main")[0], ["main"])  # the test of the settings

    def test_usage(self):
        migrate()
        with SessionLocal() as db:
            usage.flush()
            db.query(AIUsage).delete()
            db.commit()
            self.ask({}, task="ideas")
            self.ask({}, task="ideas")
            usage.add("api", "gemini-3.5-flash-lite", "question", 1_000_000, 100_000)
            usage.add("api", "unheard-of", "question", 10, 10)
            with mock.patch.object(usage, "prices", return_value={"gemini-3-5-flash-lite": (3e-7, 2.5e-6)}):
                month = usage.summary(db)[0]
            self.assertEqual(month["requests"], 4)
            self.assertAlmostEqual(month["cost"], 0.55)
            self.assertTrue(month["partial"])
            ideas = next(g for g in month["tasks"] if g["name"] == "ideas")
            self.assertEqual((ideas["requests"], ideas["tokens"], ideas["cost"]), (2, 3000, 0))  # thoughts included, free at home
            db.query(AIUsage).delete()
            db.commit()

    def test_prices(self):
        listed = {"data": [{"id": "google/gemini-3.5-flash-lite", "pricing": {"prompt": "0.0000003", "completion": "0.0000025"}},
                           {"id": "google/gemini-3.5-flash-lite:batch", "pricing": {"prompt": "0.1", "completion": "0.1"}},
                           {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}}]}
        with mock.patch.object(usage, "_prices_until", 0), mock.patch.object(usage, "_prices", {}), \
                mock.patch("app.usage.requests.get", return_value=mock.Mock(json=lambda: listed)):
            self.assertEqual(usage.prices()[usage._name("models/gemini-3.5-flash-lite")], (3e-7, 2.5e-6))
            self.assertNotIn("openrouter/auto", usage.prices())
        self.assertEqual(usage._name("claude-opus-4-5-20251101"), usage._name("anthropic/claude-opus-4.5"))


class Results(unittest.TestCase):
    """What the artist's own results teach, and the comparison with the followed artists."""
    def setUp(self):
        migrate()
        self.now = datetime.utcnow()
        with SessionLocal() as db:
            w = Watch(name="Results", schedule_enabled=False, created_at=self.now - timedelta(days=90))
            db.add(w)
            db.flush()
            self.id = w.id
            idea_of = TrendItem(watch_id=w.id, platform="tiktok", source="discovery", title="Busker", artist="Someone", format="street", url="https://x/street", score=4, published_at=self.now)
            same = TrendItem(watch_id=w.id, platform="tiktok", source="discovery", title="Another", artist="Other", format="street", url="https://x/street2", score=4, published_at=self.now)
            db.add_all([idea_of, same])
            db.flush()
            for n, (views, fmt) in enumerate(((1000, "live"), (1000, "live"), (1000, "cover"), (5000, "street"), (4000, "street"), (100, "cover"), (999_999, "pov"))):
                # The last one was posted today: too young to conclude
                db.add(TrendItem(watch_id=w.id, platform="tiktok", source="own", title=f"Own {n}", caption=f"Own {n}", artist="Results", format=fmt, views=views,
                                 creator_subscribers=1000, url=f"https://x/own{n}", published_at=self.now - timedelta(days=0 if n == 6 else 5 + n)))
            for n in range(8):
                db.add(TrendItem(watch_id=w.id, platform="tiktok", source="watch", title="t", artist="Rival", format="live", views=9000, creator_subscribers=5000,
                                 url=f"https://x/rival{n}", published_at=self.now - timedelta(days=n + 1)))
            db.add(Idea(watch_id=w.id, video_id=idea_of.id, title="Play in the station", result_url="https://x/own3", status="published"))
            db.commit()

    def tearDown(self):
        with SessionLocal() as db:
            for model in (TrendItem, Idea, FollowerCount):
                db.query(model).filter(model.watch_id == self.id).delete()
            db.query(Watch).filter(Watch.id == self.id).delete()
            db.commit()

    def test_lessons(self):
        with SessionLocal() as db:
            text = results.lessons(db, db.get(Watch, self.id))
            self.assertIn("Own 3", text.split("Worked least")[0])
            self.assertIn("inspired by a street of Someone", text)
            self.assertIn("Own 5", text.split("Worked least")[1])
            self.assertNotIn("Own 6", text)
            self.assertIn("street: 4.5x over 2 videos", text)
            with mock.patch.object(ai, "complete", return_value="ideas") as complete:
                ai_brief.generate_brief(settings(), "w", "", [], [], "en", text)
                self.assertIn("<artist_results>", complete.call_args.args[2])
                ai_brief.generate_brief(settings(), "w", "", [], [], "en")
                self.assertNotIn("<artist_results>", complete.call_args.args[2])
            db.query(TrendItem).filter(TrendItem.watch_id == self.id, TrendItem.url.in_(["https://x/own0", "https://x/own1"])).delete()
            self.assertEqual(results.lessons(db, db.get(Watch, self.id)), "")  # too few videos
            db.rollback()

    def test_ranking(self):
        with SessionLocal() as db:
            taste.rerank(db, self.id)
            rank = lambda: db.query(TrendItem).filter(TrendItem.watch_id == self.id, TrendItem.url == "https://x/street2").one().rank_score
            liked = rank()
            self.assertGreater(liked, 4)
            db.query(TrendItem).filter(TrendItem.watch_id == self.id, TrendItem.url == "https://x/own3").update({"views": 10})
            db.commit()
            taste.rerank(db, self.id)
            self.assertLess(rank(), 4)

    def test_compare(self):
        with SessionLocal() as db:
            watch, items = db.get(Watch, self.id), db.query(TrendItem).filter(TrendItem.watch_id == self.id).all()
            results.record_followers(db, self.id, items, self.now - timedelta(days=10))
            for it in items:
                it.creator_subscribers = it.creator_subscribers * 2
            results.record_followers(db, self.id, items, self.now)
            results.record_followers(db, self.id, items, self.now)  # same day: not counted twice
            self.assertEqual(db.query(FollowerCount).filter(FollowerCount.watch_id == self.id).count(), 4)
            rival, own = results.compare(db, watch)["tiktok"]
            self.assertEqual((rival["artist"], rival["per_week"], rival["reach"], rival["format"], rival["followers"]), ("Rival", 2.0, 9000, "live", 10000))
            self.assertEqual((own["own"], own["format"], own["growth"]), (True, "street", {"rate": 1.0, "days": 10}))
            self.assertIn("OUR ARTIST", results.comparison_text(db, watch))
            db.rollback()


class Questions(WithFakeAI, unittest.TestCase):
    """Questions asked to the bot, with a fake Telegram and a fake AI."""
    @classmethod
    def setUpClass(cls):
        cls.start_ai()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()

    def setUp(self):
        migrate()
        assistant._talks.clear()
        FakeAI.seen.clear()
        self.sent, now = [], datetime.utcnow()
        with SessionLocal() as db:
            db.query(Watch).update({"telegram_chat_id": ""})
            db.query(AppSettings).update({"ai_provider": "openai", "ai_base_url": self.ai_url, "ai_model": "m", "questions_per_day": 30, "questions_used": 0})
            w = Watch(name="Ours", telegram_chat_id="-100", schedule_enabled=False, description="Sad piano songs")
            other = Watch(name="Theirs", telegram_chat_id="-999", schedule_enabled=False)
            db.add_all([w, other])
            db.flush()
            self.ids = [w.id, other.id]
            for n, (watch, platform, title) in enumerate(((w, "tiktok", "Piano on the roof"), (w, "bilibili", "街头钢琴"), (other, "tiktok", "SECRET of another team"))):
                db.add(TrendItem(watch_id=watch.id, platform=platform, source="discovery", title=title, caption=title, artist=f"A<{n}>", score=9 - n,
                                 url=f"https://www.tiktok.com/@a/video/{n}", published_at=now - timedelta(days=2)))
            db.add(Idea(watch_id=w.id, title="Film at the station", shoot_on="2027-01-05"))
            db.commit()

    def tearDown(self):
        with SessionLocal() as db:
            db.query(VideoFeedback).filter(VideoFeedback.telegram_user != "").delete()
            for model in (TrendItem, Idea):
                db.query(model).filter(model.watch_id.in_(self.ids)).delete()
            db.query(Watch).filter(Watch.id.in_(self.ids)).delete()
            db.query(AppSettings).update({"ai_provider": "anthropic", "ai_base_url": "", "ai_model": ""})
            db.commit()

    def ask(self, text, chat=5, user=7, kind="private", answer="See [1], [2, 77] <b>", **message):
        def call(method, **p):
            if method == "getChatMember":
                return {"status": "member" if (p["chat_id"], p["user_id"]) == ("-100", 7) else "left"}
            if method == "getChat":
                return {"type": "supergroup"}
            if method == "sendMessage":
                self.sent.append(p["text"])
        call.bot_id = 42
        before = len(FakeAI.seen)
        with SessionLocal() as db, mock.patch.object(FakeAI, "answer", answer):
            telegram_inbox.handle(db, call, {"message_id": 1, "chat": {"id": chat, "type": kind}, "from": {"id": user}, "text": text, **message})
        return [seen[2]["messages"][-1]["content"] for seen in FakeAI.seen[before:]]

    def test_answer_from_the_data(self):
        prompt = self.ask("What works in China?")[0]
        for expected in ("Piano on the roof", "街头钢琴", "Film at the station", "Sad piano songs", "What works in China?"):
            self.assertIn(expected, prompt)
        self.assertNotIn("SECRET", prompt)  # another team's watch
        self.assertIn("&lt;b&gt;", self.sent[-1])
        self.assertIn('href="https://www.tiktok.com/@a/video/0"', self.sent[-1])
        self.assertIn("A&lt;1&gt;", self.sent[-1])
        self.assertNotIn("[77]", self.sent[-1].split("\n\n")[-1])
        follow = self.ask("And on TikTok?")[0]
        self.assertIn("Question: What works in China?", follow)
        self.assertNotIn("See [1]", follow)  # the numbers have changed since

    def test_who_can_ask(self):
        self.assertEqual(self.ask("What works?", user=8), [])  # a stranger
        self.assertIn("not in the Telegram group", self.sent[-1])
        self.sent.clear()
        self.assertEqual(self.ask("What works?", chat=-100, kind="supergroup"), [])  # people talking together
        self.assertEqual(self.ask("/ask What works?", chat=-200, kind="group"), [])  # another group
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.ask("/ask@our_bot What works?", chat=-100, kind="supergroup")), 1)
        reply = {"reply_to_message": {"from": {"id": 42}, "text": "Today's top 10"}}
        self.assertIn("Today's top 10", self.ask("Why the first?", chat=-100, kind="supergroup", **reply)[0])
        reply["reply_to_message"]["from"]["id"] = 9
        self.assertEqual(self.ask("Why?", chat=-100, kind="supergroup", **reply), [])

    def test_limits_and_errors(self):
        with SessionLocal() as db:
            db.query(AppSettings).update({"questions_per_day": 1})
            db.commit()
        self.assertEqual(len(self.ask("One?")), 1)
        self.assertEqual(self.ask("Two?"), [])
        self.assertIn("limit of questions", self.sent[-1])
        with SessionLocal() as db:
            s = db.get(AppSettings, 1)
            self.assertTrue(assistant.allowed_today(db, s, datetime.utcnow() + timedelta(days=1)))
            s.questions_per_day = 30
            s.questions_day = ""
            db.commit()
        with mock.patch.object(ai, "complete", side_effect=ai.AIError("The AI returned an empty answer")):
            self.ask("Three?")
        self.assertIn("Try again later.\nThe AI returned an empty answer", self.sent[-1])
        with SessionLocal() as db:
            db.query(AppSettings).update({"ai_provider": "chatgpt"})
            db.commit()
        with mock.patch.object(ai.chatgpt, "connected", return_value=True):
            self.ask("Four?")
        self.assertIn("only serves its owner", self.sent[-1])

    def press(self, data, user=7, chat=-100, kind="supergroup", keyboard=None):
        """Presses a button under a message; returns the short message shown."""
        shown = []

        def call(method, **p):
            if method == "getChatMember":
                return {"status": "member" if (p["chat_id"], p["user_id"]) == ("-100", 7) else "left"}
            if method == "getChat":
                return {"type": "supergroup"}
            if method == "answerCallbackQuery":
                shown.append(p["text"])
            if method == "editMessageReplyMarkup":
                self.keyboard = p["reply_markup"]
        with SessionLocal() as db:
            telegram_inbox.handle_button(db, call, {"id": "1", "data": data, "from": {"id": user}, "message": {
                "message_id": 3, "chat": {"id": chat, "type": kind}, "reply_markup": keyboard or {}}})
        return shown[0]

    def test_buttons(self):
        with SessionLocal() as db:
            video, other = (db.query(TrendItem.id).filter(TrendItem.watch_id == w, TrendItem.platform == "tiktok").scalar() for w in self.ids)
        votes = lambda: self.count(VideoFeedback, video)
        self.assertIn("Added", self.press(f"b:{video}"))
        self.assertIn("Already", self.press(f"b:{video}", chat=7, kind="private"))
        self.assertEqual(self.count(Idea, video), 1)
        self.assertIn("higher", self.press(f"u:{video}"))
        self.assertIn("lower", self.press(f"d:{video}"))  # changed their mind
        self.assertEqual(votes(), 1)
        self.assertIn("higher", self.press(f"u:{video}", user=9))  # someone else of the group
        self.assertEqual(votes(), 2)
        self.assertIn("removed", self.press(f"d:{video}"))
        self.assertEqual(votes(), 1)
        for refused in (dict(user=8, chat=8, kind="private"), dict(user=8, chat=-100, kind="channel"), dict(user=8, chat=-200)):
            self.assertIn("Only the members", self.press(f"d:{video}", **refused))
        self.assertIn("Only the members", self.press(f"b:{other}"))  # a video of another team
        self.assertIn("no longer", self.press("b:999999"))
        self.assertIn("no longer", self.press("x:1"))
        self.assertEqual(votes(), 1)

    def count(self, model, video):
        with SessionLocal() as db:
            return db.query(model).filter(model.video_id == video).count()

    def test_choose_a_video(self):
        with SessionLocal() as db:
            ids = [i for (i,) in db.query(TrendItem.id).filter(TrendItem.watch_id == self.ids[0])]
        keyboard = telegram_bot.buttons([(3, ids[0]), (12, ids[1])])
        self.press(f"s:{ids[1]}", keyboard=keyboard)
        numbers, actions = self.keyboard["inline_keyboard"]
        self.assertEqual([b["text"] for b in numbers], ["3", "▸ 12"])
        self.assertEqual([b["callback_data"] for b in actions], [f"b:{ids[1]}", f"u:{ids[1]}", f"d:{ids[1]}"])
        self.press(f"s:{ids[1]}", keyboard=self.keyboard)  # pressed again: closed
        self.assertEqual(self.keyboard, keyboard)

    def test_recap_buttons(self):
        sent = []
        with SessionLocal() as db, mock.patch.object(telegram_bot, "send_message", lambda *a, **k: sent.append((a[2], k))):
            items = db.query(TrendItem).filter(TrendItem.watch_id.in_(self.ids)).all()
            telegram_bot.send_digest("t", "1", "w", items, [], "Ideas", "en", True)
            telegram_bot.send_digest("t", "1", "w", items, [], None)
            telegram_bot.send_alert("t", "1", "w", items[:1], "en", True)
        self.assertEqual(len(sent[0][1]["keyboard"]["inline_keyboard"][0]), 3)
        self.assertIn("Tap the number", sent[0][0])
        self.assertEqual([k for _, k in sent[1:3]], [{}, {}])  # the ideas, and an app that does not read the bot
        self.assertEqual(sent[3][1]["keyboard"]["inline_keyboard"][0][0]["callback_data"], f"b:{items[0].id}")

    def test_about_a_video(self):
        with SessionLocal() as db:
            video = db.query(TrendItem).filter(TrendItem.watch_id == self.ids[0], TrendItem.platform == "bilibili").one()
            db.expunge(video)
        with mock.patch.object(links, "add", return_value=(video, True)), mock.patch.object(analysis, "analyse") as analyse:
            prompt = self.ask("Why does it work https://www.tiktok.com/@a/video/1 ?")[0]
            self.assertTrue(analyse.called)
            self.assertIn("The question is about video [1]", prompt)
            self.assertIn("街头钢琴", prompt.split("[2]")[0])
            self.assertEqual(self.ask("https://www.tiktok.com/@a/video/1"), [])  # only a link

    def test_long_answers(self):
        parts = telegram_inbox._parts("\n".join(["é" * 700] * 12) + "\n" + "x" * 5000)
        self.assertGreater(len(parts), 3)
        self.assertLess(max(map(len, parts)), 3200)


class Timing(unittest.TestCase):
    def test_only_clear_differences(self):
        # Mondays at 02:00 UTC (10:00 in China), 20 s long, do better
        monday = datetime(2026, 1, 5, 2)
        rows = [Obj(platform="bilibili", artist=f"A{n % 5}", score=10 + n, published_at=monday, duration=20) for n in range(20)]
        rows += [Obj(platform="bilibili", artist=f"A{n % 5}", score=n / 10, published_at=monday + timedelta(days=2, hours=9), duration=100) for n in range(20)]
        rows += [Obj(platform="tiktok", artist="A", score=1, published_at=monday, duration=0)] * 5
        best, few = timing.best_slots(rows, "GB,US")
        self.assertEqual((best["zone"], best["day"]["slot"], best["hour"]["slot"], best["length"]["slot"]), ("Asia/Shanghai", 0, 9, [15, 30]))
        self.assertEqual((few["zone"], few["day"]), ("Europe/London", None))
        for r in rows:
            r.artist = "One artist"  # their habits prove nothing
        self.assertIsNone(timing.best_slots(rows, "")[0]["hour"])
        same = [Obj(platform="youtube", artist=f"A{n}", score=n % 2, published_at=monday + timedelta(days=n // 2 % 7), duration=30) for n in range(140)]
        self.assertIsNone(timing.best_slots(same, "")[0]["day"])

    def test_holidays(self):
        self.assertEqual([e["name"] for e in events.between(date(2027, 2, 1), date(2027, 2, 28))],
                         ["Chinese New Year", "Valentine's Day", "Lantern Festival"])
        self.assertEqual([e["name"] for e in events.upcoming(3, date(2026, 12, 30))], ["New Year"])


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

    def test_dates_and_weekly_report(self):
        w = self.new_watch(name="My <watch>", language="fr", own={"tiktok": "ours"})["id"]
        video = self.videos(w)[0]
        self.videos(w, source="own")
        idea = self.call("POST", "/api/ideas", self.admin, json={"video_id": video}).json()
        url, soon = f"/api/ideas/{idea['id']}", (date.today() + timedelta(days=2)).isoformat()
        self.assertEqual(self.call("PATCH", url, self.admin, json={"shoot_on": "2027-02-30"}).status_code, 422)
        r = self.call("PATCH", url, self.admin, json={"shoot_on": "2026-01-01", "publish_on": soon}).json()
        self.assertEqual((r["shoot_on"], r["publish_on"]), ("2026-01-01", soon))
        with SessionLocal() as db:
            text = "".join(weekly.report(db, db.get(Watch, w)))
        for part in ("My &lt;watch&gt; — la semaine", "Meilleures vidéos de la semaine", "en retard", "Publication: A0: V0", "Notre artiste"):
            self.assertIn(part, text)
        self.assertEqual(self.call("PATCH", url, self.admin, json={"shoot_on": ""}).json()["shoot_on"], "")
        self.assertEqual(self.call("GET", "/api/events?start=2027-02-01&end=2027-02-10", self.admin).json()[0]["name"], "Chinese New Year")
        self.assertEqual(self.call("GET", "/api/events?start=2027-02-01&end=2030-02-10", self.admin).status_code, 400)
        self.assertEqual(self.call("POST", f"/api/watches/{w}/weekly", self.admin).status_code, 400)  # no chat
        self.assertEqual(self.call("POST", f"/api/watches/{w}/weekly", self.tokens["viewer"]).status_code, 403)

    def test_setup_guide(self):
        w = self.new_watch(description="", artists=[], telegram_chat_id="")["id"]
        url = f"/api/watches/{w}/setup"
        steps = self.call("GET", url, self.tokens["editor"]).json()
        self.assertEqual({k for k in ("description", "own", "artists", "chat", "run") if steps[k]}, set())
        w = self.new_watch(description="Sad piano songs, a deep voice, films alone at night", telegram_chat_id="-1",
                           own={"tiktok": "me"}, artists=[{"name": n} for n in "abc"])["id"]
        steps = self.call("GET", f"/api/watches/{w}/setup", self.tokens["editor"]).json()
        self.assertTrue(all(steps[k] for k in ("description", "own", "artists", "chat")))
        self.assertTrue(all(isinstance(v, bool) for v in steps.values()))  # nothing of the settings leaks
        self.assertEqual(self.call("GET", "/api/watches/99999/setup", self.admin).status_code, 404)

    def test_video_analysis(self):
        w = self.new_watch(language="fr")["id"]
        video = self.videos(w)[0]
        url = f"/api/videos/{video}/analysis"
        self.assertEqual(self.call("POST", url, self.admin).status_code, 400)  # no AI
        self.call("PATCH", "/api/settings", self.admin, json={"ai_provider": "openai", "ai_base_url": self.ai_url, "ai_model": "m"})
        jpeg = b"\xff\xd8\xff" + b"0" * 20
        with mock.patch.object(analysis, "pictures", lambda *a: [jpeg, jpeg]), mock.patch.object(analysis, "comments", lambda *a: ["love it"]), \
                mock.patch.object(FakeAI, "answer", "🪝 HOOK"):
            self.assertEqual(self.call("POST", url, self.tokens["viewer"]).status_code, 403)
            r = self.call("POST", url, self.tokens["editor"]).json()["analysis"]
            self.assertEqual((r["content"], r["pictures"], r["comments"]), ("🪝 HOOK", 2, 1))
            sent = FakeAI.seen[-1][2]["messages"]
            self.assertIn("French", sent[0]["content"])
            self.assertEqual([p["type"] for p in sent[1]["content"]], ["image_url", "image_url", "text"])
            self.assertTrue(sent[1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
            # A model that cannot read pictures: second try with the text only
            real, calls = ai.complete, []

            def blind(s, system, prompt, images=(), **_):
                calls.append(len(images))
                if images:
                    error = ai.AIError("no pictures")
                    error.refused_input = True
                    raise error
                return real(s, system, prompt)
            with mock.patch.object(ai, "complete", blind):
                self.assertEqual(self.call("POST", url, self.admin).json()["analysis"]["pictures"], 0)
            self.assertEqual(calls, [2, 0])
        self.assertEqual(self.call("GET", url, self.tokens["viewer"]).json()["analysis"]["content"], "🪝 HOOK")
        self.assertEqual(self.call("DELETE", f"/api/watches/{w}", self.admin).status_code, 200)
        self.assertIsNone(self.call("GET", url, self.admin).json()["analysis"])
        self.call("PATCH", "/api/settings", self.admin, json={"ai_provider": "anthropic", "ai_base_url": "", "ai_model": ""})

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
