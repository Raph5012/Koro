"""Functions the page calls (eel.expose). Errors come back as {"error": "..."} instead of exceptions."""
from __future__ import annotations

import logging
import threading
from functools import wraps

import eel

from backend.db.session import session_scope
from backend.providers import cloud, ollama
from backend.services import quiz_service, roadmap_service, section_service, sheet_service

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


def _quiz_emitter(topic_id: int):
    def emit(kind: str, data: dict) -> None:
        try:
            eel.quiz_event(topic_id, kind, data)()
        except Exception:
            pass
    return emit


def _road_emitter(section_id: int):
    def emit(kind: str, data: dict) -> None:
        try:
            eel.roadmap_event(section_id, kind, data)()
        except Exception:
            pass
    return emit


def register() -> None:
    @eel.expose
    @_safe
    def topics_list():
        topics = sheet_service.list_topics()
        with session_scope() as s:
            m = roadmap_service.mastery(s)
        return [{**t, "mastered": m.get(t["id"], {}).get("mastered", False)} for t in topics]

    @eel.expose
    @_safe
    def topic_get(topic_id):
        return sheet_service.get_topic(int(topic_id)) or {"error": "Nie ma takiego tematu."}

    @eel.expose
    @_safe
    def topic_create(query, lang="pl", depth="normal", section_id=None, node_id=None):
        topic = sheet_service.create_topic(query, lang, depth, section_id)
        if node_id:
            roadmap_service.link_topic(int(node_id), topic["id"])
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
        cur = ollama.current_model()
        models = ollama.usable_models() + cloud.cloud_models()
        if cur not in models:
            models.append(cur)
        return {"models": models, "current": cur, "labels": {m: cloud.label(m) for m in models if cloud.is_cloud(m)}}

    @eel.expose
    @_safe
    def model_set(name):
        ollama.set_model(name)
        return {"current": name}

    # ---------- cloud models through the learner's own API keys ----------
    @eel.expose
    @_safe
    def cloud_status():
        return {"providers": cloud.status(), "current": ollama.current_model()}

    @eel.expose
    @_safe
    def cloud_connect(provider, key):
        info = cloud.connect(provider, key)
        if not ollama.usable_models() or not ollama.installed_models():
            ollama.set_model(f"{provider}:{info['model']}")       # no local model here: start using it right away
        return {"provider": info, "current": ollama.current_model()}

    @eel.expose
    @_safe
    def cloud_disconnect(provider):
        cloud.disconnect(provider)
        if ollama.current_model().startswith(provider + ":"):
            ollama.reset_model()
        return {"current": ollama.current_model()}

    @eel.expose
    @_safe
    def cloud_choose(provider, model):
        cloud.choose(provider, model)
        if ollama.current_model().startswith(provider + ":"):
            ollama.set_model(f"{provider}:{model}")
        return {"current": ollama.current_model()}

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
        return {"ai": bool(ollama.installed_models()) or cloud.is_cloud(ollama.current_model()), "db": db_ok, "model": ollama.current_model(),
                "typical_seconds": sheet_service.typical_seconds() if db_ok else None}

    # ---------- quizzes ----------
    @eel.expose
    @_safe
    def quiz_prepare(topic_id):
        return quiz_service.prepare(int(topic_id))

    @eel.expose
    @_safe
    def quiz_generate_model(topic_id):
        topic_id = int(topic_id)
        threading.Thread(target=quiz_service.generate_model_questions, args=(topic_id, _quiz_emitter(topic_id)),
                         daemon=True, name=f"quiz-{topic_id}").start()
        return {"ok": True}

    @eel.expose
    @_safe
    def quiz_session(topic_id, n=10):
        return quiz_service.session(int(topic_id), int(n))

    @eel.expose
    @_safe
    def quiz_answer(item_id, answer):
        return quiz_service.check(int(item_id), answer)

    @eel.expose
    @_safe
    def quiz_stats():
        return quiz_service.stats()

    # ---------- phone ----------
    @eel.expose
    @_safe
    def phone_info():
        """Address, PIN and QR code for the phone on the same Wi-Fi."""
        from config import get_settings
        from backend import phone_access
        settings = get_settings()
        if not settings.phone_access:
            return {"enabled": False}
        return {"enabled": True, **phone_access.info(settings.app_port)}

    @eel.expose
    @_safe
    def phone_new_pin():
        from backend import phone_access
        phone_access.new_pin()
        return phone_info()

    @eel.expose
    @_safe
    def quit_app():
        """Stops the server (it keeps running after the window closes, so the phone still works)."""
        import os
        log.info("Shut down from the app")
        threading.Timer(0.5, lambda: os._exit(0)).start()
        return {"ok": True}

    # ---------- sections ----------
    @eel.expose
    @_safe
    def sections_list():
        prog = roadmap_service.all_progress()
        return [{**x, "progress": prog.get(x["id"])} for x in section_service.list_sections()]

    @eel.expose
    @_safe
    def section_save(name, icon="book", color="gray", section_id=None):
        return section_service.save_section(name, icon, color, int(section_id) if section_id else None)

    @eel.expose
    @_safe
    def section_delete(section_id):
        section_service.delete_section(int(section_id))
        return {"ok": True}

    @eel.expose
    @_safe
    def topic_move(topic_id, section_id=None):
        section_service.move_topic(int(topic_id), int(section_id) if section_id else None)
        return {"ok": True}

    # ---------- learning map ----------
    @eel.expose
    @_safe
    def roadmap_get(section_id):
        return roadmap_service.get_roadmap(int(section_id))

    @eel.expose
    @_safe
    def roadmap_generate(section_id, goals, level="zero"):
        section_id = int(section_id)
        threading.Thread(target=roadmap_service.generate, args=(section_id, list(goals or []), level,
                                                                _road_emitter(section_id)), daemon=True).start()
        return {"ok": True}

    @eel.expose
    @_safe
    def roadmap_expand(node_id, section_id):
        threading.Thread(target=roadmap_service.expand, args=(int(node_id), _road_emitter(int(section_id))),
                         daemon=True).start()
        return {"ok": True}

    @eel.expose
    @_safe
    def roadmap_known(node_id, known=True):
        roadmap_service.set_known(int(node_id), bool(known))
        return {"ok": True}

    @eel.expose
    @_safe
    def roadmap_learn(node_id, depth="normal", lang="pl"):
        """Makes the lesson (sheet) for a node of the map and links them."""
        query, section_id = roadmap_service.node_query(int(node_id))
        topic = sheet_service.create_topic(query, lang, depth, section_id)
        roadmap_service.link_topic(int(node_id), topic["id"])
        threading.Thread(target=sheet_service.generate, args=(topic["id"], _emitter(topic["id"])),
                         daemon=True, name=f"sheet-{topic['id']}").start()
        return topic

    @eel.expose
    @_safe
    def section_suggestions(section_id):
        section_id = int(section_id)
        out = roadmap_service.suggestions(section_id)
        if not out["items"] and not out.get("from_map") and not out.get("busy"):
            threading.Thread(target=roadmap_service.generate_suggestions,
                             args=(section_id, _road_emitter(section_id)), daemon=True).start()
            out["busy"] = True
        return out
