"""Functions the page calls (eel.expose). Errors come back as {"error": "..."} instead of exceptions."""
from __future__ import annotations

import logging
import threading
from functools import wraps

import eel

from backend.providers import ollama
from backend.services import sheet_service

log = logging.getLogger(__name__)


def _safe(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception as exc:          # noqa: BLE001
            log.exception("%s failed", fn.__name__)
            return {"error": f"Błąd: {exc}"}
    return wrapper


def _emitter(topic_id: int):
    def emit(kind: str, data: dict) -> None:
        try:
            eel.sheet_event(topic_id, kind, data)()
        except Exception:                 # page closed or reloading: the sheet is still saved
            pass
    return emit


def register() -> None:
    @eel.expose
    @_safe
    def topics_list():
        return sheet_service.list_topics()

    @eel.expose
    @_safe
    def topic_get(topic_id):
        return sheet_service.get_topic(int(topic_id)) or {"error": "Nie ma takiego tematu."}

    @eel.expose
    @_safe
    def topic_create(query, lang="pl", depth="normal"):
        topic = sheet_service.create_topic(query, lang, depth)
        threading.Thread(target=sheet_service.generate, args=(topic["id"], _emitter(topic["id"])),
                         daemon=True, name=f"sheet-{topic['id']}").start()
        return topic

    @eel.expose
    @_safe
    def topic_regenerate(topic_id):
        topic_id = int(topic_id)
        threading.Thread(target=sheet_service.generate, args=(topic_id, _emitter(topic_id)), daemon=True).start()
        return {"ok": True}

    @eel.expose
    @_safe
    def topic_delete(topic_id):
        sheet_service.delete_topic(int(topic_id))
        return {"ok": True}

    @eel.expose
    @_safe
    def sheet_save_markdown(sheet_id, markdown):
        sheet_service.save_markdown(int(sheet_id), markdown)
        return {"ok": True}

    @eel.expose
    @_safe
    def mermaid_fix(code):
        return {"code": sheet_service.fix_mermaid(code)}

    @eel.expose
    @_safe
    def models_info():
        return {"models": ollama.usable_models(), "current": ollama.current_model()}

    @eel.expose
    @_safe
    def model_set(name):
        ollama.set_model(name)
        return {"current": name}

    @eel.expose
    @_safe
    def status():
        from backend.db.session import get_engine
        from sqlalchemy import text
        db_ok = True
        try:
            with get_engine().connect() as c:
                c.execute(text("select 1"))
        except Exception:
            db_ok = False
        return {"ai": bool(ollama.installed_models()), "db": db_ok, "model": ollama.current_model()}
