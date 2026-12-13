# Koro: postęp

2026-12-13 (niedziela): dokończone wszystko z listy:
- tekst lekcji wpływa płynnie (każdy nowy fragment wyłania się z rozmycia, zmieniają się tylko zmienione bloki, drzewo znika płynnie),
- gałęzie mapy: każda odchodzi od pnia na swojej wysokości, rysowane warstwami bez mieszania kolorów,
- przy sprawdzaniu faktów po tekście przesuwa się światło,
- przy układaniu quizu rośnie małe drzewo,
- mapa z podtematami sprawdzona na telefonie (375 px).

Do zrobienia: lekcja "Struktura rynku i uczestnicy finansów" przerwana przez wyłączenie PC: kliknąć Odśwież (to uruchamia model).

## Phone: three ways to connect (2026-12-13, commit d171eb1)
- First start of the Android app (v2.0, versionCode 4) asks: Automatycznie / W domu (Wi-Fi) / Zdalnie (Tailscale) / Bez komputera (klucz API). Later from the drawer: "Połączenie".
- Auto: saved Wi-Fi address, then the PC's Tailscale address (the PC reports it in /la-hello; the phone saves it at every sync), then a short Wi-Fi scan, then the built-in page.
- Built-in page = frontend/ copied into android assets by scripts/build_android.py, with frontend/offline/offline.js in place of eel (prompts and stop words exported from Python).
- Sync: phone sends ops.json to /la-import (PC skips ops it already applied, keeps id maps per phone in phone_sync_state.json), then downloads /la-export into data.json.
- API keys on the phone: Android Keystore AES-GCM (Store.java). Only the built-in page can use files, keys and HTTP.
- Tested: browser harness with fake DeepSeek (lesson, quiz, grading, map, ops), ops applied to a SQLite copy of the real data, emulator (chooser, auto connect, sync, offline page with real data, real DeepSeek 401 through the bridge, Wikipedia, switch back to the PC on resume).
