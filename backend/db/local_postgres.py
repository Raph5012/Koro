r"""Starts the app's private PostgreSQL server (portable, in %LOCALAPPDATA%\EnglishCoach) when it is not running,
and creates the database on first use. Does nothing when POSTGRES_BIN / POSTGRES_DATA are not set."""
import logging
import os
import socket
import subprocess
import time
from pathlib import Path

from sqlalchemy.engine import make_url

log = logging.getLogger(__name__)


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def ensure_running(database_url: str) -> None:
    bin_dir, data_dir = os.getenv("POSTGRES_BIN"), os.getenv("POSTGRES_DATA")
    url = make_url(database_url)
    if not url.drivername.startswith("postgresql") or not bin_dir or not data_dir:
        return
    host, port = url.host or "127.0.0.1", url.port or 5432
    if not _port_open(host, port):
        _start(bin_dir, data_dir, host, port)
    try:
        _ensure_database(url)
    except Exception as exc:                       # listening but not answering: a hung server after a crash
        if "timeout" not in str(exc).lower() and "terminat" not in str(exc).lower():
            raise
        log.warning("PostgreSQL is not answering (%s); restarting it", exc)
        _pg_ctl(bin_dir, data_dir, "stop", "-m", "immediate", wait=True)
        _start(bin_dir, data_dir, host, port)
        _ensure_database(url)


def _pg_ctl(bin_dir: str, data_dir: str, *args: str, wait: bool = False) -> None:
    logfile = Path(data_dir).parent / "postgres.log"
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0     # DETACHED_PROCESS | NEW_PROCESS_GROUP
    cmd = [str(Path(bin_dir) / "pg_ctl"), "-D", data_dir, "-l", str(logfile), *args]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    try:
        # Also leave the starting program's job (a terminal or tool that started the app), so closing that program
        # does not take the database down with it. Not every job allows it: then start it normally.
        proc = subprocess.Popen(cmd, creationflags=flags | (0x01000000 if os.name == "nt" else 0), **kw)
    except OSError:
        proc = subprocess.Popen(cmd, creationflags=flags, **kw)
    if wait:
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            log.warning("pg_ctl %s is taking long", args[0])


def _start(bin_dir: str, data_dir: str, host: str, port: int) -> None:
    log.info("Starting local PostgreSQL on port %s", port)
    _pg_ctl(bin_dir, data_dir, "start")
    for _ in range(100):
        if _port_open(host, port):
            break
        time.sleep(0.15)
    else:
        raise RuntimeError(f"PostgreSQL did not start. See {Path(data_dir).parent / 'postgres.log'}")
    time.sleep(0.3)


def _ensure_database(url) -> None:
    import psycopg
    for attempt in range(120):                     # up to ~60 s while the server recovers after a crash
        try:
            psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password,
                            dbname=url.database, connect_timeout=5).close()
            return
        except psycopg.OperationalError as exc:
            if ("starting up" in str(exc) or "not yet accepting" in str(exc)) and attempt < 119:
                time.sleep(0.5)
                continue
            if "does not exist" not in str(exc):
                raise
            break
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password,
                         dbname="postgres", autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{url.database}" ENCODING \'UTF8\'')
    log.info("Created database %s", url.database)
