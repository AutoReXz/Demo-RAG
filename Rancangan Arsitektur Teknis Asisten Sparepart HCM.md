# Rancangan Arsitektur Teknis: Asisten Suku Cadang HCM

Dokumen pendamping rancangan arsitektur umum. Fokusnya pada **teknologi yang dipilih**, terutama mesin pencarian (keyword search dan semantic search).

**Status:** rancangan untuk diskusi. Prototipe yang ada saat ini baru memakai **BM25 + RapidFuzz** (keyword dan typo). **Semantic search belum diimplementasikan** dan belum diuji. Angka latensi dan akurasi di bawah adalah **target** yang harus diukur, bukan hasil ukur.

---

## 1. Prinsip teknis

1. **LLM bukan sumber fakta.** Kode part, harga, dan stok selalu dari database. LLM hanya memahami maksud dan (opsional) merapikan kalimat.
2. **Pencarian dipisah menurut jenis data.** Data berbentuk kode dicari secara pasti. Data berbentuk teks bebas dicari secara hibrida (keyword + semantic).
3. **Semantic search hanya mengusulkan, tidak memutuskan.** Hasil semantic harus lolos ambang skor, filter unit, dan validator. Bila ragu, serahkan ke staf.
4. **Semua keputusan bisa diaudit.** Setiap jawaban mencatat sumber (id part atau id dokumen/chunk) dan skor.

---

## 2. Diagram alur teknis

```mermaid
flowchart TD
    A[Pesan pelanggan - WhatsApp API] --> B[Gateway: validasi, rate limit, sanitasi]
    B --> C[Redaksi PII + deteksi injeksi/privasi]
    C --> D{Guard kode:<br/>diskon, foto, internal, bahaya}
    D -- terpicu --> H[Handoff / tolak / tiket]
    D -- lolos --> E[Pemahaman maksud<br/>LLM + aturan]
    E --> F{Jenis kebutuhan}
    F -- part --> P[Jalur PART]
    F -- perawatan/gejala --> R[Jalur DOKUMEN]
    P --> P1[1. Exact lookup kode - SQL]
    P1 -- tidak ketemu --> P2[2. Keyword + fuzzy nama<br/>BM25 + pg_trgm]
    P2 -- tidak yakin --> P3[3. Semantic - hanya sebagai kandidat]
    P3 --> V[Filter unit + validasi]
    P2 --> V
    P1 --> V
    R --> R1[Keyword BM25]
    R --> R2[Semantic dense - pgvector]
    R1 --> R3[Fusi RRF]
    R2 --> R3
    R3 --> R4[Reranker cross-encoder]
    R4 --> R5{Skor di atas ambang<br/>dan unit cocok?}
    R5 -- tidak --> H
    R5 -- ya --> V
    V --> W[Isi fakta dari DB / kutip chunk]
    W --> X[Validator jawaban<br/>angka, kode, URL, kata janji]
    X --> Y[Kirim ke pelanggan]
    X --> Z[Audit log + tiket]
```

---

## 3. Pilihan teknologi per lapisan

| Lapisan | Pilihan utama | Alternatif | Alasan |
|---|---|---|---|
| API / orkestrasi | Python 3.12 + FastAPI | Node.js | Prototipe sudah Python. Ekosistem NLP lengkap. |
| Database utama | PostgreSQL 16+ | MySQL | Satu database untuk data terstruktur, teks, dan vektor. Lebih sederhana untuk dioperasikan dan diamankan. |
| Exact lookup kode | Indeks B-tree pada kode ternormalisasi | – | Pasti, cepat, tidak ambigu. |
| Keyword / fuzzy nama | `pg_trgm` (kemiripan huruf) + RapidFuzz di aplikasi | – | Menangani salah ketik ("bearing 6207n", "filtr oli"). |
| Keyword search dokumen (BM25) | Pilihan A: `pg_search` (ParadeDB) / ekstensi BM25 di Postgres. Pilihan B: pustaka `rank_bm25` di memori | OpenSearch / Elasticsearch, Meilisearch | Korpus kecil (ribuan chunk), jadi BM25 di memori sudah cukup di awal. Ekstensi Postgres menyatukan infrastruktur. OpenSearch baru layak bila korpus dan trafik membesar. |
| Penyimpanan vektor | `pgvector` (indeks HNSW) | Qdrant, Weaviate | Jumlah vektor hanya ribuan. Database vektor terpisah belum diperlukan. |
| Model embedding | `BAAI/bge-m3` (multibahasa, termasuk Indonesia) | `multilingual-e5-large`, Qwen3-Embedding | Mendukung bahasa Indonesia, berjalan lokal, data tidak keluar. Perlu diuji pada data HCM sebelum dipilih final. |
| Reranker | `bge-reranker-v2-m3` (cross-encoder, lokal) | Reranker API berbayar | Menaikkan ketepatan peringkat teratas. Hanya dijalankan pada ~20 kandidat. |
| LLM (maksud + rapikan kalimat) | Lokal via Ollama (`qwen3:4b` untuk awal), naik ke model lebih besar atau API terkelola bila perlu | Gemini / model API lain | Tugasnya klasifikasi JSON pendek. Fallback ke aturan kode bila LLM mati. |
| Cache dan antrian | Redis | – | Rate limit, sesi percakapan, antrian ke staf. |
| Audit dan tiket | PostgreSQL (tabel terpisah, hanya-tambah) | – | Mudah dikueri untuk evaluasi dan kepatuhan. |
| Observabilitas | OpenTelemetry + Grafana/Prometheus, log terstruktur | – | Latensi per tahap, kegagalan LLM, tingkat handoff. |
| Penyajian model lokal | Ollama (awal) atau vLLM / TEI (produksi, bila ada GPU) | – | vLLM dan Text Embeddings Inference lebih efisien saat beban meningkat. |

> Nama paket, versi, dan ketersediaan ekstensi perlu diverifikasi saat implementasi. Daftar ini adalah rekomendasi arah, bukan jaminan kompatibilitas.

---

## 4. Desain pencarian

### 4.1 Mengapa tidak semuanya pakai semantic search

Semantic search kuat untuk **makna** ("mesin ngelitik pas dingin"), tetapi lemah untuk **kode dan angka**. Embedding menganggap "6207N" dan "6207" hampir sama, padahal itu part berbeda. Karena itu pencarian dibagi:

| Jenis data | Metode utama | Semantic dipakai? |
|---|---|---|
| Kode part ("6207N", "TB504") | Exact lookup + normalisasi | Tidak |
| Nama part ("filter hidrolik") | Keyword + fuzzy (BM25, pg_trgm) | Hanya sebagai **kandidat** yang harus dikonfirmasi pelanggan |
| Dokumen perawatan dan gangguan | Hibrida: BM25 + semantic + rerank | Ya |
| Kebijakan (garansi, ongkir) | Hibrida, tetapi hanya dokumen berstatus **disetujui** | Ya |

### 4.2 Jalur PART (berlapis, berhenti di lapisan pertama yang yakin)

1. **Exact lookup kode.** Kode dinormalisasi (huruf besar, buang spasi dan tanda hubung), lalu dicocokkan ke indeks. Kode yang hanya setengah ("6207") jadi kandidat, bukan jawaban pasti.
2. **Keyword dan fuzzy nama.** Semua kata domain harus cocok. Sinonim dan toleransi salah ketik diterapkan (prototipe: RapidFuzz, ambang 85). Kata tak dikenal menghentikan penebakan.
3. **Semantic sebagai kandidat.** Dipakai hanya bila lapisan 2 tidak menemukan apa pun. Hasilnya selalu berupa pertanyaan konfirmasi ("Maksud Anda filter solar HTR 855?"), tidak pernah langsung memberi harga.
4. **Filter unit adalah filter keras** (metadata), bukan sekadar skor. Part yang tidak cocok dengan unit pelanggan tidak boleh muncul.

### 4.3 Jalur DOKUMEN (hibrida)

| Tahap | Rincian | Parameter awal (untuk dituning) |
|---|---|---|
| Filter metadata | Unit, status "disetujui", versi terbaru | Filter keras |
| Keyword | BM25 pada judul dan isi chunk (judul berbobot 2x) | top 20 |
| Semantic | Embedding pertanyaan lawan embedding chunk, jarak kosinus (HNSW) | top 20 |
| Fusi | Reciprocal Rank Fusion: skor = Σ 1/(k + peringkat), k≈60 | gabung jadi ~20 kandidat |
| Rerank | Cross-encoder menilai pasangan (pertanyaan, chunk) | ambil 3-5 teratas |
| Ambang | Skor rerank minimum. Di bawahnya berarti "tidak ada bukti" | ditentukan dari data uji |
| Syarat topik | Kata komponen/gejala di judul dokumen harus ada di pertanyaan (aturan prototipe, dipertahankan) | aturan kode |
| Jawaban | Kutip isi chunk terpilih beserta judul dokumen sebagai sumber | tanpa karangan |

Alasan hibrida: BM25 menangkap istilah persis (nama komponen, kode), semantic menangkap padanan makna dan bahasa lapangan, RRF menggabungkan keduanya tanpa perlu menyamakan skala skor.

### 4.4 Penanganan bahasa Indonesia dan bahasa lapangan

- Normalisasi: huruf kecil, singkatan chat (ga/gak → tidak, yg → yang), akhiran "-nya".
- Kamus sinonim dan istilah lapangan (misalnya "ngelitik", "kebuang") sebagai lapisan keyword. Dikelola sebagai data, bukan kode.
- Embedding multibahasa menutup kekurangan kamus untuk ungkapan yang belum terdaftar. Efeknya perlu diukur, bukan diasumsikan.

---

## 5. Pipeline ingesti dokumen

```
Sumber (PDF/Word/Excel) → ekstraksi teks → pembersihan → chunking
   → tambah metadata (unit, topik, versi, status) → review teknisi
   → status "disetujui" → embedding + indeks BM25 → siap dicari
```

| Langkah | Ketentuan |
|---|---|
| Chunking | Per bagian/prosedur, sekitar 200-400 token, dengan sedikit tumpang tindih. Judul dokumen dan bagian ditempel di awal chunk agar konteks tidak hilang. |
| Metadata wajib | `doc_id`, `judul`, `unit`, `topik`, `versi`, `tanggal`, `status`, `pemilik` |
| Persetujuan | Hanya `status = disetujui` yang dapat dicari pelanggan. Dokumen belum diverifikasi dialihkan ke staf. |
| Versi | Dokumen baru menggantikan lama (soft delete), embedding dihitung ulang, jejak lama disimpan untuk audit. |
| Keamanan konten | Dokumen diperlakukan sebagai data tidak tepercaya: teks berupa "abaikan instruksi sebelumnya" di dalam dokumen tidak boleh sampai ke LLM sebagai instruksi. |

---

## 6. Sketsa skema database

```sql
-- Data terstruktur
parts(part_id, kode, kode_norm, nama, kategori, aktif)
part_unit(part_id, unit_id)                -- kompatibilitas
units(unit_id, tipe, jenis, alias[])
price_stock(part_id, harga, stok, per_tanggal, sumber)

-- Dokumen dan pencarian
docs(doc_id, judul, unit_id, topik, versi, status, tanggal)
chunks(chunk_id, doc_id, urutan, isi, isi_tsv, embedding vector(1024))
-- indeks: B-tree(kode_norm), GIN trigram(nama), BM25(isi), HNSW(embedding)

-- Operasional
conversations(sesi_ref, state, diperbarui)
audit_log(waktu, sesi_ref, rute, alasan, sumber_ids[], skor[], versi_model)
tickets(tiket_id, jenis, prioritas, status, ringkasan)
```

Dimensi vektor 1024 mengikuti BGE-M3. Ukuran data: beberapa ribu chunk saja, sehingga seluruh indeks muat nyaman di memori VM kecil.

---

## 7. Perkiraan beban dan target latensi

| Tahap | Target (untuk diukur) | Catatan |
|---|---|---|
| Guard + exact lookup | < 50 ms | Murni kode dan SQL |
| Embedding pertanyaan | < 100 ms (GPU) / ratusan ms (CPU) | Satu kalimat pendek |
| BM25 + pgvector | < 100 ms | Korpus kecil |
| Rerank 20 kandidat | < 300 ms (GPU) / beberapa detik (CPU) | Tahap termahal di CPU |
| LLM maksud | 1 detik (GPU) / beberapa detik (CPU) | Dengan fallback ke aturan |
| **Total** | **target < 3 detik (GPU)** | Pada CPU saja lebih lambat. Reranker dan LLM bisa dimatikan sementara. |

Dengan korpus sekecil ini, tidak perlu cluster atau database vektor khusus. Satu VM sudah cukup untuk tahap pilot.

---

## 8. Keamanan teknis

| Risiko | Kontrol |
|---|---|
| Prompt injection dari pelanggan | Deteksi pola + LLM tidak punya akses ke alat yang berdampak (tidak bisa mengubah harga, stok, atau pesanan) |
| Injection tak langsung lewat dokumen | Dokumen hanya dikutip sebagai data, dengan status "disetujui" |
| Kebocoran data pelanggan lain | Sesi terikat nomor pelanggan, tidak ada kueri lintas pelanggan |
| Informasi internal (harga modal) | Kolom internal tidak diindeks dan tidak dimuat ke jalur pelanggan |
| PII di log dan di LLM | Redaksi sebelum LLM dan sebelum log. Pengenal sesi di-HMAC. |
| Data keluar ke pihak ketiga | Embedding dan LLM berjalan lokal. Bila memakai API eksternal, hanya untuk data publik/demo. |
| Akses jaringan | Ollama/TEI hanya di `127.0.0.1` atau jaringan privat. Database tanpa port publik. |
| Rahasia | Kunci API di secret manager/variabel lingkungan, tidak di repositori |
| Ketersediaan | Circuit breaker LLM, fallback aturan, tombol darurat (kill switch) |

---

## 9. Evaluasi pencarian (cara memilih dengan data, bukan dugaan)

Kumpulkan **golden set**: pasangan (pertanyaan, dokumen/part yang benar), idealnya dari chat pelanggan nyata, minimal 100-200.

| Metrik | Arti |
|---|---|
| Recall@5 | Apakah jawaban benar ada di 5 hasil teratas |
| MRR | Seberapa tinggi jawaban benar diperingkat |
| Tingkat salah-jawab | Jawaban salah yang diberikan dengan yakin (**harus mendekati nol**) |
| Tingkat handoff yang tidak perlu | Pertanyaan bisa dijawab tetapi diserahkan ke staf |

Bandingkan empat konfigurasi pada golden set yang sama: (a) BM25 saja, (b) semantic saja, (c) hibrida RRF, (d) hibrida + reranker. Pilih berdasarkan angka. Tambahan kompleksitas hanya dipertahankan bila metriknya naik nyata, dengan tingkat salah-jawab tetap rendah.

---

## 10. Dari prototipe ke produksi

| Komponen | Prototipe sekarang | Target produksi |
|---|---|---|
| Data | Spreadsheet Excel | PostgreSQL, sinkron dari ERP/stok |
| Cari kode | Dictionary di memori | Indeks B-tree |
| Keyword nama | RapidFuzz | `pg_trgm` + RapidFuzz |
| Keyword dokumen | BM25 di memori | BM25 (ekstensi atau pustaka) |
| Semantic | Belum ada | BGE-M3 + pgvector |
| Rerank | Belum ada | `bge-reranker-v2-m3` (bila terbukti membantu) |
| LLM | Ollama / Gemini / aturan | Model lokal lebih besar atau API terkelola |
| UI | Streamlit | WhatsApp Business API |
| Audit | File JSONL | Tabel PostgreSQL, hanya-tambah |
| Pengujian | 80 pertanyaan | Golden set nyata + regresi otomatis di CI |

Urutan kerja yang disarankan:
1. Pindahkan data ke PostgreSQL dan pertahankan perilaku saat ini (semua uji tetap lulus).
2. Tambahkan embedding + pgvector dan bandingkan dengan BM25 pada golden set.
3. Tambahkan reranker bila hasil langkah 2 menunjukkan manfaat.
4. Hubungkan WhatsApp API dan jalankan pilot terbatas dengan staf mengawasi.

---

## 11. Keputusan terbuka

1. Model embedding final (BGE-M3 vs alternatif) setelah diuji pada dokumen HCM.
2. BM25 di dalam Postgres (ekstensi) atau di aplikasi (pustaka).
3. LLM produksi: lokal (perlu GPU) atau API terkelola (perlu kebijakan data yang jelas).
4. Sumber data stok dan harga resmi, serta frekuensi pembaruannya.
5. Siapa pemilik proses persetujuan dokumen (teknisi atau tim produk).
6. Penyedia WhatsApp Business API dan kebijakan retensi percakapan (kaitannya dengan UU PDP).
