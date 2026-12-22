"""Uji semua pertanyaan dari tab Pertanyaan_Uji dan Pertanyaan_Uji_Lanjutan.


Pakai sebagai gerbang rilis: keluar dengan kode 1 jika ada yang gagal.
    python scripts/run_eval.py          # mode offline (tanpa LLM)
    python scripts/run_eval.py --llm    # pakai LLM sesuai LLM_PROVIDER di .env
    python scripts/run_eval.py --llm --router off   # bandingkan: tanpa router LLM (cara lama)
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.assistant import Assistant  # noqa: E402
from core.audit import AuditLogger, TicketStore  # noqa: E402
from core.config import load_settings  # noqa: E402
from core.data_store import load_catalog  # noqa: E402
from core.evaluation import run_eval, write_report  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="pakai LLM sesuai LLM_PROVIDER di .env")
    ap.add_argument("-v", "--verbose", action="store_true", help="tampilkan jawaban")
    ap.add_argument("--router", choices=["on", "off"], help="paksa router LLM hidup/mati (bawaan: LLM_ROUTER di .env)")
    args = ap.parse_args()
    s = load_settings()
    if args.router:
        s = dataclasses.replace(s, llm_router=args.router == "on")
    catalog = load_catalog(s.data_file)
    tmp = Path(tempfile.mkdtemp(prefix="eval_"))
    a = Assistant(s, catalog, AuditLogger(tmp, s.audit_salt), TicketStore(tmp), use_llm=args.llm)
    if args.llm and not a.llm:
        print("PERINGATAN: --llm diminta tetapi LLM_PROVIDER=offline atau GEMINI_API_KEY kosong; berjalan offline.")
    mode = f"LLM {s.llm_provider} {s.llm_model}, router {'hidup' if s.llm_router else 'mati'}" if a.llm else "offline"
    if a.llm and s.llm_provider == "ollama":
        ok, msg = a.llm.health()
        print(msg)
        if not ok:
            return 2
    elif a.llm:
        a.llm.wait_for_quota = True
        print(f"Kuota {s.gemini_model}: maks {s.llm_max_calls_per_min} panggilan/menit; eval akan menunggu bila perlu.")
    print(f"Versi data {catalog.version} | mode {mode}\n")
    res = run_eval(a)
    for r in res:
        mark = "LULUS" if r["Lulus"] else "GAGAL"
        print(f"{r['ID']} {mark:5} {r['Rute (teks)']:22} {r['Pertanyaan']}")
        if args.verbose or not r["Lulus"]:
            print("      diharapkan:", r["Diharapkan"], "| alasan:", r["Alasan gagal"] or "-")
    passed = sum(r["Lulus"] for r in res)
    print(f"\n{passed}/{len(res)} lulus")
    stats = a.llm.stats if a.llm else None
    if stats:
        print("Statistik panggilan LLM:", stats)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    out = Path(__file__).resolve().parent.parent / "laporan_eval" / f"laporan_uji_{stamp}.md"
    write_report(res, out, mode, catalog.version, stats)
    print(f"\nLaporan lengkap: {out}")
    return 0 if passed == len(res) else 1


if __name__ == "__main__":
    sys.exit(main())
