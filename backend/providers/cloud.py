"""Cloud models through the learner's own API keys: DeepSeek, OpenAI (ChatGPT) and Anthropic (Claude).

A cloud model is named "<provider>:<model>", e.g. "deepseek:deepseek-v4-flash", so it sits in the same model list as
the local Ollama models. Keys are stored in %LOCALAPPDATA%\\LearningApp\\cloud.json, encrypted with Windows DPAPI
(only this Windows user can read them), and never sent to the page: the page only learns which providers are on.

Cloud tokens cost money, so callers ask `frugal(model)` and then use fewer sources and one verification pass."""
from __future__ import annotations

import base64
import json
import logging
import os
import threading
from typing import Iterator

import requests

from backend.providers.errors import AIError
from config import data_dir

log = logging.getLogger(__name__)
_lock = threading.Lock()

PROVIDERS = {
    "deepseek": {"name": "DeepSeek", "base": "https://api.deepseek.com", "kind": "openai",
                 "prefer": ("flash", "chat", "v4")},
    "openai": {"name": "ChatGPT", "base": "https://api.openai.com/v1", "kind": "openai",
               "prefer": ("mini",)},
    "anthropic": {"name": "Claude", "base": "https://api.anthropic.com/v1", "kind": "anthropic",
                  "prefer": ("haiku",)},
}
# models that cannot write text for us (pictures, speech, embeddings, moderation, realtime...)
_SKIP = ("embed", "image", "dall", "tts", "whisper", "audio", "realtime", "moderation", "transcribe", "search",
         "codex", "computer", "babbage", "davinci", "instruct", "vision", "sora", "nano", "reasoner")


class CloudError(AIError):
    pass


# ---------- keys, encrypted for this Windows user ----------
def _dpapi(data: bytes, encrypt: bool) -> bytes:
    if os.name != "nt":
        return data
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x01, ctypes.byref(out)):   # 0x01: no UI
        raise CloudError("Nie mogę odczytać zapisanego klucza.")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _path():
    return data_dir() / "cloud.json"


def _load() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    _path().write_text(json.dumps(data, indent=1), encoding="utf-8")


def _key(provider: str) -> str:
    entry = _load().get(provider) or {}
    if not entry.get("key"):
        raise CloudError(f"Brak klucza API dla {PROVIDERS[provider]['name']}.")
    return _dpapi(base64.b64decode(entry["key"]), False).decode()


def active() -> str:
    return _load().get("_active", "")


def set_active(model: str) -> None:
    with _lock:
        data = _load()
        data["_active"] = model
        _save(data)


def status() -> list[dict]:
    """What the settings panel shows: no keys, only whether one is saved, its last 4 characters and the models."""
    data = _load()
    out = []
    for pid, p in PROVIDERS.items():
        e = data.get(pid) or {}
        out.append({"id": pid, "name": p["name"], "connected": bool(e.get("key")), "hint": e.get("hint", ""),
                    "models": e.get("models", []), "model": e.get("model", "")})
    return out


def connect(provider: str, key: str) -> dict:
    """Check the key by listing the provider's models (costs no tokens), then save it encrypted."""
    if provider not in PROVIDERS:
        raise CloudError("Nieznany dostawca.")
    key = key.strip()
    if len(key) < 10:
        raise CloudError("To nie wygląda na klucz API.")
    models = list_models(provider, key)
    if not models:
        raise CloudError("Klucz działa, ale nie widzę żadnego modelu do pisania tekstu.")
    with _lock:
        data = _load()
        data[provider] = {"key": base64.b64encode(_dpapi(key.encode(), True)).decode(), "hint": key[-4:],
                          "models": models, "model": pick_default(provider, models)}
        _save(data)
    return next(s for s in status() if s["id"] == provider)


def disconnect(provider: str) -> None:
    with _lock:
        data = _load()
        data.pop(provider, None)
        _save(data)


def choose(provider: str, model: str) -> None:
    with _lock:
        data = _load()
        if provider in data:
            data[provider]["model"] = model
            _save(data)


def pick_default(provider: str, models: list[str]) -> str:
    """The cheap everyday model of each provider: DeepSeek's flash/chat, OpenAI's newest mini, Claude Haiku."""
    for word in PROVIDERS[provider]["prefer"]:
        hits = [m for m in models if word in m.lower()]
        if hits:
            return sorted(hits, reverse=True)[0]
    return models[0]


def list_models(provider: str, key: str) -> list[str]:
    p = PROVIDERS[provider]
    try:
        resp = requests.get(f"{p['base']}/models", headers=_headers(provider, key), timeout=15)
    except requests.RequestException as exc:
        raise CloudError(f"Nie mogę połączyć się z {p['name']} (brak internetu?).") from exc
    if resp.status_code in (401, 403):
        raise CloudError(f"{p['name']} nie przyjął tego klucza.")
    if resp.status_code >= 400:
        raise CloudError(f"{p['name']}: błąd {resp.status_code}.")
    ids = [m.get("id", "") for m in resp.json().get("data", [])]
    ids = [i for i in ids if i and not any(s in i.lower() for s in _SKIP)]
    if provider == "openai":
        ids = [i for i in ids if i.startswith(("gpt", "o", "chatgpt"))]
    return sorted(set(ids), reverse=True)


def cloud_models() -> list[str]:
    """Connected providers' chosen models, as "<provider>:<model>" names for the model list."""
    return [f"{s['id']}:{s['model']}" for s in status() if s["connected"] and s["model"]]


def is_cloud(model: str | None) -> bool:
    return bool(model) and model.split(":", 1)[0] in PROVIDERS


frugal = is_cloud          # a cloud model costs tokens: callers use fewer sources and one verification pass


def label(model: str) -> str:
    pid, _, name = model.partition(":")
    return f"{PROVIDERS[pid]['name']} · {name}" if pid in PROVIDERS else model


# ---------- requests ----------
def _headers(provider: str, key: str) -> dict:
    if PROVIDERS[provider]["kind"] == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _split(model: str) -> tuple[str, str, str]:
    pid, _, name = model.partition(":")
    return pid, name, _key(pid)


def _post(provider: str, url: str, key: str, body: dict, stream: bool) -> requests.Response:
    name = PROVIDERS[provider]["name"]
    try:
        resp = requests.post(url, headers=_headers(provider, key), json=body, timeout=(15, 180), stream=stream)
    except requests.RequestException as exc:
        raise CloudError(f"Nie mogę połączyć się z {name} (brak internetu?).") from exc
    if resp.status_code in (401, 403):
        raise CloudError(f"{name} odrzucił klucz API. Podłącz go ponownie w ustawieniach.")
    if resp.status_code == 402 or (resp.status_code == 429 and "quota" in resp.text.lower()):
        raise CloudError(f"{name}: brak środków na koncie API.")
    if resp.status_code >= 400:
        raise CloudError(f"{name}: błąd {resp.status_code}: {resp.text[:160]}")
    return resp


def _anthropic_body(name: str, messages: list[dict], temperature: float, max_tokens: int | None) -> dict:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
    body = {"model": name, "messages": rest, "max_tokens": max_tokens or 2000, "temperature": temperature}
    if system:
        body["system"] = system
    return body


def _openai_body(pid: str, name: str, messages: list[dict], temperature: float, max_tokens: int | None) -> dict:
    body = {"model": name, "messages": messages}
    if pid == "deepseek" or not name.startswith(("o1", "o3", "o4", "gpt-5", "gpt-6")):   # reasoning models: default only
        body["temperature"] = temperature
    if max_tokens:
        body["max_tokens" if pid == "deepseek" else "max_completion_tokens"] = max_tokens
    return body


def _usage(model: str, inp, out) -> None:
    log.info("%s: %s tokens in, %s out", model, inp, out)


def stream(model: str, messages: list[dict], *, temperature: float = 0.3, max_tokens: int | None = None) -> Iterator[str]:
    pid, name, key = _split(model)
    p = PROVIDERS[pid]
    if p["kind"] == "anthropic":
        body = {**_anthropic_body(name, messages, temperature, max_tokens), "stream": True}
        resp = _post(pid, f"{p['base']}/messages", key, body, True)
    else:
        body = {**_openai_body(pid, name, messages, temperature, max_tokens), "stream": True}
        if pid == "openai":
            body["stream_options"] = {"include_usage": True}
        resp = _post(pid, f"{p['base']}/chat/completions", key, body, True)
    try:
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            data = raw[5:].strip()
            if data == "[DONE]":
                break
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            if p["kind"] == "anthropic":
                if ev.get("type") == "content_block_delta":
                    text = ev.get("delta", {}).get("text", "")
                    if text:
                        yield text
                elif ev.get("type") == "message_delta" and ev.get("usage"):
                    _usage(model, "?", ev["usage"].get("output_tokens"))
                elif ev.get("type") == "error":
                    raise CloudError(str(ev.get("error", {}).get("message", "błąd"))[:200])
            else:
                for ch in ev.get("choices") or []:
                    text = (ch.get("delta") or {}).get("content") or ""
                    if text:
                        yield text
                if ev.get("usage"):
                    _usage(model, ev["usage"].get("prompt_tokens"), ev["usage"].get("completion_tokens"))
    finally:
        resp.close()


def complete(model: str, messages: list[dict], *, temperature: float = 0.2, max_tokens: int | None = None) -> str:
    return "".join(stream(model, messages, temperature=temperature, max_tokens=max_tokens))


def complete_json(model: str, messages: list[dict], schema: dict, *, temperature: float = 0.1,
                  max_tokens: int | None = 2000) -> dict:
    pid, name, key = _split(model)
    p = PROVIDERS[pid]
    if p["kind"] == "anthropic":
        # a forced tool call returns arguments that follow the schema
        body = _anthropic_body(name, messages, temperature, max_tokens)
        body["tools"] = [{"name": "answer", "description": "Zwróć odpowiedź.", "input_schema": schema}]
        body["tool_choice"] = {"type": "tool", "name": "answer"}
        data = _post(pid, f"{p['base']}/messages", key, body, False).json()
        u = data.get("usage", {})
        _usage(model, u.get("input_tokens"), u.get("output_tokens"))
        for block in data.get("content", []):
            if block.get("type") == "tool_use":
                return block.get("input") or {}
        raise CloudError("Model zwrócił niepoprawną odpowiedź.")
    msgs = [dict(m) for m in messages]
    if pid == "openai":
        body = _openai_body(pid, name, msgs, temperature, max_tokens)
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": False}}
    else:
        # DeepSeek's JSON mode takes no schema: the schema goes into the system message, compact
        msgs[0]["content"] += "\n\nOdpowiedz wyłącznie obiektem JSON zgodnym z tym schematem:\n" + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        body = _openai_body(pid, name, msgs, temperature, max_tokens)
        body["response_format"] = {"type": "json_object"}
    for attempt in range(2):
        data = _post(pid, f"{p['base']}/chat/completions", key, body, False).json()
        u = data.get("usage", {})
        _usage(model, u.get("prompt_tokens"), u.get("completion_tokens"))
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        try:
            return json.loads(text)
        except ValueError:
            log.warning("Cloud model returned invalid JSON (attempt %d): %s", attempt + 1, text[:200])
    raise CloudError("Model zwrócił niepoprawną odpowiedź.")
