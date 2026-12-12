"""Brings the database schema up to date with Alembic at start-up."""
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

import backend.models  # noqa: F401  (registers the tables)
from backend.db.base import Base

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(connection) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.attributes["connection"] = connection
    return cfg


def upgrade_schema(engine: Engine) -> None:
    """Empty database: create the tables and mark them up to date. Otherwise run pending migrations."""
    tables = set(inspect(engine).get_table_names())
    with engine.begin() as conn:
        cfg = _alembic_config(conn)
        if not tables - {"alembic_version"}:
            Base.metadata.create_all(conn)
            command.stamp(cfg, "head")
            return
        command.upgrade(cfg, "head")


def reset_cache() -> None:
    """Called by session.init_engine (nothing cached yet)."""
