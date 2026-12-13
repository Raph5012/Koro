"""Tables. A topic is what the learner wants to study; a sheet is one generated, verified study sheet for it
(a topic can be regenerated, so it can have several sheets: the newest one is shown)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class Section(Base):
    """A subject area chosen by the learner (e.g. Trading, Biologia) that groups topics (lessons)."""
    __tablename__ = "sections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    icon: Mapped[str] = mapped_column(String(30), default="book")
    color: Mapped[str] = mapped_column(String(20), default="gray")
    position: Mapped[int] = mapped_column(Integer, default=0)
    goals: Mapped[list] = mapped_column(JSON, default=list)          # what the learner wants to reach here
    level: Mapped[str] = mapped_column(String(12), default="")       # zero | basics | advanced
    suggestions: Mapped[list] = mapped_column(JSON, default=list)    # lesson ideas while there is no roadmap
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RoadmapNode(Base):
    """The section's learning map. parent_id NULL = a branch (a stage of the path); its children are lessons in
    learning order; a lesson can be opened up into deeper sub-lessons. status "known" = the learner already
    knows it; topic_id = the lesson (sheet) made from this node."""
    __tablename__ = "roadmap_nodes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("roadmap_nodes.id", ondelete="CASCADE"), index=True,
                                                  nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default="")
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("sections.id", ondelete="SET NULL"), index=True,
                                                   nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    query: Mapped[str] = mapped_column(String(500))          # what the learner typed
    lang: Mapped[str] = mapped_column(String(5), default="pl")
    depth: Mapped[str] = mapped_column(String(10), default="normal")     # short | normal | deep
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    sheets: Mapped[list["Sheet"]] = relationship(back_populates="topic", cascade="all, delete-orphan",
                                                 order_by="Sheet.id")


class Sheet(Base):
    __tablename__ = "sheets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="working")     # working | ready | error
    markdown: Mapped[str] = mapped_column(Text, default="")
    sources: Mapped[list] = mapped_column(JSON, default=list)       # [{n, title, url, domain, date, kind, text}]
    claims: Mapped[list] = mapped_column(JSON, default=list)        # verification result per claim
    stats: Mapped[dict] = mapped_column(JSON, default=dict)         # counts, timings, model, "as of" date
    error: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    topic: Mapped[Topic] = relationship(back_populates="sheets")


class QuizItem(Base):
    """One question about a topic. kind: order | cloze | match | choice | open. source: auto (made from the
    sheet's structure, no model) or model. data holds the question, the answer and the explanation."""
    __tablename__ = "quiz_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    sheet_id: Mapped[int] = mapped_column(ForeignKey("sheets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(10), default="auto")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Attempt(Base):
    """One answer to one question: score 0..1 (open questions can be partly right)."""
    __tablename__ = "attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("quiz_items.id", ondelete="CASCADE"), index=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    score: Mapped[float] = mapped_column(default=0.0)
    answer: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
