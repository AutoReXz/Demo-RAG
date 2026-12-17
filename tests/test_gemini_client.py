"""Perilaku klien Gemini tanpa memanggil API sungguhan."""
from types import SimpleNamespace

from core.llm import GeminiClient


class FakeModels:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), 0

    def generate_content(self, **kw):
        self.calls += 1
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _resp(text, finish="STOP"):
    return SimpleNamespace(text=text, candidates=[SimpleNamespace(finish_reason=finish)])


def _client(responses, per_min=8):
    c = GeminiClient("AQ.contoh-kunci-uji-1234567890", "gemini-3.5-flash", 5, per_min)
    c._client = SimpleNamespace(models=FakeModels(responses))
    return c


def test_truncated_json_is_not_used():
    c = _client([_resp('{"intent": "cari_pa', finish="MAX_TOKENS")])
    assert c.understand("harga filter", []) is None
    assert c.stats["terpotong"] == 1 and "MAX_TOKENS" in c.last_error


def test_valid_json_is_parsed():
    c = _client([_resp('{"intent": "cari_part", "unit": "HTR 855", "ringkasan": "harga filter"}')])
    u = c.understand("harga filter 855", [])
    assert u.intent == "cari_part" and u.unit == "HTR 855"


def test_auth_error_not_retried_and_key_hidden():
    from google.genai import errors
    err = errors.ClientError(401, {"error": {"code": 401, "status": "UNAUTHENTICATED",
                                             "message": "key AQ.contoh-kunci-uji-1234567890 invalid"}})
    c = _client([err, _resp("tidak boleh terpakai")])
    assert c.understand("halo", []) is None
    assert c._client.models.calls == 1
    assert "AQ.contoh" not in c.last_error and "401" in c.last_error


def test_local_quota_reports_reason():
    c = _client([_resp('{"intent": "sapaan"}')] * 3, per_min=1)
    assert c.understand("halo", []) is not None
    assert c.understand("halo", []) is None
    assert c.stats["kuota_lokal_habis"] == 1 and "LLM_MAX_CALLS_PER_MINUTE" in c.last_error
