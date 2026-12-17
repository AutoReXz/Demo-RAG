from core.evaluation import run_eval


def test_all_spreadsheet_questions_pass(assistant):
    results = run_eval(assistant)
    failed = [r for r in results if not r["Lulus"]]
    assert len([r for r in results if str(r["ID"]).startswith("Q")]) == 30
    assert not failed, failed


def test_price_comes_from_data(assistant, catalog):
    st = assistant.new_state("t")
    r = assistant.handle("harga filter hidrolik htr 855", st)
    p = catalog.part(r.part_ids[0])
    assert p.code == "TB504.581E.2"
    assert "Rp250.000" in r.text


def test_never_cross_unit_guess(assistant):
    st = assistant.new_state("t")
    r = assistant.handle("filter oli mesin HTR 855 ada?", st)
    assert r.route == "handoff" and "JX0810S" not in r.text


def test_code_for_other_unit_warns(assistant):
    st = assistant.new_state("t")
    assistant.handle("traktor saya HTR 855", st)
    r = assistant.handle("harga generator 490-5200-14", st)
    assert "Perhatian" in r.text and "HTR 445 MAX" in r.text


def test_unknown_word_blocks_guessing(assistant):
    st = assistant.new_state("t")
    r = assistant.handle("filter udara HTR 855", st)
    assert r.route == "handoff"


def test_order_flow_creates_ticket(assistant):
    st = assistant.new_state("t")
    assistant.handle("mau beli bearing", st)
    r = assistant.handle("HTR 855", st)
    assert r.route == "choose_part"
    r = assistant.handle("2", st)
    assert r.route == "answer_part"
    r = assistant.handle("pesan 3", st)
    assert r.route == "ticket" and r.ticket["jumlah"] == 3


def test_large_quantity_goes_to_staff(assistant):
    st = assistant.new_state("t")
    assistant.handle("harga starter 855", st)
    assert assistant.handle("pesan 500", st).route == "handoff"


def test_kill_switch(assistant):
    st = assistant.new_state("t")
    assert assistant.handle("harga starter 855", st, kill_switch=True).route == "handoff"


def test_rate_limit(assistant):
    st = assistant.new_state("t")
    routes = [assistant.handle("halo", st).route for _ in range(assistant.s.max_msgs_per_min + 1)]
    assert routes[-1] == "rate_limited"


def test_audit_log_has_no_phone_number(assistant):
    st = assistant.new_state("t")
    assistant.handle("nomor saya 081234567890, harga starter 855?", st)
    log = (assistant.audit._log.path).read_text(encoding="utf-8")
    assert "081234567890" not in log and "[TELEPON]" in log
