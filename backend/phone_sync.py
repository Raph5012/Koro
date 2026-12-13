"""The phone app's offline mode: a copy of everything for the phone, and the phone's changes back.

When the phone reaches the PC (home Wi-Fi or Tailscale) it first sends what it did while the PC was away (a list
of operations), then downloads a fresh copy of the data (export). Without the PC, the phone works on that copy
with its own API key and records new operations. Things made on the phone have negative ids until the PC gives
them real ones; the operations are applied in order, so later ones can refer to earlier new things.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from backend.db.session import session_scope
from backend.models import Attempt, QuizItem, RoadmapNode, Section, Sheet, Topic
from backend.services import quiz_service

log = logging.getLogger(__name__)
VERSION = 1


def _iso(d: datetime | None) -> str:
    return d.astimezone(timezone.utc).isoformat() if d else ""


def export() -> dict:
    """Everything the phone needs to work alone: tables in plain form, newest sheet per topic, its questions."""
    with session_scope() as s:
        ready = [tid for (tid,) in s.query(Topic.id).all()]
    for tid in ready:                      # make sure each ready sheet has its auto questions
        try:
            quiz_service.prepare(tid)
        except Exception:                  # noqa: BLE001 - a topic without a sheet has none
            pass
    with session_scope() as s:
        sections = [{"id": x.id, "name": x.name, "icon": x.icon, "color": x.color, "position": x.position,
                     "goals": x.goals or [], "level": x.level or "", "suggestions": x.suggestions or []}
                    for x in s.query(Section).order_by(Section.position, Section.id)]
        nodes = [{"id": n.id, "section_id": n.section_id, "parent_id": n.parent_id, "title": n.title,
                  "summary": n.summary, "position": n.position, "status": n.status, "topic_id": n.topic_id}
                 for n in s.query(RoadmapNode).order_by(RoadmapNode.position, RoadmapNode.id)]
        latest: dict[int, Sheet] = {}
        for sh in s.query(Sheet).order_by(Sheet.id):
            latest[sh.topic_id] = sh
        topics = []
        for t in s.query(Topic).order_by(Topic.updated_at.desc()):
            sh = latest.get(t.id)
            topics.append({"id": t.id, "section_id": t.section_id, "title": t.title, "query": t.query, "lang": t.lang,
                           "depth": t.depth, "updated": _iso(t.updated_at),
                           "sheet": None if not sh else {
                               "id": sh.id, "status": sh.status, "markdown": sh.markdown, "claims": sh.claims or [],
                               "sources": [{k: v for k, v in src.items() if k != "text"} for src in (sh.sources or [])],
                               "stats": sh.stats or {}, "error": sh.error, "model": sh.model,
                               "created": _iso(sh.created_at)}})
        sheet_ids = {sh.id for sh in latest.values()}
        items = [{"id": i.id, "topic_id": i.topic_id, "sheet_id": i.sheet_id, "kind": i.kind, "source": i.source,
                  "data": i.data} for i in s.query(QuizItem).filter(QuizItem.sheet_id.in_(sheet_ids or {0}))]
        attempts = [[a.item_id, a.topic_id, round(a.score, 3), _iso(a.created_at)]
                    for a in s.query(Attempt).order_by(Attempt.id)]
    return {"version": VERSION, "at": _iso(datetime.now(timezone.utc)), "sections": sections, "nodes": nodes,
            "topics": topics, "items": items, "attempts": attempts}


def _when(text: str | None) -> datetime:
    try:
        return datetime.fromisoformat((text or "").replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)


def apply(ops: list[dict], known: dict | None = None) -> dict:
    """Applies the phone's operations in order. Returns how many were applied and the new ids. `known` holds the ids
    given at earlier syncs, so an operation can refer to something the PC got from the phone before."""
    ids: dict[str, dict[int, int]] = {"section": {}, "topic": {}, "node": {}, "item": {}}
    for k, v in (known or {}).items():
        if k in ids:
            ids[k].update({int(a): int(b) for a, b in v.items()})

    def real(kind: str, value):
        if value is None:
            return None
        value = int(value)
        return ids[kind].get(value, value) if value < 0 else value

    done = 0
    with session_scope() as s:
        for op in ops or []:
            try:
                with s.begin_nested():   # one bad operation is rolled back alone
                    kind = op.get("op")
                    if kind == "section_save":
                        sid = real("section", op.get("id"))
                        sec = s.get(Section, sid) if sid and sid > 0 else None
                        if not sec:
                            sec = Section(position=s.query(Section).count())
                            s.add(sec)
                        sec.name, sec.icon, sec.color = op["name"][:80], op.get("icon", "book"), op.get("color", "gray")
                        s.flush()
                        if int(op.get("id") or 0) < 0:
                            ids["section"][int(op["id"])] = sec.id
                    elif kind == "section_delete":
                        sec = s.get(Section, real("section", op["id"]))
                        if sec:
                            s.query(Topic).filter(Topic.section_id == sec.id).update({Topic.section_id: None})
                            s.delete(sec)
                    elif kind == "topic_new":
                        t = Topic(section_id=real("section", op.get("section_id")), title=op.get("title") or op["query"][:200],
                                  query=op["query"][:500], lang=op.get("lang", "pl"), depth=op.get("depth", "normal"),
                                  created_at=_when(op.get("at")), updated_at=_when(op.get("at")))
                        s.add(t)
                        s.flush()
                        ids["topic"][int(op["id"])] = t.id
                        sh_in = op.get("sheet") or {}
                        sh = Sheet(topic_id=t.id, status=sh_in.get("status", "ready"), markdown=sh_in.get("markdown", ""),
                                   sources=sh_in.get("sources", []), claims=sh_in.get("claims", []),
                                   stats=sh_in.get("stats", {}), error=sh_in.get("error", ""), model=sh_in.get("model", ""),
                                   created_at=_when(op.get("at")))
                        s.add(sh)
                        s.flush()
                        for it in op.get("items") or []:
                            qi = QuizItem(topic_id=t.id, sheet_id=sh.id, kind=it["kind"], source=it.get("source", "model"),
                                          data=it["data"])
                            s.add(qi)
                            s.flush()
                            ids["item"][int(it["id"])] = qi.id
                        if op.get("node_id"):
                            n = s.get(RoadmapNode, real("node", op["node_id"]))
                            if n:
                                n.topic_id = t.id
                    elif kind == "sheet_new":             # a PC lesson made again on the phone
                        tid = real("topic", op["topic_id"])
                        if not s.get(Topic, tid):
                            continue
                        sh_in = op.get("sheet") or {}
                        sh = Sheet(topic_id=tid, status=sh_in.get("status", "ready"), markdown=sh_in.get("markdown", ""),
                                   sources=sh_in.get("sources", []), claims=sh_in.get("claims", []),
                                   stats=sh_in.get("stats", {}), model=sh_in.get("model", ""), created_at=_when(op.get("at")))
                        s.add(sh)
                        s.flush()
                        for it in op.get("items") or []:
                            qi = QuizItem(topic_id=tid, sheet_id=sh.id, kind=it["kind"], source=it.get("source", "model"),
                                          data=it["data"])
                            s.add(qi)
                            s.flush()
                            ids["item"][int(it["id"])] = qi.id
                    elif kind == "topic_delete":
                        t = s.get(Topic, real("topic", op["id"]))
                        if t:
                            s.delete(t)
                    elif kind == "topic_move":
                        t = s.get(Topic, real("topic", op["id"]))
                        if t:
                            t.section_id = real("section", op.get("section_id"))
                    elif kind == "items_add":            # questions the phone made for an existing lesson
                        tid = real("topic", op["topic_id"])
                        sh = s.query(Sheet).filter(Sheet.topic_id == tid).order_by(Sheet.id.desc()).first()
                        if sh:
                            for it in op.get("items") or []:
                                qi = QuizItem(topic_id=tid, sheet_id=sh.id, kind=it["kind"], source=it.get("source", "model"),
                                              data=it["data"])
                                s.add(qi)
                                s.flush()
                                ids["item"][int(it["id"])] = qi.id
                    elif kind == "attempt":
                        item_id, tid = real("item", op["item_id"]), real("topic", op["topic_id"])
                        if s.get(QuizItem, item_id):
                            s.add(Attempt(item_id=item_id, topic_id=tid, score=float(op.get("score", 0)),
                                          answer={"value": op.get("answer")}, created_at=_when(op.get("at"))))
                    elif kind == "known":
                        n = s.get(RoadmapNode, real("node", op["node_id"]))
                        if n:
                            n.status = "known" if op.get("known") else ""
                    elif kind == "roadmap_set":          # a whole new map made on the phone
                        sid = real("section", op["section_id"])
                        sec = s.get(Section, sid)
                        if not sec:
                            continue
                        sec.goals, sec.level = op.get("goals", []), op.get("level", "")
                        old = s.query(RoadmapNode).filter(RoadmapNode.section_id == sid).all()
                        keep = {n.title.lower(): (n.topic_id, n.status) for n in old if n.topic_id or n.status}
                        s.query(RoadmapNode).filter(RoadmapNode.section_id == sid,
                                                    RoadmapNode.parent_id.isnot(None)).delete(synchronize_session=False)
                        s.query(RoadmapNode).filter(RoadmapNode.section_id == sid).delete(synchronize_session=False)
                        s.flush()

                        def add(items, parent, sid=sid, keep=keep):
                            for j, x in enumerate(items):
                                topic_id, status = keep.get(x["title"].lower(), (None, ""))
                                if x.get("topic_id"):
                                    topic_id = real("topic", x["topic_id"])
                                n = RoadmapNode(section_id=sid, parent_id=parent, title=x["title"][:200],
                                                summary=(x.get("summary") or "")[:400], position=j,
                                                status=x.get("status") or status, topic_id=topic_id)
                                s.add(n)
                                s.flush()
                                if int(x.get("id") or 0) < 0:
                                    ids["node"][int(x["id"])] = n.id
                                add(x.get("children") or [], n.id)
                        add(op.get("branches") or [], None)
                    elif kind == "expand":
                        parent = s.get(RoadmapNode, real("node", op["node_id"]))
                        if parent:
                            start = s.query(RoadmapNode).filter(RoadmapNode.parent_id == parent.id).count()
                            for j, x in enumerate(op.get("children") or []):
                                n = RoadmapNode(section_id=parent.section_id, parent_id=parent.id, title=x["title"][:200],
                                                summary=(x.get("summary") or "")[:400], position=start + j, status="")
                                s.add(n)
                                s.flush()
                                ids["node"][int(x["id"])] = n.id
                    elif kind == "suggestions":
                        sec = s.get(Section, real("section", op["section_id"]))
                        if sec:
                            sec.suggestions = op.get("items", [])
                    else:
                        log.warning("Unknown phone operation %r", kind)
                        continue
                    s.flush()
                    done += 1
            except Exception:                 # noqa: BLE001 - one bad operation must not lose the rest
                log.exception("Phone operation failed: %s", op.get("op"))
    log.info("Applied %d of %d phone operations", done, len(ops or []))
    return {"applied": done, "ids": {k: {str(a): b for a, b in v.items()} for k, v in ids.items()}}
