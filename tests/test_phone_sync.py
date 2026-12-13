"""Phone sync: what the phone did offline comes back to the PC with real ids, then the export shows it."""
import pytest

from backend.db import session as db
from backend.db.base import Base


@pytest.fixture()
def fresh_db(tmp_path):
    old = (db._engine, db._factory)
    db.init_engine("sqlite:///" + (tmp_path / "t.db").as_posix())
    Base.metadata.create_all(db._engine)
    yield
    db._engine, db._factory = old


def test_ops_round_trip(fresh_db):
    from backend import phone_sync
    ops = [
        {"op": "section_save", "id": -1, "name": "Trading", "icon": "chart", "color": "green"},
        {"op": "roadmap_set", "section_id": -1, "goals": ["Daytrading"], "level": "basics", "branches": [
            {"id": -10, "title": "Etap 1", "summary": "cel", "children": [
                {"id": -11, "title": "Świece", "summary": "", "children": []}]}]},
        {"op": "topic_new", "id": -2, "section_id": -1, "node_id": -11, "query": "Świece japońskie",
         "title": "Świece japońskie", "at": "2026-12-13T10:00:00+00:00",
         "sheet": {"status": "ready", "markdown": "# Świece\n\nTekst [1].", "claims": [], "sources": [], "stats": {}},
         "items": [{"id": -5, "kind": "choice", "source": "model",
                    "data": {"prompt": "Co?", "options": ["a", "b", "c", "d"], "answer": 0}}]},
        {"op": "attempt", "item_id": -5, "topic_id": -2, "score": 1, "answer": 0, "at": "2026-12-13T10:05:00+00:00"},
        {"op": "known", "node_id": -11, "known": True},
        {"op": "bogus"},
    ]
    r = phone_sync.apply(ops)
    assert r["applied"] == 5
    data = phone_sync.export()
    assert [s["name"] for s in data["sections"]] == ["Trading"]
    sec_id = data["sections"][0]["id"]
    topic = data["topics"][0]
    assert topic["section_id"] == sec_id and topic["sheet"]["markdown"].startswith("# Świece")
    lesson = next(n for n in data["nodes"] if n["parent_id"])
    assert lesson["topic_id"] == topic["id"] and lesson["status"] == "known"
    assert any(i["data"]["prompt"] == "Co?" for i in data["items"])
    assert data["attempts"][0][2] == 1


def test_later_sync_refers_to_earlier_ids(fresh_db):
    from backend import phone_sync
    first = phone_sync.apply([{"op": "section_save", "id": -3, "name": "Chemia", "icon": "flask", "color": "blue"}])
    # the answer was lost: the phone sends a move into the section it made, the PC remembers the id it gave
    second = phone_sync.apply([{"op": "section_save", "id": -3, "name": "Chemia 2", "icon": "flask", "color": "blue"}],
                              first["ids"])
    assert second["applied"] == 1
    assert [s["name"] for s in phone_sync.export()["sections"]] == ["Chemia 2"]
