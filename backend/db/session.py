import logging
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

log = logging.getLogger(__name__)
_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None
_heal_lock = threading.Lock()
_healed_at = 0.0


def _sqlite_pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")      # make ON DELETE CASCADE work
    cur.execute("PRAGMA busy_timeout=5000")    # wait instead of failing when another thread writes
    cur.close()


def _restart_database(url: str, exc: Exception) -> bool:
    """The app's own PostgreSQL stopped while the app was running (e.g. killed with another program): start it
    again instead of failing every screen until the app is restarted. One thread restarts; the others wait."""
    global _healed_at
    from backend.db.local_postgres import ensure_running
    with _heal_lock:
        if time.monotonic() - _healed_at < 3:        # another thread has just brought it back
            return True
        log.warning("Database connection failed (%s); starting the database again", str(exc).strip()[:120])
        try:
            ensure_running(url)
        except Exception as again:                    # noqa: BLE001  (the original error is raised to the caller)
            log.error("Could not restart the database: %s", again)
            return False
        _healed_at = time.monotonic()
        log.info("Database is back")
        return True


def _self_healing(url: str):
    def do_connect(dialect, _conn_rec, cargs, cparams):
        from backend.db.local_postgres import _port_open
        host, port = str(cparams.get("host") or "127.0.0.1"), int(cparams.get("port") or 5432)
        if host in ("127.0.0.1", "localhost", "::1") and not _port_open(host, port):
            # Not listening at all: on Windows a connection attempt would still wait out its whole timeout
            # (a refused local connection is retried), so start the database first.
            _restart_database(url, RuntimeError("the database is not running"))
        try:
            return dialect.connect(*cargs, **cparams)
        except dialect.loaded_dbapi.OperationalError as exc:
            if not _restart_database(url, exc):
                raise
            return dialect.connect(*cargs, **cparams)
    return do_connect


def init_engine(url: str) -> Engine:
    global _engine, _factory
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite") and ":memory:" not in url and url not in ("sqlite://", "sqlite:///"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 10}
    elif url.startswith("postgresql"):
        kwargs["connect_args"] = {"connect_timeout": 4}      # a hung server fails fast (and gets restarted)
    _engine = create_engine(url, **kwargs)
    if _engine.dialect.name == "sqlite":
        event.listen(_engine, "connect", _sqlite_pragmas)
    elif _engine.dialect.name == "postgresql":
        event.listen(_engine, "do_connect", _self_healing(url))
    _factory = sessionmaker(bind=_engine, expire_on_commit=False)
    from backend.db import bootstrap
    bootstrap.reset_cache()
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("Database not initialised: call init_engine() first.")
    return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    """Commit on success, roll back on error."""
    if _factory is None:
        raise RuntimeError("Database not initialised: call init_engine() first.")
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
