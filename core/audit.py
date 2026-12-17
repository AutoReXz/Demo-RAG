"""Log audit dan tiket. Hanya menyimpan teks yang sudah disamarkan."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import threading
from pathlib import Path

_MAX_BYTES = 5 * 1024 * 1024


class JsonlLog:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict) -> None:
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            if self.path.exists() and self.path.stat().st_size > _MAX_BYTES:
                self.path.replace(self.path.with_suffix(self.path.suffix + ".1"))
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")


class AuditLogger:
    def __init__(self, log_dir: Path, salt: str):
        self._log = JsonlLog(log_dir / "audit.jsonl")
        self._salt = salt.encode()

    def session_ref(self, session_id: str) -> str:
        return hmac.new(self._salt, session_id.encode(), hashlib.sha256).hexdigest()[:16]

    def log(self, session_id: str, **fields) -> None:
        rec = {"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "sesi": self.session_ref(session_id)}
        rec.update(fields)
        self._log.write(rec)


class TicketStore:
    def __init__(self, log_dir: Path):
        self._log = JsonlLog(log_dir / "tiket.jsonl")

    def create(self, kind: str, summary: str, customer_id: str | None, **extra) -> dict:
        ticket = {
            "id": "T" + dt.datetime.now().strftime("%y%m%d%H%M") + secrets.token_hex(2).upper(),
            "waktu": dt.datetime.now().isoformat(timespec="seconds"),
            "jenis": kind, "pelanggan": customer_id or "publik",
            "ringkasan": summary[:300], "status": "Menunggu staf", **extra,
        }
        self._log.write(ticket)
        return ticket
