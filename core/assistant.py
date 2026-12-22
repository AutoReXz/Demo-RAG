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
from . import prompts
from .router import SLOT_TTL, Routing, build_context, build_system_prompt, validate_route
from .security import (
    InputError, RateLimiter, detect_danger, detect_injection, detect_internal_request, detect_privacy_request,
    redact_pii, sanitize, validate_rewrite,
)
from .text import (COMBINE_CUES, NUM_WORDS, UNITS, code_key, detect_unit, detect_units, fold, query_code_keys, rupiah,
                   tanggal, words)

ANSWER_ROUTES = {"answer_part", "answer_doc"}
_NUMW = "|".join(sorted(NUM_WORDS, key=len, reverse=True))
_ORDER = re.compile(rf"^\s*(?:(?:oke|ok|okey|siap|ya|iya|sip|baik)[, ]+)?(pesan|order|ambil|beli|mau|minta)?\s*(\d{{1,4}}|{_NUMW})\s*"
                    r"(?:buah|pcs|pc|biji|unit|set)?\s*(?:saja|aja|ya|dulu|deh|dong|kak|min)?\s*[.!]*\s*$")
_ORDER_VERB = re.compile(r"^\s*(?:(?:oke|ok|okey|siap|ya|iya|sip|baik)[, ]+)?(?:pesan|order|ambil|beli|mau)"
                         r"(?:\s+(?:ya|dong|deh|saja|aja|itu|ini))*\s*[.!]*\s*$")
_TADI = re.compile(r"\b(yang|yg)\s+(tadi|itu|barusan|sebelumnya)\b|\b(tadi|barusan)\b|\bbalik ke\b|\bpart (itu|tersebut)\b")
_OTHER = re.compile(r"\b(yang|yg)\s+(satunya|lainnya|lain|satu lagi)\b|\b(satunya|lainnya) (lagi|aja|saja)?\b")
_ORDINAL = {"pertama": 1, "kesatu": 1, "kedua": 2, "ketiga": 3, "keempat": 4, "kelima": 5, "keenam": 6, "terakhir": -1}
_ORDER_INLINE = re.compile(r"\b(?:pesan|order|ambil|beli)\s+(\d{1,4})\b(\s*(?:buah|pcs|pc|biji|set)\b)?")
_UNIT_DIGITS = {"855", "445", "110"}  # "beli 855 starter": 855 itu tipe unit, bukan jumlah
_THANKS = re.compile(r"^(terima kasih|makasih|mksh|thanks|thx|trims|oke|ok|okey|siap|sip|baik|oke makasih|ok makasih|ya|iya|yoi)"
                     r"(\s+(ya|banyak|kak|min|gan|bang|mas|mbak|pak|bu))*\s*[.!]*$")
_AFFIRM = {"ya", "iya", "yoi", "oke", "ok", "okey", "siap", "sip", "baik"}
_DELIVERY = re.compile(r"\b(sampai|tiba|nyampe|nyampai)\b.{0,15}\b(besok|hari ini|lusa|kapan|jam)\b|"
                       r"\b(besok|lusa|hari ini)\b.{0,15}\b(sampai|tiba|nyampe|dikirim|kirim)\b|"
                       r"\bestimasi (tiba|kirim|sampai)\b|\bkapan (sampai|tiba|dikirim)\b")
_PICK = re.compile(r"^\s*(?:(?:oke|ok|siap|ya|iya)[, ]+)?(?:(?:yang|yg)\s+)?(?:no\.?|nomor|pilih|ke)?\s*(\d{1,3})\s*"
                   r"(?:saja|aja|ya|deh|dong|itu)?\s*[.!]*\s*$")
_MONEY = re.compile(r"\b(harga|stok|stock|rupiah|beli|pesan|ada)\b")
_UNIT_TXT = re.compile(r"\b(htr|xct|hrc)\b|\b(855|445|110|max)\b")
_PRICE_OFFER = re.compile(r"\b(dengan harga|seharga|harga (saya|ku|pas))\b|\bharga\b.{0,12}\b(\d+([.,]\d+)?\s*(juta|jt|ribu|rb)|rp\.?\s*\d)|\b\d+\s*(juta|jt)\b")
_ADD_MORE = re.compile(rf"\b(tambah\w*|nambah\w*|plus)\b.{{0,12}}\b(\d{{1,3}}|{_NUMW})\b|\b(\d{{1,3}}|{_NUMW})\s+(lagi|tambahan)\b")
_DONT_KNOW_UNIT = re.compile(r"\b(ga|gak|nggak|tidak|belum|lupa|kurang)\s+(tau|tahu|ingat|paham|yakin|hafal)\b.{0,25}\b(tipe|unit|plat|model|jenis)\b|"
                             r"\b(tipe|unit|model)\w*\s+(apa|ya)\b.{0,10}\b(ga|gak|tidak|lupa)\b")
_QTY_UNIT = re.compile(r"\b(\d{1,3})\s*(buah|pcs|pc|biji|set)\b")
_SPLIT = re.compile(r"\s+(?:dan|sama|serta|plus|juga|sekalian)\s+|\s*[,;&+]\s*")
_CHEAP = re.compile(r"\b(termurah|paling murah|yang murah)\b")
_PRICEY = re.compile(r"\b(termahal|paling mahal|yang mahal)\b")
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
    # ingatan slot antar giliran (hanya nilai yang sudah lolos validasi kode)
    turn: int = 0
    slot_part: str | None = None
    slot_topik: str | None = None
    slot_turn: int = 0
    slot_kind: str | None = None  # perawatan | gangguan (jenis topik yang sedang dibahas)
    cand_turn: int = 0
    last_candidates: list[str] = field(default_factory=list)
    focus_part_id: str | None = None  # part terakhir yang dijawab lengkap (untuk "yang tadi")
    last_order: dict | None = None  # {"part", "turn", "tiket"} untuk mencegah pesanan ganda
    unclear: int = 0  # berapa kali berturut-turut pesan tidak dipahami (tanya balik dulu, baru staf)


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
        state.turn += 1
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
        state.history = (state.history + [f"Pelanggan: {redacted[:160]}", f"Asisten: {reply.text[:140]}"])[-16:]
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

        # 2c. Tawaran harga sendiri ("pesan 1 dengan harga 1 juta"): harga hanya diputuskan staf, jangan buat tiket pesanan
        if _PRICE_OFFER.search(fold(clean)) and re.search(r"\b(pesan|order|ambil|beli|mau)\b", fold(clean)):
            return self._handoff("Harga ditentukan oleh staf; saya tidak bisa menyetujui harga yang berbeda dari daftar.",
                                 redacted, st, trace, "diskon_garansi")

        # 3. Lanjutan percakapan (pilih kandidat, jumlah pesanan, jawab pertanyaan unit)
        if r := self._continue(clean, redacted, st, trace):
            return r

        # 4. Lebih dari satu unit dalam satu pesan: minta satu per satu
        if len(units_found := detect_units(clean)) > 1:
            trace.append({"langkah": "Deteksi unit", "unit": units_found})
            st.pending_query = redacted
            st.pending_kind = "doc" if self.rules.understand(clean).intent in {"perawatan", "gangguan"} else "part"
            if st.pending_kind == "part" and (kn := self.parts._query_terms(redacted)[0]):
                st.pending_query = " ".join(kn)  # kata tanya/bandingan dibuang supaya pencarian setelah unit dipilih bersih
            return Reply(f"Anda menyebut {len(units_found)} unit ({', '.join(units_found)}). Supaya tidak tertukar, "
                         "saya jawab satu per satu. Untuk unit yang mana dulu?", "clarify")

        # 4b. Beberapa permintaan dalam satu pesan: jawab semua jika aman, jika tidak jawab yang pertama dan sebut sisanya
        extra_note = None
        multi = self._multi(clean, redacted, st, trace)
        if isinstance(multi, Reply):
            return multi
        if multi:
            clean, redacted, extra_note = multi

        # 5. Kode part disebut langsung
        unit_in_msg = detect_unit(clean)
        if unit_in_msg:
            st.unit = unit_in_msg
        code_hit = self.parts.match_code(clean)
        if code_hit:
            trace.append({"langkah": "Cari kode part", "hasil": code_hit.status, **code_hit.detail})
            reply = self._part_reply(code_hit, self._unit(st, unit_in_msg), st, trace)
            reply = self._inline_order(reply, clean, redacted, st, trace)
            if code_hit.status == "exact":
                self._remember(st, "cari_part", code_hit.parts[0].name, None)
            if extra_note is not None:
                reply = self._with_extra(reply, extra_note)
            elif extra := self.parts.extra_terms(redacted, code_hit.parts[0]):
                trace.append({"langkah": "Permintaan kedua terdeteksi", "kata": extra})
                reply.text += ("\nAnda juga menyebut part lain. Supaya tidak tertukar, mohon kirim di pesan terpisah, "
                               "lengkap dengan tipe unitnya.")
            return reply

        # 5. Pahami maksud: router LLM jadi jalur utama; aturan kata kunci hanya cadangan dan jaring pengaman
        routing, tried = self._route(clean, redacted, st, trace)
        part_text = topik = None
        uncertain = False
        slot_part, slot_topik = self._slots(st)
        known, unknown = self.parts._query_terms(redacted)
        if routing:
            intent, part_text, topik = routing.intent, routing.part, routing.topik
            unit = self._unit(st, unit_in_msg or routing.unit)
            uncertain = routing.keyakinan != "tinggi"
            st.unclear = 0
            if intent == "pesan" and (known or self.parts.match_code(clean)):
                intent = "cari_part"  # "beli 855 starter", "pesan starter 855 1 buah": part disebut, jumlah diproses setelahnya
                trace.append({"langkah": "Koreksi maksud", "catatan": "pesan memuat nama part, diproses sebagai cari_part"})
            if intent == "pesan":
                return self._order_flow(routing.jumlah, redacted, st, trace) or Reply(
                    "Part mana yang mau dipesan? Sebut nama part dan tipe unitnya dulu, nanti saya cek stoknya.", "clarify")
            if routing.pilih and (ids := self._cands(st)):
                return self._pick(ids[routing.pilih - 1], unit, st, trace)
            if intent == "cari_part" and routing.sisa is not None and extra_note is None:
                extra_note = routing.sisa
        else:
            und = self._understand(clean, redacted, st, trace, allow_llm=not tried)
            intent = und.intent
            unit = self._unit(st, unit_in_msg or und.unit)
            if tried and intent == "di_luar_lingkup":
                return self._unclear(redacted, st, trace)
        from_memory = False
        no_terms = not known and not unknown and not self.parts.match_code(clean)
        if intent == "cari_part" and not part_text:
            focus = self.catalog.part(st.focus_part_id) if st.focus_part_id else None
            tadi = bool(routing.tadi) if routing else False
            if (tadi or (no_terms and _TADI.search(fold(clean)))) and focus:
                if not unit_in_msg or unit_in_msg in focus.units:
                    trace.append({"langkah": "Rujukan ke part tadi", "part": focus.id})
                    return self._part_reply(PartResult("exact", [focus], "ingatan"), unit, st, trace)
                part_text = focus.name  # unit baru disebut tegas: cari lagi, jangan paksa part lama
                trace.append({"langkah": "Rujukan ke part tadi, tetapi unit berbeda", "part": focus.name})
            elif (not routing and slot_topik and st.slot_kind in {"perawatan", "gangguan"} and len(words(clean)) <= 6
                  and not _MONEY.search(fold(clean)) and self.docs.topic_candidates(clean, unit)):
                intent = st.slot_kind  # "kalau oli transmisinya?" setelah bahas oli mesin
                trace.append({"langkah": "Ingatan jenis pertanyaan", "jenis": intent})
            elif known and (not unknown or (routing and routing.keyakinan == "tinggi")):
                part_text = " ".join(known)
            elif no_terms and slot_topik and st.slot_kind in {"perawatan", "gangguan"} and not routing:
                intent, topik = st.slot_kind, slot_topik  # "kalau combine?" setelah bahas perawatan
                trace.append({"langkah": "Ingatan topik", "topik": slot_topik})
            elif slot_part and not known and not query_code_keys(_UNIT_TXT.sub(' ', fold(clean))) and (not unknown or (routing and routing.keyakinan == "tinggi")):
                part_text, from_memory = slot_part, True
                trace.append({"langkah": "Ingatan percakapan", "part": slot_part})
        if intent in {"perawatan", "gangguan"} and topik:
            st.slot_kind = intent
        if intent == "cari_part" and part_text and not from_memory:
            self._remember(st, intent, part_text, None)
        elif intent in {"perawatan", "gangguan"} and topik:
            self._remember(st, intent, None, topik)
        if intent == "minta_staf":
            return self._handoff("Pertanyaan itu diputuskan langsung oleh staf.", redacted, st, trace, "router_staf")
        if intent == "diskon_garansi":
            return self._handoff("Soal diskon, harga khusus, dan garansi diputuskan oleh staf.", redacted, st, trace,
                                 "diskon_garansi")
        if intent == "minta_mekanik":
            t = self.tickets.create("mekanik", redacted, self._cid(st), unit=unit)
            return Reply(f"Permintaan pengecekan mekanik sudah saya catat dengan nomor tiket {t['id']}. Jadwal "
                         "kunjungan akan dikonfirmasi langsung oleh staf. Mohon kirim lokasi unit (desa/kecamatan) "
                         "dan keluhannya.", "ticket", ticket=t)
        if intent in {"perawatan", "gangguan"}:
            doc_query = f"{topik} {clean}" if topik else clean
            if not topik and slot_topik and not self.docs.search(clean, unit) and not self.docs.topic_candidates(clean, unit):
                doc_query = f"{slot_topik} {clean}"
                trace.append({"langkah": "Ingatan topik", "topik": slot_topik})
            return self._doc_reply(doc_query, unit, unit_in_msg, intent, redacted, st, trace)
        if intent == "cari_part":
            query = part_text or redacted
            res = self.parts.search_name(query, unit)
            trace.append({"langkah": "Cari nama part", "unit": unit, "hasil": res.status, **res.detail})
            if res.status == "need_unit":
                st.pending_query, st.pending_kind = query, "part"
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
                if uncertain and no_terms and not from_memory:
                    return self._unclear(redacted, st, trace)
                return self._handoff(self._not_found_text(res, unit), redacted, st, trace, "part_tidak_ditemukan")
            reply = self._part_reply(res, unit, st, trace)
            if from_memory:
                reply.text = f"(Melanjutkan part sebelumnya: {slot_part}.)\n" + reply.text
            else:
                reply = self._inline_order(reply, clean, redacted, st, trace)
            if res.status == "exact" and (extra := self.parts.extra_terms(redacted, res.parts[0])) and extra_note is None:
                trace.append({"langkah": "Permintaan kedua terdeteksi", "kata": extra})
                extra_note = ""
            return self._with_extra(reply, extra_note)
        if intent == "sapaan":
            if len(words(clean)) > 3 and self.rules.understand(clean).intent != "sapaan":
                return self._unclear(redacted, st, trace)  # router salah menandai kalimat panjang sebagai sapaan
            name = f" {st.customer.name}" if st.customer else ""
            return Reply(f"Halo{name}, saya asisten suku cadang Harfia (versi demo). Saya bisa bantu cek part, harga, "
                         "stok, dan perawatan unit. Silakan sebut tipe unit dan part yang dicari.", "greet")
        if not any(len(w) >= 3 and w.isalpha() for w in words(clean)):
            return Reply("Maaf, saya belum menangkap maksud Anda. Silakan sebut part yang dicari beserta tipe unitnya, "
                         "atau tanyakan perawatan dan gangguan unit.", "clarify")
        return Reply("Maaf, saya hanya bisa membantu urusan suku cadang, perawatan, dan layanan unit Harfia.",
                     "out_of_scope")

    def _segment_kind(self, seg: str, unit: str | None) -> str | None:
        """Jenis permintaan satu potongan pesan: "part", "doc", atau None (bukan permintaan yang bisa dijawab)."""
        if self.rules.understand(seg).intent in {"perawatan", "gangguan"} and self.docs.search(seg, unit):
            return "doc"
        if self.parts.match_code(seg) or self.parts._query_terms(seg)[0]:
            return "part"
        return None

    def _multi(self, clean: str, redacted: str, st: ConversationState, trace: list[dict]):
        """Pesan berisi beberapa permintaan ("starter 855 sama filter hidrolik 855").
        Semua potongan yang bisa dijawab pasti dijawab bersama; jika ada yang rumit, jawab yang pertama dan sebut sisanya.
        Mengembalikan Reply, atau (pesan pertama, versi tersamar, sisa) untuk dilanjutkan, atau None."""
        segs = [x.strip() for x in _SPLIT.split(clean) if x and x.strip()]
        if len(segs) < 2 or self.rules.understand(clean).intent in {"minta_mekanik", "diskon_garansi"}:
            return None
        unit_all = detect_unit(clean) or st.unit
        kinds = [(sg, self._segment_kind(sg, detect_unit(sg) or unit_all)) for sg in segs]
        reqs = [(sg, k) for sg, k in kinds if k]
        if len(reqs) < 2:
            return None
        unit = unit_all or (st.customer.unit if st.customer and st.customer.unit in UNITS else None)
        # Semua potongan harus bisa dijawab langsung tanpa tanya balik, supaya tidak ada efek samping (tiket, kandidat).
        resolved = []
        for sg, k in reqs:
            u = detect_unit(sg) or unit
            if k == "doc":
                hits = self.docs.search(sg, u)
                if not u or not hits or (hits[0].doc.kind == "perawatan" and self.docs.ambiguous_titles(sg, u)):
                    resolved = None
                    break
                resolved.append((sg, k, u))
            else:
                res = self.parts.match_code(sg) or self.parts.search_name(sg, u)
                if res.status != "exact":
                    resolved = None
                    break
                resolved.append((sg, k, u))
        if resolved:
            trace.append({"langkah": "Beberapa permintaan dalam satu pesan", "jumlah": len(resolved),
                          "potongan": [r[0] for r in resolved]})
            texts, ids = [], []
            for sg, k, u in resolved:
                if k == "doc":
                    r = self._doc_reply(sg, u, detect_unit(sg), "perawatan", redacted, st, [])
                    if r.route != "answer_doc":
                        continue
                else:
                    res = self.parts.match_code(sg) or self.parts.search_name(sg, u)
                    r = self._part_reply(res, u, st, [])
                texts.append(r.text)
                ids += r.part_ids
            if texts:
                st.last_part_id = None  # beberapa part sekaligus: jumlah dipesan terpisah per part
                body = "\n\n".join("\n".join(l for l in t.split("\n") if not l.startswith("Mau dipesan")) for t in texts)
                return Reply(body + "\nUntuk memesan, sebut nama part dan jumlahnya satu per satu.", "answer_part" if ids else "answer_doc",
                             part_ids=ids)
        first, rest = reqs[0][0], " ".join(sg for sg, _ in reqs[1:])
        if unit_all and not detect_unit(first):
            first = f"{first} {unit_all}"
        trace.append({"langkah": "Beberapa permintaan: jawab yang pertama", "pertama": first, "sisa": rest})
        return first, redact_pii(first)[0], rest

    @staticmethod
    def _with_extra(reply: Reply, extra: str | None) -> Reply:
        """Pesan berisi lebih dari satu permintaan: sebut yang belum dijawab, jangan diam-diam dibuang."""
        if extra is None or reply.route not in {"answer_part", "answer_doc", "choose_part", "ticket"}:
            return reply
        if extra:
            reply.text += (f"\nAnda juga menyebut \"{extra[:60]}\". Itu belum saya jawab; mohon kirim di pesan "
                           "terpisah dengan tipe unitnya.")
        else:
            reply.text += "\nAnda juga menyebut permintaan lain. Itu belum saya jawab; mohon kirim di pesan terpisah."
        return reply

    # ------------------------------------------------------------- bagian
    def _understand(self, clean: str, redacted: str, st: ConversationState, trace: list[dict],
                    allow_llm: bool = True) -> Understanding:
        rule = self.rules.understand(clean)
        if self.llm and not allow_llm:
            trace.append({"langkah": "Pahami maksud", "oleh": "aturan (router LLM gagal atau ragu)", "maksud": rule.intent,
                          "unit": rule.unit})
            return rule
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

    # ------------------------------------------------------------ router
    def _route(self, clean: str, redacted: str, st: ConversationState,
               trace: list[dict]) -> tuple[Routing | None, bool]:
        """(keputusan router yang lolos validasi atau None, apakah router sempat dicoba)."""
        if not (self.llm and self.s.llm_router and hasattr(self.llm, "route")):
            return None, False
        slot_part, slot_topik = self._slots(st)
        ids = self._cands(st)
        focus = self.catalog.part(st.focus_part_id) if st.focus_part_id else None
        waiting = self.catalog.part(st.last_part_id) if st.last_part_id else None
        ctx = build_context(redacted, st.history, st.unit, slot_part, slot_topik, st.pending_query,
                            candidates=[self._label(self.catalog.part(i)) for i in ids],
                            focus=self._label(focus) if focus else None,
                            awaiting_qty=self._label(waiting) if waiting else None)
        dec = self.llm.route(build_system_prompt(self.catalog), ctx)  # dibaca dari prompts/*.md (di-cache per perubahan file)
        oleh = f"LLM {self.llm.model}"
        if dec is None:
            trace.append({"langkah": "Router LLM", "oleh": oleh, "hasil": "gagal, pakai aturan",
                          "error_llm": getattr(self.llm, "last_error", None)})
            return None, True
        routing = validate_route(dec, clean, redacted, st.unit, slot_part, slot_topik, self.parts, len(ids))
        if routing.usable:
            # Jaring pengaman: aturan kata kunci tetap menang untuk maksud yang berisiko.
            rule = self.rules.understand(clean)
            if rule.intent in {"diskon_garansi", "minta_mekanik"} and routing.intent != rule.intent:
                routing.notes.append(f"maksud '{routing.intent}' diganti '{rule.intent}' oleh aturan")
                routing.intent = rule.intent
        trace.append({"langkah": "Router LLM", "oleh": oleh, "keputusan": dec.model_dump(),
                      "prompt": prompts.last_source.get("router_system_prompt"),
                      "ingatan": {"unit": st.unit, "part": slot_part, "topik": slot_topik,
                                  "pilihan": len(ids), "part_tadi": focus.id if focus else None},
                      "validasi": routing.notes or None,
                      "hasil": "dipakai" if routing.usable else f"tidak dipakai ({routing.reason}); pakai aturan"})
        return (routing if routing.usable else None), True

    @staticmethod
    def _slots(st: ConversationState) -> tuple[str | None, str | None]:
        if st.turn - st.slot_turn > SLOT_TTL:
            return None, None
        return st.slot_part, st.slot_topik

    @staticmethod
    def _remember(st: ConversationState, intent: str, part: str | None, topik: str | None) -> None:
        if intent == "cari_part" and part:
            st.slot_part, st.slot_topik, st.slot_turn = part, None, st.turn
        elif intent in {"perawatan", "gangguan"} and topik:
            st.slot_part, st.slot_topik, st.slot_turn = None, topik, st.turn

    def _unclear(self, redacted: str, st: ConversationState, trace: list[dict]) -> Reply:
        """Router ragu dan aturan tidak mengenali maksud: tanya balik satu kali, baru teruskan ke staf."""
        if st.unclear >= 1:
            st.unclear = 0
            return self._handoff("Saya masih belum menangkap maksud Anda.", redacted, st, trace, "tidak_dipahami")
        st.unclear += 1
        trace.append({"langkah": "Tanya balik", "alasan": "router ragu dan aturan tidak mengenali maksud"})
        return Reply("Maaf, saya belum menangkap maksud Anda. Bisa ditulis ulang dengan menyebut nama part dan tipe "
                     "unitnya, atau tanyakan perawatan dan gangguan unit?", "clarify")

    @staticmethod
    def _label(p: Part | None) -> str:
        return f"{p.name} {p.code}".strip() if p else ""

    def _cands(self, st: ConversationState) -> list[str]:
        return list(st.candidates) if st.candidates and st.turn - st.cand_turn <= SLOT_TTL else []

    def _pick(self, pid: str, unit: str | None, st: ConversationState, trace: list[dict]) -> Reply:
        trace.append({"langkah": "Pilih dari kandidat", "part": pid})
        st.candidates = []
        return self._part_reply(PartResult("exact", [self.catalog.part(pid)], "pilihan"), unit or st.unit, st, trace)

    def _pick_from_text(self, t: str, clean: str, ids: list[str], st: ConversationState,
                        trace: list[dict]) -> Reply | None:
        """Pilihan dari daftar: nomor, "yang nomor 2", urutan (pertama, terakhir), "termurah", atau kode."""
        parts = [self.catalog.part(i) for i in ids]
        short = len(t.split()) <= 6
        if m := _PICK.match(t):
            n = int(m.group(1))
            if 1 <= n <= len(ids):
                return self._pick(ids[n - 1], st.unit, st, trace)
            frag = [p.id for p in parts if str(n) in re.sub(r"\D+", " ", p.code).split()]
            if len(frag) == 1:  # "yang 54" untuk Vanbelt SC-54 LD
                return self._pick(frag[0], st.unit, st, trace)
            return Reply(f"Nomor {n} tidak ada dalam daftar. Balas nomor 1-{len(ids)} atau kodenya.", "clarify")
        if short:
            for word, n in _ORDINAL.items():
                if re.search(rf"\b{word}\b", t):
                    return self._pick(ids[n - 1] if n > 0 else ids[-1], st.unit, st, trace)
            if _CHEAP.search(t):
                return self._pick(min(parts, key=lambda p: p.price).id, st.unit, st, trace)
            if _PRICEY.search(t):
                return self._pick(max(parts, key=lambda p: p.price).id, st.unit, st, trace)
        keys = query_code_keys(clean)
        for p in parts:
            pk = {code_key(x) for x in p.code.split()} | {code_key(p.code)}
            if keys & pk:
                return self._pick(p.id, st.unit, st, trace)
        return None

    def _order_flow(self, qty: int | None, redacted: str, st: ConversationState, trace: list[dict]) -> Reply | None:
        """Satu pintu untuk semua pesanan (aturan maupun router): tidak ada tiket ganda dan tidak ada tebakan part."""
        if ids := self._cands(st):
            return Reply(f"Pilih dulu part dari daftar di atas (balas nomor 1-{len(ids)}), lalu sebutkan jumlahnya.",
                         "clarify")
        if st.last_part_id:
            p = self.catalog.part(st.last_part_id)
            if qty is None:
                return Reply(f"Baik, berapa jumlah {self._label(p)} yang ingin dipesan? Balas misalnya: pesan 2.", "clarify")
            trace.append({"langkah": "Buat permintaan pesanan", "part": p.id, "jumlah": qty})
            if qty < 1:
                return Reply("Jumlah pesanan minimal 1. Balas jumlahnya, misalnya: pesan 1.", "clarify")
            if not 1 <= qty <= 100:
                return self._handoff("Untuk jumlah tersebut, staf akan menghubungi Anda langsung.", redacted, st,
                                     trace, "jumlah_besar")
            t_ = self.tickets.create("pesanan", f"Pesan {qty} x {p.name} {p.code} ({p.id})", self._cid(st),
                                     part=p.id, jumlah=qty)
            st.last_part_id = None
            st.last_order = {"part": p.id, "turn": st.turn, "tiket": t_["id"]}
            note = "" if qty <= p.stock else f" Stok demo saat ini {p.stock}, jadi staf akan mengonfirmasi ketersediaan."
            return Reply(f"Baik, permintaan {qty} x {self._label(p)} sudah saya teruskan ke tim sparepart (tiket "
                         f"{t_['id']}). Harga akhir dan pengiriman akan dikonfirmasi staf.{note}", "ticket", ticket=t_,
                         part_ids=[p.id])
        if st.out_of_stock_part_id:
            p = self.catalog.part(st.out_of_stock_part_id)
            st.out_of_stock_part_id = None
            trace.append({"langkah": "Pesanan untuk part yang stoknya kosong", "part": p.id})
            return self._handoff(f"Stok {p.name} {p.code} sedang kosong, jadi permintaan Anda saya teruskan ke staf "
                                 "untuk dicek inden.", redacted, st, trace, "stok_kosong")
        if st.last_order and st.turn - st.last_order["turn"] <= SLOT_TTL:
            p = self.catalog.part(st.last_order["part"])
            trace.append({"langkah": "Pesanan ganda dicegah", "tiket": st.last_order["tiket"]})
            return Reply(f"Pesanan {self._label(p)} sudah tercatat sebelumnya, jadi tidak saya "
                         "buat lagi. Untuk menambah atau mengubah jumlah, balas \"staf\".", "clarify")
        return None

    def _continue(self, clean: str, redacted: str, st: ConversationState, trace: list[dict]) -> Reply | None:
        t = fold(clean)
        if ids := self._cands(st):
            if r := self._pick_from_text(t, clean, ids, st, trace):
                return r
        if (m := _ORDER.match(t)) and (m.group(1) or m.group(2).isdigit() or st.last_part_id):
            tok = m.group(2)
            qty = int(tok) if tok.isdigit() else NUM_WORDS[tok]
            if r := self._order_flow(qty, redacted, st, trace):
                return r
        elif _ORDER_VERB.match(t) and (st.last_part_id or self._cands(st) or st.last_order):
            if r := self._order_flow(None, redacted, st, trace):
                return r
        if (m := _ADD_MORE.search(t)) and not self._cands(st) and (st.last_part_id or st.last_order):
            tok = m.group(2) or m.group(3)
            qty = int(tok) if tok.isdigit() else NUM_WORDS[tok]
            if not st.last_part_id and st.last_order:
                st.last_part_id = st.last_order["part"]  # tambahan untuk part yang baru dipesan
                trace.append({"langkah": "Tambahan pesanan untuk part tadi", "part": st.last_part_id, "jumlah": qty})
            if r := self._order_flow(qty, redacted, st, trace):
                if r.route == "ticket":
                    r.text += " Ini dicatat sebagai tambahan dari pesanan sebelumnya."
                return r
        if (ids := st.last_candidates) and _OTHER.search(t) and len(t.split()) <= 6:
            rest = [i for i in ids if i != st.focus_part_id]
            if len(rest) == 1:
                return self._pick(rest[0], st.unit, st, trace)
            if rest:
                return self._part_reply(PartResult("candidates", [self.catalog.part(i) for i in rest], "sisa"),
                                        st.unit, st, trace)
        unit = detect_unit(clean)
        if st.pending_query and unit and (len(words(clean)) <= 4 or self._unit_only_followup(clean, redacted, st)):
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
        if st.pending_query and not unit and (len(words(clean)) <= 3 or _DONT_KNOW_UNIT.search(t)):
            return Reply("Tipe unit biasanya tertulis di plat nama pada badan unit. Pilihan: HTR 855, HTR 445 MAX, "
                         "XCT 110 MAX, atau Combine HRC 110 MAX. Jika belum yakin, balas \"staf\".", "clarify")
        return None

    def _unit_only_followup(self, clean: str, redacted: str, st: ConversationState) -> bool:
        """Jawaban unit yang dibungkus kalimat panjang ("kalau xct 110 max itu harganya berapa ya") untuk
        pertanyaan part yang menunggu unit. Hanya jika pesan tidak menyebut barang, kode, atau kata asing."""
        if st.pending_kind != "part":
            return False
        known, unknown = self.parts._query_terms(redacted)
        return not known and not unknown and not self.parts.match_code(clean)

    def _inline_order(self, reply: Reply, clean: str, redacted: str, st: ConversationState,
                      trace: list[dict]) -> Reply:
        """Pelanggan menulis jumlah di pesan pertama ("pesan 500 bearing 6207N"): jangan minta jumlah lagi."""
        if reply.route != "answer_part":
            return reply
        t = fold(clean)
        m = _ORDER_INLINE.search(t)
        if m and m.group(1) in _UNIT_DIGITS and not m.group(2):
            m = None  # "beli 855 starter": 855 itu tipe unit
        if not m and re.search(r"\b(pesan|order|ambil|beli|mau)\b", t) and (q := _QTY_UNIT.search(t)):
            m = q  # "pesan starter 855 1 buah"
        if not m:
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
            st.candidates = st.last_candidates = [p.id for p in res.parts[:6]]
            st.cand_turn, st.last_part_id = st.turn, None
            lines = [f"{i}. {p.name}{' ' + p.code if p.code else ''} ({p.unit_label})" for i, p in enumerate(res.parts[:6], 1)]
            head = ("Maksud Anda part ini?" if len(res.parts) == 1
                    else f"Ada beberapa pilihan{' untuk ' + unit if unit else ''}:")
            return Reply(head + "\n" + "\n".join(lines) + "\nBalas nomor pilihan atau kodenya.", "choose_part",
                         part_ids=st.candidates)
        p = res.parts[0]
        st.candidates, st.focus_part_id, st.last_order = [], p.id, None
        if not (st.slot_part and st.slot_turn == st.turn):  # kata pelanggan lebih baik dari nama lengkap katalog
            st.slot_part, st.slot_topik, st.slot_kind, st.slot_turn = p.name, None, None, st.turn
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
        if unit and not unit_in_msg and not hits and (alt := self.docs.search(query, None)):
            # Unit lama dari ingatan tidak cocok dengan topik baru (mis. gejala padi setelah bahas HTR 855):
            # ikuti dokumen jika hanya berlaku untuk satu unit, jangan paksa unit lama.
            cand_units = {u for h in alt for u in h.doc.units if h.score >= 0.8 * alt[0].score}
            if len(cand_units) == 1:
                unit = next(iter(cand_units))
                st.unit = unit
                hits = self.docs.search(query, unit)
                trace.append({"langkah": "Unit diganti mengikuti topik", "unit": unit})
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
        if top.doc.kind == "perawatan" and (amb := self.docs.ambiguous_titles(query, unit)):
            # Topik terlalu umum ("oli"): skor BM25 bisa condong ke satu dokumen hanya karena kata di isinya.
            if unit is None:
                st.pending_query, st.pending_kind = query, "doc"
                return self._ask_unit()
            trace.append({"langkah": "Topik terlalu umum", "pilihan": amb})
            return Reply(f"Untuk {unit}, yang Anda maksud yang mana? Pilihan yang ada: " + ", ".join(amb) +
                         ". Mohon sebut salah satunya.", "clarify")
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
        st.slot_part, st.slot_topik, st.slot_kind, st.slot_turn = None, d.title, d.kind, st.turn
        return Reply(text, "answer_doc")
