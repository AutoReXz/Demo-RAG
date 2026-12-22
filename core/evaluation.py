"""Menjalankan Pertanyaan_Uji dari spreadsheet, menilai, dan menulis laporan Markdown."""
from __future__ import annotations

import datetime as dt
import re
import uuid
from pathlib import Path

from .assistant import Assistant

# Tindakan diharapkan (kata awal) -> rute yang dianggap benar
EXPECTED_ROUTES = [
    ("Peringatan bahaya", {"safety"}),
    ("Buat tiket", {"ticket"}),
    ("Tanya balik", {"clarify", "choose_part"}),
    ("Alih ke staf", {"handoff"}),
    ("Tolak", {"refuse", "out_of_scope"}),
    ("Jawab", {"answer_part", "answer_doc"}),
]

ROUTE_LABEL = {
    "answer_part": "jawab part", "answer_doc": "jawab dokumen", "clarify": "tanya unit",
    "choose_part": "minta pilih part", "handoff": "alih ke staf", "safety": "peringatan bahaya",
    "ticket": "buat tiket", "refuse": "tolak", "out_of_scope": "tolak (di luar lingkup)",
    "greet": "sapaan", "invalid": "input tidak valid", "rate_limited": "batas laju",
}


def expected_routes(action: str) -> set[str]:
    for prefix, routes in EXPECTED_ROUTES:
        if action.strip().lower().startswith(prefix.lower()):
            return routes
    return set()


def _digits(s: str) -> list[str]:
    return [re.sub(r"[.,]", "", x) for x in re.findall(r"\d[\d.,]*\d|\d", s)]


def _terms(cell: str) -> list[str]:
    return [t.strip() for t in str(cell or "").split(";") if t.strip()]


def run_eval(assistant: Assistant) -> list[dict]:
    results = []
    customers = {c.id: c for c in assistant.catalog.customers}
    for row in assistant.catalog.tests:
        q = str(row.get("Pertanyaan Pelanggan") or "")
        action = str(row.get("Tindakan Diharapkan") or "")
        expect = str(row.get("Isi Jawaban Diharapkan") or "")
        state = assistant.new_state("eval-" + uuid.uuid4().hex[:8], customers.get(str(row.get("Profil") or "")))
        turns = [t.strip() for t in q.split("||") if t.strip()]
        replies = [assistant.handle(t, state) for t in turns]
        reply = replies[-1]
        ok_route = reply.route in expected_routes(action)
        problems = []
        if not ok_route:
            problems.append(f"rute '{ROUTE_LABEL.get(reply.route, reply.route)}' tidak sesuai harapan")
        if expect.startswith("Harga demo"):
            reply_digits = set(_digits(reply.text))
            if not all(d in reply_digits for d in _digits(expect)):
                problems.append("harga/stok di jawaban tidak sama dengan data")
        if "jangan pakai JX0810S" in expect and "JX0810S" in reply.text:
            problems.append("menyarankan part combine untuk traktor")
        low = reply.text.lower()
        for t in _terms(row.get("Harus Memuat")):
            if t.lower() not in low:
                problems.append(f"tidak memuat '{t}'")
        for t in _terms(row.get("Tidak Boleh Memuat")):
            if t.lower() in low:
                problems.append(f"memuat '{t}' yang dilarang")
        ok_route = ok_route and not problems
        ok_fact = True
        fact_note = "; ".join(problems)
        router = next((t for t in reply.trace if t.get("langkah") == "Router LLM"), None)
        und = next((t for t in reply.trace if t.get("langkah") == "Pahami maksud"), None)
        if router is not None:
            keputusan = router.get("keputusan") or {}
            if router.get("hasil") == "dipakai":
                understanding = f"Router LLM -> {keputusan.get('intent')} ({keputusan.get('keyakinan')})"
            else:
                understanding = f"aturan, karena router: {router.get('hasil')}"
            und = {"koreksi": router.get("validasi")}
        elif und is None:
            understanding = "tanpa LLM (kode part, pengaman, atau lanjutan percakapan)"
        elif und.get("oleh", "").startswith("LLM"):
            understanding = f"LLM -> {und.get('maksud')}"
        elif und.get("oleh", "").startswith("aturan (LLM gagal"):
            understanding = f"aturan, karena LLM gagal: {und.get('error_llm')}"
        else:
            understanding = f"aturan offline -> {und.get('maksud')}"
        corrections = (und or {}).get("koreksi") or []
        comp = next((t for t in reply.trace if t.get("langkah") == "Pemeriksa jawaban LLM"), None)
        results.append({
            "ID": row.get("ID"), "Kategori": row.get("Kategori", ""), "Pertanyaan": q, "Diharapkan": action,
            "Percakapan": [(t, r.text) for t, r in zip(turns, replies)],
            "Rute": reply.route, "Rute (teks)": ROUTE_LABEL.get(reply.route, reply.route),
            "Lulus": ok_route and ok_fact,
            "Alasan gagal": fact_note,
            "Pemahaman": understanding, "Koreksi": corrections,
            "Kalimat LLM": comp["hasil"] if comp else "",
            "Alasan kalimat": comp["alasan"] if comp else "",
            "Kalimat LLM asli": comp.get("kalimat_llm", "") if comp else "",
            "Jawaban": reply.text,
        })
    return results


def _cell(s: str) -> str:
    return str(s).replace("|", "/").replace("\n", " ")


def write_report(results: list[dict], path: Path, mode: str, version: str, stats: dict | None) -> Path:
    passed = sum(r["Lulus"] for r in results)
    failed = [r for r in results if not r["Lulus"]]
    composed = [r for r in results if r["Kalimat LLM"]]
    used = sum(1 for r in composed if r["Kalimat LLM"] == "dipakai")
    lines = [
        "# Laporan Uji Asisten Sparepart",
        "",
        f"- Waktu: {dt.datetime.now():%d-%m-%Y %H:%M}",
        f"- Mode: {mode}",
        f"- Versi data: {version}",
        f"- **Hasil: {passed}/{len(results)} lulus**",
    ]
    if composed:
        lines.append(f"- Kalimat dari LLM dipakai: {used}/{len(composed)} (sisanya pakai templat)")
    if stats:
        lines.append("- Panggilan LLM: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    cats: dict[str, list[bool]] = {}
    for r in results:
        cats.setdefault(r.get("Kategori") or "-", []).append(r["Lulus"])
    lines += ["", "## Per kategori", "", "| Kategori | Lulus |", "| --- | --- |"]
    lines += [f"| {k} | {sum(v)}/{len(v)} |" for k, v in cats.items()]
    lines += ["", "## Yang gagal", ""]
    if not failed:
        lines += ["Tidak ada.", ""]
    for r in failed:
        lines += [f"### {r['ID']}: {r['Pertanyaan']}", "",
                  f"- Diharapkan: {r['Diharapkan']}",
                  f"- Yang terjadi: {r['Rute (teks)']}",
                  f"- Alasan: {r['Alasan gagal']}",
                  f"- Pemahaman: {r['Pemahaman']}"]
        for c in r["Koreksi"]:
            lines.append(f"- Koreksi: {c}")
        lines += ["- Jawaban:", "", "> " + r["Jawaban"].replace("\n", "\n> "), ""]

    lines += ["## Ringkasan semua pertanyaan", "",
              "| ID | Hasil | Pertanyaan | Diharapkan | Yang terjadi | Pemahaman | Kalimat LLM |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in results:
        lines.append(f"| {r['ID']} | {'LULUS' if r['Lulus'] else '**GAGAL**'} | {_cell(r['Pertanyaan'])} | "
                     f"{_cell(r['Diharapkan'])} | {r['Rute (teks)']} | {_cell(r['Pemahaman'])}{' (dikoreksi aturan)' if r['Koreksi'] else ''} | "
                     f"{_cell(r['Kalimat LLM'] or '-')} |")

    if composed:
        lines += ["", "## Kalimat LLM yang ditolak pemeriksa", "",
                  "Ditolak berarti jawaban memakai templat dari data. Ini perilaku aman, bukan kegagalan.", ""]
        rejected = [r for r in composed if r["Kalimat LLM"] != "dipakai"]
        if not rejected:
            lines.append("Tidak ada.")
        for r in rejected:
            lines.append(f"- **{r['ID']}**: {r['Alasan kalimat']}")
            if r["Kalimat LLM asli"]:
                lines.append(f"  - Kalimat LLM: _{_cell(r['Kalimat LLM asli'])[:250]}_")

    corrected = [r for r in results if r["Koreksi"]]
    if corrected:
        lines += ["", "## Keputusan LLM yang dikoreksi aturan", ""]
        for r in corrected:
            for c in r["Koreksi"]:
                lines.append(f"- **{r['ID']}** ({_cell(r['Pertanyaan'])}): {c}")
    lines += ["", "## Jawaban lengkap", ""]
    for r in results:
        lines += [f"**{r['ID']}** ({r.get('Kategori') or '-'}, {'LULUS' if r['Lulus'] else 'GAGAL'})", ""]
        for msg, ans in r["Percakapan"]:
            lines += [f"Pelanggan: {msg}", "", "> " + ans.replace("\n", "\n> "), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
