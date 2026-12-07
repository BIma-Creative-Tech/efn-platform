# QA G64 — WMS SMD, Insight Gudang, Insight Admin

Penulis: efn-qa-engineer, 23 Nov 2026. Cakupan: `efn_setup_supermarket` 19.0.4.0.0, `efn_wms`, `efn_wms_scan`,
`efn_assortment` (W-12), `efn_expiry_monitor` (W-14), hook `efn_replenishment`, mart ETL `sm_wms.py` +
`21-g64-wms.sql`, halaman Insight `/warehouse`, Insight Admin (`efn_insight`, `efn_insight_sm`, `efn_role`, `efn_audit`,
claims/token/sesi insight-web, compose, deploy, runbook).

> **Tidak ada yang dijalankan.** QA ini membaca kode dan kontrak (docs/04 §28.17, ADR-052). Hasil uji yang sudah
> dikonfirmasi lead (Odoo tag `efn`, tour `efn_wms_scan`, insight-web tsc/lint/vitest, ETL pytest, DDL ClickHouse 24.8,
> vektor token H/I) tidak diulang. Test yang saya tambah **belum dijalankan** (lihat §3).

## 1. Temuan

Tingkat: Tinggi = salah hasil/keamanan; Sedang = salah tampilan/operasional yang nyata; Rendah = dokumen/risiko kecil.
Tidak ada temuan Tinggi.

### Sedang

| # | Temuan | Lokasi (kedua sisi) | Status |
|---|---|---|---|
| S1 | Kartu WH-1 "Gelombang tepat waktu" menghitung wave yang **belum selesai di semua zona** sebagai tepat waktu bila satu zona sudah selesai tepat waktu (`judged_n > 0` dan `late_n = 0`). Teks kartu: "dibagi gelombang yang sudah selesai". Persentase menggembung selama wave berjalan. | `services/insight-web/lib/sm-wms.ts` `waveOnTime`; kueri `services/insight-web/lib/queries-sm.ts:442` (`zones_n`, `judged_n`, `late_n`) | **Diperbaiki**: wave dinilai hanya bila semua zona dinilai (`judged_n >= zones_n`) atau sudah pasti telat (`late_n > 0`). Test baru `tests/sm-wms.test.ts`. |
| S2 | `ETL_ENABLE_SM_WMS=true` tanpa `ETL_ENABLE_SM=true` membuat **seluruh ETL gagal start** (`config.py:342`), bukan hanya mart gudang. `deploy-validate.sh` mencerminkan prasyarat ETL lain (FORECAST_LEGACY, KDS) tetapi tidak yang ini, dan jalur rilis `deploy.sh:552` meneruskan `ETL_ENABLE_SM_WMS` tanpa meneruskan `ETL_ENABLE_SM` (komentar di `deploy.sh:550` mengakuinya). Akibatnya di staging/production flag ini tidak bisa dipakai, dan menyalakannya mematikan ETL F&B. | `services/etl/efn_etl/config.py:341-343` vs `scripts/lib/deploy-validate.sh` (blok prasyarat ETL ±448-460) vs `scripts/deploy.sh:548-552` | **Diperbaiki sebagian**: validator kini menolak `ETL_ENABLE_SM_WMS=true` tanpa `ETL_ENABLE_SM=true` (gagal di validasi, bukan di runtime). **Belum**: `ETL_ENABLE_SM` tidak ada di konfigurasi rilis (keputusan lead/devsecops bila mart gudang akan jalan di staging). Catatan risiko: validator membaca env proses; bila operator hanya mengisi `ETL_ENABLE_SM` di `.env` yang tidak dimuat validator, validator menolak padahal compose menerima. |

### Rendah

| # | Temuan | Lokasi | Tindakan |
|---|---|---|---|
| R1 | Kontrak dan implementasi beda nama kode gagal untuk token admin saat `INSIGHT_ADMIN_ENABLED` mati: docs/04 §28.17.3 e + `efn_insight/tests/vectors_g64.json` N23 menyebut `bad_claims`; kode memakai `admin_disabled` (`token.ts:55,199`, `eit3-token.test.ts:382-385`). Respons HTTP tetap generik (`sso-handler.ts:131-133`, `sso-handler-flow.test.ts:129` memastikan tidak bocor), jadi hanya log internal yang beda. | `services/insight-web/lib/token.ts:199` vs `docs/04_SERVICE_CONTRACTS.md` §28.17.3 e, N23 | Laporkan. Saran: ralat kontrak ke `admin_disabled` (kode lebih informatif untuk operator; jti tidak dikonsumsi sudah benar). |
| R2 | Baris mart wave tidak pernah dinisan bila **semua picking sebuah wave dikeluarkan dari wave** (batch_id jadi NULL) atau wave kehilangan seluruh picking: wave tidak lagi "tersentuh" lewat picking, jadi baris lama bertahan di `fact_sm_wms_picking` (basi sampai TTL 3 tahun). Kasus normal (wave dibatalkan: pickings batal) benar menjadi nisan. Operasi manual jarang. | `services/etl/efn_etl/sm_wms.py` `wms_changes` (set `waves` diambil dari picking tersentuh saja) | Laporkan; efeknya satu wave hantu di "Gelombang terbuka". Mitigasi operasional: batalkan wave, jangan kosongkan. |
| R3 | `efn.wms.reason` dengan `company_id` kosong (data bawaan) boleh diubah/dihapus oleh Inventory Administrator PT mana pun (ACL manager `stock.group_stock_manager` + rule `company_id = False` lolos untuk tulis). Satu PT bisa mengubah alasan untuk semua PT. Saat ini hanya satu PT SM, jadi risiko kecil. | `efn_wms/security/efn_wms_security.xml:28-32`, `ir.model.access.csv:3` | Laporkan; perketat (rule tulis hanya `company_id in company_ids`) sebelum ada PT SM kedua. |
| R4 | Heading `docs/04` §28.17 masih berbunyi "Status: kontrak, belum dibangun" padahal §28.17.2/.3 dan kode sudah ada. | `docs/04_SERVICE_CONTRACTS.md:5816` | Laporkan (milik lead). |
| R5 | `zone_location_id` di `dim_sm_location` tidak ikut berubah bila induk lokasi dipindah (parent_path turunan berubah tanpa menaikkan `write_date`). Sudah didokumentasikan di `sm_wms.py:91-93` dan README ETL; pastikan runbook reset watermark `sm_wms_locations` ada. | `sm_wms.py:_sql_locations` | Catatan. |
| R6 | Cakupan test aplikasi scan: hanya satu tour (ambil satu baris). Layar Receive, Putaway, Staging, Cycle Count hanya teruji lewat RPC server (`test_scan_rpc.py`), tanpa UI. README `efn_wms_scan` mengakuinya. UAT di bawah (U-01..U-06) menutup celah itu secara manual. | `efn_wms_scan/tests/test_scan_tour.py` | Catatan. |

### Konsistensi kontrak yang diperiksa dan cocok

- **Nama kolom ETL ↔ DDL ↔ kueri insight-web.** `WMS_PICKING_COLUMNS` (23 kolom) = kolom `fact_sm_wms_picking`
  (`21-g64-wms.sql:87-113`); urutan kunci `ORDER BY` = 6 kolom pertama (`KEY_LEN = 6`); signature `SIG_END` 16 normalizer = 16 kolom
  nilai; baris nisan 23 kolom. Kolom view `efn_insight.v_sm_wms_picking_daily` / `v_sm_bin_occupancy`
  (`access/insight-sm-access.sql:254-264`) = daftar kontrak §28.17.2 dan semua kolom yang dikueri `queries-sm.ts:442-484` ada.
  Grant kolom Odoo untuk `efn_etl` mencakup semua kolom yang dibaca `sm_wms.py` (`test_odoo_grants_cover_columns_read`).
- **Zona.** Regex `parent_path` (`/<lot_stock>/([0-9]+)/`) benar untuk `1/7/8/20/` (zona 8), `lot_stock` sendiri = NULL → 0, dan tidak salah
  cocok pada `17` vs `7` (sentinel `/`).
- **Persona.** Odoo `PERSONAS` lima, policy ClickHouse `v_sm_wms_picking_daily W dc,exec` / `v_sm_bin_occupancy W dc,exec`
  (`insight-sm-policy.sh:56-57`), web `WAREHOUSE_PERSONAS = ['dc','exec']` (`sm-personas.ts:83`), nav "Gudang" tepat setelah DC.
  Admin lolos karena membawa kelima persona (T9b), bukan lewat pengecualian.
- **Flag.** `INSIGHT_ADMIN_ENABLED`: compose Odoo `:1002` + insight-web `:1854`, `deploy.sh:420`, `deploy-validate.sh:26,81,412`
  (gated production), Odoo `main.py:48`, web `config.ts:88`; semuanya persis `"true"`. `ETL_ENABLE_SM_WMS`: compose `:2132`,
  `deploy.sh:552`, `deploy-validate.sh:48,410`, `config.py:341`. CI `ci.yml:45,566` memasang `efn_wms`, `efn_wms_scan`, dan
  menaikkan `EFN_TOUR_MIN_TESTS` ke 32. Tidak ada flag/secret baru yang hilang.
- **Versi manifest.** `efn_insight` 19.0.3.1.0, `efn_insight_sm` 19.0.2.1.0, `efn_role` 19.0.1.2.4, `efn_audit` 19.0.1.5.1,
  `efn_setup_supermarket` 19.0.4.0.0, `efn_assortment` 19.0.1.4.0, `efn_expiry_monitor` 19.0.1.2.0 — sesuai §28.17.3 a dan README.
  `group_insight_admin` ada di `SENSITIVE_GROUP_XMLIDS` (`role_policy.py:47`) dan `CRITICAL_GROUP_XMLIDS` (`audit_policy.py:140`).
- **Konvensi.** Model baru satu-satunya (`efn.wms.reason`) punya `company_id`, rule, dan ACL; README per modul memuat ADR-052 dan risiko;
  bidang WMS menempel di model CE yang sudah ber-company (rule multi-company CE berlaku).
- **W-14.** Batas ambang inklusif (`>=`) sejalan dengan cek penerimaan outlet (`sisa hari >= minimum`): lot kedaluwarsa tepat di
  tengah malam lokal hari ke-minimum boleh dipesan. Lot tanpa tanggal kedaluwarsa tidak difilter (disengaja).
- **Cut-off.** Cut-off disimpan UTC (`efn_replenishment._efn_local_dt_to_utc`) dan cron membandingkan UTC dengan UTC, jadi zona
  SMD05 (Asia/Makassar) tidak memengaruhi cron; yang memengaruhi hanya perhitungan jam lokal → UTC.

## 2. Perbaikan yang dilakukan

| File | Perubahan |
|---|---|
| `services/insight-web/lib/sm-wms.ts` | `waveOnTime`: wave dengan zona terbuka tanpa zona telat tidak masuk penyebut (S1). |
| `scripts/lib/deploy-validate.sh` | Tolak `ETL_ENABLE_SM_WMS=true` tanpa `ETL_ENABLE_SM=true` (S2). |

## 3. Test yang ditambah (belum dijalankan; lead yang menjalankan)

| File | Test | Menguji |
|---|---|---|
| `services/insight-web/tests/sm-wms.test.ts` (baru) | `waveOnTime` kosong / semua dinilai / zona terbuka / sudah telat / tanpa jadwal; `zoneLabel`; `fmtLeadMin`; `parseBinZones` + `binTotals` | Turunan halaman Gudang yang sebelumnya tanpa test; regresi S1. Jalankan: `vitest run tests/sm-wms.test.ts` di `services/insight-web`. |
| `services/etl/tests/test_sm_wms.py` | `test_on_time_boundary_is_inclusive_and_one_minute_late_is_not`, `test_wave_zone_with_one_picking_not_done_has_no_done_at` | Batas `done_at == deadline` (inklusif, lead 570 menit) dan zona wave dengan satu picking belum selesai. |
| `services/odoo/addons/efn_wms/tests/test_wave.py` | `test_cron_release_boundary_with_makassar_schedule` | Jadwal Asia/Makassar: cut-off 10:00 WITA = 02:00 UTC, WIB 1 jam lebih lambat; wave tidak dirilis satu detik sebelum cut-off, dirilis tepat di cut-off. |
| `services/odoo/addons/efn_expiry_monitor/tests/test_dc_reservation.py` | `test_w14_lot_exactly_at_threshold_is_reservable_one_second_before_is_not`, `test_w14_threshold_follows_user_timezone` | Lot tepat di ambang boleh, `-1 detik` dilewati; ambang tengah malam lokal 16:00 UTC (Makassar) / 17:00 UTC (Jakarta). Helper `dc_picking` mendapat parameter `assign=True` (default tidak mengubah test lama). |

Risiko test baru: dua test Odoo memakai `.new()` pada `efn.delivery.schedule` dan `_efn_min_expiration_threshold()`; bila gagal,
periksa dulu asumsi `move.date` = sekarang dan tz pengguna uji kosong (UTC).

## 4. Sisa risiko / belum teruji

1. Aplikasi scan di perangkat nyata (wedge, FNC1/GS, kamera) belum diuji (Q-SM55, R-O16); UAT U-01..U-06 manual.
2. Perilaku `stock.putaway.rule` + storage category saat runtime di Odoo 19 nyata (kapasitas, `allow_new_product`) hanya diuji
   lewat test lead; belum ada skenario bin penuh bertingkat di demo.
3. `stock_picking_batch.stock_picking_batch_action` (tautan Odoo di Insight) belum terverifikasi (kontrak §28.17.2).
4. Insight Admin di production tetap terkunci sampai Q-INS-A2/A5 + inventaris PDP (runbook `insight-admin.md`).
5. ETL `sm_wms_picking` membaca picking 90 hari terakhir (terbuka) / 7 hari (selesai); backlog wave lama yang tidak pernah selesai
   tidak tampil (disengaja, data basi).

## 5. UAT untuk pemilik proyek

Prasyarat umum: stack demo `efn-prod`/dev dengan seed SMD (data demo WMS dari agent lain), `INSIGHT_SM_ENABLED=true`,
`ETL_ENABLE_SM=true`, `ETL_ENABLE_SM_WMS=true`. Tunggu ≥ 1 siklus ETL (15 menit) sebelum langkah Insight. Akun: operator
gudang (grup WMS Operator), supervisor WMS, kepala toko outlet, user persona DC dan Direksi. Hasil dicentang oleh pemilik proyek.

### A. Alur gudang (Odoo + aplikasi scan)

- [ ] **U-01 Terima barang.** Given PO ke supplier untuk SKU ber-lot dengan barcode GS1 di kemasan; When operator buka
      Inventory > WMS Scan > Terima Barang, pilih penerimaan, scan GS1 `01<GTIN>17<YYMMDD>10<LOT>`, konfirmasi qty, Selesaikan
      penerimaan; Then stok masuk lokasi Input/RCV dengan lot + tanggal kedaluwarsa benar, penerimaan `done`. Negatif: scan
      produk yang bukan di dokumen = ditolak dengan pesan jelas; qty melebihi pesanan = diminta alasan `receive_over`.
- [ ] **U-02 Putaway otomatis.** When operator buka Simpan ke Rak dan scan lot yang baru diterima; Then rak yang disarankan sesuai
      storage category/zona (DRY/CHL/FRZ/FRS/ALC/IMP) dan kapasitas; scan rak lain = diminta alasan (override tercatat). Negatif:
      rak penuh (berat/kapasitas) tidak disarankan; zona beku tidak menyarankan rak kering.
- [ ] **U-03 Usulan outlet → wave per cut-off.** Given usulan replenishment outlet disetujui kepala toko sebelum cut-off; When
      cut-off lewat (cron 5 menit); Then wave per tanggal kirim + zona dirilis (`in_progress`), tidak ada wave yang mencampur
      tanggal kirim; pesanan yang masuk setelah rilis menempati wave draft baru. Uji outlet SMD05 (Asia/Makassar): cut-off
      10:00 WITA berlaku pada 10:00 WITA (bukan WIB). Negatif: usulan lewat cut-off = `expired`, tidak masuk wave.
- [ ] **U-04 Ambil barang (wave pick).** When operator Ambil Barang > pilih wave > ambil; scan bin → scan produk → (lot) →
      Konfirmasi; Then urutan langkah mengikuti urutan jalan rak (nama ZONA-LORONG-BAY-LEVEL), satu langkah = lintas outlet.
      Negatif: bin salah, produk salah, qty lebih = ditolak; lot bukan FEFO = ditolak (`lot_not_fefo`); qty kurang = wajib alasan
      short pick, tercatat di chatter wave; dua operator menekan ambil wave yang sama = yang kedua mendapat "dipegang <nama>".
- [ ] **U-05 Staging dan tutup wave.** When Ke Staging, pilih outlet, scan lane STG outlet itu, Tutup wave; Then wave `done`,
      pergerakan ke lane tercatat; scan lane outlet lain = ditolak (`wrong_lane`); tutup wave sebelum semua langkah/lane selesai
      = ditolak. Sisa short pick mengikuti kebijakan backorder (default tertulis di konfigurasi).
- [ ] **U-06 Kirim dan terima di outlet.** When barang dikirim (DC → transit → outlet) dan kepala toko validasi penerimaan; Then
      stok outlet bertambah dengan lot yang sama. Negatif: lot dengan sisa umur di bawah minimum kategori (Q-SM9) diblokir saat
      validasi penerimaan (hanya Markdown Manager/Inventory Admin boleh override dengan alasan ≥ 10 karakter, tercatat); DC tidak
      memesan lot pendek itu sejak awal (W-14) selama masih ada lot panjang.
- [ ] **U-07 Penolakan assortment.** Given produk beralkohol/non-halal atau butuh chiller untuk outlet tanpa kemampuan itu; When
      transfer DC → outlet (atau outlet → outlet, W-12) dikonfirmasi; Then ditolak dengan kode alasan, tidak bisa di-override untuk
      alkohol/non-halal; di aplikasi scan tampil panel penolakan tanpa tombol override (hanya "Mengerti"/"Tandai bermasalah").
      Negatif: PT tanpa DC (F&B) tidak terpengaruh.
- [ ] **U-08 Offline scan.** When jaringan diputus saat memindai; Then banner merah "Tidak ada koneksi", scan dan tombol tulis
      nonaktif, tidak ada antrean offline; saat tersambung kembali layar dimuat ulang tanpa data ganda.
- [ ] **U-09 Isolasi PT.** Given user WMS Operator PT lain; Then wave/penerimaan PT SMD tidak terlihat di daftar maupun RPC.

### B. Insight Gudang (`/warehouse`)

- [ ] **U-10 Persona DC.** Given user persona DC membuka Insight dari Odoo; Then sidebar Supermarket memuat "Gudang" tepat setelah DC;
      kartu: gelombang tepat waktu %, gelombang terbuka, rak penuh (> 95%), utilisasi rata-rata; tabel gelombang terbuka, lead
      time per zona, beban ambil per zona per hari, isi rak per zona, rak paling penuh. Angka cocok dengan wave di Odoo
      (jumlah wave, zona, baris). Wave yang baru dirilis belum selesai TIDAK dihitung tepat waktu (perbaikan S1).
- [ ] **U-11 Persona Direksi.** Given persona exec saja; Then `/warehouse` terbuka dan memuat semua gudang cakupan.
- [ ] **U-12 Negatif persona.** Given user hanya kepala toko/kategori/marketing; When membuka `/warehouse` langsung; Then halaman
      "tidak berwenang"; menu Gudang tidak tampil.
- [ ] **U-13 Flag mati.** Given `INSIGHT_SM_ENABLED=false`; Then `/warehouse` = "sm-belum-aktif". Given `ETL_ENABLE_SM_WMS=false`
      (atau job belum jalan); Then kartu menampilkan "belum diaktifkan"/"Belum ada data" dan lencana kesegaran "belum aktif",
      bukan angka nol palsu.
- [ ] **U-14 Tanpa data pelaku.** Periksa seluruh halaman dan unduhan: tidak ada nama operator/picker/pembuat wave; hanya agregat
      per wave, zona, hari.
- [ ] **U-15 Berat produk kosong.** Given sebagian SKU tanpa berat; Then banner "n rak berisi SKU tanpa berat" tampil dan
      utilisasi berat ditandai terhitung kurang.
- [ ] **U-16 Kesegaran.** Hentikan ETL > 60 menit; Then lencana kesegaran gudang berubah (near_live 30/60 menit), tidak menampilkan
      "terbaru" palsu.

### C. Insight Admin (akses penuh)

- [ ] **U-17 Pemberian grup.** Given Superadmin memberi privilege "Insight Admin — akses penuh" ke satu akun (manual, Settings >
      Users); Then tercatat di audit sebagai pemberian kritis; peran `efn_role` tidak menyinkron/menimpa grup ini.
- [ ] **U-18 Login admin.** Given `INSIGHT_ADMIN_ENABLED=true` di Odoo dan insight-web, akun bergrup membuka Dashboard Insight;
      Then chip "Admin · akses penuh", semua grup sidebar, semua brand F&B, semua toko/DC SMD, `/warehouse`, `/exec`, `/store`
      (semua outlet), halaman bermargin/HPP terbuka; log `insight_open … roles=admin,…` ada, tanpa nama/login di log.
- [ ] **U-19 Saklar darurat.** When `INSIGHT_ADMIN_ENABLED=false` di insight-web saja; Then sesi admin yang sedang berjalan langsung
      jatuh ke "sesi berakhir" dan cookie dihapus; user non-admin tidak terpengaruh. When `false` di Odoo saja; Then pembukaan
      berikutnya memberi cakupan biasa (bukan admin), bukan galat.
- [ ] **U-20 Pencabutan.** When grup dicabut; Then pembukaan berikutnya tanpa cakupan admin; pencabutan tercatat di audit.
- [ ] **U-21 Negatif.** (a) User tanpa grup yang token admin-nya dipalsukan/diganti `roles` = ditolak (tanda tangan). (b) Token versi
      lama (`EFN_INSIGHT_TOKEN_VERSION=2`) tidak pernah membawa `admin`. (c) Admin tidak punya hak tindakan di Odoo (tidak bisa
      mengubah definisi KPI tanpa `kpi_admin`). (d) Admin tanpa PT SMD aktif = cakupan F&B saja, tidak galat.
- [ ] **U-22 Production terkunci.** Di production tanpa izin Superadmin (`EFN_GATED_FEATURES`), `INSIGHT_ADMIN_ENABLED=true`
      ditolak validator deploy; `ETL_ENABLE_SM_WMS=true` tanpa `ETL_ENABLE_SM=true` juga ditolak (S2).
