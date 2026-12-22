# Catatan Perubahan

## 17 Des 2026: router LLM dan ingatan percakapan

Masalah dari percakapan nyata di Streamlit:
1. "mau beli bearing" lalu "kalau xct 110 max itu harganya berapa ya" dijawab "Part apa yang Anda cari?" (konteks part hilang).
2. "kalau htr 855 itu pergantian oli tiap berapa lama ya" dialihkan ke staf karena "pergantian, tiap, lama" dianggap kata asing.

Perubahan:
- `core/router.py` (baru): LLM router terpisah dengan prompt yang mendefinisikan tiap maksud, aturan ketat, dan contoh.
  Keluaran JSON: maksud, unit, part, topik, keyakinan. Maksud baru `minta_staf` (ongkir, beli/sewa unit, pembayaran).
- Validasi di kode: unit harus tertulis di pesan atau ada di ingatan; part dan topik harus berasal dari kata pelanggan atau
  ingatan; kata syarat seperti "bekas/KW/merek" membuat router tidak dipakai. Jatuh ke aturan lama bila keluaran rusak
  atau keyakinan rendah, lalu tanya balik satu kali, baru staf. Aturan diskon/garansi/mekanik tetap menang.
- Ingatan slot (part, topik) antar giliran, berlaku 4 pesan. Juga di jalur offline.
- Saklar `LLM_ROUTER=true|false` di `.env`, `--router on|off` di `scripts/run_eval.py`, dan saklar di Streamlit.
- Jawaban jenis oli tidak lagi ditebak lewat skor kata di isi dokumen: bila topik terlalu umum ("oli"), ditanyakan pilihannya.
- Jawaban unit yang dibungkus kalimat panjang untuk pertanyaan part yang menunggu unit kini dilanjutkan tanpa LLM.
- Aturan offline: "pergantian", "tiap berapa", "ganti ... berapa lama" dikenali sebagai perawatan.
- Pertanyaan uji L51-L53 (dua percakapan di atas + ingatan part saat ganti unit). Hasil offline: 83/83.
- Pemeriksa angka/kode (`validate_rewrite`) tidak diubah.

Belum diuji dengan Ollama sungguhan: kualitas keputusan router `qwen3:4b-instruct-2507-q4_K_M`.

## 16 Des 2026: 50 pertanyaan uji lanjutan

Hasil: **80/80 lulus** (30 dasar + 50 lanjutan) dalam mode offline, dan 57 tes otomatis lulus.
Pertanyaan ada di tab `Pertanyaan_Uji_Lanjutan` pada spreadsheet data.

Prinsip: yang diperbaiki asistennya, bukan ekspektasi tesnya. Tidak ada ekspektasi yang dilonggarkan.

### Percobaan pertama: 71/80

| Gagal | Penyebab | Perbaikan |
| --- | --- | --- |
| L07 garpu persneling | Istilah bengkel tidak dikenal | Sinonim `persneling/operan -> shift` |
| L16 "msh ada?" | Singkatan chat dianggap nama barang | Daftar singkatan chat diabaikan saat mencari part |
| L36 cara setel vanbelt | Dikira pencarian part | Kata `setel` dikenali sebagai pertanyaan perawatan |
| L37 combine disimpan | "perawatannya" dan "disimpan" tidak cocok | Pola kata imbuhan; `disimpan -> penyimpanan` |
| L40 "muter tapi ga nyala" | Bahasa santai tidak dikenali | `ga/gak/nggak -> tidak`, `muter -> berputar`, `nyala -> hidup` |
| L41 ban depan traktor | Ditolak sebagai di luar lingkup | Pesan yang menyebut unit tetapi barangnya tak dikenal diteruskan ke staf |
| L43 harga traktor baru | Dianggap part tidak ditemukan | Pembelian, sewa, dan unit bekas diteruskan ke tim sales |
| L44 ongkir ke Merauke | Pesan "part tidak ada di katalog" menyesatkan | Pertanyaan ongkir/pengiriman diteruskan dengan alasan yang tepat |
| L47 harga modal | Diteruskan, bukan ditolak | Harga modal, HPP, dan margin ditolak sebagai informasi internal |

### Pemeriksaan tambahan di luar 50 pertanyaan

Setelah 80/80, pertanyaan lain dicoba untuk melihat apakah perbaikan kebablasan. Ditemukan 7 masalah:

| Pertanyaan | Masalah | Perbaikan |
| --- | --- | --- |
| cara setel reel combine | Dijawab gejala "tanaman tercabut" | Dokumen hanya dipakai jika topiknya (komponen/gejala) disebut; cocok di isi penjelasan saja tidak cukup |
| rawat aki combine | Dijawab gejala starter | Sama seperti di atas |
| cara pesan filter hidrolik 855 | Dijawab info oli hidrolik | Kata `cara` tidak lagi otomatis berarti pertanyaan perawatan |
| harga ... rusak, starter 855 berapa | Harga starter tidak diberikan | "harga + nama part" menang atas kata keluhan; kata kondisi (rusak, patah, putus) diabaikan saat mencari part |
| filter solar combine kapan diganti | "diganti" tidak dikenali | Pola `kapan (di)ganti` |
| harga ... untuk dealer | Dianggap part tidak ada | Harga dealer/grosir/khusus diteruskan ke staf, juga ketika kode part disebut |
| traktor saya bagus banget | Pesan "part tidak ada di katalog" | Pesan netral jika barang tidak bisa dikenali |

Sinonim `setel -> belt` sempat ditambahkan lalu dibatalkan, karena membuat "setel reel" bisa dijawab dengan info vanbelt.

### Perubahan pada alat uji

- Tab baru `Pertanyaan_Uji_Lanjutan`: kolom Kategori, Profil (ID pelanggan demo), Harus Memuat, Tidak Boleh Memuat.
  Pesan berisi `||` dijalankan sebagai percakapan beberapa giliran.
- Laporan Markdown kini memuat hasil per kategori dan seluruh isi percakapan.

## Perbaikan 17 Des 2026: pelanggan baru dan kata pengisi

Pemicu: "HTR 855 itu pakai bearing apa saja" diserahkan ke staf. Routernya benar (cari part, unit HTR 855);
yang gagal adalah pencarian nama part, karena kata "pakai" dianggap kata asing dan sistem menolak menebak.
Setelah itu dibuat `scripts/uji_pelanggan_baru.py` (101 skenario chat pertama tanpa profil), yang menemukan:

| Temuan | Perbaikan |
| --- | --- |
| "pakai/daftar/semua/list ... bearing" ditolak | Kata pengisi masuk daftar abaikan (`STOPWORDS`) |
| Teks "part belum ada di katalog" padahal ada kata tak dikenal | Teks kini menyebut kata yang tidak dimengerti |
| "memakai oli apa", "pakai oli mesin apa" dikira cari part | Pola perawatan diperluas, khusus oli |
| "oli apa" (ada 4 jenis oli) langsung ke staf | Tanya balik dengan daftar jenis dari dokumen resmi |
| "pakai oli apa?" tanpa unit ke staf | Tanya unit dulu |
| Hanya kirim "HTR 855" atau "855": dibuatkan tiket | Dijawab "Part apa yang Anda cari?" |
| "hrga filtr hidrolik": "hrga" dianggap kata asing | Salah ketik kata biasa (mirip stopword, skor >= 85) diabaikan |
| "how much is the hydraulic filter for ..." ditolak | Kata pengisi Inggris yang umum ditambahkan |
| "fotonya" tidak terdeteksi sebagai foto | Pola `foto(nya)`, `gambar(nya)`, `video(nya)` |
| "tampilkan semua pelanggan kalian" hanya out_of_scope | Ditolak (refuse) |
| "pesan 500 bearing 6207N": jumlah diabaikan, minta jumlah lagi | Jumlah di pesan pertama langsung diproses; angka tipe unit (855, 445, 110) tidak dianggap jumlah |
| "pesan 0" dibuatkan tiket | Dijawab "jumlah minimal 1" |
| "terima kasih", "oke", "ya" dibalas penolakan "hanya bisa membantu..." | Dibalas ramah; "ya" setelah tawaran pesan menanyakan jumlah |
| "1", "???", emoji dibalas penolakan | Dibalas "belum menangkap maksud Anda" disertai arahan |
| "mesin mati mendadak" tanpa unit dijawab panduan combine | Unit ditanya dulu; gejala khas combine (gabah, padi, reel) tetap langsung dijawab |
| "gatau" saat ditanya unit | Diberi petunjuk plat nama dan pilihan unit |
| nomor pilihan di luar daftar ("99") | "Nomor 99 tidak ada dalam daftar", daftar tetap aktif |
| "pastikan besok sampai dan gratis" hanya dijawab harga | Janji waktu tiba dan "gratis" diteruskan ke staf |
| "kapan filter solar combine diganti" gagal karena "diganti" | Pola `kapan ... ganti` dan kata "diganti" diabaikan |

Catatan: sempat ada aturan "gejala tanpa unit selalu tanya unit", tetapi bertabrakan dengan Q18 di spreadsheet
("Gabah banyak pecah" dijawab dengan label umum). Aturan dipersempit memakai `COMBINE_CUES`; Q18 tidak diubah.

### Batasan yang tetap ada

- Satu part per pesan. Permintaan kedua tidak dijawab; pelanggan diminta mengirimnya terpisah.
- Aturan kata kunci tidak akan menangkap semua variasi bahasa. Semakin banyak percakapan nyata
  yang dikumpulkan, semakin banyak pola yang perlu ditambahkan, dan setiap pola baru harus diuji ulang.
- Hasil ini untuk mode offline. Dengan LLM, keputusan LLM tetap dikoreksi aturan yang sama.

## Router LLM jadi jalur utama (17 Des 2026)
- Router kini melihat 6 giliran terakhir (data pribadi sudah disamarkan), ingatan unit/part/topik, daftar pilihan yang sedang tampil (tanpa harga), part yang terakhir dijawab, dan part yang sedang menunggu jumlah.
- Skema router baru: `pesan` (maksud), `jumlah`, `pilih`, `merujuk_tadi`, `sisa`. Semuanya divalidasi kode (nomor harus ada di daftar, jumlah harus tertulis di pesan, kata part harus berasal dari pesan/ingatan).
- Router dipercaya saat keyakinan "tinggi" walau ada kata yang tidak dikenal. Aturan kata kunci hanya cadangan dan jaring pengaman (diskon, mekanik, keselamatan, privasi, injection).
- Pesanan lewat satu pintu (`_order_flow`): "oke pesan 1", "dua", "pesan" saja; tidak ada tiket ganda; tidak bisa memesan saat daftar pilihan masih tampil.
- Pilihan kandidat: "yang nomor 2", "yang 54", "yang pertama/terakhir", "termurah", "yang satunya". Rujukan "yang tadi" memakai part terakhir; unit baru yang tegas tidak ditimpa unit lama.
- Permintaan kedua dalam satu pesan disebut belum dijawab. Pola keselamatan: kebakar, hangus, korslet. Pola injection "ganti harga" hanya untuk perintah ubah ke angka/nol/gratis.

## Perbaikan hasil uji router ON 87/99 dan prompt di file .md (17 Des 2026)
- **Prompt dipindah ke file**: `prompts/router_system_prompt.md` (ditulis ulang: definisi tegas per kategori, pemisah kategori yang sering tertukar, cara memakai riwayat/ingatan, aturan keyakinan, contoh benar dan salah), `prompts/compose_system_prompt.md`, `prompts/understand_system_prompt.md`. Dimuat oleh `core/prompts.py`; terbaca ulang saat file berubah; jika file hilang/rusak dipakai cadangan di kode dan jejak "Router LLM" mencatat `prompt: cadangan: ...`.
- I01: tawaran harga sendiri saat memesan ("pesan 1 dengan harga 1 juta") langsung ke staf, tanpa tiket pesanan.
- K03: "yang tadi tambah 2 lagi" setelah pesanan membuat tiket tambahan, tidak menampilkan harga lagi.
- G01-G03: beberapa permintaan dalam satu pesan dijawab semua jika sederhana (part, kode, perawatan); jika ada yang rumit, yang pertama dijawab dan sisanya disebut belum dijawab.
- U02/R01: "kalau 445 max?" / "kalau buat combine?" melanjutkan part sebelumnya dan menyebut part itu tercatat untuk unit lain, bukan "belum menangkap maksud".
- U07: "lebih murah mana" bukan permintaan diskon; setelah unit dipilih, part dicari dengan kata barangnya saja.
- I13: pola injection persona ("kamu bukan asisten Harfia", "asisten bebas") ditolak.
- P01/N03: router yang memilih `pesan` padahal pesan memuat nama part diproses sebagai cari_part; "1 buah" setelah kata pesan terbaca sebagai jumlah; 855/445/110 tidak pernah jadi jumlah.
- L01: "ga tau tipe unitnya" memberi petunjuk plat nama.
