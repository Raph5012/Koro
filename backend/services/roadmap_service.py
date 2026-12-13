"""Learning map of a section: the learner names goals, the model lays out stages (branches) of lessons in learning
order, and each lesson can be opened up into deeper sub-lessons. Progress per lesson: "known" (marked by the
learner) or "mastered" (its quiz went well), so the map shows what is already learned."""
from __future__ import annotations

import logging
import threading
from datetime import date

from backend import prompts
from backend.db.session import session_scope
from backend.models import Attempt, RoadmapNode, Section, Sheet, Topic
from backend.providers import gentle, ollama

log = logging.getLogger(__name__)
MASTER_MIN_ANSWERS = 8          # answers needed before a lesson can count as mastered
MASTER_ACCURACY = 80            # % right in the last MASTER_WINDOW answers
MASTER_WINDOW = 20
_busy: set[tuple[str, int]] = set()
_busy_lock = threading.Lock()


def _claim(kind: str, key: int) -> bool:
    with _busy_lock:
        if (kind, key) in _busy:
            return False
        _busy.add((kind, key))
        return True


def _release(kind: str, key: int) -> None:
    with _busy_lock:
        _busy.discard((kind, key))


def busy(kind: str, key: int) -> bool:
    return (kind, key) in _busy


# ---------- progress ----------
def mastery(s, topic_ids=None) -> dict[int, dict]:
    """Per topic: whether its sheet is ready, answers, accuracy of the recent answers, mastered."""
    q = s.query(Attempt.topic_id, Attempt.score).order_by(Attempt.id.desc())
    if topic_ids is not None:
        if not topic_ids:
            return {}
        q = q.filter(Attempt.topic_id.in_(topic_ids))
    recent: dict[int, list[float]] = {}
    count: dict[int, int] = {}
    for tid, score in q.all():
        count[tid] = count.get(tid, 0) + 1
        if len(recent.setdefault(tid, [])) < MASTER_WINDOW:
            recent[tid].append(score)
    sq = s.query(Sheet.topic_id, Sheet.status).order_by(Sheet.id)
    if topic_ids is not None:
        sq = sq.filter(Sheet.topic_id.in_(topic_ids))
    ready = {tid: st == "ready" for tid, st in sq.all()}         # newest sheet wins
    out = {}
    for tid in set(ready) | set(count):
        acc = round(100 * sum(recent[tid]) / len(recent[tid])) if recent.get(tid) else None
        out[tid] = {"ready": ready.get(tid, False), "answers": count.get(tid, 0), "accuracy": acc,
                    "mastered": count.get(tid, 0) >= MASTER_MIN_ANSWERS and (acc or 0) >= MASTER_ACCURACY}
    return out


def _state(node: RoadmapNode, m: dict) -> str:
    if node.status == "known":
        return "known"
    info = m.get(node.topic_id) if node.topic_id else None
    if info and info["mastered"]:
        return "mastered"
    if node.topic_id:
        return "learning"
    return ""


def progress(section_id: int) -> dict:
    with session_scope() as s:
        nodes = s.query(RoadmapNode).filter(RoadmapNode.section_id == section_id,
                                            RoadmapNode.parent_id.isnot(None)).all()
        m = mastery(s, [n.topic_id for n in nodes if n.topic_id])
        done = sum(1 for n in nodes if _state(n, m) in ("known", "mastered"))
        return {"done": done, "total": len(nodes)}


def all_progress() -> dict[int, dict]:
    with session_scope() as s:
        nodes = s.query(RoadmapNode).filter(RoadmapNode.parent_id.isnot(None)).all()
        m = mastery(s, [n.topic_id for n in nodes if n.topic_id])
        out: dict[int, dict] = {}
        for n in nodes:
            p = out.setdefault(n.section_id, {"done": 0, "total": 0})
            p["total"] += 1
            p["done"] += _state(n, m) in ("known", "mastered")
        return out


# ---------- reading the map ----------
def get_roadmap(section_id: int) -> dict:
    with session_scope() as s:
        sec = s.get(Section, section_id)
        if not sec:
            raise ValueError("Nie ma takiej sekcji.")
        nodes = (s.query(RoadmapNode).filter(RoadmapNode.section_id == section_id)
                 .order_by(RoadmapNode.position, RoadmapNode.id).all())
        m = mastery(s, [n.topic_id for n in nodes if n.topic_id])
        titles = dict(s.query(Topic.id, Topic.title).filter(Topic.section_id == section_id).all())
        kids: dict[int | None, list[RoadmapNode]] = {}
        for n in nodes:
            kids.setdefault(n.parent_id, []).append(n)

        def node_dict(n: RoadmapNode) -> dict:
            info = m.get(n.topic_id, {}) if n.topic_id else {}
            return {"id": n.id, "title": n.title, "summary": n.summary, "state": _state(n, m),
                    "known": n.status == "known", "topic_id": n.topic_id, "topic_title": titles.get(n.topic_id),
                    "ready": info.get("ready", False), "answers": info.get("answers", 0),
                    "accuracy": info.get("accuracy"), "children": [node_dict(c) for c in kids.get(n.id, [])]}

        branches = [{"id": b.id, "title": b.title, "goal": b.summary,
                     "nodes": [node_dict(n) for n in kids.get(b.id, [])]} for b in kids.get(None, [])]
        flat = []

        def walk(items):
            for x in items:
                flat.append(x)
                walk(x["children"])
        for b in branches:
            walk(b["nodes"])
        nxt = next((x["id"] for x in flat if x["state"] not in ("known", "mastered")), None)
        return {"section_id": sec.id, "goals": sec.goals or [], "level": sec.level or "", "branches": branches,
                "done": sum(1 for x in flat if x["state"] in ("known", "mastered")), "total": len(flat),
                "next_id": nxt, "busy": busy("map", sec.id)}


def suggestions(section_id: int) -> dict:
    """Lesson ideas for the start screen: the next lessons of the map, or ideas made for this section."""
    road = get_roadmap(section_id)
    out = []

    def walk(items):
        for x in items:
            if not x["topic_id"] and x["state"] != "known":
                out.append({"title": x["title"], "summary": x["summary"], "node_id": x["id"]})
            walk(x["children"])
    for b in road["branches"]:
        walk(b["nodes"])
    if out:
        return {"items": out[:8], "from_map": True}
    with session_scope() as s:
        sec = s.get(Section, section_id)
        have = {t.lower() for (t,) in s.query(Topic.title).filter(Topic.section_id == section_id).all()}
        items = [x for x in (sec.suggestions or []) if x.get("title", "").lower() not in have]
    return {"items": items[:8], "from_map": False, "busy": busy("suggest", section_id)}


# ---------- making the map ----------
def _clean(items, limit: int) -> list[dict]:
    out, seen = [], set()
    for x in items or []:
        if not isinstance(x, dict):
            continue
        title = " ".join(str(x.get("title", "")).split())[:200]
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        out.append({"title": title, "summary": " ".join(str(x.get("summary", "")).split())[:400]})
    return out[:limit]


def _hints(section: str, goals: list[str]) -> str:
    """A few search snippets about how people learn this, so the order follows real curricula."""
    try:
        from backend.research.web import search_many
        queries = [f"{section} {g} czego się nauczyć od podstaw" for g in goals[:3]] or [f"{section} plan nauki"]
        results = search_many(queries)[:8]
        return "\n".join(f"- {r['title']}: {r['snippet']}" for r in results if r.get("snippet"))[:3500]
    except Exception as exc:              # noqa: BLE001 - the map can be made without them
        log.info("Roadmap hints skipped: %s", exc)
        return ""


def generate(section_id: int, goals: list[str], level: str, emit=lambda kind, data: None) -> None:
    goals = [" ".join(str(g).split())[:200] for g in goals if str(g).strip()][:8]
    if not goals:
        emit("error", {"text": "Wpisz co najmniej jeden cel."})
        return
    if not _claim("map", section_id):
        emit("error", {"text": "Mapa już się układa."})
        return
    try:
        with session_scope() as s:
            sec = s.get(Section, section_id)
            if not sec:
                raise ValueError("Nie ma takiej sekcji.")
            sec.goals, sec.level, name = goals, level if level in prompts.LEVELS else "zero", sec.name
            level = sec.level
        emit("status", {"text": "Sprawdzam, jak uczą tego inni"})
        hints = _hints(name, goals)
        emit("status", {"text": "Układam etapy i lekcje"})
        system = prompts.ROADMAP_SYSTEM.format(section=name, level=prompts.LEVELS[level], today=date.today())
        user = "CELE:\n" + "\n".join(f"- {g}" for g in goals)
        if hints:
            user += "\n\nMATERIAŁY POMOCNICZE (fragmenty z wyszukiwarki, tylko do inspiracji kolejności):\n" + hints
        with gentle.gentle():
            data = ollama.complete_json([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                        prompts.ROADMAP_SCHEMA, temperature=0.3, max_tokens=4000)
        branches = [b for b in data.get("branches", []) if isinstance(b, dict)][:7]
        if not branches:
            raise ValueError("Model nie ułożył mapy.")
        with session_scope() as s:
            old = s.query(RoadmapNode).filter(RoadmapNode.section_id == section_id).all()
            keep = {n.title.lower(): (n.topic_id, n.status) for n in old if n.topic_id or n.status}
            s.query(RoadmapNode).filter(RoadmapNode.section_id == section_id,
                                        RoadmapNode.parent_id.isnot(None)).delete(synchronize_session=False)
            s.query(RoadmapNode).filter(RoadmapNode.section_id == section_id).delete(synchronize_session=False)
            for i, b in enumerate(branches):
                head = RoadmapNode(section_id=section_id, title=" ".join(str(b.get("title", "")).split())[:200]
                                   or f"Etap {i + 1}", summary=str(b.get("goal", ""))[:400], position=i, status="")
                s.add(head)
                s.flush()
                for j, t in enumerate(_clean(b.get("topics"), 10)):
                    topic_id, status = keep.get(t["title"].lower(), (None, ""))
                    s.add(RoadmapNode(section_id=section_id, parent_id=head.id, title=t["title"],
                                      summary=t["summary"], position=j, status=status, topic_id=topic_id))
        _release("map", section_id)
        emit("done", {})
    except Exception as exc:              # noqa: BLE001
        log.exception("Roadmap failed")
        _release("map", section_id)
        emit("error", {"text": f"Nie udało się ułożyć mapy: {exc}"[:300]})
    finally:
        _release("map", section_id)


def expand(node_id: int, emit=lambda kind, data: None) -> None:
    if not _claim("expand", node_id):
        return
    try:
        with session_scope() as s:
            n = s.get(RoadmapNode, node_id)
            if not n or n.parent_id is None:
                raise ValueError("Nie ma takiej lekcji.")
            sec = s.get(Section, n.section_id)
            before = [x.title for x in s.query(RoadmapNode).filter(RoadmapNode.section_id == n.section_id,
                                                                   RoadmapNode.parent_id.isnot(None))]
            system = prompts.EXPAND_SYSTEM.format(section=sec.name, node=n.title, summary=n.summary,
                                                  before="; ".join(before)[:2500])
            section_id = n.section_id
        with gentle.gentle():
            data = ollama.complete_json([{"role": "system", "content": system},
                                         {"role": "user", "content": "Podaj lekcje."}],
                                        prompts.TOPICS_SCHEMA, temperature=0.3, max_tokens=1200)
        have = {t.lower() for t in before}
        new = [t for t in _clean(data.get("topics"), 5) if t["title"].lower() not in have]
        with session_scope() as s:
            start = s.query(RoadmapNode).filter(RoadmapNode.parent_id == node_id).count()
            for i, t in enumerate(new):
                s.add(RoadmapNode(section_id=section_id, parent_id=node_id, title=t["title"], summary=t["summary"],
                                  position=start + i, status=""))
        _release("expand", node_id)
        emit("done", {"node_id": node_id, "added": len(new)})
    except Exception as exc:              # noqa: BLE001
        log.exception("Expand failed")
        _release("expand", node_id)
        emit("error", {"text": f"Nie udało się rozwinąć tematu: {exc}"[:300]})
    finally:
        _release("expand", node_id)


def generate_suggestions(section_id: int, emit=lambda kind, data: None) -> None:
    if not _claim("suggest", section_id):
        return
    try:
        with session_scope() as s:
            sec = s.get(Section, section_id)
            if not sec:
                return
            goals = f" (cele: {'; '.join(sec.goals)})" if sec.goals else ""
            system = prompts.SUGGEST_SYSTEM.format(section=sec.name, goals=goals)
            have = [t for (t,) in s.query(Topic.title).filter(Topic.section_id == section_id).all()]
            if have:
                system += "\nUczeń ma już lekcje (nie proponuj ich ani bardzo podobnych): " + "; ".join(have)[:1500]
        data = ollama.complete_json([{"role": "system", "content": system},
                                     {"role": "user", "content": "Podaj tematy."}],
                                    prompts.TOPICS_SCHEMA, temperature=0.5, max_tokens=1200)
        items = _clean(data.get("topics"), 8)
        with session_scope() as s:
            sec = s.get(Section, section_id)
            if sec:
                sec.suggestions = items
        _release("suggest", section_id)
        emit("suggestions", {})
    except Exception as exc:              # noqa: BLE001
        log.warning("Suggestions failed: %s", exc)
        _release("suggest", section_id)
        emit("suggestions", {"error": str(exc)[:200]})
    finally:
        _release("suggest", section_id)


# ---------- learner actions ----------
def set_known(node_id: int, known: bool) -> None:
    with session_scope() as s:
        n = s.get(RoadmapNode, node_id)
        if not n:
            raise ValueError("Nie ma takiej lekcji.")
        n.status = "known" if known else ""


def link_topic(node_id: int, topic_id: int) -> None:
    with session_scope() as s:
        n = s.get(RoadmapNode, node_id)
        if n:
            n.topic_id = topic_id


def node_query(node_id: int) -> tuple[str, int]:
    """What to ask the sheet writer for this lesson, and its section."""
    with session_scope() as s:
        n = s.get(RoadmapNode, node_id)
        if not n:
            raise ValueError("Nie ma takiej lekcji.")
        sec = s.get(Section, n.section_id)
        q = f"{n.title} ({sec.name})"
        if n.summary:
            q += f": {n.summary}"
        return q[:500], n.section_id
