# efn_wms_scan — aplikasi scan gudang (handheld) SMD

**Tujuan.** Gap W-09 fit-gap `docs/fit-gap/G64_SMD_WMS.md` §6: aplikasi scan internal karena `stock_barcode` adalah
modul Enterprise. Client action OWL (`ir.actions.client` tag `efn_wms_scan.app`, menu **Inventory > WMS Scan**, grup
`efn_wms.group_wms_operator`) dengan layar Home, Terima Barang (Receive), Simpan ke Rak (Putaway), Ambil Barang (Wave
Pick per zona), Staging, Hitung Stok (Cycle Count). Spesifikasi UX yang mengikat: `docs/design/efn-wms-scan.md`.
Semua logika bisnis ada di server (`efn_wms`, RPC `efn_scan_*`); modul ini hanya UI + service `barcode` Odoo.

**ADR.** ADR-052 (*Proposed*, belum disetujui klien), ADR-031 (tanpa modul pihak ketiga/Enterprise), ADR-022 (TLS;
aplikasi hanya di ERP internal, tidak terekspos internet). Lisensi LGPL-3. Depends: `web`, `barcodes`, `efn_wms`.

## Isi

| Bagian | File | Catatan |
|---|---|---|
| Client action + menu | `views/efn_wms_scan_views.xml` | Menu disaring grup WMS Operator; hak sebenarnya dicek server |
| App (kerangka, status koneksi, banner, umpan balik, riwayat scan) | `static/src/app.js` | Satu pintu scan `dispatchScan`: offline / sedang menyimpan → scan tidak diproses (tidak ditumpuk) |
| Kolom scan, stepper, dialog | `static/src/widgets.js` | Wedge mengetik ke kolom (`inputmode="none"`, tombol "Ketik manual"); fokus di luar kolom → service `barcode` (bus `barcode_scanned`); kamera via `scanBarcode` CE bila didukung |
| Layar | `home.js`, `receive.js`, `putaway.js`, `pick.js`, `stage.js`, `count.js` | Mesin status per spesifikasi §4 |
| Pesan + format | `static/src/common.js` | Kamus pesan §3 (satu tempat, untuk penyesuaian Levi's), format tanggal "12 Jan 2027", angka `id-ID`, WebAudio + `navigator.vibrate` |
| Token visual | `static/src/scan_app.scss` | `--wms-*` §2; target sentuh 48–64 px; fokus 4 px; `prefers-reduced-motion` |
| Tour | `static/tests/tours/efn_wms_scan_tour.js` + `tests/test_scan_tour.py` (tag `efn_tour`) | Ambil satu baris wave end-to-end (data dibuat test, tanpa demo) |

Kode galat server `efn_wms:<kode>` dipetakan ke pesan §3; detail hanya terlihat oleh WMS Supervisor (lipatan
"Detail"). Penolakan assortment tampil sebagai panel tanpa override ("Mengerti" / "Tandai bermasalah" = lewati
langkah dengan alasan `flagged`, tercatat di chatter wave).

## Risiko yang dimitigasi / dicatat

- **R-O16 (usulan)** ketergantungan perangkat scan (wedge, FNC1/GS, kamera): kolom ketik selalu ada, scan wedge
  ditangkap baik di kolom maupun lewat service `barcode`; parsing GS1 di server (`efn_scan_resolve`). Belum diuji di
  perangkat nyata (Q-SM55).
- Kebocoran data antar-PT: semua data dari RPC yang dibatasi `env.company` (efn_wms), tidak ada data operasional di
  `localStorage`.
- Salah ambil lot / lokasi: verifikasi lokasi → produk → lot per langkah; ganti lot FEFO default dilarang
  (`efn_wms.lot_change_allowed=false`).
- Operasi saat koneksi putus: banner merah tetap, aksi tulis + scan dinonaktifkan (tanpa antrean offline).

## Cara uji manual

1. Pasang `efn_wms_scan`; beri user grup *WMS Operator* (Inventory > Configuration > Users / widget hak akses).
2. Buat transfer internal Stock → lane dalam wave lalu *Confirm* wave (atau tunggu cron cut-off `efn_wms`).
3. Buka **Inventory > WMS Scan** di handheld/tablet (atau DevTools mode perangkat 360 px) → *Ambil Barang* → *Ambil
   wave* → scan barcode bin → scan EAN produk → *Konfirmasi ambil* → *Ke Staging* → pilih outlet → scan lane →
   *Tutup wave*.
4. Receive: buat PO/receipt → *Terima Barang* → scan barcode dokumen atau pilih → scan GS1
   `01<GTIN14>17<YYMMDD>10<LOT>` → konfirmasi → *Selesaikan penerimaan* → pilih perlakuan sisa.
5. Matikan jaringan (DevTools offline) → banner "Tidak ada koneksi", tombol nonaktif.
6. Cycle count: isi *Inventory Frequency* bin + tanggal hitung terakhir lampau → *Hitung Stok* → scan bin → scan
   produk (tiap scan +1) → *Kirim hitungan*; sebagai Inventory Administrator → *Tinjau selisih* → *Terapkan*.

## Batasan / belum

- **Belum dijalankan** di Odoo 19 nyata oleh penulis (tanpa shell); tour dan test Python menunggu dijalankan.
- **Penyesuaian referensi Levi's (Q-SM58) belum**: tata letak, istilah, urutan konfirmasi mengikuti draf spesifikasi.
- **Perangkat (Q-SM55) belum diuji**: perilaku awalan/akhiran wedge, FNC1 → GS, kamera, TalkBack, sarung tangan.
- Preferensi suara/getar hanya untuk sesi (state komponen), belum disimpan di preferensi user server.
- Tarik-untuk-segarkan tidak dibuat; tombol *Segarkan* + muat ulang otomatis 60 detik (Home) sebagai pengganti.
- Staging parsial (stepper) belum: satu konfirmasi lane = seluruh qty baris (server menolak qty sebagian).
- Tombol "Daftar langkah" (rute penuh wave) dan peringatan timeout sesi 2 menit belum dibuat.
- Tidak ada test JS (hoot); validasi UI hanya lewat tour.
- Kontras token dihitung manual di spesifikasi; belum diverifikasi alat.

## Referensi desain (ADR-031)

OCA `shopfloor` (stock-logistics-shopfloor) — konsep skenario scan per layar; tidak ada kode yang disalin, tidak ada
dependency. API CE 19 yang dipakai diverifikasi di source `odoo/odoo` branch 19.0 (23 Nov 2026):
`barcodes/static/src/barcode_service.js` (service `barcode`, bus `barcode_scanned` `{barcode, target}`, input
editable dilewati), `web/static/src/core/barcode/barcode_dialog.js` (`scanBarcode(env, facingMode)`),
`barcode_video_scanner.js` (`isBarcodeScannerSupported()`), `web/static/src/core/network/rpc.js` (`RPCError`,
`ConnectionLostError`).
