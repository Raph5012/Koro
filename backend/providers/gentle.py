"""Keep the PC usable while a sheet is made.

A sheet keeps the GPU busy for minutes, and Ollama runs its model server (llama-server.exe) at ABOVE_NORMAL
priority, so the desktop, the browser and English Coach stutter. While LearningApp generates, the model
server (and this app) run at BELOW_NORMAL; afterwards the server gets its old priority back, so English
Coach answers as fast as before. Short pauses between the checking requests give the screen room to breathe."""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

log = logging.getLogger(__name__)
SERVER_NAMES = ("llama-server.exe", "ollama.exe")
BELOW_NORMAL, NORMAL, ABOVE_NORMAL = 0x4000, 0x20, 0x8000
PAUSE_BETWEEN_CALLS = 0.8          # seconds of idle GPU between two checking requests
_lock = threading.Lock()
_active = 0


def _pids(name: str) -> list[int]:
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[1].strip('"').isdigit():
            pids.append(int(parts[1].strip('"')))
    return pids


def _set_priority(pid: int, cls: int) -> int | None:
    """Sets a process's priority class; returns the old one (None when not allowed)."""
    try:
        import win32api
        import win32con
        import win32process
        h = win32api.OpenProcess(win32con.PROCESS_SET_INFORMATION | win32con.PROCESS_QUERY_INFORMATION, False, pid)
        try:
            old = win32process.GetPriorityClass(h)
            win32process.SetPriorityClass(h, cls)
            return old
        finally:
            win32api.CloseHandle(h)
    except Exception as exc:          # noqa: BLE001  (not our process, gone, or no rights: skip)
        log.debug("Priority of %s not changed: %s", pid, exc)
        return None


def calm_model_server() -> None:
    """Call before each model request: Ollama starts a new llama-server when it (re)loads a model."""
    if sys.platform != "win32":
        return
    for name in SERVER_NAMES:
        for pid in _pids(name):
            _set_priority(pid, BELOW_NORMAL)


@contextmanager
def gentle():
    """While a sheet is made: low priority for the model server and this app; restored at the end."""
    global _active
    if sys.platform != "win32":
        yield
        return
    with _lock:
        _active += 1
    me = None
    try:
        import win32api
        me = win32api.GetCurrentProcessId()
        _set_priority(me, BELOW_NORMAL)
    except Exception:                 # noqa: BLE001
        pass
    calm_model_server()
    try:
        yield
    finally:
        with _lock:
            _active -= 1
            last = _active == 0
        if last:
            for name in SERVER_NAMES:          # Ollama's own default: English Coach stays as fast as before
                for pid in _pids(name):
                    _set_priority(pid, ABOVE_NORMAL if name == "llama-server.exe" else NORMAL)
            if me:
                _set_priority(me, NORMAL)


def breathe() -> None:
    calm_model_server()
    time.sleep(PAUSE_BETWEEN_CALLS)
