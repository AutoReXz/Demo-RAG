"""Memuat sistem prompt dari file .md di folder prompts/ (mudah diedit tanpa mengubah kode).

- Hanya teks antara <!-- PROMPT-MULAI --> dan <!-- PROMPT-SELESAI --> yang dikirim ke model; teks lain di file adalah catatan.
  Tanpa penanda, seluruh file dipakai.
- Penanda <<NAMA>> diisi dari katalog. Penanda wajib harus ada; jika tidak, file dianggap rusak.
- File hilang, kosong, atau rusak: pakai prompt cadangan bawaan (dari kode) dan sebutkan alasannya.
- File dibaca ulang saat berubah (berdasarkan waktu ubah), jadi edit terbaca tanpa restart.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPT_DIR = ROOT / "prompts"
_START, _END = "<!-- PROMPT-MULAI -->", "<!-- PROMPT-SELESAI -->"
_cache: dict[Path, tuple[float, str]] = {}
last_source: dict[str, str] = {}  # nama -> "file" | "cadangan: alasan" (untuk jejak dan diagnosis)


def _read(path: Path) -> str | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if _START in raw and _END in raw and raw.index(_START) < raw.index(_END):
        raw = raw.split(_START, 1)[1].split(_END, 1)[0]
    text = raw.strip()
    _cache[path] = (mtime, text)
    return text


def load_prompt(name: str, fallback: str, subs: dict[str, str] | None = None, required: tuple[str, ...] = (),
                directory: Path | None = None) -> str:
    """Prompt `prompts/<name>.md`; `fallback` (sudah berisi isian) dipakai bila file bermasalah."""
    path = (directory or PROMPT_DIR) / f"{name}.md"
    text = _read(path)
    if not text:
        last_source[name] = f"cadangan: file {path.name} hilang atau kosong"
        return fallback
    for key in required:
        if f"<<{key}>>" not in text:
            last_source[name] = f"cadangan: penanda <<{key}>> tidak ada di {path.name}"
            return fallback
    for key, value in (subs or {}).items():
        text = text.replace(f"<<{key}>>", value)
    if re.search(r"<<[A-Z_]+>>", text):
        last_source[name] = f"cadangan: ada penanda yang tidak dikenal di {path.name}"
        return fallback
    last_source[name] = "file"
    return text
