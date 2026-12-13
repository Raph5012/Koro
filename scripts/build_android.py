"""Build the Koro Android app and put it where the PC serves it (http://PC:8790/Koro.apk).

With the PC in reach the app shows the PC's page live. For working without the PC it also carries a copy of the
page (assets/web: frontend/ with offline.js in place of the PC's eel.js), so rebuild when android/ or the page
changes if the phone should have the newest page offline too.
Needs a JDK 17+ and the Android SDK (android/local.properties points to it).
Usage: python scripts/build_android.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANDROID = ROOT / "android"
OUT = ANDROID / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
DIST = ROOT / "dist" / "Koro.apk"


FRONTEND = ROOT / "frontend"
ASSETS = ANDROID / "app" / "src" / "main" / "assets" / "web"


def build_web() -> None:
    """The page for working without the PC: the same files, offline.js instead of the PC's eel.js, and the prompts
    and stop words from the Python side (so both write lessons the same way)."""
    sys.path.insert(0, str(ROOT))
    from backend import prompts
    from backend.research import web
    if ASSETS.exists():
        shutil.rmtree(ASSETS)
    shutil.copytree(FRONTEND, ASSETS, ignore=shutil.ignore_patterns("offline"))
    shutil.copy2(FRONTEND / "offline" / "offline.js", ASSETS / "js" / "offline.js")
    data = {k: getattr(prompts, k) for k in dir(prompts) if k.isupper()}
    (ASSETS / "js" / "offline-data.js").write_text(
        "window.KORO_PROMPTS = " + json.dumps(data, ensure_ascii=False) + ";\n"
        "window.KORO_STOP = " + json.dumps(sorted(web._STOP), ensure_ascii=False) + ";\n", encoding="utf-8")
    index = (ASSETS / "index.html").read_text(encoding="utf-8")
    tag = '<script src="/eel.js" defer></script>'
    assert tag in index, "index.html no longer loads /eel.js: update build_web()"
    index = index.replace(tag, '<script src="js/offline-data.js" defer></script>\n  <script src="js/offline.js" defer></script>')
    (ASSETS / "index.html").write_text(index, encoding="utf-8")
    # this PC's Tailscale address, so a phone that never met the PC at home still finds it from anywhere
    from backend.phone_access import tailscale_ip
    from config import get_settings
    ts = tailscale_ip()
    (ASSETS.parent / "pc.json").write_text(json.dumps(
        {"remote": f"http://{ts}:{get_settings().app_port}" if ts else None}), encoding="utf-8")


def main() -> None:
    build_web()
    gradlew = ANDROID / ("gradlew.bat" if sys.platform == "win32" else "gradlew")
    subprocess.run([str(gradlew), "assembleRelease", "--console=plain", "-q"], cwd=ANDROID, check=True)
    DIST.parent.mkdir(exist_ok=True)
    shutil.copy2(OUT, DIST)
    print(f"Built {DIST} ({DIST.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
