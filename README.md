# Asisten Suku Cadang HCM (Prototipe Demo)

Asisten tanya jawab suku cadang untuk pelanggan, dengan Streamlit sebagai tampilan sementara
(pengganti WhatsApp). Harga, stok, dan pelanggan di data adalah **rekaan**.

## Menjalankan (Windows)

```bat
cd "C:\Nitro\AI Engineer\Demo\asisten_sparepart"
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Pilih LLM lewat `LLM_PROVIDER` di `.env`:

| Nilai | Keterangan |
| --- | --- |
| `ollama` (bawaan) | LLM lokal. Data tidak keluar dari komputer, tanpa batas kuota |
| `gemini` | Isi `GEMINI_API_KEY`. Tier gratis punya batas panggilan per menit |
| `offline` | Tanpa LLM, hanya aturan. Tetap lulus 30 pertanyaan uji |

### Menyiapkan LLM lokal (Ollama)

1. Pasang Ollama untuk Windows dari ollama.com/download.
2. Unduh model (sekitar 2,5 GB): `ollama pull qwen3:4b`
3. Cek: `python scripts\cek_ollama.py`
4. Jalankan aplikasi atau eval seperti biasa.

Jika komputer lambat, coba model lebih kecil (misalnya `qwen3:1.7b`) dengan mengganti `OLLAMA_MODEL`.
Jika Ollama mati, asisten tetap menjawab memakai aturan offline. Jangan pernah commit file `.env`.

## Menguji

```bat
python -m pytest -q                 :: tes unit, keamanan, dan regresi
python scripts\run_eval.py          :: 80 pertanyaan (Pertanyaan_Uji + Pertanyaan_Uji_Lanjutan), offline
python scripts\run_eval.py --llm -v :: sama, memakai LLM sesuai LLM_PROVIDER
```

`run_eval.py` keluar dengan kode 1 jika ada yang gagal, jadi bisa dipakai sebagai gerbang rilis.

## Struktur

| File | Isi |
| --- | --- |
| `app.py` | Tampilan Streamlit: percakapan, jejak sistem, tiket, uji otomatis |
| `core/assistant.py` | Orkestrator: urutan langkah dari pesan masuk sampai jawaban |
| `core/retrieval.py` | Pencarian kode part, nama part, dan dokumen (BM25) |
| `core/security.py` | Validasi input, penyamaran data pribadi, deteksi injection, batas laju, pemeriksa jawaban |
| `core/llm.py` | Klien Ollama dan Gemini (keluaran JSON terstruktur) serta aturan offline sebagai cadangan |
| `core/data_store.py` | Memuat spreadsheet dan menolak berjalan jika data tidak valid |
| `core/audit.py` | Log audit dan tiket (format JSONL) |
| `data/` | Spreadsheet data demo |

## Prinsip desain

1. **LLM tidak pernah menjadi sumber fakta.** Gemini hanya mengklasifikasi maksud dan merapikan
   kalimat. Kode part, harga, dan stok selalu diisi dari data.
2. **Pemeriksa jawaban.** Jika teks LLM mengubah, menambah, atau menghilangkan angka/kode, memuat
   tautan baru, atau menjanjikan diskon/garansi/jadwal, teks itu dibuang dan dipakai templat.
3. **Tidak menebak.** Semua kata di pertanyaan harus cocok dengan nama part, dan unit harus sesuai.
   Kata yang tidak dikenal (misalnya "udara" atau "ban") membuat pertanyaan dialihkan ke staf.
4. **Pengaman berjalan sebelum LLM**, ditulis sebagai kode: prompt injection, permintaan data
   pelanggan lain, kondisi berbahaya, diskon/garansi, dan foto.
5. **Gagal tertutup.** Data yang rusak membuat layanan berhenti. LLM yang gagal, lambat, atau
   kehabisan kuota membuat asisten beralih ke aturan offline.
6. **Data pribadi disamarkan** (telepon, email, NIK, rekening) sebelum dicatat atau dikirim ke LLM.
   Log hanya menyimpan ID sesi yang di-hash.

## Batasan sebelum dipakai pelanggan sungguhan

Pencarian, pengaman, dan pengujian di sini dirancang untuk produksi. Infrastrukturnya belum:

- **Tier gratis Gemini**: data yang dikirim dapat dipakai Google untuk meningkatkan produknya.
  Untuk data pelanggan asli, pakai tier berbayar atau Vertex AI dengan ketentuan data yang sesuai,
  dan minta tim legal memeriksa UU PDP (transfer data ke luar negeri).
- **Kanal**: ganti Streamlit dengan webhook WhatsApp Business yang memverifikasi tanda tangan.
- **Data**: pindahkan dari spreadsheet ke database dengan alur persetujuan dan riwayat versi.
- **Akses staf**: tambahkan login untuk melihat tiket dan log.
- **Rahasia**: simpan API key di secrets manager, bukan file `.env`.
- **Pemantauan**: kirim log audit ke sistem pemantauan dan pasang peringatan biaya serta error.
- **Batas laju** saat ini per sesi di memori; di produksi simpan per nomor di Redis atau sejenisnya.
