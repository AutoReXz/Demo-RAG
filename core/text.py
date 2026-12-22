"""Normalisasi teks, kamus sinonim, dan deteksi unit."""
from __future__ import annotations

import re
import unicodedata

_WORD = re.compile(r"[a-z0-9]+")
_CODEISH = re.compile(r"[A-Za-z0-9]+(?:[./\-][A-Za-z0-9]+)*")

UNITS = ("HTR 855", "HTR 445 MAX", "XCT 110 MAX", "Combine HRC 110 MAX")

# Pola nama unit yang mungkin diketik pelanggan. Urutan penting.
_UNIT_PATTERNS = [
    ("XCT 110 MAX", re.compile(r"\bxct\s*-?\s*110\b")),
    ("Combine HRC 110 MAX", re.compile(r"\bhrc\s*-?\s*110\b|\bcombine\b|\bkombin\b|\bharvester\b|\bmesin panen\b")),
    ("HTR 445 MAX", re.compile(r"\b(?:htr\s*-?\s*)?445(?:\s*-?\s*max)?\b")),
    ("HTR 855", re.compile(r"\b(?:htr\s*-?\s*)?855\b")),
]

# Kata yang menunjuk unit, bukan part.
UNIT_WORDS = {
    "htr", "xct", "hrc", "max", "combine", "kombin", "harvester", "traktor", "tractor",
    "roda", "unit", "mesin_panen", "crawler",
}

STOPWORDS = {
    "harga", "berapa", "brp", "stok", "stock", "ada", "ready", "redi", "mau", "beli", "pesan",
    "order", "untuk", "utk", "buat", "saya", "aku", "kami", "min", "admin", "kak", "pak", "bu",
    "bapak", "ibu", "mas", "yang", "yg", "dan", "apa", "apakah", "gak", "ga", "nggak", "tidak",
    "dong", "kah", "ini", "itu", "sparepart", "spare", "part", "parts", "suku", "cadang",
    "tolong", "minta", "butuh", "cari", "tersedia", "masih", "ganti", "baru", "nya", "juga",
    "sama", "dengan", "dgn", "punya", "kalau", "kalo", "ya", "sih", "nih", "tuh", "lagi",
    "saja", "aja", "bisa", "boleh", "mohon", "info", "kode", "kodenya", "jenis", "tipe",
    "type", "model", "berapaan", "sekarang", "dulu", "halo", "hai", "selamat", "pagi",
    "siang", "sore", "malam", "terima", "kasih", "makasih", "oke", "ok", "siap", "the",
    # kata obrolan dan penanda data pribadi yang sudah disamarkan
    "nomor", "nomer", "hp", "telepon", "telpon", "email", "nik", "rekening", "alamat", "rumah",
    "sawah", "lokasi", "kirim", "dikirim", "dari", "mohon", "segera", "cepat", "gan", "bos", "bang",
    "kapan", "sampai", "kira", "sekitar", "harganya", "stoknya", "unitnya", "traktornya", "kita",
    "mana", "gimana", "bagaimana", "satu", "dua", "tiga", "biji", "buah", "pcs", "lho", "deh",
    "toko", "gudang", "kabar", "maaf", "permisi", "mas", "mbak", "pakde", "wa", "whatsapp",
    "beda", "bedanya", "perbedaan", "lebih", "mahal", "murah", "bandingkan", "dibanding", "atau",
    "skalian", "sekalian", "sm", "sama", "dan", "plus",
    # kata pengisi pertanyaan daftar/ketersediaan ("pakai bearing apa saja", "daftar bearing")
    "pakai", "pake", "memakai", "dipakai", "daftar", "list", "semua", "seluruh", "macam", "pilihan",
    "cocok", "sesuai", "terpasang", "dipasang", "pasang", "apa-apa", "saja", "lengkap",
    # kata pengisi bahasa Inggris yang kadang dipakai pelanggan ("how much is the hydraulic filter for ...")
    "how", "much", "for", "price", "you", "have", "what", "which", "can", "buy", "want", "need", "please",
    "does", "there", "hello", "available", "cost", "many",
    # kata rujukan dan basa-basi ("yang tadi", "balik ke starter", "maaf mengganggu, mau tanya")
    "tadi", "barusan", "sebelumnya", "balik", "kembali", "tersebut", "tsb", "mengganggu", "ganggu", "tanya",
    "bertanya", "menanyakan", "kira", "kiranya", "banyak", "terima",
    # kata kondisi/keluhan: menjelaskan keadaan, bukan nama barang
    "diganti", "mengganti", "rusak", "patah", "aus", "jebol", "putus", "retak", "macet", "cara", "kondisi", "sudah", "udah",
    # singkatan chat
    "msh", "udh", "sdh", "blm", "gmn", "gk", "tdk", "sy", "ane", "gw", "gue", "aq", "jg", "lg", "dl",
    "bs", "bsa", "tp", "tapi", "krn", "bgt", "kpn", "mksh", "thx", "pls", "dg", "klo", "kl", "trs",
}

# Sinonim kata pelanggan -> kata yang dipakai di nama part.
SYNONYMS: dict[str, set[str]] = {
    "solar": {"fuel"}, "bensin": {"fuel"}, "bbm": {"fuel"},
    "hydraulic": {"hidrolik"}, "hidrolis": {"hidrolik"}, "hidrolic": {"hidrolik"},
    "oil": {"oli"}, "olie": {"oli"},
    "vbelt": {"vanbelt"}, "belt": {"vanbelt"}, "fanbelt": {"vanbelt"}, "vanbel": {"vanbelt"},
    "pisau": {"pisau", "blade", "knife"}, "mata": {"blade", "knife", "pisau"},
    "mesin": {"engine"},
    "nosel": {"nozzle"}, "injektor": {"nozzle"}, "injector": {"nozzle"},
    "gir": {"gear"}, "bantalan": {"bearing"}, "laher": {"bearing"}, "lahar": {"bearing"},
    "tutup": {"cover"}, "garpu": {"fork"},
    "dinamo": {"starter", "generator"}, "alternator": {"generator"}, "ampere": {"generator"},
    "clutch": {"kopling"}, "rotari": {"rotavator", "rotary"},
    "transmisi": {"transmission"}, "bajak": {"bajak", "plough"},
    "persneling": {"shift"}, "perseneling": {"shift"}, "operan": {"shift"}, "oper": {"shift"},
}

# Sinonim untuk pencarian dokumen perawatan.
DOC_SYNONYMS: dict[str, list[str]] = {
    "solar": ["bahan", "bakar"], "bbm": ["bahan", "bakar"], "fuel": ["bahan", "bakar"],
    "hydraulic": ["hidrolik"], "oil": ["oli"], "vbelt": ["belt"], "vanbelt": ["belt"],
    "aki": ["baterai"], "accu": ["baterai"],
    "kebuang": ["terbuang"], "kebuangan": ["terbuang"], "buang": ["terbuang"], "hilang": ["terbuang"],
    "remuk": ["pecah"], "hancur": ["pecah"], "patah": ["pecah"],
    "nyala": ["hidup"], "mogok": ["mati"], "muter": ["berputar"], "mutar": ["berputar"],
    "simpan": ["penyimpanan"], "disimpan": ["penyimpanan"], "menyimpan": ["penyimpanan"],
}

# Bentuk santai -> bentuk baku, diterapkan sebelum pencarian dokumen (penting untuk frasa "tidak hidup").
DOC_NORMALIZE = {"ga": "tidak", "gak": "tidak", "nggak": "tidak", "enggak": "tidak", "tdk": "tidak",
                 "gk": "tidak", "ngga": "tidak", "g": "tidak"}

# Kata yang hanya masuk akal untuk combine harvester: gejala dengan kata ini boleh dijawab tanpa menanyakan unit.
COMBINE_CUES = {"gabah", "padi", "tanaman", "terontok", "tercabut", "reel", "perontok", "rontok", "malai", "jerami"}

DOC_STOPWORDS = {
    "yang", "yg", "dan", "di", "ke", "apa", "berapa", "pakai", "kapan", "saya", "kenapa",
    "mengapa", "gimana", "bagaimana", "ini", "itu", "untuk", "utk", "buat", "dengan", "atau",
    "ya", "dong", "min", "pak", "bu", "kak", "harus", "perlu", "kah", "nya", "ada", "sih",
    "the", "mau", "tanya", "tolong", "cara", "saja", "aja", "kok", "jadi", "sudah", "udah",
    # kata penguat yang terlalu umum untuk jadi dasar jawaban
    "banyak", "sering", "sangat", "agak", "sekali", "banget", "terus", "selalu", "kadang",
    "tapi", "tp", "pas", "lagi", "lama", "gimana", "gmn", "nya",
}


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").lower()


def words(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(fold(text)):
        # akhiran -nya ("gabahnya", "filternya", "olinya") dilepas agar cocok dengan kata dasar
        if len(w) > 5 and w.endswith("nya") and w.isalpha():
            w = w[:-3]
        # pengulangan "pecah2" = "pecah"
        elif re.fullmatch(r"[a-z]{3,}2", w):
            w = w[:-1]
        out.append(w)
    return out


def code_key(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKC", text or "").upper())


def is_code_key(key: str) -> bool:
    return len(key) >= 4 and any(c.isdigit() for c in key)


def query_code_keys(text: str) -> set[str]:
    raw = _CODEISH.findall(unicodedata.normalize("NFKC", text or ""))
    keys = [code_key(r) for r in raw]
    out = {k for k in keys if is_code_key(k)}
    for a, b in zip(keys, keys[1:]):
        if is_code_key(a + b):
            out.add(a + b)
    return out


def detect_units(text: str) -> list[str]:
    """Semua unit yang disebut. Lebih dari satu berarti pertanyaan perlu dipecah."""
    t = fold(text)
    return [unit for unit, pattern in _UNIT_PATTERNS if pattern.search(t)]


def detect_unit(text: str) -> str | None:
    units = detect_units(text)
    return units[0] if len(units) == 1 else None


def rupiah(value: int) -> str:
    return "Rp" + f"{value:,}".replace(",", ".")


_BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def tanggal(d) -> str:
    return f"{d.day} {_BULAN[d.month - 1]} {d.year}"


# --- angka dalam kata ("dua", "sepuluh") untuk jumlah pesanan -------------------------------------
NUM_WORDS = {"satu": 1, "sebiji": 1, "sebuah": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7,
             "delapan": 8, "sembilan": 9, "sepuluh": 10, "selusin": 12}


def numbers_in(text: str) -> set[int]:
    """Semua angka (digit atau kata) yang tertulis di teks."""
    t = fold(text)
    out = {int(x) for x in re.findall(r"\b\d{1,5}\b", t)}
    out |= {v for k, v in NUM_WORDS.items() if re.search(rf"\b{k}\b", t)}
    return out
