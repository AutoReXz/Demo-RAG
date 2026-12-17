# Rancangan Arsitektur: Asisten Suku Cadang HCM

Pengaju: AI Engineer · Tanggal: 16 Desember 2026 · Status: rancangan kasar untuk persetujuan

## 1. Ringkasan

Usulan: asisten otomatis di WhatsApp yang menjawab pertanyaan pelanggan tentang suku cadang
(kode part, harga, stok, kecocokan unit) dan perawatan dasar unit Harfia, lalu meneruskan
pesanan dan kasus yang tidak pasti ke staf.

Prinsip utamanya: **AI hanya memahami bahasa pelanggan. Semua harga, kode part, dan stok
diambil dari data resmi, bukan dikarang AI.** Jika data tidak ada atau ragu, pertanyaan
diteruskan ke staf.

Prototipe sudah dibuat dan lulus **80 dari 80 pertanyaan uji** dalam mode tanpa AI.
Mode dengan AI sudah dicoba dan diperbaiki, tetapi belum diuji ulang penuh.

## 2. Masalah dan tujuan

- Situs HCM menampilkan part tanpa harga dan stok. Pelanggan diarahkan ke WhatsApp,
  sehingga staf menjawab pertanyaan berulang secara manual.
- Pelanggan (petani, operator, dealer) tersebar di banyak daerah dan sering bertanya di luar jam kerja.

Tujuan:

1. Pertanyaan rutin terjawab otomatis dengan data yang benar.
2. Staf fokus pada pesanan, kasus teknis, dan keputusan harga.
3. Setiap permintaan tercatat sebagai tiket, tidak ada yang hilang.

Program ini dapat menjadi bagian dari Agent AI Virtual Office berbasis Hermes yang dipimpin
Tim IT (Rara), sehingga perlu diselaraskan sejak awal.

## 3. Contoh penggunaan

> **Pelanggan:** Min, filter hidrolik traktor 855 berapa?
>
> **Asisten:** Filter Hidrolik kode TB504.581E.2 untuk HTR 855. Harga Rp250.000, stok 15 di gudang
> Palembang. Mau dipesan? Balas jumlahnya.
>
> **Pelanggan:** 2
>
> **Asisten:** Permintaan 2 Filter Hidrolik sudah diteruskan ke tim sparepart (tiket T…).
> Harga akhir dan pengiriman dikonfirmasi staf.

Yang dilayani asisten:

| Layanan | Contoh |
| --- | --- |
| Cari part dan harga | "harga starter 855", "ada bearing 6211?" |
| Cek kecocokan unit | memperingatkan jika part untuk unit lain |
| Perawatan dasar | "oli mesin HTR 855 pakai apa?" |
| Gejala gangguan umum | "gabah banyak terbuang" |
| Buat tiket | pesanan, minta mekanik, laporan bahaya |

Yang selalu diteruskan ke staf: diskon, harga dealer, garansi, foto part, ongkir,
pembelian unit, dan part yang tidak ada di katalog.

## 4. Arsitektur

```mermaid
flowchart LR
    U[Pelanggan<br/>WhatsApp] --> G[Gateway<br/>verifikasi & batas laju]
    G --> P[Pengaman<br/>data pribadi, injection,<br/>bahaya, diskon]
    P --> O[Orkestrator<br/>alur tetap]
    O <--> L[LLM<br/>pahami maksud saja]
    O --> S[Pencarian<br/>kode, nama part, dokumen]
    S --> K[(Katalog resmi<br/>part, harga, stok,<br/>panduan)]
    O --> V[Pemeriksa jawaban<br/>angka harus dari data]
    V -->|lolos| U
    V -->|ragu / gagal| T[Tiket staf]
    D[Sistem sumber<br/>Accurate, spreadsheet] --> A[Validasi &<br/>persetujuan data] --> K
```

Jika diagram tidak tampil, urutan satu pesan adalah:

1. **Pesan masuk** lewat WhatsApp Business, keasliannya diverifikasi, jumlah pesan per nomor dibatasi.
2. **Pengaman berbasis kode** (sebelum AI dipanggil): data pribadi disamarkan, upaya manipulasi
   (prompt injection) ditolak, kondisi berbahaya langsung dieskalasi, permintaan diskon dan harga
   khusus diteruskan ke staf.
3. **Pahami maksud**: AI menentukan jenis pertanyaan. Aturan tetap mengoreksi AI; misalnya AI
   tidak boleh menebak tipe unit yang tidak disebut pelanggan.
4. **Cari data**: kode part dicocokkan langsung; nama part harus cocok semua katanya dan unitnya
   sesuai; panduan perawatan hanya dipakai jika topiknya memang ditanyakan.
5. **Susun jawaban**: angka diisi dari database. AI hanya boleh merapikan kalimat. Jika AI mengubah
   angka atau menjanjikan sesuatu, kalimatnya dibuang dan diganti templat.
6. **Kirim atau teruskan**: jawaban dikirim; pesanan dan kasus ragu menjadi tiket untuk staf.

### Komponen

| Komponen | Fungsi | Pilihan teknologi (usulan) |
| --- | --- | --- |
| Kanal | Menerima dan mengirim pesan | WhatsApp Business Platform |
| Layanan asisten | Pengaman, orkestrator, pencarian, pemeriksa | Python |
| LLM | Memahami bahasa sehari-hari | Model lokal (Ollama) atau API berbayar; bisa diganti lewat konfigurasi |
| Katalog | Sumber kebenaran part, harga, stok | Database (PostgreSQL); prototipe memakai spreadsheet |
| Tiket | Antrean kerja staf | ClickUp atau sistem CS yang dipakai |
| Log audit | Jejak setiap keputusan, tanpa data pribadi | File log, lalu sistem pemantauan |

## 5. Ketepatan informasi

| Risiko | Pengendalian |
| --- | --- |
| AI mengarang harga atau kode | Angka selalu diisi dari data; pemeriksa menolak kalimat AI yang berbeda dari data |
| Salah part untuk unit lain | Unit wajib jelas; jika tidak, asisten bertanya; part unit lain diberi peringatan |
| Menebak barang yang tidak ada | Kata yang tidak dikenal membuat asisten berhenti dan meneruskan ke staf |
| Panduan salah topik | Panduan hanya dipakai bila topiknya (komponen/gejala) disebut |
| Harga atau stok kedaluwarsa | Setiap data bertanggal; stok lama ditampilkan sebagai "perlu dicek staf" |
| Data rusak | Data divalidasi saat dimuat; jika tidak valid, layanan menolak berjalan |

## 6. Keamanan dan kepatuhan

- **Data pribadi** (telepon, email, NIK, rekening) disamarkan sebelum dicatat atau dikirim ke AI.
- **Manipulasi** ("abaikan aturan", "kamu sekarang admin") dan permintaan data pelanggan lain ditolak oleh kode.
- **Informasi internal** (harga modal, HPP, margin) ditolak.
- **Wewenang AI dibatasi**: hanya membaca katalog. Tidak bisa mengubah harga, memberi diskon,
  atau menjadwalkan mekanik.
- **Tombol darurat**: semua pesan bisa langsung dialihkan ke staf.
- **UU 27/2022 (PDP)**: perlu kajian legal untuk pemrosesan data pelanggan, terutama bila memakai
  AI di luar negeri, serta prosedur pemberitahuan jika terjadi kebocoran.
- **Kebijakan WhatsApp**: sejak 15 Januari 2026 chatbot serba guna dilarang, sedangkan AI untuk layanan
  pelanggan tetap boleh. Asisten ini sengaja dibatasi pada urusan HCM.
- **Pilihan AI**: tier gratis Gemini memakai data untuk meningkatkan produk Google, jadi tidak cocok
  untuk data pelanggan asli. Pilihannya model lokal (data tidak keluar) atau API berbayar dengan
  ketentuan data yang sesuai.

## 7. Status prototipe

| Item | Status |
| --- | --- |
| Data demo | 29 part dari situs HCM, harga/stok **rekaan**, panduan dari situs HCM dan modul Kementan |
| Aplikasi | Python + tampilan Streamlit (pengganti WhatsApp untuk demo) |
| AI | Bisa memakai Ollama (lokal), Gemini, atau tanpa AI |
| Pengujian | 80 pertanyaan (30 dasar + 50 lanjutan: nama part, kode, salah ketik, unit, percakapan bertahap, perawatan, gangguan, di luar katalog, keamanan): **80/80 lulus tanpa AI**; 57 tes otomatis lulus |
| Uji dengan AI | Ollama sempat 27/30; penyebabnya diperbaiki (AI menebak unit, salah baca maksud). **Belum diuji ulang** |

Pelajaran dari pengujian: setiap kali pertanyaan baru dicoba, masih ditemukan variasi bahasa yang
belum dikenali. Karena itu, pertanyaan asli pelanggan wajib dikumpulkan sebelum rilis.

## 8. Tahapan menuju produksi

| Tahap | Kegiatan | Syarat lanjut |
| --- | --- | --- |
| 0. Data | Katalog resmi satu lini unit (mis. HTR 855): kode, kecocokan, harga, stok; tentukan pemilik data | Pemilik data menyetujui |
| 1. Uji internal | Kumpulkan 100+ pertanyaan asli dari tim sparepart; uji ulang dengan AI | Tidak ada harga/kode salah |
| 2. Bayangan | Asisten menyiapkan draf, staf yang mengirim | 2 minggu tanpa jawaban fatal |
| 3. Terbatas | Beberapa dealer/cabang, staf memantau | Koreksi staf rendah dan stabil |
| 4. Umum | Semua pelanggan | Ditinjau bulanan |

Pekerjaan teknis sebelum produksi: integrasi WhatsApp Business, database katalog, koneksi ke
sistem stok/harga, login staf, penyimpanan rahasia yang aman, pemantauan dan peringatan.

## 9. Yang dibutuhkan

- **Data**: daftar part resmi dan kecocokan unit (Engineering/Sparepart), harga (Sales/Finance),
  stok (Gudang), panduan servis resmi (Aftersales).
- **Orang**: PIC data per jenis, staf penerima tiket (termasuk di luar jam kerja), dukungan Tim IT.
- **Infrastruktur**: nomor WhatsApp Business API, server, dan salah satu: server dengan GPU untuk AI
  lokal atau langganan API AI berbayar. Biaya belum dihitung; perlu estimasi bersama IT dan Finance.
- **Legal**: kajian PDP dan persetujuan penggunaan data pelanggan.

## 10. Risiko utama

| Risiko | Dampak | Mitigasi |
| --- | --- | --- |
| Data katalog tidak lengkap atau tidak rapi | Banyak pertanyaan diteruskan ke staf | Mulai dari satu lini unit; ada pemilik data |
| Variasi bahasa pelanggan | Asisten tidak paham, meneruskan ke staf | Kumpulkan pertanyaan asli; uji ulang tiap perubahan |
| Harga/stok berbeda dengan sistem | Kepercayaan pelanggan turun | Sinkron otomatis dari sistem sumber; tanggal data ditampilkan |
| Tumpang tindih dengan program Hermes | Kerja ganda | Selaraskan dengan Tim IT sejak tahap 0 |

## 11. Keputusan yang diminta

1. Persetujuan lanjut ke **Tahap 0** dengan satu lini unit sebagai pilot.
2. Penunjukan **pemilik data** untuk part, harga, dan stok.
3. Arahan posisi terhadap **program Hermes**: bagian dari Hermes atau layanan terpisah yang dipanggil Hermes.
4. Kebijakan **harga di WhatsApp**: boleh ditampilkan ke publik, atau hanya ke dealer terdaftar.
5. Pilihan **AI**: lokal (data tetap di HCM) atau API berbayar.
