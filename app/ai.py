"""One entry point for every AI provider.

- anthropic: Claude, through the official SDK
- openai:    any server speaking the OpenAI "chat completions" format: Ollama, LM Studio,
             OpenAI, Gemini, Mistral, DeepSeek, OpenRouter...
- chatgpt:   the person's ChatGPT plan, without an API key (chatgpt.py)
"""
import base64
import json
import re
import time

import anthropic
import requests

from . import chatgpt, usage

CLAUDE_MODEL = "claude-opus-5-5"
TIMEOUT_S = 300  # local models can be slow
BUSY = (502, 503, 504, 529)
RETRY_AFTER_S = (4, 12)  # a busy server often answers a few seconds later
# Models that do not answer with text: hidden from the list (their name can still be typed)
NOT_TEXT = re.compile(r"(^|[-_/.])(embed\w*|image\w*|imagen|veo|sora|lyria|tts|audio|live|realtime|transcribe|whisper|dall|moderation|aqa|"
                      r"robotics|computer-use|deep-research|antigravity|nano-banana)([-_/.:]|$)", re.I)


class AIError(RuntimeError):
    refused_input = False  # the server refused the request itself (HTTP 4xx), e.g. pictures
    model_problem = False  # another model of the same server may answer


def ready(settings) -> bool:
    if settings.ai_provider == "openai":
        return bool(settings.ai_base_url and settings.ai_model)
    if settings.ai_provider == "chatgpt":
        return chatgpt.connected()
    return bool(settings.anthropic_api_key)


def may_use(settings, user_id: int | None) -> bool:
    """A ChatGPT plan only serves its owner (OpenAI's terms)."""
    return settings.ai_provider != "chatgpt" or (user_id is not None and chatgpt.owner_id() == user_id)


def check_user(settings, user):
    if not may_use(settings, user.id):
        raise AIError("Only the person who connected their ChatGPT account can use it")


def _headers(settings) -> dict:
    return {"Authorization": f"Bearer {settings.ai_api_key}"} if settings.ai_api_key else {}


def _url(settings, path: str) -> str:
    return settings.ai_base_url.rstrip("/") + path


def _media_type(image: bytes) -> str:
    return "image/png" if image[:4] == b"\x89PNG" else "image/webp" if image[8:12] == b"WEBP" else "image/jpeg"


def _data_url(image: bytes) -> str:
    return f"data:{_media_type(image)};base64,{base64.b64encode(image).decode()}"


def is_local(settings) -> bool:
    """A server at home, such as Ollama."""
    return settings.ai_provider == "openai" and (settings.ai_base_url or "").startswith("http://")


def complete(settings, system: str, prompt: str, images: list[bytes] = (), task: str = "other", model: str = "") -> str:
    """task: for the usage statistics. model: only this one, without the backup (OpenAI format)."""
    if not ready(settings):
        raise AIError("No AI is configured")
    if settings.ai_provider == "openai":
        text = _openai(settings, system, prompt, images, task, model)
    else:
        text = (_chatgpt if settings.ai_provider == "chatgpt" else _claude)(settings, system, prompt, images, task)
    # Local reasoning models write their thoughts before the answer
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    if not text:
        raise AIError("The AI returned an empty answer")
    return text


def _claude(settings, system: str, prompt: str, images, task: str) -> str:
    content = [{"type": "image", "source": {"type": "base64", "media_type": _media_type(i), "data": base64.b64encode(i).decode()}}
               for i in images]
    model = settings.ai_model if (settings.ai_model or "").startswith("claude-") else CLAUDE_MODEL
    resp = anthropic.Anthropic(api_key=settings.anthropic_api_key).beta.messages.create(
        model=model,
        max_tokens=16000,
        system=system,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": [*content, {"type": "text", "text": prompt}]}],
    )
    usage.add("claude", model, task, resp.usage.input_tokens or 0, resp.usage.output_tokens or 0)
    if resp.stop_reason == "refusal":
        raise AIError("The AI declined to answer")
    return "".join(b.text for b in resp.content if b.type == "text")


def _request(settings, method: str, path: str, timeout: int, waits=RETRY_AFTER_S, **kw) -> requests.Response:
    for wait in (*waits, None):
        r = _send(settings, method, path, timeout, **kw)
        if r.status_code not in BUSY or wait is None:
            break
        time.sleep(wait)
    if r.status_code < 400:
        return r
    detail = _detail(r)
    # Google answers 400 to a wrong key
    if r.status_code == 401 or (r.status_code == 400 and re.search(r"(api|auth).?key", detail, re.I)):
        raise AIError("The API key is not valid: copy it again")
    if r.status_code in BUSY:
        raise _model_error("The AI is overloaded for now: try again in a few minutes, or choose another model")
    if r.status_code == 429:
        raise _model_error("The usage limit of this AI is reached: try again later, or choose another model")
    error = AIError(f"AI server HTTP {r.status_code}: {detail[:200]}")
    # Ollama answers 500 when a model cannot read pictures
    error.refused_input = r.status_code in (400, 404, 415, 422, 500)
    error.model_problem = r.status_code == 404  # retired model
    raise error


def _model_error(text: str) -> AIError:
    error = AIError(text)
    error.model_problem = True
    return error


def _send(settings, method: str, path: str, timeout: int, **kw) -> requests.Response:
    try:
        return requests.request(method, _url(settings, path), headers=_headers(settings), timeout=timeout, **kw)
    except requests.Timeout:
        raise _model_error("The AI server took too long to answer") from None
    except (requests.exceptions.InvalidHeader, UnicodeError):
        raise AIError("The API key is not valid: copy it again") from None
    except requests.RequestException as e:
        if "NameResolution" in str(e) or "name resolution" in str(e):
            raise AIError("The name of the AI server was not found: check the address, and the internet access of Trend Tracker") from None
        raise AIError("The AI server cannot be reached") from None


def _detail(r: requests.Response) -> str:
    """The explanation of an error, whatever the server puts around it."""
    try:
        body = r.json()
        body = body[0] if isinstance(body, list) else body  # Google
        error = body["error"]
        return str(error["message"] if isinstance(error, dict) else error)
    except (ValueError, KeyError, IndexError, TypeError):
        return r.text


def _openai(settings, system: str, prompt: str, images, task: str, only: str = "") -> str:
    """Asks the model, then the backup one when the first is overloaded, at its limit or retired."""
    backup = getattr(settings, "ai_backup_model", "") or ""
    if only or not backup or backup == settings.ai_model:
        return _ask(settings, only or settings.ai_model, system, prompt, images, task)
    try:
        if (text := _ask(settings, settings.ai_model, system, prompt, images, task, RETRY_AFTER_S[:1])).strip():
            return text
    except AIError as e:
        if not e.model_problem:
            raise
        print(f"[ai] {settings.ai_model} did not answer, {backup} is asked instead: {e}", flush=True)
    return _ask(settings, backup, system, prompt, images, task)


def _ask(settings, model: str, system: str, prompt: str, images, task: str, waits=RETRY_AFTER_S) -> str:
    content = prompt if not images else [
        *({"type": "image_url", "image_url": {"url": _data_url(i)}} for i in images),
        {"type": "text", "text": prompt}]
    r = _request(settings, "POST", "/chat/completions", TIMEOUT_S, waits, json={
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
    })
    try:
        data = r.json()
        text = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError):
        raise AIError("Unexpected answer from the AI server") from None
    count = data.get("usage") or {}
    asked = count.get("prompt_tokens") or 0
    # Google leaves the thoughts out of completion_tokens, but they are paid
    answered = max(count.get("completion_tokens") or 0, (count.get("total_tokens") or 0) - asked)
    usage.add("local" if is_local(settings) else "api", model, task, asked, answered)
    return text


def _chatgpt(settings, system: str, prompt: str, images, task: str) -> str:
    try:
        text = chatgpt.complete(settings.ai_model, system, prompt, [_data_url(i) for i in images])
        usage.add("chatgpt", settings.ai_model or "ChatGPT", task)
        return text
    except chatgpt.ChatGPTError as e:
        error = AIError(str(e))
        error.refused_input = e.refused_input
        raise error from None


def models(settings) -> list[str]:
    """Models offered by an OpenAI-compatible server (for Ollama: the installed ones)."""
    if settings.ai_provider == "chatgpt":
        return chatgpt.models()
    r = _request(settings, "GET", "/models", 20)
    try:
        names = sorted(m["id"].removeprefix("models/") for m in r.json()["data"])
        return [n for n in names if not NOT_TEXT.search(n)] or names
    except (ValueError, KeyError, TypeError):
        raise AIError("Unexpected answer from the AI server") from None


def parse_json_object(text: str) -> dict:
    """First JSON object of an answer, even wrapped in prose or a code block."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1])
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}
