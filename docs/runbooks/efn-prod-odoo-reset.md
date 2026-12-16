# Runbook: reset DB Odoo `efn-prod` lokal (tanpa demo Odoo) + backfill SMD & PB

Lingkup: env gladi lokal `efn-prod` (K25-06, compose project `efn-prod`, worktree `efn-platform-smd`). **Bukan** untuk
VPS/production. Pertama kali dijalankan 22 Nov 2026 (keputusan user: reset lalu backfill SMD + PB dari data ESB yang
**sudah** ditarik; tidak menarik data baru dari API ESB). Terkait: ADR-042 (migrasi ESB), `migrasi-esb-odoo.md`,
`demo-supermarket-seed.md`, `forecast-worker.md`, `dev-stack-boot.md` §3e.

Alasan reset 22 Nov: DB dibuat `--with-demo` sehingga ada company demo "My Company" dan produk furniture Odoo, dan admin
default-nya di company demo sehingga data PB hasil migrasi tidak terlihat.

`DC` = `docker compose -p efn-prod -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.forecast.yml
-f docker-compose.local-edge.yml -f docker-compose.prodlocal-urls.yml --env-file .env --env-file prod-local.overrides`
(dari `infra/compose` worktree efn-prod). Start/stop service ber-profile memakai `--profile '*'`.

## 0. Backup (wajib sebelum drop)
- `pg_dump -Fc efn_odoo`, `pg_dump -Fc efn_platform`, dan tar volume `efn-prod_odoo-data:/filestore/efn_odoo` disimpan
  **di luar repo**. Cek `pg_restore -l` bisa membacanya.
- Catat `ir_config_parameter` `efn_*`, user nyata beserta grupnya, dan pemilik API key.

## 1. Hentikan konsumen
`DC --profile '*' stop etl forecast-worker api-gateway insight-web insight-web-tls metabase metabase-tls
odoo-rpc-gateway odoo odoo-tls odoo-ws-tls`.
**Koordinasi:** kabari sesi/orang lain yang mungkin mengimpor ke efn-prod. Pada 22 Nov ada sesi lain yang mengimpor
histori PB secara paralel (lihat §5 catatan).

## 2. DB baru tanpa demo
`DROP DATABASE efn_odoo` lalu `CREATE DATABASE efn_odoo OWNER efn_odoo`. Lalu `odoo -i base` dan modul `efn_*`
yang sama, `--stop-after-init`, **tanpa** `--with-demo` (Odoo 19: tanpa flag = tanpa demo).
Cek: `select count(*) from ir_module_module where demo` = 0.

## 3. Rapikan company (odoo shell)
- Company 1 (`base.main_company`) tidak bisa dihapus: ganti nama menjadi "EFN Sistem (tidak dipakai)", keluarkan dari
  user nyata, lalu arsipkan. Holding `efn_setup_company.company_efn` juga diarsipkan (belum ada holding).
- Admin: default company PB (`efn_setup_company.company_fnb`), dengan allowed company = semua company nyata.
- Flag yang sebelumnya datang dari demo `account_tax_demo.xml`: `company_rtl` dan `company_bcr`
  `account_price_include='tax_included'`.

## 4. Backfill SMD
- Data SMD berada di file **demo** `efn_setup_supermarket`: muat 8 file demo sesuai urutan manifest dengan
  `convert_file(env, 'efn_setup_supermarket', f, {}, mode='init', noupdate=True, kind='demo')`, lalu
  `UPDATE ir_module_module SET demo=true WHERE name='efn_setup_supermarket'` (dibutuhkan skrip forecast & migrasi modul).
  Traceback warning dari convert_file tidak berarti gagal: cek hasilnya lewat SQL.
- `scripts/dev/seed_demo_supermarket.py` lewat `DC run --rm --no-deps -T odoo odoo shell -d efn_odoo --no-http`
  (±2 jam). Hasil 22 Nov: 400 produk, 3.650 pos.order (532.638 baris), 2.211 lot, 665 PO.
- Set ulang `efn_expiry_monitor.enabled=true`.

## 5. Backfill PB dari ClickHouse (data yang sudah ditarik, TANPA memanggil API ESB)
Ikuti `migrasi-esb-odoo.md` §2.6–§4.3. Gotcha yang muncul 22 Nov:
- User `efn_migration` hanya untuk company PB; set `efn_mig_esb.sales_line_months` = nilai `--sales-line-months`
  saat ekspor (24).
- Bulan yang dipecah `_p1`/`_p2` **wajib** divalidasi dalam satu panggilan `validate_import.py`, kalau tidak hasilnya
  `PARTS_INCOMPLETE` (SEC-197).
- Bundel `--step cutover` **tidak** menulis `efn_mig_esb.cutover_date.<PT>` kecuali importer diberi
  `"steps":["cutover-param"]` secara eksplisit di `EFN_MIG_ARGV`. Cek parameternya setelah impor.
- Impor histori bersifat "penulis terakhir menang" per slice bulan. Dua ekspor (parent berbeda) yang diimpor ke DB yang
  sama menghasilkan data campuran. Hasilnya tetap valid, tetapi `reconcile --final` harus dijalankan **per parent** dengan
  bulan milik parent itu, masing-masing dengan totals sendiri (`"steps":["totals"]`, `months` = bulan parent tersebut).
- Pemblokir `5b_sales_daily` berpola "kunci beda" (sumber: menu X, Odoo: produk kosong, nilai sama) = kode menu tidak ada
  di bundel master. Pastikan Σ net/qty per bulan identik; catat sebagai temuan data master.
- Saldo awal (stok/AR/AP) **tidak** dimuat (ADR-042, Q-ESB21).

## 6. Bersihkan turunan & pulihkan akses
- ClickHouse `efn_dwh`: TRUNCATE mart turunan Odoo dan `etl_watermark` (semua job Odoo). Tabel `*esb*`, `efn_esb.*`,
  dan tabel BFF (visitor/loyalty) **tidak** disentuh. Hapus `map_esb_odoo` yang `run_id`-nya bukan dari impor ini.
- `services/etl/sql/odoo-readonly-grants.sql` dijalankan ulang sebagai `efn_odoo` (3 NOTICE modul online wajar).
- User nyata dibuat ulang dengan grup yang sama. Hash password lama dipulihkan dari dump dengan SQL UPDATE, tanpa mencetak
  hash.
- Bot `efn_forecast_smd`/`efn_forecast_pb` + API key: Odoo 19 **mewajibkan tanggal kedaluwarsa** (pakai 35 hari).
  Tulis key ke `secrets/odoo_api_key_forecast_<pt>.txt` tanpa newline.

## 7. Nyalakan & verifikasi
- `DC --profile '*' up -d --no-deps --force-recreate odoo odoo-rpc-gateway`, lalu sidecar `odoo-tls odoo-ws-tls`.
  Setelah itu `api-gateway insight-web metabase etl forecast-worker`, lalu `insight-web-tls metabase-tls`. Sidecar TLS
  **wajib** di-recreate setelah service utamanya, kalau tidak hasilnya 502.
- Cek:
  - modul demo hanya `efn_setup_supermarket`;
  - company aktif tanpa "My Company";
  - `https://erp.efn.local:9443/web/login` = 200;
  - log ETL `status=ok` tanpa divergence;
  - batch forecast tanpa 401.
- Produk "chair/cabinet" di PB adalah item aset tetap asli dari ESB, bukan demo Odoo.
