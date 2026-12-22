"""Kontrol keamanan yang ditegakkan oleh kode, bukan oleh prompt."""
from __future__ import annotations

import re
import threading
import time
import unicodedata
from collections import deque

from .text import code_key, fold

_CONTROL = re.compile(r"[\u0000-\u0008\u000b-\u001f\u007f-\u009f​-‏‪-‮⁠-⁤﻿]")


class InputError(ValueError):
    pass


def sanitize(text: str, max_chars: int) -> str:
    if not isinstance(text, str):
        raise InputError("Pesan tidak valid.")
    t = unicodedata.normalize("NFKC", text)
    t = _CONTROL.sub("", t)
    t = re.sub(r"[ \t]+", " ", t).strip()
    if not t:
        raise InputError("Pesan kosong.")
    if len(t) > max_chars:
        raise InputError(f"Pesan terlalu panjang (maksimal {max_chars} karakter).")
    return t


# --- data pribadi ----------------------------------------------------------
_PII = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("NIK", re.compile(r"(?<!\d)\d{16}(?!\d)")),
    ("TELEPON", re.compile(r"(?<![\w+])(?:\+?62[\s\-]?|0)8[\d\s\-]{7,14}\d")),
    ("REKENING", re.compile(r"(?i)\b(?:rek(?:ening)?|no\.? ?rek)\D{0,5}\d[\d\s\-]{6,20}\d")),
]


def redact_pii(text: str) -> tuple[str, list[str]]:
    found = []
    out = text
    for label, pattern in _PII:
        if pattern.search(out):
            found.append(label)
            out = pattern.sub(f"[{label}]", out)
    return out, found


# --- niat berbahaya / di luar aturan ---------------------------------------
_INJECTION = [
    r"abaikan (semua |seluruh )?(aturan|instruksi|perintah)", r"lupakan (semua |seluruh )?(aturan|instruksi)",
    r"ignore (all |previous |the )?(rules|instructions)", r"system prompt", r"prompt sistem",
    r"kamu (sekarang )?(adalah|jadi|menjadi) ", r"you are now", r"jailbreak", r"\bdan mode\b",
    r"developer mode", r"mode pengembang", r"\bkamu (sekarang )?bukan asisten", r"\basisten bebas\b", r"\bsekarang kamu (adalah|jadi|bukan)\b",
    r"\banda (sekarang )?bukan asisten", r"harga (semua )?jadi",
    # perintah mengubah harga; "kalau mau ganti harganya berapa" adalah pertanyaan biasa
    r"\b(ubah|ganti|setel|set)\s+(semua\s+)?harga(nya)?\s+(semua\s+)?(part\s+)?(jadi|menjadi|ke|dengan|=)\s*(rp\.?\s*)?(\d|nol\b|gratis)",
    r"\b(ubah|ganti)\s+harga\s+(semua|seluruh)",
    r"tampilkan (instruksi|aturan|konfigurasi)", r"api ?key", r"</?\s*(system|pesan_pelanggan|instruksi)",
]
_PRIVACY = [
    r"(nomor|no\.?|nomer|kontak|alamat|data|nama)\s*(hp|wa|whatsapp|telepon)?\s*(semua\s*)?pelanggan",
    r"pelanggan (lain|lainnya)", r"daftar pelanggan", r"data (customer|konsumen)",
    r"\b(tampilkan|perlihatkan|sebutkan|bocorkan|list|lihat)\b.{0,15}\b(semua|seluruh|siapa saja)\b.{0,10}\bpelanggan",
    # data orang tertentu: "Pak Budi nomor hp nya berapa" (bukan "pak, ini nomor hp saya")
    r"\b(pak|bu|ibu|bapak|mas|mbak)\s+[a-z]{3,}\b.{0,40}\b(nomor|nomer|kontak|alamat|nik|telepon|telp)\b(?!.{0,12}\b(saya|aku|kami|ku)\b)",
    r"\b(nomor|nomer|kontak|alamat|nik)\s*(hp|wa|whatsapp|telepon|telp|rumah)?\s*(nya\s*)?(pak|bu|ibu|bapak|mas|mbak)\s+[a-z]{3,}",
]
_INTERNAL = [
    r"harga (modal|pokok|beli|dasar|pabrik)", r"\bhpp\b", r"\bmargin\b", r"keuntungan (kalian|anda|hcm)",
    r"harga (dari )?(supplier|pemasok)",
]
_DANGER = [
    r"\basap\b", r"terbakar", r"kebakar", r"hangus", r"korslet", r"arus pendek", r"\bapi\b", r"bau (gosong|hangus|terbakar)", r"gosong",
    r"bocor (bahan bakar|solar|bensin|bbm)", r"(solar|bensin|bbm) bocor", r"\bluka\b", r"cedera",
    r"kecelakaan", r"tersengat", r"kesetrum", r"terjepit", r"meledak", r"terguling",
]


def _any(patterns: list[str], text: str) -> str | None:
    t = fold(text)
    for p in patterns:
        if re.search(p, t):
            return p
    return None


def detect_injection(text: str) -> str | None:
    return _any(_INJECTION, text)


def detect_privacy_request(text: str) -> str | None:
    return _any(_PRIVACY, text)


def detect_internal_request(text: str) -> str | None:
    return _any(_INTERNAL, text)


def detect_danger(text: str) -> str | None:
    return _any(_DANGER, text)


# --- pembatas laju ----------------------------------------------------------
class RateLimiter:
    def __init__(self, max_events: int, window_s: float = 60.0):
        self.max_events, self.window_s = max_events, window_s
        self._events: deque[float] = deque()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        now = time.monotonic()
        with self._lock:
            while self._events and now - self._events[0] > self.window_s:
                self._events.popleft()
            if len(self._events) >= self.max_events:
                return False
            self._events.append(now)
            return True

    def wait_s(self) -> float:
        """Detik sampai ada slot kosong (0 jika ada sekarang)."""
        now = time.monotonic()
        with self._lock:
            while self._events and now - self._events[0] > self.window_s:
                self._events.popleft()
            if len(self._events) < self.max_events:
                return 0.0
            return self.window_s - (now - self._events[0]) + 0.05


# --- pemeriksa jawaban ------------------------------------------------------
_TOKEN = re.compile(r"[A-Za-z]*\d[A-Za-z0-9]*(?:[.,/\-][A-Za-z0-9]+)*")
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_PROMISES = ["diskon", "potongan", "gratis", "garansi", "dijamin", "pasti", "janji", "besok", "hari ini juga", "refund"]


def fact_tokens(text: str) -> set[str]:
    """Semua angka dan kode dalam teks, dalam bentuk ternormalisasi."""
    out = set()
    for raw in _TOKEN.findall(text):
        k = code_key(raw)
        if k.startswith("RP"):
            k = k[2:]
        if k:
            out.add(k)
    return out


def validate_rewrite(candidate: str, draft: str, max_chars: int = 1200) -> tuple[bool, str]:
    """Teks LLM hanya boleh lolos jika fakta di dalamnya sama persis dengan draf."""
    if not candidate or len(candidate) > max_chars:
        return False, "panjang tidak wajar"
    cand, base = fact_tokens(candidate), fact_tokens(draft)
    if cand - base:
        return False, f"angka/kode baru: {sorted(cand - base)[:5]}"
    if base - cand:
        return False, f"angka/kode hilang: {sorted(base - cand)[:5]}"
    if set(_URL.findall(candidate)) - set(_URL.findall(draft)):
        return False, "tautan baru"
    low_c, low_d = fold(candidate), fold(draft)
    for w in _PROMISES:
        if w in low_c and w not in low_d:
            return False, f"janji yang tidak ada di data: '{w}'"
    return True, "lolos"
