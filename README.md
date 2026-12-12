# Catat Warung — aplikasi stok & penjualan dengan backend SQLite

Bukan mockup: katalog, stok, transaksi, riwayat pergerakan, laporan, dan pengaturan disimpan server-side di SQLite. Proyek ini menggunakan Python standard library, jadi tidak perlu memasang paket pihak ketiga.

## Fungsi yang tersedia
- **Barang:** tambah barang, SKU opsional yang unik, harga jual, stok awal, ambang stok menipis, edit nama/harga, arsip tanpa menghapus transaksi lama.
- **Stok:** penerimaan dan penyesuaian stok tercatat sebagai pergerakan dengan alasan, jumlah perubahan, dan stok setelah tindakan; riwayat stok; stok awal dan stok saat ini dipisahkan dari transaksi penjualan.
- **Penjualan multi-barang:** satu transaksi bisa berisi beberapa barang; stok diperiksa dan dikurangi dalam satu transaksi database atomik. Jika salah satu barang tidak cukup, seluruh transaksi dibatalkan.
- **Riwayat yang konsisten:** nama dan harga yang terjual disimpan sebagai snapshot; edit katalog tidak mengubah penjualan lama. Pembatalan transaksi memerlukan alasan, mengembalikan stok, dan tetap meninggalkan jejak.
- **Laporan:** omzet dan jumlah transaksi/barang untuk rentang tanggal, tidak termasuk transaksi yang dibatalkan; omzet bukan laba. Ringkasan juga merangking hingga 10 produk berdasarkan omzet beserta jumlah unit terjual.
- **Pengaturan:** tema sistem/terang/gelap dan bahasa Indonesia/English; peringatan browser opsional saat aplikasi terbuka.
- **Ekspor:** laporan transaksi CSV dan cadangan JSON dari data yang tersimpan.
- **UX:** validasi dan pesan sukses/gagal yang terlihat; bila server mati, perubahan tidak dianggap tersimpan.

## Menjalankan di komputer sendiri
Perlu Python 3.10+ (server dijalankan dengan Python standar; `zoneinfo` memerlukan data zona waktu yang tersedia pada sistem operasi).

```bash
python3 server.py
```

Buka <http://127.0.0.1:8000>. Jangan membuka file HTML langsung dari `file://`; antarmuka berkomunikasi dengan backend lokal.

Penghitungan laporan menggunakan zona waktu `Asia/Jakarta` secara default. Atur `CATAT_WARUNG_TIMEZONE` ke zona IANA yang sesuai lokasi toko bila berbeda.

Konfigurasi opsional melalui environment:

```bash
CATAT_WARUNG_HOST=127.0.0.1 CATAT_WARUNG_PORT=8000 python3 server.py
CATAT_WARUNG_DB=/path/yang/aman/catat-warung.sqlite3 python3 server.py
```

Secara default, database dibuat di folder `data/`. Simpan cadangan secara rutin: salin database ketika server tidak sedang menerima perubahan atau gunakan ekspor JSON dari aplikasi. Uji pemulihan cadangan sebelum mengandalkannya.

## API ringkas
Semua API menerima/merespons JSON. Endpoint utama: `GET /api/health`, `GET/POST /api/products`, `PUT/DELETE /api/products/{id}`, `POST /api/products/{id}/restock`, `GET/POST /api/sales`, `POST /api/sales/{id}/void`, `GET /api/reports/summary?from=YYYY-MM-DD&to=YYYY-MM-DD`, `GET /api/stock-movements`, `GET /api/reports/products?from=YYYY-MM-DD&to=YYYY-MM-DD`, `POST /api/products/{id}/adjust` (butuh `stock` dan `note`), serta `GET/PUT /api/settings`.

## Menjalankan tes

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile server.py
node --check public/app.js
```

Tes memakai database sementara; tidak menyentuh database penggunaan.

## Keamanan dan batasan
Server terikat ke `127.0.0.1` secara default untuk penggunaan satu komputer. Belum ada autentikasi pengguna, sinkronisasi banyak perangkat, pencadangan otomatis terjadwal, dukungan multi-kasir, perhitungan modal/laba, pajak, struk printer, atau deployment publik yang diamankan. Jangan mengubah bind ke `0.0.0.0` atau membuka port ke internet sebelum menambahkan autentikasi, HTTPS, perlindungan CSRF, konfigurasi server produksi dan strategi backup/pemulihan. Notifikasi browser tidak berjalan di latar belakang. Buat salinan cadangan sebelum upgrade kode/database. Sistem diuji dengan suite yang disertakan, tetapi tidak dapat dijamin bebas semua bug.

## Teknologi
Python 3 standard library (`http.server`, `sqlite3`), SQLite, HTML, CSS, JavaScript tanpa framework/dependensi.
