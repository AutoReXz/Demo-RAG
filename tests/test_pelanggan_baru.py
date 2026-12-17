"""Seluruh skenario pelanggan baru (scripts/uji_pelanggan_baru.py) dijalankan sebagai bagian dari pytest."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import uji_pelanggan_baru as uji  # noqa: E402


def test_semua_skenario_pelanggan_baru_lulus():
    hasil = uji.jalankan(use_llm=False)
    gagal = {h["id"]: [g for t in h["turns"] for g in t["gagal"]] for h in hasil if not h["lulus"]}
    assert not gagal, gagal
    assert len(hasil) >= 100
