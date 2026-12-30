"""ChatGPT plan: sign-in, renewal, requests and who may use it (OpenAI is simulated)."""
import io
import json
import os
import stat
import time
import unittest
from types import SimpleNamespace as Obj
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import jwt
import requests
from cryptography.hazmat.primitives.asymmetric import rsa

from app import ai, chatgpt
from tests.test_api import ApiCase

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
REAL_REQUEST = requests.request
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def answer(status=200, data=None, events=None):
    r = requests.Response()
    r.status_code = status
    r.raw = io.BytesIO(b"".join(b"event: x\ndata: " + json.dumps(e).encode() + b"\n\n" for e in events) if events is not None
                  else json.dumps(data or {}).encode())
    return r


class FakeOpenAI:
    def __init__(self):
        self.forms, self.calls, self.nonce = [], [], ""
        self.sub, self.key, self.scope, self.token_error = "user-1", KEY, chatgpt.SCOPES, None
        self.responses = []

    def post(self, url, data=None, timeout=0, **_):
        self.forms.append((url, data))
        if url == chatgpt.REVOKE_URL:
            return answer()
        if self.token_error:
            return answer(400, {"error": self.token_error})
        n = len(self.forms)
        now = int(time.time())
        token = jwt.encode({"iss": chatgpt.ISSUER, "aud": data["client_id"], "sub": self.sub, "email": "me@example.com",
                            "nonce": self.nonce, "iat": now, "exp": now + 600}, self.key, algorithm="RS256", headers={"kid": "k1"})
        return answer(200, {"access_token": f"access-{n}", "refresh_token": f"refresh-{n}", "id_token": token,
                            "expires_in": 3600, "scope": self.scope})

    def get(self, url, timeout=0):
        return answer(200, {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k1"}]})

    def request(self, method, url, headers=None, **kw):
        if not url.startswith(chatgpt.API):
            return REAL_REQUEST(method, url, headers=headers, **kw)  # the tests calling Trend Tracker
        self.calls.append((method, url, headers["Authorization"], kw.get("json")))
        return self.responses.pop(0)


class ChatGPT(ApiCase):
    def setUp(self):
        self.openai = FakeOpenAI()
        for name in ("post", "get", "request"):
            p = mock.patch.object(chatgpt.requests, name, getattr(self.openai, name))
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: os.path.exists(chatgpt.FILE) and os.remove(chatgpt.FILE))

    def sign_in(self, user=1, other=False, **changes):
        sent = {k: v[0] for k, v in parse_qs(urlsplit(chatgpt.start(user, other)).query).items()}
        self.openai.nonce = changes.pop("nonce", sent["nonce"])
        query = {"code": "c", "state": sent["state"], "client_id": "oaiapp_1", **changes}
        chatgpt.finish(chatgpt.REDIRECT_URI + "?" + requests.models.RequestEncodingMixin._encode_params(query), user)
        return sent

    def test_sign_in(self):
        first = self.sign_in()
        self.assertEqual((first["client_id"], first["agent_name_hint"], first["code_challenge_method"]), ("dynamic_agent_client", "Trend Tracker", "S256"))
        self.assertEqual(self.openai.forms[0][1]["client_id"], "oaiapp_1")
        self.assertEqual(stat.S_IMODE(os.stat(chatgpt.FILE).st_mode), 0o600)
        self.assertEqual(chatgpt.status(), {"connected": True, "email": "me@example.com", "known": True})
        again = self.sign_in()
        self.assertEqual((again["client_id"], again["ext_agent_host_id"]), ("oaiapp_1", first["ext_agent_host_id"]))
        self.assertNotIn("agent_name_hint", again)
        self.openai.sub = "user-2"
        with self.assertRaisesRegex(chatgpt.ChatGPTError, "another ChatGPT account"):
            self.sign_in()
        self.sign_in(other=True, client_id="oaiapp_2")
        self.assertTrue(chatgpt.disconnect())
        self.assertFalse(chatgpt.connected())
        self.assertNotIn("access_token", open(chatgpt.FILE).read())

    def test_refused_sign_ins(self):
        for changes, message in (({"state": "x"}, "not the address"), ({"error": "access_denied"}, "refused"),
                                 ({"client_id": "dynamic_agent_client"}, "incomplete"), ({"nonce": "x"}, "identity")):
            with self.assertRaisesRegex(chatgpt.ChatGPTError, message):
                self.sign_in(**changes)
        self.openai.key = OTHER_KEY
        with self.assertRaisesRegex(chatgpt.ChatGPTError, "identity"):
            self.sign_in()
        self.openai.key, self.openai.scope = KEY, "openid email"
        with self.assertRaisesRegex(chatgpt.ChatGPTError, "not allowed"):
            self.sign_in()
        with self.assertRaisesRegex(chatgpt.ChatGPTError, "expired"):
            chatgpt.finish("http://127.0.0.1/?state=x", 1)
        self.assertFalse(chatgpt.connected())

    def test_requests(self):
        self.sign_in()
        done = [{"type": "response.output_text.delta", "delta": "Salut "}, {"type": "response.output_text.delta", "delta": "é"}, {"type": "response.completed"}]
        settings = Obj(ai_provider="chatgpt", ai_model="gpt-x")
        # The first token is refused: renewed once
        self.openai.responses = [answer(401), answer(events=done)]
        self.assertEqual(ai.complete(settings, "sys", "hi", [b"\xff\xd8pic"]), "Salut é")
        self.assertEqual([c[2] for c in self.openai.calls], ["Bearer access-1", "Bearer access-2"])
        body = self.openai.calls[-1][3]
        self.assertEqual((body["store"], body["stream"], body["instructions"]), (False, True, "sys"))
        self.assertTrue(body["input"][0]["content"][0]["image_url"].startswith("data:image/jpeg;base64,"))
        # No model chosen: the first one offered
        self.openai.responses = [answer(200, {"models": [{"slug": "hidden", "visibility": "hide"}, {"slug": "best", "visibility": "list"}]}), answer(events=done)]
        ai.complete(Obj(ai_provider="chatgpt", ai_model=""), "", "hi")
        self.assertEqual(self.openai.calls[-1][3]["model"], "best")
        limit = {"code": "subscription_sharing_usage_limit_exceeded"}
        for reply, message, refused in (
                (answer(429, {"error": limit}), "limit", False),
                (answer(events=[{"type": "response.failed", "response": {"error": limit}}]), "limit", False),
                (answer(400, {"error": {"code": "subscription_sharing_unsupported_capability"}}), "unsupported", True),
                (answer(403, {"detail": "region"}), "region", False), (answer(events=done[:1]), "stopped", False)):
            self.openai.responses = [reply]
            with self.assertRaisesRegex(ai.AIError, message) as caught:
                ai.complete(settings, "", "hi")
            self.assertEqual(caught.exception.refused_input, refused)
        # Ended connection
        data = chatgpt._read()
        chatgpt._write({**data, "expires_at": 0})
        self.openai.token_error = "invalid_grant"
        with self.assertRaisesRegex(ai.AIError, "sign in again"):
            ai.complete(settings, "", "hi")
        self.assertFalse(ai.ready(settings))

    def test_only_its_owner(self):
        me = self.call("GET", "/api/me", self.admin).json()["id"]
        self.assertEqual(self.call("POST", "/api/settings/chatgpt/start", self.tokens["editor"], json={}).status_code, 403)
        url = self.call("POST", "/api/settings/chatgpt/start", self.admin, json={}).json()["url"]
        sent = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.openai.nonce = sent["nonce"]
        r = self.call("POST", "/api/settings/chatgpt/finish", self.admin, json={"address": f"{chatgpt.REDIRECT_URI}?code=c&client_id=a&state={sent['state']}"})
        self.assertEqual(r.status_code, 200, r.text)
        shown = self.call("GET", "/api/settings", self.admin)
        self.assertEqual((shown.json()["ai_provider"], shown.json()["ai_ready"]), ("chatgpt", True))
        self.assertNotIn("access-", shown.text)
        self.assertNotIn("refresh-", shown.text)
        settings = Obj(ai_provider="chatgpt")
        self.assertTrue(ai.may_use(settings, me))
        self.assertFalse(ai.may_use(settings, me + 1))
        self.assertFalse(ai.may_use(settings, None))
        self.call("DELETE", "/api/settings/chatgpt", self.admin)
        self.call("PATCH", "/api/settings", self.admin, json={"ai_provider": "anthropic"})


if __name__ == "__main__":
    unittest.main()
