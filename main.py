"""Koro (LearningApp): study any topic from verified sources, then test yourself.

python main.py               opens the app window
python main.py --no-browser  server only (http://localhost:8790)"""
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import eel

from backend import desktop_window
from config import get_settings, log_dir

FRONTEND = Path(__file__).parent / "frontend"


def _setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    file = RotatingFileHandler(log_dir() / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(fmt)
    root.addHandler(file)
    if sys.stderr is not None:            # no console when started from the shortcut (pythonw)
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)
    for noisy in ("httpx", "primp", "urllib3", "geventwebsocket"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _already_running(port: int) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=1) as r:
            head = r.read(600)
            return any(n in head for n in (b"<title>Koro", b"Branchwise", b"LearningApp"))
    except Exception:
        return False


def _open_window_when_ready(port: int) -> None:
    def work():
        for _ in range(120):
            if _already_running(port):
                break
            time.sleep(0.25)
        desktop_window.open_window(port)
        desktop_window.ensure_shortcuts()
    threading.Thread(target=work, daemon=True).start()


def main() -> None:
    _setup_logging()
    desktop_window.set_process_app_id()
    settings = get_settings()
    log = logging.getLogger("main")
    if "--no-browser" not in sys.argv and _already_running(settings.app_port):
        desktop_window.open_window(settings.app_port)
        time.sleep(6)
        return
    from backend.db.bootstrap import upgrade_schema
    from backend.db.local_postgres import ensure_running
    from backend.db.session import init_engine
    try:
        ensure_running(settings.database_url)
    except RuntimeError as exc:
        sys.exit(str(exc))
    upgrade_schema(init_engine(settings.database_url))
    from backend.services import sheet_service
    sheet_service.mark_interrupted()

    from backend import api
    from backend.providers import ollama
    api.register()

    def warm():
        ollama.start_ollama(settings.ollama_host)
        log.info("Model: %s", ollama.current_model())
    threading.Thread(target=warm, daemon=True).start()

    # Eel looks for eel.expose(...) in the page files; only index.html (it names the functions Python calls), not
    # the big vendor libraries (scanning mermaid.min.js alone took ~7 s at every start).
    eel.init(str(FRONTEND), allowed_extensions=[".html"])
    if "--no-browser" not in sys.argv:
        _open_window_when_ready(settings.app_port)
    log.info("Koro on http://localhost:%s/", settings.app_port)
    options = dict(mode=None, port=settings.app_port, host="127.0.0.1", close_callback=lambda page, sockets: None)
    if settings.phone_access:
        # reachable from phones on the Wi-Fi (PIN-protected); the server stays up when the PC window closes
        from backend import phone_access
        options.update(host="0.0.0.0", app=phone_access.make_app())
        log.info("Phone access on: http://%s:%s/", phone_access.lan_ip(), settings.app_port)
    eel.start("index.html", **options)


if __name__ == "__main__":
    main()
