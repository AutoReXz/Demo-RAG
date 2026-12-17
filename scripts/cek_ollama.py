"""Diagnosa LLM lokal (Ollama).

    python scripts/cek_ollama.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import load_settings  # noqa: E402
from core.llm import OllamaClient  # noqa: E402


def main() -> int:
    s = load_settings()
    print("1. LLM_PROVIDER :", s.llm_provider, "" if s.llm_provider == "ollama" else "(set LLM_PROVIDER=ollama di .env)")
    c = OllamaClient(s.ollama_url, s.ollama_model, s.ollama_timeout_s)
    ok, msg = c.health()
    print("2. Ollama       :", msg)
    if not ok:
        return 1
    try:
        info = c._post("/api/show", {"model": s.ollama_model})
        caps = info.get("capabilities") or []
        fam = (info.get("details") or {}).get("family", "?")
        print(f"   Model        : keluarga {fam}, kemampuan {caps}")
        if "thinking" in caps:
            print("   Catatan      : model ini bisa 'berpikir'. Jika langkah 5 terpotong karena thinking,")
            print("                  pakai OLLAMA_MODEL=qwen3:4b-instruct-2507-q4_K_M (tanpa thinking).")
    except Exception as exc:  # versi Ollama lama mungkin tidak punya /api/show
        print("   Model        : info tidak tersedia:", exc)
    for label, q in [("3. Pahami maksud", "Min, filter hidrolik traktor 855 berapa?"),
                     ("4. Pahami maksud", "minta mekanik datang ke sawah")]:
        t0 = time.perf_counter()
        u = c.understand(q, [])
        dt = time.perf_counter() - t0
        print(f"{label:16}: {u.model_dump() if u else 'GAGAL -> ' + str(c.last_error)}  ({dt:.1f} dtk)")
    t0 = time.perf_counter()
    out = c.compose("Filter Hidrolik kode TB504.581E.2, untuk HTR 855. Harga demo: Rp250.000. Stok demo: 15.")
    dt = time.perf_counter() - t0
    print(f"5. Rapikan kalimat: {out!r} ({dt:.1f} dtk)" if out else f"5. Rapikan kalimat: GAGAL -> {c.last_error} ({dt:.1f} dtk)")
    print("   Statistik    :", c.stats)
    print("   (Pemeriksa jawaban di aplikasi tetap menolak hasil yang mengubah angka.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
