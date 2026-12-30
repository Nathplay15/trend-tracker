"""ChatGPT plan as the AI, without an API key: OpenAI's official "Sign in with ChatGPT".

https://developers.openai.com/siwc/token-sharing-open-source
OpenAI's terms: the plan only serves the person whose account it is.

The sign-in page always returns to 127.0.0.1, the computer of the browser. Trend Tracker usually runs
on another machine, so the person pastes the address of that page. The tokens never leave this server:
they are kept in a protected file next to the database, outside the backups.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
import requests

from .database import DATA_DIR

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
REVOKE_URL = f"{ISSUER}/api/accounts/oauth/revoke"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
API = "https://api.openai.com/v1"
REDIRECT_URI = "http://127.0.0.1:51455/auth/callback"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
FIRST_TIME = "dynamic_agent_client"
FILE = os.path.join(DATA_DIR, ".chatgpt.json")
SIGN_IN_S = 15 * 60
TIMEOUT_S = 300
# The refresh token can no longer be used: the person has to sign in again
ENDED = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
         "refresh_token_invalidated", "refresh_token_reused"}
TOKENS = ("access_token", "refresh_token", "id_token", "expires_at")

_lock = threading.RLock()  # a refresh token works once: never two refreshes at the same time
_pending: dict = {}


class ChatGPTError(RuntimeError):
    refused_input = False


def _read() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write(data: dict):
    tmp = FILE + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, FILE)


def connected() -> bool:
    return bool(_read().get("refresh_token"))


def owner_id() -> int | None:
    """The Trend Tracker user who connected the account."""
    return _read().get("user_id")


def status() -> dict:
    data = _read()
    return {"connected": bool(data.get("refresh_token")), "email": data.get("email", ""), "known": bool(data.get("client_id"))}


# ---------- Sign-in ----------
def start(user_id: int, other_account: bool = False) -> str:
    """Address of OpenAI's sign-in page."""
    with _lock:
        data = _read()
        if not data.get("host_id"):
            data["host_id"] = f"urn:uuid:{uuid.uuid4()}"
            _write(data)
        client_id = "" if other_account else data.get("client_id", "")
        verifier = secrets.token_urlsafe(48)
        _pending.clear()
        _pending.update(state=secrets.token_urlsafe(24), nonce=secrets.token_urlsafe(24), verifier=verifier,
                        client_id=client_id, user_id=user_id, until=time.time() + SIGN_IN_S)
        params = {
            "client_id": client_id or FIRST_TIME, "ext_agent_host_id": data["host_id"], "response_type": "code",
            "redirect_uri": REDIRECT_URI, "scope": SCOPES, "resource": API,
            "state": _pending["state"], "nonce": _pending["nonce"], "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
        }
        if client_id:
            params["login_hint"] = data.get("email", "")
        else:
            params["agent_name_hint"] = "Trend Tracker"
        return f"{AUTHORIZE_URL}?{urlencode(params)}"


def finish(address: str, user_id: int):
    """`address`: the page the browser could not open, with the one-time code."""
    query = {k: v[0] for k, v in parse_qs(urlsplit(address.strip()).query).items()}
    with _lock:
        attempt = dict(_pending)
        if not attempt or attempt["until"] < time.time() or attempt["user_id"] != user_id:
            raise ChatGPTError("This sign-in has expired: start again")
        if not hmac.compare_digest(query.get("state", "").encode(), attempt["state"].encode()):
            raise ChatGPTError("This is not the address of the last sign-in: copy the whole address")
        _pending.clear()  # one try per sign-in
        if query.get("error"):
            raise ChatGPTError("The sign-in was refused or cancelled")
        client_id = attempt["client_id"] or query.get("client_id", "")
        if not query.get("code") or client_id in ("", FIRST_TIME) or query.get("client_id", client_id) != client_id:
            raise ChatGPTError("The sign-in is incomplete: start again")
        answer = _token({"grant_type": "authorization_code", "client_id": client_id, "code": query["code"],
                         "code_verifier": attempt["verifier"], "redirect_uri": REDIRECT_URI})
        identity = _identity(answer.get("id_token", ""), client_id, attempt["nonce"])
        data = _read()
        if attempt["client_id"] and data.get("subject") != identity["sub"]:
            raise ChatGPTError("This is another ChatGPT account: choose Use another account")
        if PLAN_SCOPE not in answer.get("scope", "").split() or not answer.get("refresh_token"):
            raise ChatGPTError("The use of the ChatGPT plan was not allowed: start again and accept it")
        _write({"host_id": data["host_id"], "client_id": client_id, "subject": identity["sub"],
                "email": identity.get("email", ""), "user_id": user_id, **_tokens(answer)})


def _tokens(answer: dict) -> dict:
    return {"access_token": answer["access_token"], "refresh_token": answer["refresh_token"],
            "id_token": answer.get("id_token", ""), "expires_at": time.time() + int(answer.get("expires_in") or 3600)}


def _identity(id_token: str, client_id: str, nonce: str) -> dict:
    try:
        keys = requests.get(JWKS_URL, timeout=20).json()["keys"]
        kid = jwt.get_unverified_header(id_token)["kid"]
        key = next(jwt.PyJWK(k) for k in keys if k.get("kid") == kid)
        identity = jwt.decode(id_token, key, algorithms=["RS256"], audience=client_id, issuer=ISSUER, leeway=60,
                              options={"require": ["exp", "sub", "aud", "iss"]})
        if not hmac.compare_digest(str(identity.get("nonce", "")).encode(), nonce.encode()):
            raise ValueError
        return identity
    except (requests.RequestException, jwt.PyJWTError, ValueError, KeyError, TypeError, StopIteration):
        raise ChatGPTError("The identity sent by OpenAI could not be checked") from None


def _token(form: dict) -> dict:
    try:
        r = requests.post(TOKEN_URL, data={**form, "resource": API}, timeout=30)
        answer = r.json()
    except (requests.RequestException, ValueError):
        raise ChatGPTError("OpenAI cannot be reached") from None
    if r.status_code != 200 or not answer.get("access_token"):
        error = answer.get("error")
        error = error.get("code") if isinstance(error, dict) else error
        if form["grant_type"] == "refresh_token" and error in ENDED:
            _forget_tokens()
            raise ChatGPTError("The ChatGPT connection has ended: sign in again in the settings")
        raise ChatGPTError(f"OpenAI refused the sign-in ({error or r.status_code})")
    return answer


def _forget_tokens():
    _write({k: v for k, v in _read().items() if k not in TOKENS})


def disconnect() -> bool:
    """False when OpenAI did not confirm: the person can remove the app in the ChatGPT settings."""
    with _lock:
        data, confirmed = _read(), False
        if data.get("refresh_token"):
            try:
                confirmed = requests.post(REVOKE_URL, timeout=20, data={
                    "token": data["refresh_token"], "token_type_hint": "refresh_token", "client_id": data["client_id"],
                }).status_code == 200
            except requests.RequestException:
                pass
        _forget_tokens()
        return confirmed


def _access_token(renew: bool = False) -> str:
    with _lock:
        data = _read()
        if not data.get("refresh_token"):
            raise ChatGPTError("The ChatGPT connection has ended: sign in again in the settings")
        if renew or data["expires_at"] < time.time() + 300:
            answer = _token({"grant_type": "refresh_token", "client_id": data["client_id"], "refresh_token": data["refresh_token"]})
            data.update(_tokens({"refresh_token": data["refresh_token"], "id_token": data.get("id_token"), **answer}))
            _write(data)
        return data["access_token"]


# ---------- Requests ----------
def _call(method: str, path: str, **kw) -> requests.Response:
    for renew in (False, True):
        try:
            r = requests.request(method, API + path, headers={"Authorization": f"Bearer {_access_token(renew)}"}, timeout=TIMEOUT_S, **kw)
        except requests.RequestException:
            raise ChatGPTError("OpenAI cannot be reached") from None
        if r.status_code != 401:
            break
    if r.status_code >= 400:
        try:
            body = r.json()
        except (requests.RequestException, ValueError):
            body = {}
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        raise _error(error.get("code"), r.status_code, error.get("message") or body.get("detail"))
    return r


def _error(code: str | None, http: int = 0, detail="") -> ChatGPTError:
    if code == "subscription_sharing_usage_limit_exceeded":
        return ChatGPTError("The usage limit of the ChatGPT plan is reached. See chatgpt.com/settings/usage")
    if code == "subscription_sharing_user_not_eligible":
        return ChatGPTError("This ChatGPT account cannot use its plan in other apps")
    if http == 401:
        return ChatGPTError("The ChatGPT connection has ended: sign in again in the settings")
    error = ChatGPTError(f"ChatGPT: {code or http or 'error'} {str(detail or '')[:200]}".strip())
    error.refused_input = http in (400, 413, 415, 422)
    return error


def models() -> list[str]:
    try:
        return [m["slug"] for m in _call("GET", "/models").json()["models"] if m.get("visibility") == "list"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise ChatGPTError("Unexpected answer from OpenAI") from None


def complete(model: str, system: str, prompt: str, images: list[str] = ()) -> str:
    """`images`: data URLs."""
    if not model:
        offered = models()
        if not offered:
            raise ChatGPTError("This ChatGPT account cannot use its plan in other apps")
        model = offered[0]
    content = [*({"type": "input_image", "image_url": i} for i in images), {"type": "input_text", "text": prompt}]
    text = []
    with _call("POST", "/responses", stream=True, json={
        "model": model, "instructions": system, "store": False, "stream": True,
        "input": [{"role": "user", "content": content}],
    }) as r:
        try:
            for line in r.iter_lines():
                if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                    continue
                event = json.loads(line[5:])
                kind = event.get("type")
                if kind == "response.output_text.delta":
                    text.append(event["delta"])
                elif kind == "response.completed":
                    return "".join(text)
                elif kind == "response.failed":
                    error = (event.get("response") or {}).get("error") or {}
                    raise _error(error.get("code"), detail=error.get("message"))
                elif kind == "error":
                    raise _error(event.get("code"), detail=event.get("message"))
                elif kind == "response.incomplete":
                    break
        except (requests.RequestException, ValueError, KeyError):
            pass
    raise ChatGPTError("ChatGPT stopped before the end of its answer")
