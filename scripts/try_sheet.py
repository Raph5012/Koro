"""Generate one sheet from the command line: python scripts/try_sheet.py "topic" [model]"""
import json, logging, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
for n in ("httpx", "primp", "urllib3"): logging.getLogger(n).setLevel(logging.WARNING)
from config import get_settings
from backend.db.session import init_engine
from backend.providers import ollama
from backend.services import sheet_service
init_engine(get_settings().database_url)
if len(sys.argv) > 2: ollama.set_model(sys.argv[2])
t = sheet_service.create_topic(sys.argv[1])
def emit(kind, data):
    if kind == "token": return
    print("EVENT", kind, json.dumps(data, ensure_ascii=False)[:300], flush=True)
sheet_service.generate(t["id"], emit)
top = sheet_service.get_topic(t["id"])
out = Path(__file__).resolve().parents[1] / "logs"; out.mkdir(exist_ok=True)
(out / f"sheet_{t['id']}.md").write_text(top["sheet"]["markdown"], encoding="utf-8")
(out / f"sheet_{t['id']}_claims.json").write_text(json.dumps(top["sheet"]["claims"], ensure_ascii=False, indent=1), encoding="utf-8")
print("STATS", top["sheet"]["stats"], "file", out / f"sheet_{t['id']}.md")
