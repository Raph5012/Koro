"""Sections: the learner's subject areas (name, icon, color) that group topics."""
from __future__ import annotations

from backend.db.session import session_scope
from backend.models import Section, Topic

ICONS = {"book", "chart", "coins", "flask", "atom", "leaf", "globe", "landmark", "brain", "heart", "code", "calc",
         "music", "palette", "language", "briefcase", "dumbbell", "rocket", "bulb", "scale", "cpu", "map", "camera",
         "star"}
COLORS = {"gray", "blue", "teal", "green", "lime", "amber", "orange", "red", "pink", "violet"}


def _dict(x: Section) -> dict:
    return {"id": x.id, "name": x.name, "icon": x.icon, "color": x.color, "position": x.position,
            "goals": x.goals or [], "level": x.level or ""}


def list_sections() -> list[dict]:
    with session_scope() as s:
        return [_dict(x) for x in s.query(Section).order_by(Section.position, Section.id)]


def save_section(name: str, icon: str = "book", color: str = "gray", section_id: int | None = None) -> dict:
    name = " ".join((name or "").split())[:80]
    if not name:
        raise ValueError("Podaj nazwę sekcji.")
    icon = icon if icon in ICONS else "book"
    color = color if color in COLORS else "gray"
    with session_scope() as s:
        if section_id:
            x = s.get(Section, int(section_id))
            if not x:
                raise ValueError("Nie ma takiej sekcji.")
        else:
            last = s.query(Section).order_by(Section.position.desc()).first()
            x = Section(position=(last.position + 1) if last else 0, goals=[], level="", suggestions=[])
            s.add(x)
        x.name, x.icon, x.color = name, icon, color
        s.flush()
        return _dict(x)


def delete_section(section_id: int) -> None:
    """Removes the section only; its topics stay, without a section."""
    with session_scope() as s:
        s.query(Topic).filter(Topic.section_id == section_id).update({Topic.section_id: None})
        x = s.get(Section, section_id)
        if x:
            s.delete(x)


def move_topic(topic_id: int, section_id: int | None) -> None:
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if not t:
            raise ValueError("Nie ma takiego tematu.")
        if section_id and not s.get(Section, section_id):
            raise ValueError("Nie ma takiej sekcji.")
        t.section_id = section_id or None
