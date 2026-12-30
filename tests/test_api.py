"""API tests against a real server: accounts, permissions, secrets, watches, videos."""
import socket
import threading
import time
import unittest
from datetime import datetime, timedelta

import requests
import uvicorn

from app import auth
from app.database import SessionLocal
from app.main import app
from app.version import __version__
from app.models import AppSettings, RunLog, TrendItem, VideoSnapshot, Watch

ADMIN = ("admin", "admin-test-password")


class ApiCase(unittest.TestCase):
    """A real server, an admin, an editor and a viewer."""
    @classmethod
    def setUpClass(cls):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.base = f"http://127.0.0.1:{port}"
        cls.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        for _ in range(100):
            if cls.server.started:
                break
            time.sleep(0.05)
        cls.admin = cls.login(*ADMIN).json()["access_token"]
        cls.tokens = {}
        for role in ("editor", "viewer"):
            r = cls.call("POST", "/api/users", cls.admin,
                         json={"username": role, "password": f"{role}-password", "role": role})
            assert r.status_code == 200, r.text
            cls.tokens[role] = cls.login(role, f"{role}-password").json()["access_token"]

    @classmethod
    def tearDownClass(cls):
        for user in cls.call("GET", "/api/users", cls.admin).json():
            if user["username"] in cls.tokens:
                cls.call("DELETE", f"/api/users/{user['id']}", cls.admin)
        cls.server.should_exit = True
        cls.thread.join(5)

    def setUp(self):
        auth._attempts.clear()

    @classmethod
    def call(cls, method, path, token=None, **kw):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return requests.request(method, cls.base + path, headers=headers, timeout=10, **kw)

    @classmethod
    def login(cls, username, password):
        return cls.call("POST", "/api/login", json={"username": username, "password": password})

    def new_watch(self, token=None, **fields):
        body = {"name": "Test", "schedule_enabled": False, "alerts_enabled": False, **fields}
        r = self.call("POST", "/api/watches", token or self.admin, json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()


class ApiTest(ApiCase):
    # ---------- access ----------
    def test_everything_requires_an_account(self):
        paths = ["/api/me", "/api/users", "/api/settings", "/api/platforms", "/api/watches", "/api/watches/1",
                 "/api/watches/1/runs", "/api/watches/1/brief", "/api/videos", "/api/videos/1/history"]
        for path in paths:
            self.assertEqual(self.call("GET", path).status_code, 401, path)
            self.assertEqual(self.call("GET", path, "forged.token.here").status_code, 401, path)

    def test_every_route_is_protected(self):
        public = {"/api/login", "/api/health"}
        for route in app.routes:
            path = getattr(route, "path", "")
            if path.startswith("/api/") and path not in public:
                for method in route.methods - {"HEAD", "OPTIONS"}:
                    url = path.replace("{watch_id}", "1").replace("{user_id}", "1").replace("{video_id}", "1")
                    self.assertEqual(self.call(method, url, json={}).status_code, 401, f"{method} {path}")

    def test_unsigned_token_is_refused(self):
        import jwt
        for forged in (jwt.encode({"sub": "1", "ver": 0}, None, algorithm="none"),
                       jwt.encode({"sub": "1", "ver": 0}, "x" * 48, algorithm="HS256")):
            self.assertEqual(self.call("GET", "/api/me", forged).status_code, 401)

    def test_roles(self):
        watch = self.new_watch()["id"]
        rules = [  # method, path, body, viewer, editor
            ("GET", "/api/users", None, 403, 403),
            ("GET", "/api/settings", None, 403, 403),
            ("PATCH", "/api/settings", {"apify_token": "x"}, 403, 403),
            ("PATCH", "/api/users/1", {"role": "viewer"}, 403, 403),
            ("DELETE", "/api/users/1", None, 403, 403),
            ("POST", "/api/watches", {"name": "W", "schedule_enabled": False, "alerts_enabled": False}, 403, 200),
            ("DELETE", f"/api/watches/{watch}", None, 403, 403),  # created by someone else
            ("GET", f"/api/watches/{watch}", None, 200, 200),
            ("GET", "/api/videos", None, 200, 200),
        ]
        for method, path, body, viewer, editor in rules:
            for role, expected in (("viewer", viewer), ("editor", editor)):
                r = self.call(method, path, self.tokens[role], json=body)
                self.assertEqual(r.status_code, expected, f"{role} {method} {path}: {r.text}")

    # ---------- accounts ----------
    def test_brute_force_is_blocked(self):
        codes = [self.login("admin", "wrong").status_code for _ in range(auth.MAX_ATTEMPTS + 1)]
        self.assertEqual(codes, [400] * auth.MAX_ATTEMPTS + [429])
        self.assertEqual(self.login(*ADMIN).status_code, 429)

    def test_password_reset_unlocks_the_account(self):
        user = self.call("POST", "/api/users", self.admin,
                         json={"username": "locked", "password": "first-password"}).json()
        for _ in range(auth.MAX_ATTEMPTS):
            self.login("locked", "wrong")
            self.login("editor", "wrong")
        self.assertEqual(self.login("locked", "first-password").status_code, 429)
        self.call("PATCH", f"/api/users/{user['id']}", self.admin, json={"password": "second-password"})
        self.assertEqual(self.login("locked", "second-password").status_code, 200)
        self.assertEqual(self.login("editor", "editor-password").status_code, 429)  # others stay locked

    def test_password_spraying_is_blocked(self):
        for i in range(auth.MAX_ATTEMPTS_IP):
            auth.record_failed_login("127.0.0.1", f"user{i}")
        self.assertEqual(self.login("someone", "wrong").status_code, 429)

    def test_public_passwords_are_refused(self):
        for password in ("admin123", "change_moi", "short"):
            r = self.call("POST", "/api/users", self.admin, json={"username": "weak", "password": password})
            self.assertEqual(r.status_code, 400, password)

    def test_password_change_and_deactivation_sign_out(self):
        user = self.call("POST", "/api/users", self.admin,
                         json={"username": "leaver", "password": "first-password"}).json()
        old = self.login("leaver", "first-password").json()["access_token"]
        r = self.call("PATCH", "/api/me", old, json={"current_password": "wrong", "new_password": "second-password"})
        self.assertEqual(r.status_code, 400)
        new = self.call("PATCH", "/api/me", old, json={
            "current_password": "first-password", "new_password": "second-password"}).json()["access_token"]
        self.assertEqual(self.call("GET", "/api/me", old).status_code, 401)
        self.assertEqual(self.call("GET", "/api/me", new).status_code, 200)
        self.call("PATCH", f"/api/users/{user['id']}", self.admin, json={"is_active": False})
        self.assertEqual(self.call("GET", "/api/me", new).status_code, 401)
        self.assertEqual(self.login("leaver", "second-password").status_code, 400)

    def test_last_admin_is_kept(self):
        self.assertEqual(self.call("PATCH", "/api/users/1", self.admin, json={"role": "viewer"}).status_code, 400)
        self.assertEqual(self.call("DELETE", "/api/users/1", self.admin).status_code, 400)

    # ---------- secrets ----------
    def test_api_keys_are_never_returned(self):
        secret = "apify_api_abcdefghijklmnop1234"
        self.call("PATCH", "/api/settings", self.admin, json={"apify_token": secret})
        for path in ("/api/settings", "/api/platforms", "/api/watches"):
            self.assertNotIn(secret, self.call("GET", path, self.admin).text)
        self.assertEqual(self.call("GET", "/api/settings", self.admin).json()["apify_token"]["hint"], "…1234")
        self.call("PATCH", "/api/settings", self.admin, json={"apify_token": ""})

    def test_password_hashes_are_never_returned(self):
        self.assertNotIn("pbkdf2", self.call("GET", "/api/users", self.admin).text)

    def test_security_headers(self):
        page = self.call("GET", "/")
        self.assertIn("script-src 'self'", page.headers["Content-Security-Policy"])
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("<script>", page.text)  # inline scripts would be blocked
        health = self.call("GET", "/api/health")
        self.assertEqual(health.headers["Cache-Control"], "no-store")
        self.assertEqual(health.json()["version"], __version__)
        self.assertEqual(self.call("GET", "/openapi.json").status_code, 404)

    # ---------- watches and videos ----------
    def test_watch_round_trip(self):
        w = self.new_watch(language="fr", check_hours=6, artists=[
            {"name": "A", "tiktok": "https://www.tiktok.com/@some.artist?lang=fr", "instagram": "@artist"}, {"name": " "}])
        self.assertEqual((w["language"], w["check_hours"]), ("fr", 6))
        self.assertEqual([(a["tiktok"], a["instagram"]) for a in w["artists"]], [("some.artist", "artist")])
        r = self.call("POST", "/api/watches", self.admin, json={"name": "W", "language": "xx"})
        self.assertEqual(r.status_code, 422)

    def test_videos_filters_favorites_and_deletion(self):
        watch = self.new_watch()["id"]
        now = datetime.utcnow()
        with SessionLocal() as db:
            for n, platform in enumerate(("tiktok", "bilibili", "tiktok")):
                db.add(TrendItem(watch_id=watch, platform=platform, source="watch", title=f"Song {n}", artist="A",
                                 url=f"https://example.com/{watch}/{n}", views=1000 * (n + 1), score=n,
                                 rising_at=now if n == 0 else now - timedelta(days=3)))
            db.commit()
            video = db.query(TrendItem).filter(TrendItem.watch_id == watch, TrendItem.title == "Song 0").one().id
            db.add_all([VideoSnapshot(video_id=video, at=now - timedelta(hours=3), reach=10, views=10),
                        VideoSnapshot(video_id=video, at=now, reach=20, views=20)])
            db.commit()

        def titles(query):
            data = self.call("GET", f"/api/videos?watch_id={watch}&{query}", self.admin).json()
            return [v["title"] for v in data["items"]]

        self.assertEqual(titles("sort=score"), ["Song 2", "Song 1", "Song 0"])
        self.assertEqual(titles("platforms=bilibili"), ["Song 1"])
        self.assertEqual(titles("rising=true"), ["Song 0"])
        self.assertEqual(titles("q=song 1"), ["Song 1"])
        self.assertEqual([p["reach"] for p in self.call("GET", f"/api/videos/{video}/history", self.admin).json()], [10, 20])

        self.call("POST", f"/api/videos/{video}/favorite", self.tokens["viewer"])
        mine = self.call("GET", "/api/videos?favorites=true", self.tokens["viewer"]).json()["total"]
        others = self.call("GET", "/api/videos?favorites=true", self.tokens["editor"]).json()["total"]
        self.assertEqual((mine, others), (1, 0))

        self.assertEqual(self.call("DELETE", f"/api/watches/{watch}", self.admin).status_code, 200)
        with SessionLocal() as db:
            self.assertEqual(db.query(VideoSnapshot).filter(VideoSnapshot.video_id == video).count(), 0)

    def test_logs_hide_secrets(self):
        from unittest import mock

        from app import scheduler
        watch = self.new_watch(telegram_chat_id="1")["id"]
        token = "123456789:AAabcdefghijklmnopqrstuvwxyz0123456"
        with SessionLocal() as db:
            db.get(AppSettings, 1).telegram_bot_token = token
            db.commit()
        try:
            error = requests.ConnectionError(f"Max retries exceeded with url: /bot{token}/sendMessage?key=AIzaSECRET12345")
            with mock.patch("requests.post", side_effect=error):
                r = self.call("POST", f"/api/watches/{watch}/test-telegram", self.admin)
            self.assertEqual(r.status_code, 400)
            self.assertNotIn(token, r.text)
            with mock.patch.object(scheduler, "collect", side_effect=error):
                self.assertEqual(scheduler.run_watch(watch)["status"], "error")
            with SessionLocal() as db:
                log = db.query(RunLog).filter(RunLog.watch_id == watch).one().log
            self.assertIn("ERROR", log)
            self.assertNotIn(token, log)
            self.assertNotIn("AIzaSECRET", log)
        finally:
            with SessionLocal() as db:
                db.get(AppSettings, 1).telegram_bot_token = ""
                db.commit()


class Page(ApiCase):
    def test_versioned_files(self):
        """An update changes the address of every script: no old copy can be used."""
        from app.version import __version__
        page = requests.get(self.base + "/", timeout=10).text
        self.assertNotIn('"/static/js', page)
        for name in ("js/app.js", "css/app.css", "i18n/fr.json"):
            self.assertEqual(requests.get(f"{self.base}/static/{__version__}/{name}", timeout=10).status_code, 200)


if __name__ == "__main__":
    unittest.main()
