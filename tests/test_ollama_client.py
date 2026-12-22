"""Klien Ollama diuji dengan server tiruan di localhost (tanpa model sungguhan)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from core.llm import OllamaClient


class _Handler(BaseHTTPRequestHandler):
    reply: dict = {}
    seen: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": "qwen3:4b"}]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers["Content-Length"])
        _Handler.seen.append(json.loads(self.rfile.read(n)))
        body = json.dumps(_Handler.reply).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Handler.seen.clear()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_understand_sends_schema_and_parses(server):
    _Handler.reply = {"message": {"content": '{"intent": "cari_part", "unit": "HTR 855"}'}, "done_reason": "stop"}
    c = OllamaClient(server, "qwen3:4b", 5)
    u = c.understand("harga filter 855", [])
    assert u.intent == "cari_part" and u.unit == "HTR 855"
    sent = _Handler.seen[-1]
    assert sent["format"]["properties"]["intent"]["enum"]  # skema dipaksakan
    assert sent["think"] is False and sent["options"]["temperature"] == 0


def test_truncated_and_bad_json_rejected(server):
    c = OllamaClient(server, "qwen3:4b", 5)
    _Handler.reply = {"message": {"content": '{"intent": "cari'}, "done_reason": "length"}
    assert c.understand("x", []) is None and "terpotong" in c.last_error
    _Handler.reply = {"message": {"content": '{"intent": "beli_pesawat"}'}, "done_reason": "stop"}
    assert c.understand("x", []) is None and "skema" in c.last_error


def test_health(server):
    assert OllamaClient(server, "qwen3:4b", 5).health()[0]
    ok, msg = OllamaClient(server, "llama9:1b", 5).health()
    assert not ok and "ollama pull llama9:1b" in msg


def test_down_server_trips_breaker():
    c = OllamaClient("http://127.0.0.1:9", "qwen3:4b", 2)
    assert c.understand("x", []) is None
    assert "Ollama berjalan" in c.last_error
    calls_before = c.stats["gagal"]
    assert c.understand("x", []) is None  # langsung dilewati, tanpa menunggu timeout
    assert c.stats["gagal"] == calls_before + 1


def test_assistant_uses_rules_when_ollama_down(assistant):
    assistant.llm = OllamaClient("http://127.0.0.1:9", "qwen3:4b", 2)
    r = assistant.handle("harga starter 855", assistant.new_state("t"))
    assert r.route == "answer_part" and "Rp1.450.000" in r.text


def test_compose_uses_qwen_sampling_and_small_budget(server):
    _Handler.reply = {"message": {"content": "Filter hidrolik tersedia."}, "done_reason": "stop"}
    c = OllamaClient(server, "qwen3:4b", 5)
    assert c.compose("Oli hidrolik HTR 855: ISO VG 68, 10 liter.") == "Filter hidrolik tersedia."
    sent = _Handler.seen[-1]
    opts = sent["options"]
    assert opts["temperature"] > 0  # Qwen3 tidak boleh greedy: bisa mengulang tanpa henti
    assert opts["num_predict"] <= 512 and sent["think"] is False
    assert sent["messages"][1]["content"].endswith("/no_think")
    c2 = OllamaClient(server, "qwen3:4b-instruct-2507-q4_K_M", 5)
    c2.compose("draf")
    assert not _Handler.seen[-1]["messages"][1]["content"].endswith("/no_think")


def test_compose_truncated_by_thinking_explains_cause(server):
    c = OllamaClient(server, "qwen3:4b", 5)
    _Handler.reply = {"message": {"content": "", "thinking": "Okay, the user wants..."},
                      "done_reason": "length", "eval_count": 192}
    assert c.compose("draf") is None
    assert "terpotong" in c.last_error and "thinking" in c.last_error
    _Handler.reply = {"message": {"content": "<think>Hmm, saya perlu"}, "done_reason": "length"}
    assert c.compose("draf") is None and "thinking" in c.last_error
    _Handler.reply = {"message": {"content": "", "thinking": "selesai berpikir"}, "done_reason": "stop"}
    assert c.compose("draf") is None and "non-thinking" in c.last_error


def test_compose_truncated_by_repetition_explains_cause(server):
    c = OllamaClient(server, "qwen3:4b", 5)
    _Handler.reply = {"message": {"content": "Terima kasih sudah menghubungi kami. " * 30}, "done_reason": "length"}
    assert c.compose("draf") is None and "mengulang" in c.last_error


def test_think_tags_removed_from_answer(server):
    c = OllamaClient(server, "qwen3:4b", 5)
    _Handler.reply = {"message": {"content": "<think>\n\n</think>\n\nOli hidrolik: ISO VG 68."}, "done_reason": "stop"}
    assert c.compose("draf") == "Oli hidrolik: ISO VG 68."


def test_route_sends_schema_and_parses(server):
    _Handler.reply = {"message": {"content": '{"intent": "perawatan", "unit": "HTR 855", "part": null, '
                                              '"topik": "oli", "keyakinan": "tinggi"}'}, "done_reason": "stop"}
    c = OllamaClient(server, "qwen3:4b-instruct-2507-q4_K_M", 5)
    d = c.route("SISTEM", "pesan")
    assert d.intent == "perawatan" and d.unit == "HTR 855" and d.topik == "oli" and d.keyakinan == "tinggi"
    sent = _Handler.seen[-1]
    assert sent["messages"][0] == {"role": "system", "content": "SISTEM"}
    assert "keyakinan" in sent["format"]["properties"] and "minta_staf" in sent["format"]["properties"]["intent"]["enum"]
    assert sent["options"]["temperature"] == 0 and sent["options"]["num_ctx"] >= 8192


def test_route_rejects_bad_output(server):
    c = OllamaClient(server, "qwen3:4b", 5)
    _Handler.reply = {"message": {"content": '{"intent": "beli_pesawat", "keyakinan": "tinggi"}'}, "done_reason": "stop"}
    assert c.route("s", "p") is None and "skema" in c.last_error
    _Handler.reply = {"message": {"content": '{"intent": "cari_pa'}, "done_reason": "length"}
    assert c.route("s", "p") is None and "terpotong" in c.last_error
