"""Diagnosa koneksi Gemini. API key tidak pernah ditampilkan.

    python scripts/cek_gemini.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import load_settings  # noqa: E402
from core.llm import Understanding, describe_error  # noqa: E402


def main() -> int:
    s = load_settings()
    key = s.gemini_api_key
    print("1. API key       :", "terisi" if key else "KOSONG")
    if not key:
        return 1
    fmt = "AQ. (auth key baru)" if key.startswith("AQ.") else "AIza (standar lama)" if key.startswith("AIza") else "tidak dikenal"
    print("   format        :", fmt, f"| {len(key)} karakter")
    if key != key.strip() or key[:1] in "\"'":
        print("   PERINGATAN    : ada spasi atau tanda kutip di sekitar key")

    import google.genai as genai_pkg
    from google import genai
    from google.genai import types
    print("2. SDK google-genai:", genai_pkg.__version__)
    print("3. Model         :", s.gemini_model)
    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=s.llm_timeout_s * 1000))

    tests = [
        ("4. Panggilan polos", {}),
        ("5. Dengan thinking_level", {"config": types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(thinking_level="low"), max_output_tokens=256)}),
        ("6. Konfigurasi aplikasi (JSON)", {"config": types.GenerateContentConfig(
            temperature=0.0, max_output_tokens=1024, thinking_config=types.ThinkingConfig(thinking_level="low"),
            response_mime_type="application/json", response_schema=Understanding)}),
    ]
    ok_all = True
    for label, kw in tests:
        try:
            r = client.models.generate_content(model=s.gemini_model, contents="Harga filter hidrolik HTR 855?", **kw)
            print(f"{label:32}: OK -> {(r.text or '').strip()[:80]!r}")
        except Exception as e:
            ok_all = False
            print(f"{label:32}: GAGAL -> {describe_error(e, key)}")
    try:
        names = [m.name for m in client.models.list() if "flash" in (m.name or "")]
        print("7. Model flash yang bisa dipakai:", ", ".join(n.split("/")[-1] for n in names[:10]) or "(tidak ada)")
    except Exception as e:
        print("7. Daftar model  : GAGAL ->", describe_error(e, key))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
