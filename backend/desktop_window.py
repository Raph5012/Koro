"""The PC window: one dedicated LearningApp window with its own taskbar identity.

Without this the window is just another Microsoft Edge window: it groups under Edge on the taskbar, a pin starts
plain Edge, and every launch opens one more window. Here the window runs in its own Edge profile, carries our own
AppUserModelID, relaunch command and icon (so pinning it pins LearningApp), and a second launch focuses the
window that is already open. Every function is a safe no-op outside Windows.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from config import data_dir

log = logging.getLogger(__name__)
APP_ID = "LearningApp.Desktop"
TITLE = "Koro"
OLD_TITLES = ("Branchwise", "LearningApp")
ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "frontend" / "favicon.ico"
IS_WINDOWS = sys.platform == "win32"


def set_process_app_id() -> None:
    if IS_WINDOWS:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass


def launch_command() -> tuple[str, str]:
    """(executable, arguments) that start LearningApp (no console window)."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return str(exe), f'"{ROOT / "main.py"}"'


def _browser() -> str | None:
    for path in (os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                 os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
                 os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                 os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe")):
        if os.path.exists(path):
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def _find_window() -> int:
    if not IS_WINDOWS:
        return 0
    try:
        import win32gui
        return win32gui.FindWindow(None, TITLE) or 0
    except Exception:
        return 0


def _focus(hwnd: int) -> None:
    import win32con
    import win32gui
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Windows only lets the foreground app take focus; flash the taskbar button instead
        try:
            win32gui.FlashWindow(hwnd, True)
        except Exception:
            pass


WINDOW_ZOOM = 0.9      # the whole page at 90%, the same size as English Coach


def _set_page_zoom(profile, zoom: float) -> None:
    """The window's default page zoom, stored in its own browser profile (read when the window opens)."""
    import json
    import math
    prefs = profile / "Default" / "Preferences"
    try:
        data = json.loads(prefs.read_text(encoding="utf-8")) if prefs.exists() else {}
        level = math.log(zoom) / math.log(1.2)
        hosts = data.setdefault("partition", {}).setdefault("per_host_zoom_levels", {}).setdefault("x", {})
        if hosts.get("localhost", {}).get("zoom_level") == level:
            return
        stamp = str(int((time.time() + 11644473600) * 1_000_000))       # browser time: microseconds since 1601
        hosts["localhost"] = {"last_modified": stamp, "zoom_level": level}
        prefs.parent.mkdir(parents=True, exist_ok=True)
        prefs.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        pass


def open_window(port: int) -> None:
    """Focus the LearningApp window if it is open, otherwise open it (in its own Edge profile)."""
    hwnd = _find_window()
    if hwnd:
        _focus(hwnd)
        brand_window_async()
        return
    url = f"http://localhost:{port}/index.html"
    browser = _browser()
    if not browser:
        import webbrowser
        webbrowser.open(url)
        return
    profile = data_dir() / "browser-profile"
    profile.mkdir(parents=True, exist_ok=True)
    _set_page_zoom(profile, WINDOW_ZOOM)
    subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1320,860",
                      "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    brand_window_async()


def brand_window_async() -> None:
    if IS_WINDOWS:
        threading.Thread(target=_brand_window, daemon=True, name="taskbar-identity").start()


def _brand_window(timeout: float = 30.0) -> None:
    try:
        import win32gui
        from win32com.propsys import propsys, pscon
    except ImportError:
        log.warning("pywin32 is missing: the window keeps Edge's taskbar identity")
        return
    hwnd, deadline = 0, time.time() + timeout
    while not hwnd and time.time() < deadline:
        hwnd = _find_window()
        time.sleep(0.25)
    if not hwnd:
        log.warning("LearningApp window not found")
        return
    exe, args = launch_command()
    values = {
        pscon.PKEY_AppUserModel_ID: APP_ID,
        pscon.PKEY_AppUserModel_RelaunchCommand: f'"{exe}" {args}',
        pscon.PKEY_AppUserModel_RelaunchDisplayNameResource: TITLE,
        pscon.PKEY_AppUserModel_RelaunchIconResource: f"{ICON},0",
    }
    for _ in range(3):          # Edge may touch the window again right after creating it
        try:
            store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
            for key, value in values.items():
                store.SetValue(key, propsys.PROPVARIANTType(value))
            store.Commit()
            _set_icon(hwnd)
        except Exception:
            log.exception("Could not set the window identity")
        time.sleep(2)


def _set_icon(hwnd: int) -> None:
    import win32api
    import win32con
    import win32gui
    for kind, metric in ((win32con.ICON_BIG, win32con.SM_CXICON), (win32con.ICON_SMALL, win32con.SM_CXSMICON)):
        size = win32api.GetSystemMetrics(metric)
        icon = win32gui.LoadImage(0, str(ICON), win32con.IMAGE_ICON, size, size, win32con.LR_LOADFROMFILE)
        win32gui.SendMessage(hwnd, win32con.WM_SETICON, kind, icon)


def ensure_shortcuts() -> None:
    """Start Menu and Desktop shortcuts start LearningApp and carry the same AppUserModelID, so a pin, the
    shortcut and the window are one app on the taskbar."""
    if not IS_WINDOWS:
        return
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon
        from win32com.shell import shell
        from win32com.client import Dispatch
    except ImportError:
        return
    exe, args = launch_command()
    places = [Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"]
    try:
        places.append(Path(shell.SHGetFolderPath(0, 0x0010, None, 0)))      # the real Desktop (may be in OneDrive)
    except Exception:
        pass
    try:
        pythoncom.CoInitialize()
        wsh = Dispatch("WScript.Shell")
        for folder in places:
            if not folder.is_dir():
                continue
            path = folder / f"{TITLE}.lnk"
            for old_title in OLD_TITLES:            # the app was renamed: keep the user's shortcut, new name
                old = folder / f"{old_title}.lnk"
                if old.exists():
                    try:
                        old.rename(path) if not path.exists() else old.unlink()
                    except OSError:
                        pass
            marker = data_dir() / "desktop_shortcut_made"
            if folder != places[0] and not path.exists() and marker.exists():
                continue                    # made once; if the user deleted it, leave it deleted
            if folder != places[0]:
                marker.touch()
            lnk = wsh.CreateShortcut(str(path))
            lnk.TargetPath, lnk.Arguments, lnk.WorkingDirectory = exe, args, str(ROOT)
            lnk.IconLocation, lnk.Description = f"{ICON},0", "Learn any topic from verified sources"
            lnk.Save()
            store = propsys.SHGetPropertyStoreFromParsingName(str(path), None, 2,      # GPS_READWRITE
                                                             propsys.IID_IPropertyStore)
            store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
            store.Commit()
    except Exception:
        log.exception("Could not update the shortcuts")
