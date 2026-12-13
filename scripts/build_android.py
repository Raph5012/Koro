"""Build the LearningApp Android app and put it where the PC serves it (http://PC:8790/LearningApp.apk).

The app is a thin shell: the whole interface comes live from this PC, so rebuild only when android/ changes.
Needs a JDK 17+ and the Android SDK (android/local.properties points to it).
Usage: python scripts/build_android.py
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANDROID = ROOT / "android"
OUT = ANDROID / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
DIST = ROOT / "dist" / "LearningApp.apk"


def main() -> None:
    gradlew = ANDROID / ("gradlew.bat" if sys.platform == "win32" else "gradlew")
    subprocess.run([str(gradlew), "assembleRelease", "--console=plain", "-q"], cwd=ANDROID, check=True)
    DIST.parent.mkdir(exist_ok=True)
    shutil.copy2(OUT, DIST)
    print(f"Built {DIST} ({DIST.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
