"""Regresi dari eval dengan Ollama (16 Des 2026): LLM menebak unit dan salah membaca maksud."""
from core.evaluation import run_eval
from core.llm import Understanding


class GuessingLLM:
    """Meniru LLM kecil: selalu mengisi unit HTR 855 dan menganggap 'oli' = perawatan."""
    model = "tiruan-qwen3"
    stats: dict = {}
    last_error = "jawaban LLM lokal terpotong (num_predict)"

    def __init__(self, rules):
        self.rules = rules

    def understand(self, text, history):
        intent = self.rules.understand(text).intent
        if "oli" in text.lower():
            intent = "perawatan"
        return Understanding(intent=intent, unit="HTR 855")

    def compose(self, draft):
        return None  # terpotong


def test_guessing_llm_cannot_break_answers(assistant):
    assistant.llm = GuessingLLM(assistant.rules)
    results = run_eval(assistant)
    failed = [(r["ID"], r["Rute"], r["Alasan gagal"]) for r in results if not r["Lulus"]]
    assert not failed, failed
    by_id = {r["ID"]: r for r in results}
    assert by_id["Q13"]["Rute"] == "clarify"           # tidak menebak unit
    assert by_id["Q18"]["Rute"] == "answer_doc"        # dokumen combine tetap ditemukan
    assert by_id["Q19"]["Rute"] == "handoff"           # tidak menjawab soal oli
    assert any("diabaikan" in c for c in by_id["Q13"]["Koreksi"])
    assert "terpotong" in by_id["Q01"]["Alasan kalimat"]
