# Catat Warung

Aplikasi web sederhana untuk membantu warung mencatat stok dan penjualan. Bisa dijalankan tanpa instalasi dan tanpa akun.

## Fitur
- Tambah/hapus barang dengan harga jual dan stok awal.
- Catat penjualan; stok berkurang otomatis dan jumlah penjualan tidak boleh melebihi stok.
- Ringkasan omzet berdasarkan tanggal yang dipilih dan indikator stok menipis (3 atau kurang).
- Riwayat penjualan terbaru serta ekspor cadangan JSON.
- Antarmuka responsif berbahasa Indonesia.

## Menjalankan
Buka `index.html` dengan browser modern. Data tersimpan pada `localStorage` browser/perangkat yang digunakan; data tidak tersinkron antar perangkat. Ekspor JSON secara berkala untuk cadangan. Jangan gunakan sebagai satu-satunya catatan akuntansi.

## Batasan
Belum ada multi-pengguna, sinkronisasi daring, pengelolaan modal, atau pemulihan otomatis. Data lokal dapat hilang jika data situs/browser dihapus. Harga disimpan dalam rupiah bulat.

## Teknologi
HTML, CSS, JavaScript murni; tidak membutuhkan dependensi.