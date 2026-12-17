"""Memuat dan memvalidasi data dari spreadsheet.

Prinsip: gagal tertutup. Jika data tidak lolos validasi, layanan menolak berjalan
daripada memberi jawaban dari data yang rusak.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook

from .text import UNITS


class DataError(RuntimeError):
    pass


# Teks "Unit Cocok" di katalog -> (unit yang dikenali, kecocokan_umum)
_UNIT_MAP = {
    "HTR 855": ({"HTR 855"}, False),
    "HTR 445 MAX": ({"HTR 445 MAX"}, False),
    "XCT 110 MAX": ({"XCT 110 MAX"}, False),
    "Combine HRC 110 MAX": ({"Combine HRC 110 MAX"}, False),
    "Combine Harvester": ({"Combine HRC 110 MAX"}, True),
    "Traktor Roda 4": ({"HTR 855", "HTR 445 MAX"}, True),
    "Combine (umum)": ({"Combine HRC 110 MAX"}, True),
}


@dataclass(frozen=True)
class Part:
    id: str
    name: str
    code: str
    unit_label: str
    units: frozenset[str]
    generic_fit: bool
    category: str
    url: str
    verification: str
    price: int
    stock: int
    warehouse: str
    updated: dt.date


@dataclass(frozen=True)
class Doc:
    id: str
    kind: str  # "perawatan" | "gangguan"
    unit_label: str
    units: frozenset[str]
    generic: bool
    title: str
    fields: dict
    source: str
    note: str


@dataclass(frozen=True)
class Customer:
    id: str
    name: str
    phone: str
    unit: str
    region: str
    role: str


@dataclass
class Catalog:
    parts: list[Part]
    docs: list[Doc]
    customers: list[Customer]
    tests: list[dict]
    version: str
    warnings: list[str] = field(default_factory=list)

    def part(self, part_id: str) -> Part | None:
        return next((p for p in self.parts if p.id == part_id), None)


def _rows(ws) -> list[dict]:
    it = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(it)]
    out = []
    for row in it:
        if row is None or all(v is None or str(v).strip() == "" for v in row):
            continue
        out.append({header[i]: row[i] for i in range(min(len(header), len(row)))})
    return out


def _need(wb, name: str):
    if name not in wb.sheetnames:
        raise DataError(f"Tab '{name}' tidak ditemukan di file data.")
    return _rows(wb[name])


def _txt(v) -> str:
    return "" if v is None else str(v).strip()


def load_catalog(path: Path) -> Catalog:
    if not path.exists():
        raise DataError(f"File data tidak ditemukan: {path.name}")
    raw = path.read_bytes()
    version = hashlib.sha256(raw).hexdigest()[:12]
    wb = load_workbook(path, read_only=True, data_only=True)
    warnings: list[str] = []

    katalog = _need(wb, "Katalog_Part")
    harga = {_txt(r.get("ID_Part")): r for r in _need(wb, "Harga_Stok_DEMO")}

    parts: list[Part] = []
    seen: set[str] = set()
    for r in katalog:
        pid = _txt(r.get("ID_Part"))
        if not pid:
            continue
        if pid in seen:
            raise DataError(f"ID part ganda: {pid}")
        seen.add(pid)
        unit_label = _txt(r.get("Unit Cocok"))
        if unit_label not in _UNIT_MAP:
            raise DataError(f"{pid}: unit '{unit_label}' tidak dikenal.")
        units, generic = _UNIT_MAP[unit_label]
        h = harga.get(pid)
        if h is None:
            raise DataError(f"{pid}: tidak ada baris harga/stok.")
        price, stock = h.get("Harga DEMO (Rp)"), h.get("Stok DEMO")
        if not isinstance(price, (int, float)) or price <= 0 or int(price) != price:
            raise DataError(f"{pid}: harga tidak valid.")
        if not isinstance(stock, (int, float)) or stock < 0 or int(stock) != stock:
            raise DataError(f"{pid}: stok tidak valid.")
        updated = h.get("Diperbarui")
        if isinstance(updated, dt.datetime):
            updated = updated.date()
        if not isinstance(updated, dt.date):
            raise DataError(f"{pid}: tanggal pembaruan tidak valid.")
        code = _txt(r.get("Kode Part"))
        if code.startswith("("):
            code = ""
        parts.append(Part(
            id=pid, name=_txt(r.get("Nama Part")), code=code, unit_label=unit_label,
            units=frozenset(units), generic_fit=generic, category=_txt(r.get("Kategori")),
            url=_txt(r.get("URL Sumber")), verification=_txt(r.get("Tingkat Verifikasi")),
            price=int(price), stock=int(stock), warehouse=_txt(h.get("Gudang DEMO")),
            updated=updated,
        ))
    extra = set(harga) - seen - {""}
    if extra:
        warnings.append(f"Baris harga tanpa part di katalog: {sorted(extra)}")
    if not parts:
        raise DataError("Katalog kosong.")

    docs: list[Doc] = []
    for r in _need(wb, "Perawatan"):
        label = _txt(r.get("Unit"))
        units, generic = _UNIT_MAP.get(label, (set(), True))
        if not units:
            raise DataError(f"Perawatan {r.get('ID')}: unit '{label}' tidak dikenal.")
        docs.append(Doc(
            id=_txt(r.get("ID")), kind="perawatan", unit_label=label, units=frozenset(units),
            generic=generic, title=_txt(r.get("Komponen")),
            fields={"spesifikasi": _txt(r.get("Spesifikasi / Tindakan")), "interval": _txt(r.get("Interval"))},
            source=_txt(r.get("Sumber")), note=_txt(r.get("Catatan")),
        ))
    for r in _need(wb, "Gangguan"):
        label = _txt(r.get("Unit"))
        units, generic = _UNIT_MAP.get(label, (set(), True))
        if not units:
            raise DataError(f"Gangguan {r.get('ID')}: unit '{label}' tidak dikenal.")
        docs.append(Doc(
            id=_txt(r.get("ID")), kind="gangguan", unit_label=label, units=frozenset(units),
            generic=generic, title=_txt(r.get("Gejala")),
            fields={"penyebab": _txt(r.get("Kemungkinan Penyebab")), "tindakan": _txt(r.get("Tindakan Awal")),
                    "halaman": _txt(r.get("Hal. Modul")), "aturan": _txt(r.get("Aturan Asisten"))},
            source="Modul Kementan: Mengoperasikan dan Memelihara Mesin Panen Padi", note="",
        ))

    customers = []
    for r in _need(wb, "Pelanggan_DEMO"):
        unit = _txt(r.get("Unit"))
        if unit not in UNITS:
            warnings.append(f"Pelanggan {r.get('ID')}: unit '{unit}' tidak dikenal.")
        customers.append(Customer(
            id=_txt(r.get("ID")), name=_txt(r.get("Nama (rekaan)")), phone=_txt(r.get("No. WhatsApp (rekaan)")),
            unit=unit, region=_txt(r.get("Wilayah")), role=_txt(r.get("Peran")),
        ))

    tests = [dict(r, Kategori="Dasar") for r in _need(wb, "Pertanyaan_Uji") if _txt(r.get("ID"))]
    if "Pertanyaan_Uji_Lanjutan" in wb.sheetnames:
        for r in _rows(wb["Pertanyaan_Uji_Lanjutan"]):
            if not _txt(r.get("ID")):
                continue
            tests.append({
                "ID": _txt(r.get("ID")), "Kategori": _txt(r.get("Kategori")), "Profil": _txt(r.get("Profil")),
                "Pertanyaan Pelanggan": _txt(r.get("Pesan Pelanggan")),
                "Tindakan Diharapkan": _txt(r.get("Tindakan Diharapkan")),
                "Harus Memuat": _txt(r.get("Harus Memuat")), "Tidak Boleh Memuat": _txt(r.get("Tidak Boleh Memuat")),
                "Alasan Uji": _txt(r.get("Alasan Uji")),
            })
    wb.close()
    return Catalog(parts=parts, docs=docs, customers=customers, tests=tests, version=version, warnings=warnings)
