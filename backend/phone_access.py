"""Use LearningApp from a phone on the same Wi-Fi (same approach as English Coach).

The server listens on the local network. The PC itself (localhost) needs nothing; any other device enters a
6-digit PIN once and then gets a long-lived cookie. The PIN and the cookie secret live in the user's data folder
(never in the repo). A new PIN signs every phone out. The Android app (android/, built by
scripts/build_android.py) is a thin shell that loads this page live, so it is always the PC's current version.
"""
import hashlib
import hmac
import json
import threading
import logging
import secrets
import socket
import time
from html import escape
from pathlib import Path

import bottle

from config import data_dir

log = logging.getLogger(__name__)
bottle.BaseRequest.MEMFILE_MAX = 32 * 1024 * 1024     # the phone sends whole lessons back when it syncs

COOKIE = "la_auth"
COOKIE_AGE = 365 * 24 * 3600
APK_NAME = "Koro.apk"
APK = Path(__file__).resolve().parent.parent / "dist" / APK_NAME
OPEN_PATHS = {"/login", "/favicon.ico", "/icon-192.png", "/icon-512.png", "/manifest.webmanifest", "/la-hello", "/get",
              "/" + APK_NAME}
LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
MAX_FAILS, LOCK_SECONDS = 8, 300

_fails: dict[str, list[float]] = {}


# ---------- stored PIN ----------
def _file() -> Path:
    return data_dir() / "phone_access.json"


def _load() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        if data.get("pin") and data.get("secret"):
            return data
    except (OSError, ValueError):
        pass
    return new_pin()


def new_pin() -> dict:
    data = {"pin": f"{secrets.randbelow(10**6):06d}", "secret": secrets.token_hex(32)}
    _file().write_text(json.dumps(data), encoding="utf-8")
    return data


def _token(data: dict) -> str:
    return hmac.new(data["secret"].encode(), ("ok:" + data["pin"]).encode(), hashlib.sha256).hexdigest()


# ---------- network ----------
def lan_ip() -> str | None:
    """The address other devices on the Wi-Fi use to reach this PC (the interface of the default route)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))      # no packet is sent; this only picks the outgoing interface
        ip = s.getsockname()[0]
        return None if ip.startswith(("127.", "169.254.")) else ip
    except OSError:
        return None
    finally:
        s.close()


_ts_cache: list = [0.0, None]


def _is_tailscale(ip: str) -> bool:
    try:
        a, b = (int(x) for x in ip.split(".")[:2])
    except ValueError:
        return False
    return a == 100 and 64 <= b <= 127


def tailscale_ip() -> str | None:
    """This PC's Tailscale address (100.64.0.0/10), if Tailscale runs here: the phone uses it away from home.
    Looked up in the PC's addresses, else asked of Tailscale itself; remembered for a minute."""
    if time.time() - _ts_cache[0] < 60:
        return _ts_cache[1]
    found = None
    try:
        for *_, sa in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if _is_tailscale(sa[0]):
                found = sa[0]
                break
    except OSError:
        pass
    if not found:
        import shutil
        import subprocess
        exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
        try:
            out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=3,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            found = next((x.strip() for x in out.split() if _is_tailscale(x.strip())), None)
        except (OSError, subprocess.SubprocessError):
            found = None
    _ts_cache[:] = [time.time(), found]
    return found


def info(port: int) -> dict:
    data = _load()
    ip = lan_ip()
    url = f"http://{ip}:{port}/" if ip else None
    qr = None
    if url:
        try:
            import segno
            qr = segno.make(url + "get", error="m").svg_inline(omitsize=True, border=2, dark="#171717", light="#ffffff")
        except Exception as exc:          # the QR code is a convenience; the address is enough
            log.info("QR code unavailable: %s", exc)
    ts = tailscale_ip()
    return {"url": url, "pin": data["pin"], "qr": qr, "apk": APK.exists(),
            "remote": f"http://{ts}:{port}/" if ts else None}


# ---------- request gate ----------
def _is_local() -> bool:
    return (bottle.request.remote_addr or "") in LOOPBACK


def _locked(ip: str) -> bool:
    now = time.time()
    _fails[ip] = [t for t in _fails.get(ip, []) if now - t < LOCK_SECONDS]
    return len(_fails[ip]) >= MAX_FAILS


def _gate() -> None:
    if _is_local() or bottle.request.path in OPEN_PATHS:
        return
    cookie = bottle.request.get_cookie(COOKIE) or ""
    if cookie and hmac.compare_digest(cookie, _token(_load())):
        return
    if bottle.request.path == "/eel":
        ws = bottle.request.environ.get("wsgi.websocket")   # gevent has already accepted the upgrade: hang up
        if ws is not None:
            try:
                ws.close(1008, b"PIN required")
            except Exception:
                pass
        raise bottle.HTTPResponse(status=401, body="PIN required")
    raise bottle.HTTPResponse(status=303, headers={"Location": "/login"})


STYLE = """<meta name="viewport" content="width=device-width, initial-scale=1"><title>Koro</title>
<link rel="icon" href="/favicon.ico"><link rel="apple-touch-icon" href="/icon-192.png"><meta name="theme-color" content="#212121">
<style>
 body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#212121;color:#ececec;
   font-family:"Segoe UI",system-ui,sans-serif;text-align:center}
 .box{width:min(340px,88vw);display:flex;flex-direction:column;gap:14px}
 img{width:76px;height:76px;margin:0 auto 4px;border-radius:20px} h1{font-size:1.4rem;margin:0}
 p{margin:0;color:#9a9a9a;line-height:1.45}
 input{font:inherit;font-size:1.6rem;letter-spacing:.5em;text-align:center;padding:12px;border-radius:14px;
   border:1px solid #353535;background:#2a2a2a;color:#ececec}
 button,a.btn{font:inherit;font-weight:650;padding:13px;border:0;border-radius:999px;background:#ececec;color:#171717;
   text-decoration:none;display:block}
 a.alt{background:#2a2a2a;color:#ececec;border:1px solid #353535}
 .err{color:#ef8a8a} .small{font-size:.86rem}
</style>"""

LOGIN_PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">""" + STYLE + """</head><body>
<form class="box" method="post" action="/login">
<img src="/icon-192.png" alt=""><h1>Koro</h1>
<p>Wpisz PIN widoczny na komputerze<br>(ikona telefonu na lewym pasku).</p>
<input name="pin" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="one-time-code" autofocus required>
{error}<button type="submit">Otwórz</button></form></body></html>"""


def _login_page(error: str = "") -> str:
    return LOGIN_PAGE.replace("{error}", f'<p class="err">{escape(error)}</p>' if error else "")


def _login_get():
    return _login_page()


def _login_post():
    ip = bottle.request.remote_addr or "?"
    if _locked(ip):
        return _login_page("Za dużo błędnych prób. Odczekaj 5 minut.")
    data = _load()
    pin = (bottle.request.forms.get("pin") or "").strip()
    if not hmac.compare_digest(pin, data["pin"]):
        _fails.setdefault(ip, []).append(time.time())
        log.warning("Wrong phone PIN from %s", ip)
        return _login_page("Zły PIN. Sprawdź numer na komputerze.")
    _fails.pop(ip, None)
    log.info("Phone signed in from %s", ip)
    bottle.response.set_cookie(COOKIE, _token(data), max_age=COOKIE_AGE, path="/", httponly=True, samesite="lax")
    bottle.redirect("/index.html")


GET_PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">""" + STYLE + """</head><body><div class="box">
<img src="/icon-192.png" alt=""><h1>Koro</h1>
{apk}
<a class="btn alt" href="/index.html">Otwórz w przeglądarce</a>
</div></body></html>"""


def _get_page():
    apk = ('<p>Zainstaluj aplikację raz. Zawsze pokazuje najnowszą wersję z Twojego komputera.</p>'
           f'<a class="btn" href="/{APK_NAME}" download>Pobierz aplikację na Androida</a>'
           '<p class="small">Po pobraniu stuknij plik i zezwól na instalację z Chrome, jeśli Android zapyta.</p>'
           if APK.exists() else "")
    return GET_PAGE.replace("{apk}", apk)


def _apk():
    if not APK.exists():
        raise bottle.HTTPResponse(status=404, body="Aplikacja na Androida nie jest jeszcze zbudowana.")
    return bottle.static_file(APK.name, root=str(APK.parent), mimetype="application/vnd.android.package-archive",
                              download=APK_NAME)


def _hello():
    bottle.response.content_type = "application/json"
    return json.dumps({"app": "learning-app", "remote": tailscale_ip()})


def _export():
    from backend import phone_sync
    bottle.response.content_type = "application/json"
    return json.dumps(phone_sync.export(), ensure_ascii=False)


_import_lock = threading.Lock()


def _import():
    """The phone's work done without the PC. An operation the PC has already applied is skipped, so nothing is
    added twice when the phone sends again (say the answer to its first try got lost). The ids given to the
    phone's new things are kept per phone, for operations that refer to them later."""
    from backend import phone_sync
    body = bottle.request.json or {}
    ops = [o for o in (body.get("ops") or []) if isinstance(o, dict)]
    device = str(body.get("device") or (ops[0].get("dev") if ops else "") or "phone")[:40]
    bottle.response.content_type = "application/json"
    state_file = data_dir() / "phone_sync_state.json"
    with _import_lock:
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        seen = state.setdefault("seen", [])
        known = set(seen)
        marks = [hashlib.sha1(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20] for o in ops]
        fresh = [o for o, m in zip(ops, marks) if m not in known]
        ids = state.setdefault("ids", {}).setdefault(device, {})
        result = phone_sync.apply(fresh, ids)
        for kind, new in result["ids"].items():
            ids.setdefault(kind, {}).update(new)
        result["skipped"] = len(ops) - len(fresh)
        state["seen"] = (seen + [m for m in marks if m not in known])[-5000:]
        state_file.write_text(json.dumps(state), encoding="utf-8")
    return json.dumps(result)


def _manifest():
    bottle.response.content_type = "application/manifest+json"
    return json.dumps({
        "name": "Koro", "short_name": "Koro", "start_url": "/index.html", "display": "standalone",
        "scope": "/", "id": "/index.html", "background_color": "#212121", "theme_color": "#212121",
        "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}],
    })


def make_app() -> bottle.Bottle:
    """A Bottle app with the PIN gate; eel adds its own routes to it."""
    app = bottle.Bottle()
    app.add_hook("before_request", _gate)
    app.route("/login", "GET", _login_get)
    app.route("/login", "POST", _login_post)
    app.route("/manifest.webmanifest", "GET", _manifest)
    app.route("/la-hello", "GET", _hello)
    app.route("/la-export", "GET", _export)          # behind the PIN gate, like the app itself
    app.route("/la-import", "POST", _import)
    app.route("/get", "GET", _get_page)
    app.route("/" + APK_NAME, "GET", _apk)
    return app
