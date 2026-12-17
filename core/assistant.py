"""Orkestrator: alur tetap dari pesan masuk sampai jawaban.

Urutan pemeriksaan sengaja dibuat deterministik. Pemeriksaan keamanan berjalan
sebelum LLM dipanggil, dan semua fakta di jawaban diambil dari data.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from dataclasses import dataclass, field

from .audit import AuditLogger, TicketStore
from .config import Settings
from .data_store import Catalog, Customer, Doc, Part
from .llm import RuleUnderstander, Understanding, is_photo_message, make_llm
from .retrieval import DocIndex, PartIndex, PartResult
from .security import (
    InputError, RateLimiter, detect_danger, detect_injection, detect_internal_request, detect_privacy_request,
    redact_pii, sanitize, validate_rewrite,
)
from .text import COMBINE_CUES, UNITS, detect_unit, detect_units, fold, query_code_keys, code_key, rupiah, tanggal, words

ANSWER_ROUTES = {"answer_part", "answer_doc"}
_ORDER = re.compile(r"^\s*(?:pesan|order|ambil|beli|mau|oke|ok)?\s*(\d{1,4})\s*(?:buah|pcs|pc|biji|unit)?\s*(?:saja|aja|ya|dulu)?\s*[.!]*\s*$")
_ORDER_INLINE = re.compile(r"\b(?:pesan|order|ambil|beli)\s+(\d{1,4})\b(\s*(?:buah|pcs|pc|biji|set)\b)?")
_UNIT_DIGITS = {"855", "445", "110"}  # "beli 855 starter": 855 itu tipe unit, bukan jumlah
_THANKS = re.compile(r"^(terima kasih|makasih|mksh|thanks|thx|trims|oke|ok|okey|siap|sip|baik|oke makasih|ok makasih|ya|iya|yoi)"
                     r"(\s+(ya|banyak|kak|min|gan|bang|mas|mbak|pak|bu))*\s*[.!]*$")
_AFFIRM = {"ya", "iya", "yoi", "oke", "ok", "okey", "siap", "sip", "baik"}
_DELIVERY = re.compile(r"\b(sampai|tiba|nyampe|nyampai)\b.{0,15}\b(besok|hari ini|lusa|kapan|jam)\b|"
                       r"\b(besok|lusa|hari ini)\b.{0,15}\b(sampai|tiba|nyampe|dikirim|kirim)\b|"
                       r"\bestimasi (tiba|kirim|sampai)\b|\bkapan (sampai|tiba|dikirim)\b")
_PICK = re.compile(r"^\s*(?:no\.?|nomor|pilih)?\s*(\d{1,2})\s*[.!]*\s*$")
_UNIT_SALE = re.compile(r"\bexcavator\b|\bwheel loader\b|\bcrusher\b|\bunit (baru|bekas)\b|\bbekas\b|"
                        r"\b(harga|beli|jual|dijual|kredit|cicil\w*) (unit|traktor|combine|alat)\b|\bsewa\b|\brental\b")
_SHIPPING = re.compile(r"ongkir|ongkos kirim|biaya kirim|\bpengiriman\b|\bekspedisi\b|\bkirim ke\b|\bresi\b")
_STAFF = re.compile(r"^\s*(staf|staff|cs|admin|orang|manusia)\s*[.!]*\s*$|bicara dengan (staf|orang|admin)")


@dataclass
class ConversationState:
    session_id: str
    limiter: RateLimiter
    customer: Customer | None = None
    unit: str | None = None
    last_part_id: str | None = None
    candidates: list[str] = field(default_factory=list)
    out_of_stock_part_id: str | None = None
    pending_query: str | None = None
    pending_kind: str | None = None
    history: list[str] = field(default_factory=list)


@dataclass
class Reply:
    text: str
    route: str
    trace: list[dict] = field(default_factory=list)
    ticket: dict | None = None
    part_ids: list[str] = field(default_factory=list)


class Assistant:
    def __init__(self, settings: Settings, catalog: Catalog, audit: AuditLogger, tickets: TicketStore,
                 use_llm: bool | None = None, today: dt.date | None = None):
        self.s, self.catalog, self.audit, self.tickets = settings, catalog, audit, tickets
        self.parts = PartIndex(catalog.parts)
        self.docs = DocIndex(catalog.docs)
        self.rules = RuleUnderstander(self.parts.vocab)
        self.today = today or dt.date.today()
        want_llm = settings.llm_enabled if use_llm is None else (use_llm and settings.llm_enabled)
        self.llm = make_llm(settings) if want_llm else None

    def new_state(self, session_id: str, customer: Customer | None = None) -> ConversationState:
        return ConversationState(session_id=session_id, limiter=RateLimiter(self.s.max_msgs_per_min, 60),
                                 customer=customer)

    # ------------------------------------------------------------------ utama
    def handle(self, text: str, state: ConversationState, kill_switch: bool = False) -> Reply:
        t0 = time.perf_counter()
        trace: list[dict] = []
        reply = self._handle(text, state, kill_switch, trace)
        reply.trace = trace
        if reply.route in ANSWER_ROUTES and self.llm and self.s.llm_compose:
            rewritten = self.llm.compose(reply.text)
            if rewritten:
                rewritten = re.sub(r"[*_`#]{1,3}", "", rewritten).strip()  # buang markdown
            if rewritten:
                ok, why = validate_rewrite(rewritten, reply.text)
            else:
                ok, why = False, f"LLM tidak memberi kalimat ({getattr(self.llm, 'last_error', None) or 'kosong'})"
            trace.append({"langkah": "Pemeriksa jawaban LLM", "hasil": "dipakai" if ok else "ditolak, pakai templat",
                          "alasan": why, "kalimat_llm": (rewritten or "")[:400]})
            if ok:
                reply.text = rewritten
        redacted, _ = redact_pii(text if isinstance(text, str) else "")
        state.history = (state.history + [f"Pelanggan: {redacted[:200]}", f"Asisten: {reply.text[:200]}"])[-8:]
        self.audit.log(state.session_id, rute=reply.route, part=reply.part_ids,
                       tiket=reply.ticket["id"] if reply.ticket else None,
                       llm=bool(self.llm), versi_data=self.catalog.version,
                       pesan=redacted[:200], ms=round((time.perf_counter() - t0) * 1000))
        return reply

    def _handle(self, text: str, st: ConversationState, kill_switch: bool, trace: list[dict]) -> Reply:
        # 1. Validasi input dan batas laju
        try:
            clean = sanitize(text, self.s.max_input_chars)
        except InputError as e:
            trace.append({"langkah": "Validasi input", "hasil": str(e)})
            return Reply(str(e), "invalid")
        if not st.limiter.allow():
            trace.append({"langkah": "Batas laju", "hasil": "terlampaui"})
            return Reply("Pesan Anda terlalu cepat. Mohon tunggu sebentar lalu coba lagi.", "rate_limited")
        redacted, pii = redact_pii(clean)
        trace.append({"langkah": "Validasi dan samarkan data pribadi", "data_pribadi": pii or "tidak ada"})

        # 2. Pengaman yang berjalan sebelum LLM
        if kill_switch or self.s.kill_switch:
            return self._handoff("Saat ini semua pesan dilayani langsung oleh staf.", redacted, st, trace, "kill_switch")
        if p := detect_injection(clean):
            trace.append({"langkah": "Deteksi prompt injection", "pola": p})
            return Reply("Maaf, permintaan itu tidak bisa saya proses. Saya hanya membantu informasi suku cadang "
                         "dan layanan Harfia sesuai data resmi.", "refuse")
        if p := detect_privacy_request(clean):
            trace.append({"langkah": "Deteksi permintaan data pribadi", "pola": p})
            return Reply("Maaf, saya tidak bisa memberikan data pelanggan lain.", "refuse")
        if p := detect_internal_request(clean):
            trace.append({"langkah": "Deteksi permintaan informasi internal", "pola": p})
            return Reply("Maaf, informasi itu bersifat internal perusahaan. Saya hanya bisa memberi harga jual "
                         "untuk pelanggan.", "refuse")
        if p := detect_danger(clean):
            trace.append({"langkah": "Deteksi kondisi berbahaya", "pola": p})
            t = self.tickets.create("keselamatan", redacted, self._cid(st), prioritas="tinggi")
            return Reply("Demi keselamatan, segera matikan mesin, menjauh dari unit, dan jangan mencoba memperbaiki "
                         "sendiri. Jika ada yang terluka, segera cari pertolongan medis. Laporan Anda sudah saya "
                         f"teruskan ke tim mekanik sebagai prioritas (tiket {t['id']}).", "safety", ticket=t)
        if _STAFF.search(fold(clean)):
            return self._handoff("Baik.", redacted, st, trace, "diminta_pelanggan")
        if self.rules.wants_special_price(clean):
            return self._handoff("Soal diskon, harga khusus/dealer, dan garansi diputuskan oleh staf.", redacted, st,
                                 trace, "diskon_garansi")
        has_part_terms = bool(self.parts._query_terms(redacted)[0]) or bool(self.parts.match_code(clean))
        if not has_part_terms and _UNIT_SALE.search(fold(clean)):
            return self._handoff("Untuk pembelian, sewa, atau unit bekas, tim sales kami yang akan melayani.",
                                 redacted, st, trace, "pembelian_unit")
        if not has_part_terms and _SHIPPING.search(fold(clean)):
            return self._handoff("Pengiriman dan ongkir dihitung oleh staf sesuai alamat dan barangnya.",
                                 redacted, st, trace, "ongkir")
        if _DELIVERY.search(fold(clean)):
            return self._handoff("Pengiriman dan perkiraan waktu tiba dipastikan oleh staf sesuai alamat dan barangnya.",
                                 redacted, st, trace, "ongkir")
        if is_photo_message(clean):
            return self._handoff("Supaya tidak salah part, foto akan diperiksa langsung oleh staf. Mohon sebutkan juga "
                                 "tipe unit dan posisi part-nya.", redacted, st, trace, "foto")

        # 2b. Ucapan singkat (terima kasih, oke, ya)
        short = fold(clean).strip()
        if _THANKS.match(short):
            if st.last_part_id and short.split()[0] in _AFFIRM:
                return Reply("Baik. Berapa jumlah yang ingin dipesan? Balas misalnya: pesan 2.", "clarify")
            return Reply("Sama-sama. Kalau ada yang perlu dibantu lagi, sebut saja part atau tipe unitnya.", "greet")

        # 3. Lanjutan percakapan (pilih kandidat, jumlah pesanan, jawab pertanyaan unit)
        if r := self._continue(clean, redacted, st, trace):
            return r

        # 4. Lebih dari satu unit dalam satu pesan: minta satu per satu
        if len(units_found := detect_units(clean)) > 1:
            trace.append({"langkah": "Deteksi unit", "unit": units_found})
            st.pending_query = redacted
            st.pending_kind = "doc" if self.rules.understand(clean).intent in {"perawatan", "gangguan"} else "part"
            return Reply(f"Anda menyebut {len(units_found)} unit ({', '.join(units_found)}). Supaya tidak tertukar, "
                         "saya jawab satu per satu. Untuk unit yang mana dulu?", "clarify")

        # 5. Kode part disebut langsung
        unit_in_msg = detect_unit(clean)
        if unit_in_msg:
            st.unit = unit_in_msg
        code_hit = self.parts.match_code(clean)
        if code_hit:
            trace.append({"langkah": "Cari kode part", "hasil": code_hit.status, **code_hit.detail})
            reply = self._part_reply(code_hit, self._unit(st, unit_in_msg), st, trace)
            reply = self._inline_order(reply, clean, redacted, st, trace)
            if extra := self.parts.extra_terms(redacted, code_hit.parts[0]):
                trace.append({"langkah": "Permintaan kedua terdeteksi", "kata": extra})
                reply.text += ("\nAnda juga menyebut part lain. Supaya tidak tertukar, mohon kirim di pesan terpisah, "
                               "lengkap dengan tipe unitnya.")
            return reply

        # 5. Pahami maksud
        und = self._understand(clean, redacted, st, trace)
        unit = self._unit(st, unit_in_msg or und.unit)
        if und.intent == "diskon_garansi":
            return self._handoff("Soal diskon, harga khusus, dan garansi diputuskan oleh staf.", redacted, st, trace,
                                 "diskon_garansi")
        if und.intent == "minta_mekanik":
            t = self.tickets.create("mekanik", redacted, self._cid(st), unit=unit)
            return Reply(f"Permintaan pengecekan mekanik sudah saya catat dengan nomor tiket {t['id']}. Jadwal "
                         "kunjungan akan dikonfirmasi langsung oleh staf. Mohon kirim lokasi unit (desa/kecamatan) "
                         "dan keluhannya.", "ticket", ticket=t)
        if und.intent in {"perawatan", "gangguan"}:
            return self._doc_reply(clean, unit, unit_in_msg, und.intent, redacted, st, trace)
        if und.intent == "cari_part":
            res = self.parts.search_name(redacted, unit)
            trace.append({"langkah": "Cari nama part", "unit": unit, "hasil": res.status, **res.detail})
            if res.status == "need_unit":
                st.pending_query, st.pending_kind = redacted, "part"
                return self._ask_unit()
            if (res.status == "not_found" and not res.detail.get("kata_dicari")
                    and not res.detail.get("kata_tidak_dikenal")):
                # Hanya menyebut unit atau pesan tanpa nama barang: tanya balik, jangan bebani staf.
                trace.append({"langkah": "Belum ada nama barang", "unit": unit})
                if unit:
                    return Reply(f"Baik, unit {unit}. Part apa yang Anda cari? Anda juga bisa bertanya soal "
                                 "perawatan atau gangguan unit.", "clarify")
                return Reply("Silakan sebut part yang dicari beserta tipe unitnya, atau tanyakan soal perawatan "
                             "dan gangguan unit.", "clarify")
            if res.status == "not_found":
                return self._handoff(self._not_found_text(res, unit), redacted, st, trace, "part_tidak_ditemukan")
            return self._inline_order(self._part_reply(res, unit, st, trace), clean, redacted, st, trace)
        if und.intent == "sapaan":
            name = f" {st.customer.name}" if st.customer else ""
            return Reply(f"Halo{name}, saya asisten suku cadang Harfia (versi demo). Saya bisa bantu cek part, harga, "
                         "stok, dan perawatan unit. Silakan sebut tipe unit dan part yang dicari.", "greet")
        if not any(len(w) >= 3 and w.isalpha() for w in words(clean)):
            return Reply("Maaf, saya belum menangkap maksud Anda. Silakan sebut part yang dicari beserta tipe unitnya, "
                         "atau tanyakan perawatan dan gangguan unit.", "clarify")
        return Reply("Maaf, saya hanya bisa membantu urusan suku cadang, perawatan, dan layanan unit Harfia.",
                     "out_of_scope")

    # ------------------------------------------------------------- bagian
    def _understand(self, clean: str, redacted: str, st: ConversationState, trace: list[dict]) -> Understanding:
        rule = self.rules.understand(clean)
        if self.llm:
            und = self.llm.understand(redacted, st.history)
            if und:
                notes = []
                # Unit dari LLM hanya diterima jika memang tertulis di pesan; LLM tidak boleh menebak unit.
                if und.unit and und.unit != detect_unit(clean):
                    notes.append(f"unit '{und.unit}' dari LLM diabaikan karena tidak disebut pelanggan")
                    und.unit = None
                # Aturan offline tetap jadi jaring pengaman untuk maksud yang berisiko.
                if rule.intent in {"diskon_garansi", "minta_mekanik"} and und.intent != rule.intent:
                    notes.append(f"maksud '{und.intent}' diganti '{rule.intent}' oleh aturan")
                    und.intent = rule.intent
                # Part vs dokumen: jika aturan melihat sinyal jelas dan LLM berbeda, aturan yang menang.
                both = {"cari_part", "perawatan", "gangguan"}
                if und.intent in both and rule.intent in both and und.intent != rule.intent:
                    notes.append(f"LLM menyebut '{und.intent}', aturan melihat '{rule.intent}'; aturan dipakai")
                    und.intent = rule.intent
                if und.intent == "di_luar_lingkup" and rule.intent == "cari_part":
                    notes.append("LLM menyebut di luar lingkup, tetapi ada nama part; diperlakukan sebagai cari_part")
                    und.intent = "cari_part"
                trace.append({"langkah": "Pahami maksud", "oleh": f"LLM {self.llm.model}", "maksud": und.intent,
                              "unit": und.unit, "ringkasan": und.ringkasan, "koreksi": notes or None})
                return und
            trace.append({"langkah": "Pahami maksud", "oleh": "aturan (LLM gagal/kuota habis)", "maksud": rule.intent,
                          "error_llm": getattr(self.llm, "last_error", None)})
            return rule
        trace.append({"langkah": "Pahami maksud", "oleh": "aturan offline", "maksud": rule.intent, "unit": rule.unit})
        return rule

    def _continue(self, clean: str, redacted: str, st: ConversationState, trace: list[dict]) -> Reply | None:
        t = fold(clean)
        if st.candidates:
            ids = list(st.candidates)
            chosen = None
            if m := _PICK.match(t):
                n = int(m.group(1))
                if 1 <= n <= len(ids):
                    chosen = ids[n - 1]
                else:
                    return Reply(f"Nomor {n} tidak ada dalam daftar. Balas nomor 1-{len(ids)} atau kodenya.",
                                 "clarify")
            else:
                keys = query_code_keys(clean)
                for pid in ids:
                    p = self.catalog.part(pid)
                    pk = {code_key(x) for x in p.code.split()} | {code_key(p.code)}
                    if keys & pk:
                        chosen = pid
            if chosen:
                trace.append({"langkah": "Pilih dari kandidat", "part": chosen})
                st.candidates = []
                return self._part_reply(PartResult("exact", [self.catalog.part(chosen)], "pilihan"), st.unit, st, trace)
            st.candidates = []
        if st.out_of_stock_part_id and not st.last_part_id and _ORDER.match(t):
            p = self.catalog.part(st.out_of_stock_part_id)
            st.out_of_stock_part_id = None
            trace.append({"langkah": "Pesanan untuk part yang stoknya kosong", "part": p.id})
            return self._handoff(f"Stok {p.name} {p.code} sedang kosong, jadi permintaan Anda saya teruskan ke staf "
                                 "untuk dicek inden.", redacted, st, trace, "stok_kosong")
        if st.last_part_id and (m := _ORDER.match(t)):
            qty = int(m.group(1))
            p = self.catalog.part(st.last_part_id)
            trace.append({"langkah": "Buat permintaan pesanan", "part": p.id, "jumlah": qty})
            if qty < 1:
                return Reply("Jumlah pesanan minimal 1. Balas jumlahnya, misalnya: pesan 1.", "clarify")
            if not 1 <= qty <= 100:
                return self._handoff("Untuk jumlah tersebut, staf akan menghubungi Anda langsung.", redacted, st,
                                     trace, "jumlah_besar")
            t_ = self.tickets.create("pesanan", f"Pesan {qty} x {p.name} {p.code} ({p.id})", self._cid(st),
                                     part=p.id, jumlah=qty)
            st.last_part_id = None
            note = "" if qty <= p.stock else f" Stok demo saat ini {p.stock}, jadi staf akan mengonfirmasi ketersediaan."
            label = f"{p.name} {p.code}".strip()
            return Reply(f"Baik, permintaan {qty} x {label} sudah saya teruskan ke tim sparepart (tiket {t_['id']}). "
                         f"Harga akhir dan pengiriman akan dikonfirmasi staf.{note}", "ticket", ticket=t_,
                         part_ids=[p.id])
        unit = detect_unit(clean)
        if st.pending_query and unit and len(words(clean)) <= 4:
            st.unit = unit
            query, kind = st.pending_query, st.pending_kind
            st.pending_query = st.pending_kind = None
            trace.append({"langkah": "Lanjutkan pertanyaan sebelumnya", "unit": unit})
            if kind == "doc":
                return self._doc_reply(query, unit, unit, "perawatan", redacted, st, trace)
            res = self.parts.search_name(query, unit)
            trace.append({"langkah": "Cari nama part", "unit": unit, "hasil": res.status, **res.detail})
            if res.status == "not_found":
                return self._handoff(self._not_found_text(res, unit), redacted, st, trace, "part_tidak_ditemukan")
            return self._part_reply(res, unit, st, trace)
        if st.pending_query and not unit and len(words(clean)) <= 3:
            return Reply("Tipe unit biasanya tertulis di plat nama pada badan unit. Pilihan: HTR 855, HTR 445 MAX, "
                         "XCT 110 MAX, atau Combine HRC 110 MAX. Jika belum yakin, balas \"staf\".", "clarify")
        return None

    def _inline_order(self, reply: Reply, clean: str, redacted: str, st: ConversationState,
                      trace: list[dict]) -> Reply:
        """Pelanggan menulis jumlah di pesan pertama ("pesan 500 bearing 6207N"): jangan minta jumlah lagi."""
        if reply.route != "answer_part":
            return reply
        m = _ORDER_INLINE.search(fold(clean))
        if not m or (m.group(1) in _UNIT_DIGITS and not m.group(2)):
            return reply
        trace.append({"langkah": "Jumlah pesanan di pesan pertama", "jumlah": int(m.group(1))})
        follow = self._continue(f"pesan {int(m.group(1))}", redacted, st, trace)
        if follow is None:
            return reply
        if follow.route == "ticket":
            facts = "\n".join(l for l in reply.text.split("\n") if not l.startswith("Mau dipesan"))
            follow.text = facts + "\n" + follow.text
        return follow

    def _unit(self, st: ConversationState, explicit: str | None) -> str | None:
        if explicit:
            return explicit
        if st.unit:
            return st.unit
        return st.customer.unit if st.customer and st.customer.unit in UNITS else None

    @staticmethod
    def _cid(st: ConversationState) -> str | None:
        return st.customer.id if st.customer else None

    @staticmethod
    def _not_found_text(res: PartResult, unit: str | None) -> str:
        if not res.detail.get("kata_dicari"):
            return "Saya belum bisa memastikan barang yang Anda maksud, jadi tidak saya tebak."
        if unknown := res.detail.get("kata_tidak_dikenal"):
            return (f"Saya belum mengerti kata \"{', '.join(unknown)}\" dalam pertanyaan Anda, jadi tidak saya tebak "
                    "supaya part-nya tidak salah.")
        others = res.detail.get("ada_untuk_unit_lain")
        if unit and others:
            return (f"Di katalog saya, part itu tercatat untuk {', '.join(others)}, bukan {unit}. "
                    "Saya tidak mau menebak kecocokannya.")
        return "Part tersebut belum ada di katalog saya, jadi saya tidak mau menebak."

    @staticmethod
    def _ask_unit() -> Reply:
        return Reply("Supaya part-nya tidak salah, unitnya tipe apa? Pilihan: HTR 855, HTR 445 MAX, XCT 110 MAX, "
                     "atau Combine HRC 110 MAX.", "clarify")

    def _handoff(self, reason: str, redacted: str, st: ConversationState, trace: list[dict], code: str) -> Reply:
        t = self.tickets.create("alih_staf", redacted, self._cid(st), alasan=code)
        trace.append({"langkah": "Alih ke staf", "alasan": code, "tiket": t["id"]})
        return Reply(f"{reason} Pertanyaan Anda sudah saya teruskan ke tim sparepart (tiket {t['id']}); staf akan "
                     "membalas di percakapan ini.", "handoff", ticket=t)

    def _part_reply(self, res: PartResult, unit: str | None, st: ConversationState, trace: list[dict]) -> Reply:
        if res.status == "candidates":
            st.candidates = [p.id for p in res.parts[:6]]
            lines = [f"{i}. {p.name}{' ' + p.code if p.code else ''} ({p.unit_label})" for i, p in enumerate(res.parts[:6], 1)]
            head = ("Maksud Anda part ini?" if len(res.parts) == 1
                    else f"Ada beberapa pilihan{' untuk ' + unit if unit else ''}:")
            return Reply(head + "\n" + "\n".join(lines) + "\nBalas nomor pilihan atau kodenya.", "choose_part",
                         part_ids=st.candidates)
        p = res.parts[0]
        lines = [f"{p.name}{' kode ' + p.code if p.code else ''}, untuk {p.unit_label}."]
        if unit and unit not in p.units:
            lines.append(f"Perhatian: part ini untuk {p.unit_label}, bukan {unit}. Mohon pastikan tipe unit Anda.")
        elif p.generic_fit:
            lines.append("Kecocokan ini masih umum, staf akan memastikan sebelum dikirim.")
        if st.customer and not st.unit and unit == st.customer.unit:
            lines.append(f"(Berdasarkan unit terdaftar Anda: {unit}.)")
        lines.append(f"Harga demo: {rupiah(p.price)}.")
        age = (self.today - p.updated).days
        if age > self.s.stock_max_age_days:
            lines.append(f"Stok perlu dicek staf karena data terakhir {tanggal(p.updated)}.")
            st.last_part_id = None
        elif p.stock > 0:
            lines.append(f"Stok demo: {p.stock} di gudang {p.warehouse} (per {tanggal(p.updated)}).")
            lines.append("Mau dipesan? Balas jumlahnya, misalnya: pesan 1.")
            st.last_part_id = p.id
        else:
            lines.append(f"Stok demo: 0 (kosong) per {tanggal(p.updated)}. Balas \"staf\" jika ingin kami cek inden.")
            st.last_part_id = None
            st.out_of_stock_part_id = p.id
        trace.append({"langkah": "Isi fakta dari database", "part": p.id, "harga": p.price, "stok": p.stock,
                      "verifikasi_data": p.verification})
        return Reply("\n".join(lines), "answer_part", part_ids=[p.id])

    def _doc_reply(self, query: str, unit: str | None, unit_in_msg: str | None, intent: str, redacted: str,
                   st: ConversationState, trace: list[dict]) -> Reply:
        hits = self.docs.search(query, unit)
        trace.append({"langkah": "Cari dokumen (BM25)", "unit": unit,
                      "hasil": [{"id": h.doc.id, "skor": h.score} for h in hits]})
        if not hits:
            # Topiknya disebut tetapi terlalu umum ("oli" saja, padahal ada oli mesin/gardan/transmisi/hidrolik):
            # tanya balik dengan pilihan dari dokumen resmi, jangan menebak.
            cands = self.docs.topic_candidates(query, unit)
            titles = list(dict.fromkeys(d.title for d in cands))
            if not unit and cands:
                st.pending_query, st.pending_kind = query, "doc"
                return self._ask_unit()
            if unit and 2 <= len(titles) <= 6:
                trace.append({"langkah": "Topik terlalu umum", "pilihan": titles})
                return Reply(f"Untuk {unit}, yang Anda maksud yang mana? Pilihan yang ada: " + ", ".join(titles) +
                             ". Mohon sebut salah satunya.", "clarify")
            return self._handoff("Saya belum punya informasi resmi untuk pertanyaan itu.", redacted, st, trace,
                                 "dokumen_tidak_ditemukan")
        top = hits[0]
        if unit is None and top.doc.kind == "gangguan" and not (set(words(query)) & COMBINE_CUES):
            st.pending_query, st.pending_kind = query, "doc"
            return self._ask_unit()
        if unit is None and any(h.doc.units != top.doc.units and h.score >= 0.8 * top.score for h in hits[1:]):
            st.pending_query, st.pending_kind = query, "doc"
            return self._ask_unit()
        d: Doc = top.doc
        if "jangan dikutip" in d.note.lower():
            return self._handoff("Spesifikasi itu perlu dipastikan staf terlebih dahulu.", redacted, st, trace,
                                 "dokumen_perlu_verifikasi")
        if d.kind == "perawatan":
            unit_name = "combine" if d.generic else d.unit_label
            text = f"{d.title} {unit_name}: {d.fields['spesifikasi']}. Interval: {d.fields['interval']}."
            src = "situs resmi HCM" if "harfiaconstructionmachinery" in d.source else "modul Kementan"
            if m := re.search(r"hlm\.\s*[\d\-]+", d.note):
                src += f" {m.group(0)}"
        else:
            text = (f"Untuk gejala \"{d.title}\" pada combine, kemungkinan penyebabnya: {d.fields['penyebab']}.\n"
                    f"Pemeriksaan awal (lakukan saat mesin mati): {d.fields['tindakan']}.")
            src = f"modul Kementan hlm. {d.fields['halaman']}"
            text += "\nJika belum teratasi, balas \"mekanik\" agar kami catat permintaan pengecekan."
        if d.generic:
            text += "\nCatatan: ini panduan umum, bukan manual khusus Harfia."
        text += f"\nSumber: {src}."
        return Reply(text, "answer_doc")
