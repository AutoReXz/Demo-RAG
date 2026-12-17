# Catatan Perubahan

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
