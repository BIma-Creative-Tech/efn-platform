# UAT G71 — Insight "Bahan & produksi CK" (`/bahan`)

Kontrak: `docs/04_SERVICE_CONTRACTS.md` §35. Runbook: `docs/runbooks/esb-extract.md` §6c. Data uji **sintetis/ringkas**; jangan menyalin angka klien ke dokumen ini. Pelaksana mencatat hasil (lulus/gagal + tangkapan layar tanpa Rupiah bila bukan exec) di tiket UAT.

Prasyarat umum: `ESB_MATERIAL_BRANDS=pb`, `refresh-material` sukses (`aggregate_refresh` `material_pb` = `ok`), `INSIGHT_MATERIAL_ENABLED=true`. Akun uji: exec F&B, planner CK (`pp_planner`), kepala gudang (`pp_warehouse`), satu akun peran lain (mis. marketing).

## A. Planner CK (`pp_planner`)

**A1 — Kebutuhan bahan 28 hari**
- Given planner login, flag aktif, refresh `ok`.
- When membuka `/bahan` (tab Kebutuhan harian), memilih cabang CK.
- Then pivot bahan x 28 hari terakhir tampil (hari tanpa produksi = 0), urut qty menurun; **tidak ada kolom/nilai Rupiah** di halaman, tabel, maupun CSV; Unduh CSV berisi kode bahan, satuan, qty per hari, total.

**A2 — Teoretis vs kiriman**
- Given bahan dengan kiriman gudang bersatuan sama dan bahan dengan kiriman satuan lain.
- When membuka tab Teoretis vs kiriman.
- Then rasio total ditampilkan **per satuan** (tidak dijumlah lintas satuan); bahan `outlier` dan `Satuan beda` tidak ikut total tetapi muncul di tabel dengan label Indonesia; tidak ada garis Rp bulanan.

**A3 — ROP dan stok**
- Given bahan dengan stok < ROP, bahan tanpa snapshot stok.
- When membuka tab ABC-XYZ & ROP.
- Then bahan stok < ROP bertulis "Di bawah ROP" dan di atas; bahan tanpa snapshot bertulis "Stok tidak diketahui" (bukan "cukup"); kolom lead time menunjukkan "Median PO" atau "Bawaan (tanpa data PO)".

**A4 — Produksi CK**
- Given produk CK dengan BOM per batch dan produk BATCH yang dinormalisasi massa.
- When membuka tab Produksi CK.
- Then kolom "Sumber rasio batch" berlabel Indonesia (mis. "Rasio dari BOM", "Batch dinormalisasi massa", "Dikeluarkan (tanpa BOM)"), bukan teks mentah; pola rata-rata Senin..Minggu 7 nilai; produk di luar 85–115 % bertulis "Tidak seimbang".

**A5 (negatif) — Rupiah tidak bocor**
- Given planner login.
- When memeriksa respons jaringan halaman dan `GET /api/bahan/daily`.
- Then tidak ada `th_value`/`waste_value`/`value`/Rp di payload (query non-`_val` dipakai di server).

## B. Kepala gudang (`pp_warehouse`)

**B1 — Kiriman vs kebutuhan**
- Given kepala gudang login.
- When membuka tab Teoretis vs kiriman, memfilter status "Kiriman jauh di bawah teoretis".
- Then daftar bahan terfilter; tabel memuat kiriman, satuan kirim, qty teoretis; tanpa Rupiah.

**B2 — Kualitas data**
- Given refresh memuat outlier produksi dan produk dikeluarkan.
- When membuka tab Kualitas data.
- Then jumlah isu per jenis tampil (Outlier produksi, Dikeluarkan dari explosion, BOM dinormalisasi massa, Rasio batch diasumsikan 1, ...); rincian maks 3000 baris, jumlah per jenis tetap akurat.

**B3 (negatif) — Peran lain ditolak**
- Given akun marketing/toko/user biasa.
- When membuka `/bahan` langsung (URL) dan `/api/bahan/daily`.
- Then diarahkan ke `/tidak-berwenang` (halaman) dan ditolak (API); menu "Bahan & produksi CK" tidak muncul.

## C. Exec

**C1 — Nilai teoretis**
- Given exec login.
- When membuka `/bahan`.
- Then pivot menampilkan kolom "Nilai teoretis total (Rp)" dan urut nilai menurun; tab Teoretis vs kiriman memuat garis Rp per bulan; tabel produksi menampilkan nilai waste.

**C2 — ABC sebelum item**
- Given satu bahan memegang > 80 % nilai total.
- When membuka tab ABC-XYZ & ROP.
- Then bahan dominan itu kelas **A** (bukan B/C); matriks 3x3 menjumlah semua bahan (total = jumlah bahan berkebutuhan > 0).

**C3 — Filter PT/cabang**
- Given dua cabang CK.
- When memilih satu cabang CK di dropdown.
- Then semua tab menyempit ke cabang itu; daftar opsi cabang tidak ikut menyempit.

## D. Flag mati dan data kosong

**D1 — Flag mati**
- Given `INSIGHT_MATERIAL_ENABLED=false` (default).
- When exec/planner membuka `/bahan` dan `/api/bahan/daily`.
- Then halaman "belum aktif", menu tersembunyi, API 404; tidak ada query ke ClickHouse.

**D2 — Fitur ESB mati**
- Given `ESB_MATERIAL_BRANDS` kosong.
- When `refresh-material` dijalankan.
- Then exit 0 tanpa tulisan; loop `run` tidak menjadwalkan refresh.

**D3 — Data kosong / kedaluwarsa**
- Given tidak ada refresh `ok` > 14 hari (TTL) atau brand baru belum pernah refresh.
- When membuka `/bahan`.
- Then halaman menampilkan keadaan kosong yang jelas (bukan galat, bukan angka basi); setelah `refresh-material` data muncul.

**D4 (negatif) — Refresh gagal tidak merusak tampilan**
- Given refresh baru gagal (mis. `no_production`, `lock_lost`, galat ClickHouse).
- When membuka `/bahan` dan memeriksa `aggregate_refresh`.
- Then tampilan tetap versi lama yang utuh (tidak campuran versi); `error` tercatat dengan label tetap; ekstraksi harian tidak terpengaruh.

**D5 (negatif) — Brand multi-PT**
- Given cabang aktif brand tersebar di > 1 PT.
- When refresh berjalan.
- Then `error = multi_company`, tidak ada tulisan.

## E. Kualitas hitungan (dengan set data sintetis kecil)

**E1 — Normalisasi BATCH per produk**
- Given produk BATCH di CK-1 dikirim keluar dalam GR, dan CK-2 mencatat produksi produk yang sama dengan satuan EA.
- When refresh dijalankan.
- Then kedua cabang memakai skala massa (`batch_scaled_by_mass`); bila dikirim dalam EA, keduanya dikeluarkan (`excluded_batch_unknown`, isu "Dikeluarkan dari explosion"); tidak ada yang di-explode sebagai rasio 1.

**E2 — Outlier produksi dan kiriman**
- Given satu hari produksi > 10x median dan satu bahan dengan kiriman > 10x teoretis.
- When refresh dijalankan.
- Then hari produksi itu tidak dihitung dan tercantum di Kualitas data; bahan kiriman outlier berstatus "Outlier (dikeluarkan)" dan tidak masuk total rasio.

**E3 — Rasio validasi**
- Given data sintetis yang kebutuhan teoretisnya sama dengan kiriman.
- When membuka tab Teoretis vs kiriman.
- Then rasio total per satuan mendekati 1,0 (±) dan konsisten dengan query verifikasi runbook §6c.

## Kriteria lulus
Semua skenario A–E lulus; tidak ada nilai enum tampil sebagai teks mentah (`po_median`, `batch_scaled_by_mass`, dst.); tidak ada Rupiah untuk non-exec; flag dan data kosong tidak menghasilkan galat 500.
