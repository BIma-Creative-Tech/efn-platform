# G70 — Kontrak kerja efn-lead (Oriental Kopi + Insight Anomali Penjualan)

Status: **kontrak sementara efn-lead, 4 Des 2026.** Sumber kebenaran final = `docs/04` §34 + amandemen ADR-040/041
yang ditulis efn-architect dari dokumen ini. Bila agent menemukan kontrak ini salah atau bertabrakan dengan kode,
**laporkan ke efn-lead**, jangan mengubah kontrak sepihak.

## Keputusan pemilik proyek (4 Des 2026)

- K-G70-1: Brand baru **Oriental Kopi**, kunci brand `ok`, kode PT **`OK`**, nama PT **placeholder**
  (`PT Oriental Kopi (placeholder)`) sampai nama resmi diberikan.
- K-G70-2: Halaman anomali penjualan untuk **semua brand yang punya data OMS** (saat ini pb, imd, + ok).
- K-G70-3 (default efn-lead, disetujui implisit): eksekutif/Finance melihat semua cabang PT yang boleh diakses;
  kepala toko (kelas BR) hanya cabangnya; backfill Oriental Kopi sejak 2026-11-26; deploy efn-prod hanya dengan
  persetujuan eksplisit pemilik proyek; feature flag default OFF.
- K-G70-4: Login ESB Core akun Oriental Kopi **belum terverifikasi** (OMS Basic auth sudah). Jalur utama: brand
  diperlakukan normal (Core + OMS). Mode OMS-saja **tidak dibangun** sampai efn-lead memberi tahu hasil probe.

## Fakta data dari tarikan nyata Oriental Kopi (efn-reports, 3–4 Des 2026; JANGAN tulis angka klien ke repo)

- `sales-head` struk: `salesDate` (tanggal bisnis ESB, `YYYY-MM-DD`) bisa BERBEDA dari `salesDateIn`
  (contoh nyata: seluruh struk satu hari tercatat di salesDate hari sebelumnya karena end-day terlambat).
- `salesMenus[]`: `otherTax` (= % service charge), `otherTaxValue` (= nilai SC rupiah, terisi untuk baris menu),
  `otherTaxOnVat` (0/1), `vat` (% PB1), `vatValue` (PB1 rupiah), `total` = harga × qty (kotor, SEBELUM diskon struk)
  + SC + PB1 + **pajak lain yang tidak punya kolom** (PPN 11% merchandise). Diskon struk TIDAK ada per baris.
- Baris `statusName = 'Print Cancelled'` tidak dihitung ESB di subtotal (perlakukan sebagai batal untuk anomali).
- `extras[]` hanya membawa persen (`otherTax`, `vat`), tanpa nilai; extras TIDAK ikut diskon struk.
- Pembayaran gabungan: struk anak `parentLinkSalesNum` terisi + `paymentTotal = 0`, induk membayar total grup.
- Nomor struk (`billNum`) berurutan per cabang-hari (`<branch><yyyymmdd><nnnn>`); lubang urutan juga terjadi di hari
  normal (kemungkinan void) → anomali kelas **info**, bukan peringatan.
- Retail Oriental Kopi = `menuCategoryName IN ('MERCHANDISE','PACKAGING')` (dikonfirmasi pemilik proyek: barang
  kemasan & tas = PPN, bukan PB1, tanpa SC).

## A. esb-extract + ClickHouse (efn-data-ai-engineer)

1. Brand `ok`: `KNOWN_BRANDS`, `DEFAULT_COMPANY ok→OK`, `ALLOWED_COMPANY_CODES` + `OK`; tanpa CK default. Env turunan
   standar `ESB_USER_OK`, `ESB_PASSWORD_OK_FILE=/run/secrets/esb_core_password_ok`, `ESB_COMPANY_OK`. Compose,
   `.env.example`, `scripts/secrets.list` (`host:disabled`), test kontrak, `08-g20-entities.sql`, `22-g53` allowlist.
   Nama user ESB TIDAK ditulis di repo (SEC-180).
2. Retail per brand: env baru `ESB_OMS_RETAIL_CATEGORIES` (format `ok:MERCHANDISE|PACKAGING,pb:...`; default
   `ok:MERCHANDISE|PACKAGING`); runner OMS menulis `efn_dwh.dim_esb_oms_retail_category (brand, menu_category_name,
   _version)` ReplacingMergeTree tiap siklus master; validasi ketat (brand dikenal, nama kategori `[A-Z0-9 &/._-]{1,64}`).
3. Skema baru `infra/clickhouse/init/29-g70-esb-oms-anomaly.sql` (27/28 dipakai PR lain yang belum merge) —
   `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, idempoten:
   - `fact_esb_oms_bill`: `esb_sales_date Nullable(Date)` (salesDate ESB struk; NULL bila kosong/tak terbaca).
   - `fact_esb_oms_bill_line`: `other_tax_pct Decimal(9,4)`, `other_tax_value Nullable(Decimal(18,2))`
     (NULL bila sumber tidak mengirim nilai, mis. extras), `other_tax_on_vat UInt8`, `vat_pct Decimal(9,4)`.
   - Transform mengisi kolom baru; urutan `line_no` (§33.4) TIDAK berubah.
4. Backfill kolom baru untuk slice OMS yang sudah ada: perintah `oms-reparse --brand B --from D --to D` membaca
   `efn_esb.raw_doc` (payload sudah di-strip, otherTax* masih ada) → tulis ulang mart dengan `_version` baru
   (tanpa panggilan API). Untuk `ok` dipakai backfill OMS biasa sejak 2026-11-26.
5. View `efn_dwh` + wrapper `efn_insight` (row policy kelas BR = per cabang, ikut pola G69; DEFINER view +
   GRANT + `ESB_POLICY_VIEWS`/`ESB_POLICY_EXPECTED` + test hitungan diperbarui bersama). Batas hari bisnis =
   `sales_ts_in - INTERVAL 4 HOUR` (konstanta di view, didokumentasikan).
   - `v_esb_oms_anom_date_shift` (per struk final): brand, company_code, branch_id, branch_code, branch_name,
     sales_num, bill_num, esb_sales_date, business_date, sales_ts_in, sales_ts_out, visit_purpose_name,
     grand_total, payment_total. Baris = struk dengan `esb_sales_date != business_date`.
   - `v_esb_oms_anom_retail_sc` (per baris): kolom identitas struk + line_no, menu_code, menu_name,
     menu_category_name, menu_category_detail_name, qty, price, other_tax_pct, sc_value
     (= other_tax_value, atau `price*qty*other_tax_pct/100` dengan `sc_estimated=1` bila NULL), tax_on_sc
     (= sc_value × 0.11 bila baris punya pajak tersembunyi > Rp0,5 [PPN]; selain itu sc_value × vat_pct/100),
     over_total = sc_value + tax_on_sc. Baris = kategori retail brand (dim) AND sc > 0 AND baris tidak batal.
   - `v_esb_oms_anom_summary_gap` (per cabang-hari): dari `v_esb_oms_recon_daily`; baris bila |selisih jumlah struk|
     ≥ 1 atau |selisih grand total| ≥ Rp1.000.
   - `v_esb_oms_anom_payment_gap` (per grup pembayaran): grup = induk + anak `parentLinkSalesNum`; baris bila
     |Σ grand_total − Σ payment_total| > Rp100.
   - `v_esb_oms_anom_bill_seq_gap` (per cabang-hari, info): nomor urut yang hilang dari bill_num berpola standar.
   - `v_esb_oms_anomaly_daily` (ringkasan): brand, company_code, branch_id, branch_code, branch_name, day
     (= business_date untuk date_shift, sales_date ESB untuk lainnya), kind (`date_shift|retail_sc|summary_gap|
     payment_gap|bill_seq_gap`), severity (`warn|info`; bill_seq_gap = info), items UInt64, amount Decimal(18,2).

## B. Kode PT `OK` di semua lapisan (efn-odoo-functional → efn-odoo-engineer; lapisan non-Odoo efn-lead/bff)

- res.company placeholder di `efn_setup_company` (pola IMD/CUP: data XML + migrasi + pajak minimal), `efn_brand_code
  = 'OK'`, business type F&B.
- Semua lapisan pada `scripts/migration/tests/test_company_codes_layers.py` (efn_core, efn_insight insight_token
  `ESB_CODES/ESB_BRANDS/BRAND_COMPANY_CODES/_BRS_RE`, efn_legacy_history, etl entities, api-gateway loyalty/metrics,
  insight-web claims, postgres CHECK via migrasi baru, deploy-validate, migration mapping, ClickHouse 08-g20).
- **Batas token**: `MAX_CODES_V2 = 7` sudah penuh. Naikkan (usulan 12) di Odoo `insight_token.py` DAN insight-web
  `claims.ts` (v2 `> 7` → batas baru; v1 tetap) + test vektor; architect memastikan ukuran cookie tetap aman.
- `ESB_BRAND_SELECTION` efn_insight_esb_branch + efn_esb_identity ikut.

## C. insight-web (efn-frontend-engineer)

- Halaman `/anomalies` ("Anomali Penjualan"), grup nav F&B, feature flag `INSIGHT_G70_ENABLED` (string persis
  "true"; default false → halaman "Segera"), pola G68 (`lib/config.ts`, `proxy.ts`, `lib/page-filters.ts`, nav,
  personas). Persona exec + Finance: semua cabang dalam scope; persona Toko (BR): hanya cabangnya (row policy).
- Isi: kartu ringkasan per kind (items, amount) untuk rentang tanggal; tabel per cabang-hari; drill-down per kind
  ke view detail; ekspor CSV per detail (`lib/table-defs.ts`, `app/api/export/[name]/route.ts`).
- Penjelasan singkat per kind dalam Bahasa Indonesia (apa artinya, tindak lanjut). bill_seq_gap ditandai "info".
- Brand `ok`: `lib/brands.ts` (label "Oriental Kopi", warna baru — palet c1..c7 penuh, tambah c8 kontras AA),
  `lib/claims.ts` (bersama butir B).
- Tanpa angka klien di fixture/test (pakai data sintetis).

## Aturan umum

- Branch `feat/g70-oriental-kopi-anomaly`, worktree `E:\Projects\efn-platform-g70`. Jangan commit/push; efn-lead yang
  commit. Jangan sentuh `secrets/`.
- Test dijalankan di container (CLAUDE.md "Batasan lingkungan kerja"); laporkan perintah + hasil apa adanya.
- Laporan kerja ke `docs/agent-reports/<agent>.md` (bagian G70).
