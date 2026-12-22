"""Konfigurasi dari .env. Rahasia hanya dibaca dari environment, tidak pernah ditulis ke log."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=False)


def _str(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _bool(name: str, default: bool) -> bool:
    value = _str(name)
    if not value:
        return default
    return value.lower() in {"1", "true", "ya", "yes", "on"}


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(_str(name, str(default)))
    except ValueError:
        value = default
    return max(low, min(high, value))


def _path(name: str, default: str) -> Path:
    p = Path(_str(name, default))
    return p if p.is_absolute() else ROOT / p


@dataclass(frozen=True)
class Settings:
    llm_provider: str  # "ollama" | "gemini" | "offline"
    ollama_url: str
    ollama_model: str
    ollama_timeout_s: int
    gemini_api_key: str
    gemini_model: str
    llm_timeout_s: int
    llm_max_calls_per_min: int
    llm_compose: bool
    data_file: Path
    log_dir: Path
    max_input_chars: int
    max_msgs_per_min: int
    stock_max_age_days: int
    kill_switch: bool
    audit_salt: str
    audit_salt_is_random: bool
    llm_router: bool = True  # True: LLM router terpisah memilih arah pesan; False: cara lama (aturan + LLM klasifikasi)

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider == "ollama" or (self.llm_provider == "gemini" and bool(self.gemini_api_key))

    @property
    def llm_model(self) -> str:
        return self.ollama_model if self.llm_provider == "ollama" else self.gemini_model

    def __repr__(self) -> str:  # jangan pernah menampilkan key
        return f"Settings(provider={self.llm_provider!r}, model={self.llm_model!r}, llm_enabled={self.llm_enabled})"


def load_settings() -> Settings:
    salt = _str("AUDIT_SALT")
    key = _str("GEMINI_API_KEY")
    provider = _str("LLM_PROVIDER", "gemini" if key else "offline").lower()
    if provider not in {"ollama", "gemini", "offline"}:
        provider = "offline"
    return Settings(
        llm_provider=provider,
        ollama_url=_str("OLLAMA_URL", "http://localhost:11434"),
        ollama_model=_str("OLLAMA_MODEL", "qwen3:4b"),
        ollama_timeout_s=_int("OLLAMA_TIMEOUT_SECONDS", 60, 5, 300),
        gemini_api_key=key,
        gemini_model=_str("GEMINI_MODEL", "gemini-3.5-flash"),
        llm_timeout_s=_int("LLM_TIMEOUT_SECONDS", 15, 3, 60),
        llm_max_calls_per_min=_int("LLM_MAX_CALLS_PER_MINUTE", 8, 1, 120),
        llm_compose=_bool("LLM_COMPOSE", True),
        data_file=_path("DATA_FILE", "data/Data Demo Asisten Sparepart HCM.xlsx"),
        log_dir=_path("LOG_DIR", "logs"),
        max_input_chars=_int("MAX_INPUT_CHARS", 500, 50, 2000),
        max_msgs_per_min=_int("MAX_MESSAGES_PER_MINUTE", 10, 1, 120),
        stock_max_age_days=_int("STOCK_MAX_AGE_DAYS", 30, 0, 3650),
        kill_switch=_bool("KILL_SWITCH", False),
        audit_salt=salt or secrets.token_hex(16),
        audit_salt_is_random=not salt,
        llm_router=_bool("LLM_ROUTER", True),
    )
