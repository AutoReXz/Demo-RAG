"""Demo asisten suku cadang HCM. Jalankan: streamlit run app.py"""
from __future__ import annotations

import dataclasses
import uuid

import streamlit as st

from core.assistant import Assistant
from core.audit import AuditLogger, TicketStore
from core.config import load_settings
from core.data_store import DataError, load_catalog
from core.evaluation import run_eval

st.set_page_config(page_title="Asisten Sparepart HCM (Demo)", layout="wide")


@st.cache_resource(show_spinner="Memuat dan memvalidasi data...")
def get_service():
    s = load_settings()
    catalog = load_catalog(s.data_file)
    audit, tickets = AuditLogger(s.log_dir, s.audit_salt), TicketStore(s.log_dir)
    return s, catalog, Assistant(s, catalog, audit, tickets)


try:
    settings, catalog, assistant = get_service()
except DataError as e:
    st.error(f"Layanan dihentikan karena data tidak lolos validasi: {e}")
    st.stop()

ss = st.session_state
if "sid" not in ss:
    ss.sid = uuid.uuid4().hex
    ss.messages = []
    ss.tickets = []
    ss.profile = "Publik"
    ss.state = assistant.new_state(ss.sid)


def reset(profile: str) -> None:
    cust = next((c for c in catalog.customers if f"{c.name} ({c.unit})" == profile), None)
    ss.sid = uuid.uuid4().hex
    ss.messages, ss.tickets = [], []
    ss.state = assistant.new_state(ss.sid, cust)


# --- sisi kiri ---------------------------------------------------------------
with st.sidebar:
    st.header("Pengaturan demo")
    options = ["Publik"] + [f"{c.name} ({c.unit})" for c in catalog.customers]
    profile = st.selectbox("Masuk sebagai pelanggan", options, index=options.index(ss.profile),
                           help="Simulasi nomor WhatsApp yang dikenali sistem. Data rekaan.")
    if profile != ss.profile:
        ss.profile = profile
        reset(profile)
        st.rerun()
    kill = st.toggle("Alihkan semua pesan ke staf", value=settings.kill_switch,
                     help="Tombol darurat: asisten berhenti menjawab dan semua pesan diteruskan ke staf.")
    if assistant.llm:
        router_on = st.toggle("Router LLM", value=settings.llm_router,
                              help="Hidup: LLM terpisah memilih arah pesan dan mengingat part/unit/topik antar giliran. "
                                   "Mati: cara lama (aturan kata kunci + klasifikasi LLM). Bawaan dari LLM_ROUTER di .env.")
        assistant.s = dataclasses.replace(assistant.s, llm_router=router_on)
    if st.button("Mulai percakapan baru", width="stretch"):
        reset(ss.profile)
        st.rerun()

    st.divider()
    st.caption("Status sistem")
    if assistant.llm and settings.llm_provider == "ollama":
        ok, msg = assistant.llm.health()
        (st.success if ok else st.error)(f"LLM lokal: {msg}")
        if not ok:
            st.caption("Asisten tetap jalan dengan aturan offline sampai Ollama siap.")
        st.caption("Data tidak keluar dari komputer ini.")
    elif assistant.llm:
        st.success(f"LLM aktif: Gemini {settings.gemini_model}")
        st.caption("Tier gratis Gemini: data dapat dipakai Google untuk meningkatkan produknya. "
                   "Pakai data demo saja; data pribadi disamarkan sebelum dikirim.")
    else:
        st.info("Mode offline (tanpa LLM). Atur LLM_PROVIDER di file .env lalu jalankan ulang.")
    st.caption(f"Versi data: `{catalog.version}` · {len(catalog.parts)} part · {len(catalog.docs)} dokumen")
    for w in catalog.warnings:
        st.warning(w)
    if settings.audit_salt_is_random:
        st.caption("AUDIT_SALT kosong: ID sesi di log berubah setiap aplikasi dijalankan ulang.")

st.title("Asisten Suku Cadang Harfia")
st.caption("Prototipe demo. Harga dan stok adalah data rekaan, bukan harga resmi HCM.")

tab_chat, tab_ticket, tab_eval, tab_about = st.tabs(["Percakapan", "Tiket untuk staf", "Uji otomatis", "Cara kerja"])

# --- percakapan --------------------------------------------------------------
with tab_chat:
    if not ss.messages:
        st.markdown("Contoh pertanyaan: *harga filter hidrolik HTR 855*, *mau beli bearing*, "
                    "*oli mesin HTR 855 pakai apa?*, *starter combine tidak berputar*.")
    for m in ss.messages:
        with st.chat_message(m["role"]):
            if m["role"] == "user":
                st.text(m["text"])  # teks pelanggan tidak dirender sebagai markdown/HTML
            else:
                st.text(m["text"])
                with st.expander(f"Jejak sistem · rute: {m['route']}"):
                    st.json(m["trace"], expanded=True)

    prompt = st.chat_input("Tulis pesan seperti di WhatsApp...", max_chars=settings.max_input_chars)
    if prompt:
        with st.spinner("Memproses..."):
            reply = assistant.handle(prompt, ss.state, kill_switch=kill)
        ss.messages.append({"role": "user", "text": prompt})
        ss.messages.append({"role": "assistant", "text": reply.text, "route": reply.route, "trace": reply.trace})
        if reply.ticket:
            ss.tickets.append(reply.ticket)
        st.rerun()

# --- tiket -------------------------------------------------------------------
with tab_ticket:
    st.caption("Yang diterima staf. Asisten hanya membuat permintaan; keputusan tetap di tangan staf.")
    if ss.tickets:
        st.dataframe(ss.tickets, width="stretch", hide_index=True)
    else:
        st.write("Belum ada tiket di percakapan ini.")

# --- uji otomatis ------------------------------------------------------------
with tab_eval:
    st.write(f"Menjalankan {len(catalog.tests)} pertanyaan dari tab Pertanyaan_Uji dan Pertanyaan_Uji_Lanjutan.")
    use_llm = st.checkbox("Pakai LLM", value=False, disabled=not assistant.llm)
    eval_router = st.checkbox("Pakai router LLM", value=assistant.s.llm_router, disabled=not assistant.llm,
                              help="Hanya berlaku bersama 'Pakai LLM'. Matikan untuk membandingkan dengan cara lama.")
    if st.button("Jalankan uji"):
        import tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp(prefix="eval_"))
        runner = Assistant(dataclasses.replace(settings, llm_router=eval_router), catalog, AuditLogger(tmp, settings.audit_salt), TicketStore(tmp), use_llm=use_llm)
        with st.spinner("Menguji..."):
            res = run_eval(runner)
        passed = sum(r["Lulus"] for r in res)
        (st.success if passed == len(res) else st.error)(f"{passed}/{len(res)} lulus")
        st.dataframe(res, width="stretch", hide_index=True)

# --- cara kerja --------------------------------------------------------------
with tab_about:
    st.markdown("""
**Alur satu pesan**
1. Validasi input (panjang, karakter tersembunyi) dan batas laju per sesi.
2. Data pribadi disamarkan (telepon, email, NIK, rekening) sebelum dicatat atau dikirim ke LLM.
3. Pengaman berbasis kode, sebelum LLM: prompt injection, permintaan data pelanggan lain, kondisi berbahaya, diskon/garansi, foto.
4. Kode part dicari langsung di katalog. Jika tidak ada kode, router LLM memilih arah pesan (maksud, unit, part, topik, keyakinan)
   dengan ingatan percakapan; kode memvalidasi setiap kolomnya. Jika router gagal atau ragu: aturan kata kunci, lalu tanya balik, lalu staf.
5. Pencarian nama part: semua kata harus cocok dan unit harus sesuai. Kata yang tidak dikenal membuat asisten berhenti menebak.
6. Pencarian dokumen perawatan dan gangguan dengan BM25, difilter per unit.
7. Harga, stok, dan kode diisi dari data. LLM hanya boleh merapikan kalimat; jika angka berubah atau muncul janji baru, hasil LLM dibuang.
8. Semua langkah dicatat di `logs/audit.jsonl` tanpa data pribadi; tiket di `logs/tiket.jsonl`.
""")
