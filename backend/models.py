"""Tables. A topic is what the learner wants to study; a sheet is one generated, verified study sheet for it
(a topic can be regenerated, so it can have several sheets: the newest one is shown)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db.base import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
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
