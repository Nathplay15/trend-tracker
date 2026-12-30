"""One entry point for every AI provider.

- anthropic: Claude, through the official SDK
- openai:    any server speaking the OpenAI "chat completions" format: Ollama, LM Studio,
             OpenAI, Gemini, Mistral, DeepSeek, OpenRouter...
- chatgpt:   the person's ChatGPT plan, without an API key (chatgpt.py)
"""
import base64
import json
import re

import anthropic
import requests

from . import chatgpt

CLAUDE_MODEL = "claude-opus-5-5"
TIMEOUT_S = 300  # local models can be slow


class AIError(RuntimeError):
    refused_input = False  # the server refused the request itself (HTTP 4xx), e.g. pictures


def ready(settings) -> bool:
    if settings.ai_provider == "openai":
        return bool(settings.ai_base_url and settings.ai_model)
    if settings.ai_provider == "chatgpt":
        return chatgpt.connected()
    return bool(settings.anthropic_api_key)


def may_use(settings, user_id: int | None) -> bool:
    """A ChatGPT plan only serves its owner (OpenAI's terms)."""
    return settings.ai_provider != "chatgpt" or chatgpt.owner_id() == user_id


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


def complete(settings, system: str, prompt: str, images: list[bytes] = ()) -> str:
    if not ready(settings):
        raise AIError("No AI is configured")
    ask = {"openai": _openai, "chatgpt": _chatgpt}.get(settings.ai_provider, _claude)
    text = ask(settings, system, prompt, images)
    # Local reasoning models write their thoughts before the answer
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    if not text:
        raise AIError("The AI returned an empty answer")
    return text


def _claude(settings, system: str, prompt: str, images) -> str:
    content = [{"type": "image", "source": {"type": "base64", "media_type": _media_type(i), "data": base64.b64encode(i).decode()}}
               for i in images]
    resp = anthropic.Anthropic(api_key=settings.anthropic_api_key).beta.messages.create(
        model=settings.ai_model if (settings.ai_model or "").startswith("claude-") else CLAUDE_MODEL,
        max_tokens=16000,
        system=system,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": [*content, {"type": "text", "text": prompt}]}],
    )
    if resp.stop_reason == "refusal":
        raise AIError("The AI declined to answer")
    return "".join(b.text for b in resp.content if b.type == "text")


def _openai(settings, system: str, prompt: str, images) -> str:
    content = prompt if not images else [
        *({"type": "image_url", "image_url": {"url": _data_url(i)}} for i in images),
        {"type": "text", "text": prompt}]
    try:
        r = requests.post(_url(settings, "/chat/completions"), headers=_headers(settings), timeout=TIMEOUT_S, json={
            "model": settings.ai_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        })
    except requests.Timeout:
        raise AIError("The AI server took too long to answer") from None
    except requests.RequestException:
        raise AIError("The AI server cannot be reached") from None
    if r.status_code >= 400:
        error = AIError(f"AI server HTTP {r.status_code}: {r.text[:200]}")
        # Ollama answers 500 when a model cannot read pictures
        error.refused_input = r.status_code in (400, 404, 415, 422, 500)
        raise error
    try:
        return r.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError):
        raise AIError("Unexpected answer from the AI server") from None


def _chatgpt(settings, system: str, prompt: str, images) -> str:
    try:
        return chatgpt.complete(settings.ai_model, system, prompt, [_data_url(i) for i in images])
    except chatgpt.ChatGPTError as e:
        error = AIError(str(e))
        error.refused_input = e.refused_input
        raise error from None


def models(settings) -> list[str]:
    """Models offered by an OpenAI-compatible server (for Ollama: the installed ones)."""
    if settings.ai_provider == "chatgpt":
        return chatgpt.models()
    try:
        r = requests.get(_url(settings, "/models"), headers=_headers(settings), timeout=15)
        r.raise_for_status()
        return sorted(m["id"].removeprefix("models/") for m in r.json()["data"])
    except requests.RequestException:
        raise AIError("The AI server cannot be reached") from None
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
