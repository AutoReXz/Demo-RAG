"""Pertanyaan sulit (16 Des 2026): multi-part, multi-unit, slang, kode sebagian, stok kosong."""


def _chat(assistant, *msgs):
    st = assistant.new_state("t")
    return [assistant.handle(m, st) for m in msgs]


def test_short_code_asks_confirmation_and_flags_second_part(assistant):
    r = _chat(assistant, "min laher 6207 buat traktor 855 brp, sm filter solar nya skalian")[0]
    assert r.route == "choose_part" and "6207N" in r.text and "pesan terpisah" in r.text


def test_two_units_asked_one_by_one_then_resumes(assistant):
    a, b = _chat(assistant, "starter traktor 855 sama 445 harganya beda ga?", "855")
    assert a.route == "clarify" and b.route == "answer_part" and "4D32Y40-51100-4" in b.text


def test_slang_symptom_matches_right_doc(assistant):
    r = _chat(assistant, "kenapa combine saya gabahnya banyak kebuang")[0]
    assert r.route == "answer_doc" and "Gabah terbuang" in r.text


def test_weak_words_alone_do_not_answer(assistant):
    r = _chat(assistant, "combine saya banyak masalah terus")[0]
    assert "pecah" not in r.text


def test_part_for_other_unit_explained(assistant):
    r = _chat(assistant, "kampas kopling buat 855 ada?")[0]
    assert r.route == "handoff" and "HTR 445 MAX" in r.text


def test_order_out_of_stock_goes_to_staff_with_clear_reason(assistant):
    *_, r = _chat(assistant, "bearing 6308 855", "pesan 2")
    assert r.route == "handoff" and "kosong" in r.text


import pytest

# Ditemukan saat memeriksa di luar 50 pertanyaan uji (16 Des 2026): jawaban yang dulu salah topik.
@pytest.mark.parametrize("msg,route,must,must_not", [
    ("cara setel reel combine", "handoff", "", "tercabut"),          # dulu dijawab gejala lain
    ("rawat aki combine gimana", "handoff", "", "Starter"),          # dulu dijawab gejala starter
    ("cara pesan filter hidrolik 855", "answer_part", "TB504.581E.2", "ISO VG"),
    ("harga traktor saya rusak, starter 855 berapa", "answer_part", "4D32Y40-51100-4", ""),
    ("filter solar combine kapan diganti", "answer_doc", "200 jam", ""),
    ("harga TB504 buat dealer", "handoff", "dealer", "Rp250.000"),   # harga khusus diputuskan staf
    ("traktor saya bagus banget", "handoff", "belum bisa memastikan", "katalog"),
])
def test_topic_must_match(assistant, msg, route, must, must_not):
    r = assistant.handle(msg, assistant.new_state("t"))
    assert r.route == route, r.text
    if must:
        assert must in r.text
    if must_not:
        assert must_not not in r.text


# --- regresi 17 Des 2026: kata pengisi tidak boleh membuat pencarian part gagal -------------------
import pytest


@pytest.mark.parametrize("pesan", [
    "HTR 855 itu pakai bearing apa saja",
    "daftar bearing HTR 855",
    "semua bearing untuk HTR 855 dong",
    "bearing yg dipakai HTR 855 apa",
])
def test_filler_words_do_not_block_part_search(assistant, pesan):
    r = _chat(assistant, pesan)[0]
    assert r.route == "choose_part" and "6207N" in r.text


@pytest.mark.parametrize("pesan", ["HTR 855 itu memakai oli apa", "traktor 855 pake oli apa"])
def test_memakai_oli_apa_is_maintenance_not_part(assistant, pesan):
    r = _chat(assistant, pesan)[0]
    # "oli" saja terlalu umum (mesin/gardan/transmisi/hidrolik): harus bertanya balik, bukan cari part atau menebak
    assert r.route == "clarify" and "Oli mesin" in r.text and "Oli hidrolik" in r.text


def test_specific_oil_question_still_answered(assistant):
    r = _chat(assistant, "HTR 855 itu memakai oli mesin apa")[0]
    assert r.route == "answer_doc"


def test_unknown_word_message_names_the_word(assistant):
    r = _chat(assistant, "HTR 855 butuh bearing ukuran berapa")[0]
    assert r.route == "handoff" and "ukuran" in r.text and "belum ada di katalog" not in r.text
