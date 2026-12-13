"""Ollama client: model choice, streamed writing, JSON answers (with a schema), starting Ollama hidden.

Ollama runs requests one at a time on this PC (-np 1), and English Coach may use the same model. The same
num_ctx as English Coach is used for Gemma 4, so switching between the two apps never reloads the model."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
from typing import Iterator

import requests

from config import PREFERRED_MODELS, get_settings, log_dir
from backend.providers import cloud

log = logging.getLogger(__name__)
_start_lock = threading.Lock()
_model_lock = threading.Lock()
_chosen: str | None = None


from backend.providers.errors import AIError  # noqa: E402  (re-exported: callers use ollama.AIError)


def num_ctx_for(model: str) -> int:
    name = model.lower()
    if "gemma-4" in name or "gemma4" in name:
        return 16384          # Gemma 4: long context is cheap (sliding-window layers); same value as English Coach
    if "qwen3.5" in name or "qwen3" in name:
        return 12288
    return 8192


def frugal(model: str | None = None) -> bool:
    """True when the model is a paid cloud model: then every step spends as few tokens as it can."""
    return cloud.is_cloud(model or current_model())


def source_budget(model: str) -> int:
    """Characters of source text that fit next to the instructions and the answer."""
    if cloud.is_cloud(model):
        return 9000            # about 2.5k tokens of sources: enough for a good sheet, cheap to send
    return {16384: 26000, 12288: 18000}.get(num_ctx_for(model), 11000)


def _answers(host: str, timeout: float = 1.5) -> bool:
    try:
        requests.get(f"{host}/api/version", timeout=timeout)
        return True
    except requests.RequestException:
        return False


def _ollama_exe() -> str | None:
    local = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    return local if os.path.exists(local) else shutil.which("ollama")


def start_ollama(host: str, wait: float = 20.0) -> bool:
    """Start plain `ollama serve` hidden (never the desktop app: it opens a chat window and a tray icon)."""
    if not any(h in host for h in ("localhost", "127.0.0.1")):
        return False
    with _start_lock:
        if _answers(host):
            return True
        exe = _ollama_exe()
        if not exe:
            log.warning("Ollama is not installed")
            return False
        flags = 0x08000000 | 0x00000200 if os.name == "nt" else 0    # CREATE_NO_WINDOW | NEW_PROCESS_GROUP
        with open(log_dir() / "ollama_server.log", "ab") as out:
            kw = dict(stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=os.path.dirname(exe), close_fds=True)
            try:
                subprocess.Popen([exe, "serve"], creationflags=flags | 0x01000000, **kw)   # + leave our job
            except OSError:
                subprocess.Popen([exe, "serve"], creationflags=flags, **kw)
        log.info("Started Ollama in the background")
        end = time.time() + wait
        while time.time() < end:
            if _answers(host):
                return True
            time.sleep(0.5)
        return False


def installed_models() -> list[str]:
    try:
        resp = requests.get(f"{get_settings().ollama_host}/api/tags", timeout=3)
        resp.raise_for_status()
        return [m["name"] for m in resp.json().get("models", [])]
    except (requests.RequestException, ValueError):
        return []


def usable_models() -> list[str]:
    """Installed models that can write a study sheet (tiny models and cloud models left out)."""
    small = ("tinyllama", "phi3", "qwen2.5:3b", "gemma3:4b", "sarah-gpt", ":cloud", "llama3:latest", "embed")
    return [m for m in installed_models() if not any(s in m for s in small)]


def current_model() -> str:
    global _chosen
    with _model_lock:
        if _chosen:
            return _chosen
        saved = cloud.active()                      # the learner's last pick, kept across restarts
        if saved and (not cloud.is_cloud(saved) or saved in cloud.cloud_models()):
            _chosen = saved
            return _chosen
        wanted = get_settings().ollama_model
        have = installed_models()
        for name in ([wanted] if wanted else []) + list(PREFERRED_MODELS):
            if name in have:
                _chosen = name
                break
        if not _chosen and not have and cloud.cloud_models():
            _chosen = cloud.cloud_models()[0]       # no local model here: use a connected cloud one
        return _chosen or wanted or PREFERRED_MODELS[-1]


def reset_model() -> None:
    """Forget the pick (its cloud key was removed): the next call chooses again."""
    global _chosen
    with _model_lock:
        _chosen = None
    cloud.set_active("")


def set_model(name: str) -> None:
    global _chosen
    with _model_lock:
        _chosen = name
    cloud.set_active(name)


def _payload(model: str, messages: list[dict], *, temperature: float, stream: bool,
             schema: dict | None = None, max_tokens: int | None = None) -> dict:
    options = {"temperature": temperature, "num_ctx": num_ctx_for(model)}
    if max_tokens:
        options["num_predict"] = max_tokens
    payload = {"model": model, "messages": messages, "stream": stream, "keep_alive": "30m", "options": options}
    payload["think"] = False           # thinking models (Gemma 4, Qwen 3.5) would spend the tokens on hidden thoughts
    if schema is not None:
        payload["format"] = schema
    return payload


def _post(payload: dict, stream: bool) -> requests.Response:
    s = get_settings()
    for attempt in range(3):
        try:
            resp = requests.post(f"{s.ollama_host}/api/chat", json=payload, timeout=s.ollama_timeout, stream=stream)
        except requests.ConnectionError as exc:
            if attempt == 0 and start_ollama(s.ollama_host):
                continue
            raise AIError("Nie mogę połączyć się z Ollamą. Czy jest uruchomiona?") from exc
        except requests.Timeout as exc:
            raise AIError("Model nie odpowiedział na czas.") from exc
        if resp.status_code == 400 and "think" in payload and "think" in resp.text.lower():
            payload = {k: v for k, v in payload.items() if k != "think"}     # model without a thinking mode
            continue
        if resp.status_code == 404:
            raise AIError(f"Brak modelu {payload['model']} (ollama pull {payload['model']}).")
        if resp.status_code >= 500 and attempt < 2:
            # e.g. "CUDA error: out of memory" while another app (English Coach's voice) holds the GPU: retry
            log.warning("Ollama error %s, retrying: %s", resp.status_code, resp.text[:120])
            time.sleep(4 + 4 * attempt)
            continue
        if resp.status_code >= 400:
            raise AIError(f"Błąd Ollamy {resp.status_code}: {resp.text[:200]}")
        return resp
    raise AIError("Nie mogę połączyć się z Ollamą.")


def _log_speed(model: str, data: dict) -> None:
    count, dur = data.get("eval_count"), data.get("eval_duration")
    if count and dur:
        log.info("%s: %d tokens, %.1f tok/s, prompt %s tokens in %.1fs, load %.1fs", model, count, count / (dur / 1e9),
                 data.get("prompt_eval_count", "?"), data.get("prompt_eval_duration", 0) / 1e9,
                 data.get("load_duration", 0) / 1e9)


def stream(messages: list[dict], *, temperature: float = 0.3, max_tokens: int | None = None,
           model: str | None = None) -> Iterator[str]:
    model = model or current_model()
    if cloud.is_cloud(model):
        yield from cloud.stream(model, messages, temperature=temperature, max_tokens=max_tokens)
        return
    resp = _post(_payload(model, messages, temperature=temperature, stream=True, max_tokens=max_tokens), True)
    try:
        for line in resp.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                raise AIError(str(chunk["error"])[:200])
            token = chunk.get("message", {}).get("content", "")
            if token:
                yield token
            if chunk.get("done"):
                _log_speed(model, chunk)
                break
    finally:
        resp.close()


def complete(messages: list[dict], *, temperature: float = 0.2, max_tokens: int | None = None,
             model: str | None = None) -> str:
    return "".join(stream(messages, temperature=temperature, max_tokens=max_tokens, model=model))


def complete_json(messages: list[dict], schema: dict, *, temperature: float = 0.1, max_tokens: int | None = 2000,
                  model: str | None = None) -> dict:
    model = model or current_model()
    if cloud.is_cloud(model):
        return cloud.complete_json(model, messages, schema, temperature=temperature, max_tokens=max_tokens)
    for attempt in range(2):
        resp = _post(_payload(model, messages, temperature=temperature, stream=False, schema=schema,
                              max_tokens=max_tokens), False)
        data = resp.json()
        _log_speed(model, data)
        text = data.get("message", {}).get("content", "")
        try:
            return json.loads(text)
        except ValueError:
            log.warning("Model returned invalid JSON (attempt %d): %s", attempt + 1, text[:200])
    raise AIError("Model zwrócił niepoprawną odpowiedź.")


def warm_up() -> None:
    model = current_model()
    if cloud.is_cloud(model):
        return
    try:
        requests.post(f"{get_settings().ollama_host}/api/generate", timeout=120,
                      json={"model": model, "keep_alive": "30m", "options": {"num_ctx": num_ctx_for(model)}})
    except requests.RequestException:
        pass
