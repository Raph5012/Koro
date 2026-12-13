"""Application settings, read from environment / .env (no secrets in code)."""
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

# Models tried in this order when OLLAMA_MODEL is not set or not installed. Gemma 4 12B first: strong at writing,
# good Polish, and a long context costs it little memory (room for many source passages).
PREFERRED_MODELS = (
    "gemma4:12b",
    "hf.co/SC117/gemma-4-12B-it-heretic-QAT-GGUF:UD-Q4_K_XL",
    "hf.co/igorls/gemma-4-12B-it-heretic-GGUF:Q4_K_M",
    "qwen3.5:9b",
)


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_host: str
    ollama_model: str
    ollama_timeout: int
    app_port: int
    phone_access: bool


def ipv4_loopback(url: str) -> str:
    """On Windows "localhost" tries IPv6 first and waits ~2 s per connection; Ollama/Postgres listen on IPv4."""
    return re.sub(r"(?i)(//)localhost(?=[:/]|$)", r"\g<1>127.0.0.1", url)


def data_dir() -> Path:
    base = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share") / "LearningApp"
    base.mkdir(parents=True, exist_ok=True)
    return base


def log_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _default_database_url() -> str:
    return "sqlite:///" + (data_dir() / "learning_app.db").as_posix()


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL") or _default_database_url(),
        ollama_host=ipv4_loopback(os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")),
        ollama_model=os.getenv("OLLAMA_MODEL", ""),
        ollama_timeout=int(os.getenv("OLLAMA_TIMEOUT", "300")),
        app_port=int(os.getenv("APP_PORT", "8790")),
        phone_access=os.getenv("APP_PHONE_ACCESS", "1").lower() not in ("0", "false", "no", "off"),
    )
