"""Pencarian part dan dokumen.

Deterministik dan bisa dijelaskan: setiap hasil membawa skor dan alasan.
Aturan utama: lebih baik "tidak ketemu, alih ke staf" daripada salah part.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .data_store import Doc, Part
from .text import (
    DOC_NORMALIZE, DOC_STOPWORDS, DOC_SYNONYMS, STOPWORDS, SYNONYMS, UNIT_WORDS,
    code_key, is_code_key, query_code_keys, words,
)

FUZZY_MIN = 85  # kemiripan minimal untuk salah ketik (0-100)


@dataclass
class PartResult:
    status: str  # "exact" | "candidates" | "need_unit" | "not_found"
    parts: list[Part] = field(default_factory=list)
    method: str = ""
    detail: dict = field(default_factory=dict)


def _name_tokens(name: str) -> set[str]:
    return {w for w in words(name) if w.isalpha() and len(w) >= 3}


class PartIndex:
    def __init__(self, parts: list[Part]):
        self.parts = parts
        self._names = {p.id: _name_tokens(p.name) for p in parts}
        self._code_index: dict[str, set[str]] = {}
        for p in parts:
            keys = {code_key(p.code)} if p.code else set()
            for piece in p.code.replace("/", " ").split():
                keys.add(code_key(piece))
            for piece in p.code.split():
                keys.add(code_key(piece))
            for k in keys:
                if is_code_key(k):
                    self._code_index.setdefault(k, set()).add(p.id)
        vocab = set().union(*self._names.values()) - UNIT_WORDS
        self.vocab = vocab | set(SYNONYMS)
        self._all_name_tokens = sorted(set().union(*self._names.values()))

    # --- kode part -------------------------------------------------------
    def match_code(self, text: str) -> PartResult | None:
        keys = query_code_keys(text)
        if not keys:
            return None
        hits: Counter[str] = Counter()
        matched: dict[str, list[str]] = {}
        partial = False
        for k in keys:
            ids = set(self._code_index.get(k, set()))
            if not ids:  # kode diketik sebagian, mis. "TB504" atau "6207" untuk 6207N
                for ik, iids in self._code_index.items():
                    if ik.startswith(k):
                        ids |= iids
                        partial = partial or len(k) < 5
            exact_key = k in self._code_index
            for pid in ids:
                # kunci utuh dan unik paling kuat; kode sebagian hanya bernilai 1
                hits[pid] += 2 if exact_key and len(self._code_index[k]) == 1 else 1
                matched.setdefault(pid, []).append(k)
        if not hits:
            return None
        top = max(hits.values())
        best = [pid for pid, s in hits.items() if s == top]
        parts = [p for p in self.parts if p.id in best]
        # Kode pendek yang hanya cocok sebagian (mis. 6207 -> 6207N) tetap diminta konfirmasi.
        status = "exact" if len(parts) == 1 and not (partial and top < 2) else "candidates"
        return PartResult(status, parts, "kode", {"kunci_kode": matched, "kode_sebagian": partial})

    # --- nama part -------------------------------------------------------
    def _query_terms(self, text: str) -> tuple[list[str], list[str]]:
        """Kembalikan (kata_domain, kata_tidak_dikenal)."""
        known, unknown = [], []
        for w in words(text):
            if not w.isalpha() or len(w) < 3 or w in STOPWORDS or w in UNIT_WORDS:
                continue
            if w in self.vocab:
                known.append(w)
                continue
            if len(w) >= 4 and any(len(s) >= 4 and fuzz.ratio(w, s) >= FUZZY_MIN for s in STOPWORDS):
                continue  # salah ketik kata biasa ("hrga", "stk"): diabaikan seperti kata aslinya
            best, score = None, 0
            if len(w) >= 5:
                for t in list(self._all_name_tokens) + list(SYNONYMS):
                    s = fuzz.ratio(w, t)
                    if s > score:
                        best, score = t, s
            if best and score >= FUZZY_MIN:
                known.append(best)
            else:
                unknown.append(w)
        return known, unknown

    def extra_terms(self, text: str, part: Part) -> list[str]:
        """Kata part di pesan yang tidak cocok dengan part terpilih (tanda ada permintaan kedua)."""
        known, _ = self._query_terms(text)
        return [t for t in known if not self._token_hits(t, self._names[part.id])]

    @staticmethod
    def _token_hits(term: str, name_tokens: set[str]) -> bool:
        options = {term} | SYNONYMS.get(term, set())
        return any(o in name_tokens for o in options)

    def search_name(self, text: str, unit: str | None) -> PartResult:
        terms, unknown = self._query_terms(text)
        detail = {"kata_dicari": terms, "kata_tidak_dikenal": unknown}
        if not terms:
            return PartResult("not_found", [], "nama", detail)
        if unknown:
            # Ada kata penting yang tidak ada di katalog (mis. "udara", "ban").
            # Jangan tebak dengan part yang hanya mirip sebagian.
            return PartResult("not_found", [], "nama", detail)
        matches = []
        for p in self.parts:
            names = self._names[p.id]
            if all(self._token_hits(t, names) for t in terms):
                coverage = sum(1 for n in names if any(self._token_hits(t, {n}) for t in terms)) / max(1, len(names))
                matches.append((coverage, p))
        if not matches:
            return PartResult("not_found", [], "nama", detail)
        if unit is None:
            detail["jumlah_kandidat_semua_unit"] = len(matches)
            return PartResult("need_unit", [], "nama", detail)
        other_units = sorted({p.unit_label for _, p in matches if unit not in p.units})
        matches = [(c, p) for c, p in matches if unit in p.units]
        if not matches:
            detail["catatan"] = f"tidak ada yang cocok untuk {unit}"
            detail["ada_untuk_unit_lain"] = other_units
            return PartResult("not_found", [], "nama", detail)
        matches.sort(key=lambda x: (-x[0], x[1].id))
        parts = [p for _, p in matches]
        detail["skor"] = {p.id: round(c, 2) for c, p in matches}
        return PartResult("exact" if len(parts) == 1 else "candidates", parts[:6], "nama", detail)


# --- dokumen: BM25 ---------------------------------------------------------
def _doc_tokens(text: str) -> list[str]:
    toks: list[str] = []
    for w in words(text):
        w = DOC_NORMALIZE.get(w, w)
        if w in DOC_STOPWORDS or w in UNIT_WORDS:
            continue
        toks.append(w)
        toks.extend(DOC_SYNONYMS.get(w, []))
    toks += [f"{a}_{b}" for a, b in zip(toks, toks[1:])]  # bigram untuk frasa
    return toks


@dataclass
class DocHit:
    doc: Doc
    score: float


class DocIndex:
    K1, B = 1.5, 0.75
    MIN_SCORE = 2.0

    def __init__(self, docs: list[Doc]):
        self.docs = docs
        self._toks = []
        self._title = []
        for d in docs:
            self._title.append({t for t in _doc_tokens(d.title) if "_" not in t})
            title = d.title + " " + d.title  # judul diberi bobot ganda
            body = " ".join(str(v) for k, v in d.fields.items() if k in {"spesifikasi", "penyebab", "interval"})
            self._toks.append(_doc_tokens(f"{title} {body}"))
        self._avg = sum(map(len, self._toks)) / max(1, len(self._toks))
        df: Counter[str] = Counter()
        for t in self._toks:
            df.update(set(t))
        n = len(docs)
        self._idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def ambiguous_titles(self, query: str, unit: str | None) -> list[str]:
        """Dokumen perawatan yang sama-sama cocok dengan topik di pertanyaan (mis. "oli" saja: mesin, gardan,
        transmisi, hidrolik). Kembalikan judulnya jika imbang, supaya ditanyakan dan bukan ditebak lewat skor
        kata di isi dokumen."""
        q_uni = {t for t in _doc_tokens(query) if "_" not in t}
        best, titles = 0, []
        for d, title in zip(self.docs, self._title):
            if d.kind != "perawatan" or (unit and unit not in d.units):
                continue
            overlap = len(q_uni & title)
            if overlap > best:
                best, titles = overlap, [d.title]
            elif overlap == best and overlap > 0:
                titles.append(d.title)
        titles = list(dict.fromkeys(titles))
        return titles if len(titles) >= 2 else []

    def topic_candidates(self, query: str, unit: str | None) -> list[Doc]:
        """Dokumen untuk unit ini yang topiknya disebut di pertanyaan (dipakai untuk bertanya balik)."""
        q_uni = {t for t in _doc_tokens(query) if "_" not in t}
        return [d for d, title in zip(self.docs, self._title)
                if (not unit or unit in d.units) and q_uni & title]

    def search(self, query: str, unit: str | None, k: int = 3) -> list[DocHit]:
        q = _doc_tokens(query)
        q_uni = {t for t in q if "_" not in t}
        hits = []
        for d, toks, title in zip(self.docs, self._toks, self._title):
            if unit and unit not in d.units:
                continue
            # Topik dokumen (komponen/gejala) harus disebut. Cocok hanya di isi penjelasan
            # (mis. "reel" atau "aki") tidak cukup, karena itu jawaban untuk pertanyaan lain.
            if not (q_uni & title):
                continue
            tf = Counter(toks)
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self._idf.get(t, 0) * f * (self.K1 + 1) / (f + self.K1 * (1 - self.B + self.B * len(toks) / self._avg))
            if s >= self.MIN_SCORE:
                hits.append(DocHit(d, round(s, 2)))
        hits.sort(key=lambda h: -h.score)
        return hits[:k]
