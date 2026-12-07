# etl — PostgreSQL -> ClickHouse incremental

**Tujuan:** memuat data operasional ke data mart ClickHouse `efn_dwh` setiap 15 menit.
**ADR:** ADR-003 (batch 15 menit, D-02), ADR-007/D-06 (PostgreSQL source of truth), ADR-020 (ledger poin). Status `Proposed`.
**Risiko:** R-O03 (ETL membebani Odoo -> incremental + keyset + replica + statement_timeout), R-L01 (UU PDP -> hash member, geo dibulatkan).

## Job

| Job | Sumber | Target | Cursor |
|---|---|---|---|
| `competitor_prices` | `platform.price_hunter_report` (status akhir) | `competitor_prices` | `updated_at`, `id` |
| `loyalty_events` | `platform.loyalty_ledger` (append-only) | `loyalty_events` | `created_at`, `id` |
| `sales_fact_pos` (`ETL_ENABLE_ODOO=true`, kolom Odoo 19.0) | Odoo `pos_order_line` + `pos_order` | `fact_sales_line` | `l.write_date`, `l.id` |
| `privacy_erasure` (`ETL_ERASURE_ENABLED`, default `true`) | `platform.dsar_request` (`processing`, `clickhouse` ∈ `stores_pending`) | `ALTER TABLE ... DELETE` di `competitor_prices`, `loyalty_events` + publish `privacy.erasure.completed` | tiap siklus, sebelum job lain |
| `companies`, `gl_accounts`, `gl_lines`, `gl_lines_by_move` (`ETL_ENABLE_GL=true`, G12) | Odoo `res_company`, `account_account` (+ rel company), `account_move_line` + `account_move` | `dim_company`, `dim_gl_account`, `fact_gl_line` | `write_date` (`gl_lines_by_move`: `account_move.write_date`) |
| `audit_copy` (`ETL_AUDIT_COPY_ENABLED=true`, G12) | Odoo `efn_audit_log` + `efn_audit_log_line` | `audit_log_copy`, `audit_log_line_copy` (MergeTree append-only), `audit_recon_run` | id (keyset) + jendela settle/late |
| `pos_outlets`, `products`, `pos_payments` (`ETL_ENABLE_ODOO=true`, G13) | Odoo `pos_config`; `product_product`+`product_template`; `pos_payment`+`pos_payment_method` | `dim_outlet`, `dim_product`, `fact_pos_payment` | `write_date` (produk: `GREATEST(variant, template)`) |
| `loyalty_recon` (`ETL_LOYALTY_RECON_ENABLED`, default = `ETL_ENABLE_ODOO`, G14) | platform `loyalty_pos_earn`, `loyalty_ledger` (`pos_*`), `loyalty_reservation` + Odoo `pos_order`, baris Poin EFN, `efn_pos_loyalty_outbox`, `efn_pos_loyalty_reservation` | `loyalty_recon_run`, `loyalty_recon_finding` + log `EFN_LOYALTY_RECON_ETL` | harian (`ETL_LOYALTY_RECON_INTERVAL_SECONDS`), jendela 72 jam |
| `regions` + kolom `customer_region_code` di `sales_fact_pos` (`ETL_PARTNER_REGION_ENABLED`, default `false`, G21) | Odoo view `efn_etl.region` (master `efn.region`) dan `efn_etl.partner_region` (LEFT JOIN di `sales_fact_pos`) | `dim_region`, `fact_sales_line.customer_region_code` | `write_date`, `region_code` |
| `stock_snapshot` (`ETL_ENABLE_STOCK`, default = `ETL_ENABLE_ODOO`, G13) | Odoo `stock_quant` (lokasi internal) + `stock_lot` + `stock_warehouse_orderpoint` | `fact_stock_snapshot`, `fact_orderpoint_snapshot`, penanda `stock_snapshot_run` | snapshot penuh tiap `ETL_STOCK_SNAPSHOT_INTERVAL_SECONDS` (3600) + saat ganti tanggal WIB |

### Mart Fase 1 (Gelombang 13) — docs/01 §7 "ETL dasar + 3 dashboard Metabase"
Skema: `infra/clickhouse/init/04-fase1-marts.sql`. Dashboard: `infra/metabase/`.
- **Penjualan POS**: `fact_sales_line` + `order_id`, `is_refund` (`pos_order.is_refund` / `refunded_orderline_id`), `line_kind` (`product|discount|reward|points|tip`: produk "Poin EFN" = `default_code` di `ETL_POINTS_PRODUCT_CODES`, default `EFN-POINTS` — kontrak dengan modul POS loyalty; reward loyalty Odoo; produk diskon/tip `pos_config`), `discount_amount` (diskon persen baris, basis tanpa pajak). Metode bayar: `fact_pos_payment` (tanpa data kartu/nomor referensi). View: `v_pos_sales_daily`, `v_pos_outlet_daily`, `v_pos_sales_hourly`, `v_pos_payment_daily`.
- **Stok & kedaluwarsa**: snapshot penuh dalam satu transaksi `REPEATABLE READ READ ONLY` (Odoo menghapus quant nol, jadi incremental tidak cukup). Snapshot hanya terlihat setelah penanda `stock_snapshot_run` ditulis (snapshot setengah jadi tidak tampil). View: `v_stock_daily` (snapshot terakhir per tanggal), `v_stock_current`, `v_stock_expiring` (lot ≤ 7 hari, termasuk yang sudah lewat), `v_stock_below_reorder` (on-hand per gudang ≤ `product_min_qty`; Odoo memakai stok perkiraan per lokasi — pendekatan).
- **Price Hunter**: `v_price_index` = laporan valid yang termatch ke `dim_product` lewat `product_sku = default_code` atau nama dinormalisasi (lowercase, spasi dirapatkan); indeks = harga pesaing / `list_price` × 100, plus terhadap harga POS rata-rata 30 hari. `v_price_hunter_match_rate` menunjukkan porsi laporan yang bisa dipakai.
- **Backfill** kolom baru `fact_sales_line` setelah upgrade: tulis watermark epoch sebagai admin ClickHouse, `INSERT INTO efn_dwh.etl_watermark (job, watermark, rows_loaded, updated_at) VALUES ('sales_fact_pos', toDateTime64('1970-01-01 00:00:00', 6, 'UTC'), 0, now64(6, 'UTC'))` — siklus berikutnya memuat ulang semua baris (ReplacingMergeTree, idempoten).

### Heartbeat & dead-man (SEC-52 butir 1) — Gelombang 13
Setiap job + setiap siklus menulis satu baris log logfmt dan satu baris `efn_dwh.etl_job_run` (retensi 90 hari):

```
EFN_ETL_HEARTBEAT job=<job> status=<ok|error|partial> rows=<n> pages=<n> duration_ms=<n> watermark=<iso|-> ts=<iso>
```

`job` ∈ `cycle` (loop hidup; selalu `ok`), `competitor_prices`, `loyalty_events`, `sales_fact_pos`, `pos_outlets`, `products`, `pos_payments`, `companies`, `gl_accounts`, `gl_lines`, `gl_lines_by_move`, `stock_snapshot`, `audit_copy`, `audit_recon` (hanya saat rekonsiliasi jatuh tempo, default harian), `privacy_erasure` (`partial` bila ada request gagal). Nama job divalidasi `^[a-z0-9_]{1,64}$` (anti log injection). Alert yang diusulkan (Loki ruler, devsecops), contoh:
`absent_over_time({service="etl"} |= "EFN_ETL_HEARTBEAT" | logfmt | job="audit_copy" | status="ok" [1h])` (prod), `job="cycle"` 45m, `job="sales_fact_pos"` 45m, `job="stock_snapshot"` 3h, `job="audit_recon"` 26h. Kartu "Kesegaran data ETL" di Metabase membaca `v_etl_freshness`.

### Verifikasi sink audit + jangkar rantai (SEC-51/52) — Gelombang 14
`efn_etl/sink.py` + `efn_etl/loki.py`, dijalankan di dalam rekonsiliasi audit harian (`audit_recon`) bila
`ETL_AUDIT_SINK_ENABLED` (default: aktif bila `ETL_AUDIT_COPY_ENABLED=true` dan `LOKI_URL` di-set):
- Loki `query_range` lewat `LOKI_URL` (`https://loki:3100` = loki-tls) dengan mTLS: sertifikat klien CN `etl`
  (`LOKI_CLIENT_CERT_FILE`/`LOKI_CLIENT_KEY_FILE`), CA internal (`LOKI_CA_FILE`), hostname diverifikasi. Kunci HMAC dari
  `EFN_AUDIT_SINK_KEY_FILE` (>= 32 byte). Konfigurasi tidak lengkap = ETL gagal start (fail closed).
- Stream `{stream="efn_audit_sink"}` jendela `ETL_AUDIT_SINK_WINDOW_SECONDS` (default 25 jam): `sink_mac_invalid`
  (mac salah/null/JSON rusak), `sink_missing_log` (sink valid tanpa log di PG maupun salinan), `log_missing_sink` (log
  model kontrol/purge di PG, lebih tua dari settle, tanpa sink valid). Paginasi tidak lengkap = `sink_truncated` (alert).
- Stream `{stream="efn_audit_anchor", audit_event="chain_head"}` `ETL_AUDIT_ANCHOR_LOOKBACK_SECONDS` (8 hari):
  setiap (company, seq) yang pernah dijangkarkan dibandingkan dengan `row_hash` salinan saat ini — `anchor_mismatch`
  (ditulis ulang / dua hash untuk seq sama), `anchor_missing` (baris hilang), `anchor_absent` (tidak ada jangkar).
- Hasil masuk `EFN_AUDIT_RECON {json}` (kunci pertama tetap `max_log_id`; WARNING bila anomali atau `sink_error=1`
  = Loki/PG gagal) dan kolom baru `audit_recon_run` (`05-loyalty-recon.sql`). View `v_audit_recon_daily`.
- Batas: baris jangkar tidak ber-HMAC — jangkar palsu (injeksi log) hanya menimbulkan alarm palsu, tidak bisa
  menyembunyikan penulisan ulang. Sink dari proses Odoo di luar container utama (mis. `odoo shell` via `docker exec`)
  tidak tertangkap promtail -> `log_missing_sink` (benar: jalur itu memang tidak ter-sink).

### Rekonsiliasi loyalty ledger <-> pos.order (sisa SEC-61) — Gelombang 14
`efn_etl/loyalty_recon.py` (docstring = daftar lengkap `kind`). Critical (`anomalies`, alert): `earn_without_paid_order`
(order fiktif — tidak terlihat recon BFF), `paid_member_order_without_earn` (> `ETL_LOYALTY_RECON_SETTLE_HOURS`, 6),
`redeem_without_points_line`, `points_line_value_mismatch` (toleransi Rp1/baris), `points_line_without_redeem`,
`redeem_points_mismatch`, `reverse_without_refund_order`. Warning (`open_items`): outbox `hold`/`pending` menua
(`ETL_LOYALTY_RECON_AGED_HOURS`, 24), outbox `failed`, order/reservasi `review` menua (dalam
`ETL_LOYALTY_RECON_OPEN_DAYS`, 30). `ETL_LOYALTY_RECON_NOT_BEFORE` (ISO UTC) = go-live loyalty POS; order lama (tanpa
hook) tidak dibandingkan. Log: `<ts> (INFO|WARNING) efn_etl.loyalty_recon EFN_LOYALTY_RECON_ETL {"status":"ok",...}`
(ERROR `{"status":"error","error":"<Tipe>"}` bila gagal), tanpa PII: hanya kind, kode PT, hitungan, id order Odoo / id
ledger sampel. Tabel `loyalty_recon_run` (penanda, ditulis terakhir) + `loyalty_recon_finding`, retensi 400 hari; view
`v_loyalty_recon_latest`, `v_loyalty_recon_daily`. Grant Odoo baru: `sql/odoo-readonly-grants.sql` bagian G14.

### Redeem poin = pembayaran Poin EFN (docs/04 §9.9 K-18-1/K-18-6, Odoo E-30) — Gelombang 18
`ETL_LOYALTY_POINTS_MODE` = `payment` (**default sejak SEC-114 / L-25b**; butuh E-30 + grant `efn_is_loyalty_points` dari
`sql/odoo-readonly-grants.sql`) | `product` (redeem = baris produk Poin EFN, hanya data historis pra-E-30; **ditolak di
production** oleh ETL dan `deploy-validate`). Mode `payment`:
- kind `redeem_without_points_line`, `points_line_value_mismatch`, `points_line_without_redeem` memakai pembayaran
  metode `pos_payment_method.efn_is_loyalty_points` (toleransi `ETL_LOYALTY_POINTS_TOLERANCE_IDR`, default 0, 0..1000);
  order tanpa pembayaran Poin EFN jatuh ke baris produk lama (order pra-E-30 di jendela lookback, toleransi Rp1 x baris)
  sehingga tidak ada `redeem_without_points_line` palsu; order itu juga dikeluarkan dari perbandingan harian;
- **K-18-6 harian**: per PT x hari WIB yang sudah utuh + settle, Σ `pos.payment` Poin EFN (refund negatif) =
  Σ `value_idr` reservasi committed − Σ `points_restored_value`. Sisi BFF diatribusikan ke hari/PT order Odoo
  (`order_ref` = `pos.order.uuid`), sehingga commit BFF lewat tengah malam (order offline) tidak memicu alarm palsu.
  Beda → kind critical `points_payment_daily_mismatch` di log `EFN_LOYALTY_RECON_ETL` (WARNING, kunci `points_daily`)
  dan `loyalty_recon_finding`; semua hari ditulis ke `loyalty_points_daily` / view `v_loyalty_points_daily` (dashboard);
- **SEC-118**: per order refund, `points_restored_value` (Rupiah dari Odoo) − `points_restored` x `LOYALTY_POINT_VALUE_IDR`
  (poin yang benar-benar dikembalikan BFF, `platform.loyalty_pos_reverse`) harus di [0, nilai 1 poin) = sisa pembulatan
  floor BFF. Di luar itu -> kind critical terpisah `points_restore_value_mismatch` (sampel id order refund Odoo), kunci
  log `points_daily.restore_mismatched`, kolom `bff_restored_points_idr` / `restore_value_mismatched` di
  `loyalty_points_daily`. Env `LOYALTY_POINT_VALUE_IDR` (default 100, 1..10^9) **harus sama** dengan BFF.
- `fact_pos_payment.is_loyalty_points` = 1 untuk pembayaran Poin EFN (mode `product`: selalu 0).
**Ketergantungan BFF (usulan kontrak, belum ada):** `platform.loyalty_pos_reverse` (`refund_order_ref`,
`original_order_ref`, `company_code`, `points_restored_value` bigint, `created_at`) + grant SELECT kolom ke `efn_readonly`.
Tanpa tabel itu mode `payment` gagal di siklus recon (heartbeat `loyalty_recon` error), job lain tetap jalan.

### Penjualan per wilayah domisili (ADR-036 §0.7, docs/04 §13.2 E-38b) — Gelombang 21
`efn_etl/region.py`. Alamat/kota/kode pos partner terenkripsi (ADR-036), jadi laporan per wilayah memakai kode kab/kota
Kemendagri `res.partner.efn_region_id` (modul `efn_region`, plaintext, ±500 nilai — kebocoran yang diterima Q-PII10).
- **Sumber**: view `efn_etl.partner_region(partner_id, company_id, region_code)` dan `efn_etl.region(region_code, name,
  state_code, state_name, active, write_date)` milik `efn_odoo`, dibuat `sql/odoo-readonly-grants.sql` bagian G21
  (bersyarat: dilewati sampai `efn_region` terpasang). `efn_etl` hanya `SELECT` pada kedua view; **tidak** ada grant ke
  `res_partner`/`efn_region` (K-36-5). Kolom yang dibaca view: `res_partner.id, company_id, efn_region_id`;
  `efn_region.code, name, state_id, active, write_date`; `res_country_state.code, name`. Tidak ada kolom terenkripsi,
  blind index, atau token nama.
- **Mart**: `fact_sales_line.customer_region_code` (LEFT JOIN view di job `sales_fact_pos` = wilayah **saat baris
  dimuat**; '' = tanpa member/tanpa wilayah/kode tidak valid) + `dim_region` (`09-g21-region.sql`). Tidak ada tabel
  partner -> wilayah di ClickHouse (minimisasi). View Metabase `v_pos_sales_region_daily` (tanpa `customer_id`);
  kartu "Penjualan per wilayah domisili pembeli" di dashboard Penjualan Harian Outlet.
- **Aktivasi**: pasang `efn_region` -> jalankan ulang grant -> `ETL_PARTNER_REGION_ENABLED=true` (butuh
  `ETL_ENABLE_ODOO=true`; gagal start bila tidak). Backfill wilayah baris lama = reset watermark `sales_fact_pos` (lihat
  "Backfill" G13) — memakai wilayah partner **saat ini**.
- Koneksi PostgreSQL ETL memaksa `search_path=public`: nama skema `efn_etl` = nama role, sehingga `"$user"` di
  search_path bawaan akan me-resolve nama tak berkualifikasi ke skema view.

### Poin online + KPI dapur KDS (docs/04 §14.B, §14.C.5) — Gelombang 22
Risiko yang dimitigasi: R-B05/R-B06 (fraud/salah saji poin), SEC-61 (rekonsiliasi dua sumber kebenaran). ADR-020
(liabilitas poin per PT), ADR-032 (F&B online lewat SO + KDS), ADR-036 (minimisasi PII).
- **Rekonsiliasi poin online** (`efn_etl/loyalty_recon_online.py`, dipanggil di job `loyalty_recon` bila
  `ETL_LOYALTY_RECON_ONLINE_ENABLED=true`): ledger BFF `source='online'` (`online_redeem|restore|earn|reverse`,
  `source_ref = part_id`; kolom efn_readonly lama, tanpa hash member) vs view Odoo `efn_etl.online_points_payment`
  (pembayaran jurnal Poin EFN di faktur [+] / nota kredit refund [−] SO online) dan `efn_etl.online_order_ref`
  (state bagian, jumlah refund non-gagal). Temuan critical `online_points_payment_mismatch`,
  `online_points_restore_mismatch` (sisa pembulatan floor < nilai poin per refund diterima, pola SEC-118),
  `online_earn_without_picked_up`, `online_reverse_without_refund` -> ikut `anomalies` (alert
  `EfnLoyaltyEtlReconAnomaly` yang ada). Baris harian `loyalty_points_daily.channel='online'`; view
  `v_loyalty_points_daily_total` = persamaan kontrak §14.C.5 (POS + online per PT x hari). Bagian yang punya aktivitas
  setelah batas jendela (belum settle) ditunda ke run berikutnya.
- **KPI dapur** (`efn_etl/kds.py`, `ETL_ENABLE_KDS=true`): `efn_kds_ticket` -> `fact_kds_ticket` (durasi antre/masak/
  tunggu/saji, status, rush, cetak offline, hitungan baris; tanpa label meja, nomor antrean, catatan, nama produk),
  `efn_kds_station` -> `dim_kds_station`. Kanal `online` (tiket SO E-29a, kolom `efn_online_order_id`) hanya dibaca bila
  `ETL_KDS_ONLINE_ENABLED=true` (setelah `efn_online_kds_bridge` terpasang). View Metabase `v_kds_ticket_daily`
  (rata-rata/p50/p90 waktu tunggu, tiket terlambat vs `late_minutes` stasiun **saat ini**), `v_kds_ticket_hourly`.
- **Waste & yield CK** (`efn_etl/waste.py`, `ETL_ENABLE_WASTE=true`, G32 docs/04 §21, K25-08): `stock_scrap` (done +
  alasan utama, nilai valuasi Odoo) -> `fact_scrap`; `mrp_production` (rencana/aktual, yield/by-product/varians/alert
  tersimpan Odoo) -> `fact_mo_yield`; bahan baku MO (`stock_move`, rumus `_efn_variance_rows`) -> `fact_mo_component`
  (kursor `write_date` + kunci `MO:produk`); alasan, ambang `efn_ck_*` PT, gudang -> `dim_scrap_reason`,
  `dim_ck_threshold`, `dim_warehouse`. Baris yang tidak lagi `done` ditulis `is_done=0`. Tanpa partner/pelaku/dokumen/
  lot. View `v_waste_daily`, `v_waste_warehouse_daily`, `v_mo_yield`, `v_mo_yield_daily` (yield tertimbang),
  `v_mo_component_variance`; dashboard Metabase **Waste & Yield CK**. Butuh `efn_ck_production` + grant G32 (bersyarat).
  Odoo menghapus tiket > 90 hari (autovacuum); salinan mart tetap (tanpa PII).
- **Histori penjualan ESB untuk forecast** (`efn_etl/forecast.py` job `fc_legacy_sales`,
  `ETL_ENABLE_FORECAST_LEGACY=true` + `ETL_ENABLE_FORECAST=true`, G46 docs/04 §28.2a, L-165): Odoo
  `efn_legacy_sales_daily` (G43; menu ESB sudah dipetakan, hari < cutover) -> `fact_legacy_sales_daily` (qty saja,
  tanpa nama/rupiah) -> bagian dari `v_fc_sales_daily` (hari x gudang yang sudah punya POS Odoo memakai POS saja).
  Butuh `efn_legacy_history` + grant G46. Setelah impor ulang histori di Odoo: hapus baris PT itu di
  `fact_legacy_sales_daily` dan reset watermark `fc_legacy_sales` (penghapusan tidak terbaca cursor).
- **Forecast supermarket** (`efn_etl/forecast.py`, `ETL_ENABLE_FORECAST=true`, G44 ADR-046 Proposed, docs/04 §28.1,
  R-T21): `stock_warehouse` (+ kode gudang & kode PT) -> `dim_fc_warehouse`; `efn_forecast_calendar` -> `dim_calendar`;
  `efn_forecast_run` -> `dim_forecast_run`; `efn_forecast_daily` -> `fact_forecast_daily` (riwayat semua run). Harian:
  `fact_forecast_accuracy` = per SKU x gudang x minggu (Senin, WIB) dari run `ok` (kind `daily`) TERAKHIR yang dibuat
  sebelum tanggalnya (lead >= 1 hari) vs penjualan POS `v_fc_sales_daily`; WAPE = Σ|F−A|/ΣA, bias = Σ(F−A)/ΣA, MAPE
  hanya hari dengan penjualan; jumlah mentah disimpan agar bisa diagregasi ulang. Minggu yang sudah selesai dihitung
  ulang `ETL_FORECAST_ACCURACY_WEEKS` (default 2) setiap hari (versi `computed_at`). **Skema Odoo v2 = asumsi** (model
  dibangun paralel; cocokkan SQL di `forecast.py` + grant G44 sebelum flag dinyalakan). Worker forecast membaca view
  `efn_forecast.*` (user `efn_forecast_reader`, `access/forecast-access.sql`), tidak menulis ClickHouse.
- **Grant / view Odoo**: `sql/odoo-readonly-grants.sql` bagian G22 (bersyarat; jalankan ulang setelah modul terpasang).
  ClickHouse: `infra/clickhouse/init/10-g22-kds-online-points.sql`, akses di `access/etl-access.sql` +
  `access/metabase-access.sql`.
- **Observability poin hangus (W-17, §14.D.9)**: dashboard Grafana `efn-loyalty-expiry.json` (metrik BFF
  `efn_loyalty_expiry_total`, `efn_loyalty_expired_points_total`, `efn_loyalty_expiry_notice_failed_total` + heartbeat
  `EFN_LOYALTY_EXPIRY_RUN`); alert run di `loki-rules/efn-loyalty.yml` (devsecops), alert notifikasi gagal di
  `alert-rules.yml` grup `efn-loyalty-expiry`.

### Erasure DSAR (docs/04 §8.4)
`efn_etl/erasure.py`: per request hitung baris `user_hash`/`member_hash` cocok → `ALTER TABLE ... DELETE` (mutation, `mutations_sync=2`; menghapus fisik, bukan sekadar mask seperti lightweight `DELETE`) → verifikasi `count()=0` → publish `{schema_version: 2, idempotency_key: "erasure:<request_id>:clickhouse", request_id, store: "clickhouse"}` (amqps, user `efn-etl`, properti `user_id`/`message_id`). Belum 0 / error → request tetap `processing`, diulang siklus berikutnya. Hash yang sedang dihapus dikecualikan dari job incremental pada siklus itu (overlap window tidak memuat ulang); bila `dsar_request` tidak terbaca, job ber-hash dilewati (fail closed). ETL tidak mendeklarasikan queue (milik BFF).

### Mart konsolidasi GL (F-19, docs/08 §5.3) — Gelombang 12
`efn_etl/gl.py`. Semua state baris jurnal dimuat (draft/posted/cancel, versi `GREATEST(line.write_date, move.write_date)`), dua cursor (baris & header) ke `fact_gl_line` (`ReplacingMergeTree`, partisi per company karena tanggal draft bisa berubah). `partner_id` hanya dipakai untuk menandai inter-company (`ic_company_id` = company grup lawan); label baris/`ref` tidak dibaca. View `v_gl_consolidated` (Metabase): per bulan, tahun fiskal (dari `fiscalyear_last_month/day`), company, akun (kode per company dari `code_store`), `is_intercompany`, `balance` dan `balance_after_elimination`; hanya `posted`. Konsolidasi grup = SUM `balance_after_elimination` per `account_code` lintas company. **Tidak** masuk semantic layer Text-to-SQL (laporan keuangan lintas PT tanpa pembatasan per company; keputusan Q-6).

### Enam entitas (W-32, docs/04 §12.1, ADR-001 revisi 18 Okt) — Gelombang 20
`efn_etl/entities.py` (logika murni): `COMPANY_CODES` = `EFN, GL, PB, BCR, BCF, WTZ, FARM, SMD` (WTZ sejak G24 §16.1; SMD = PT Supermarket Demo, retail, G44 §12.1 revisi 18 Nov 2026); kode lama `RTL`/`FNB` **ditolak** (fail closed) di `loyalty_events.company_code` dan `dim_company`. `dim_company` bertambah `business_type` (`EFN`→holding, `GL`/`BCR`→retail, `PB`/`BCF`→fnb, `FARM`→farm; company tanpa kode → '') dan `brand_group` (`BCR`+`BCF` = `BACHA`). DDL + view di `infra/clickhouse/init/08-g20-entities.sql` (view `v_gl_consolidated` dipindah dari 03 karena membaca kolom baru):
- `v_gl_consolidated` bertambah `business_type`, `brand_group`, `counterparty_brand`, `ic_relation` (`tp_holding` = Holding↔PT, `tp_bacha` = BCR↔BCF, `non_tp` = pasangan lain/Q-AD1-1, `unknown` = kode company lawan tidak dikenal). **Eliminasi tetap untuk semua pasangan** (semua baris ber-`ic_company_id`); label hanya untuk rekonsiliasi dasar harga.
- `v_gl_ic_recon`: per bulan × pasangan tak berurut, `balance_a`, `balance_b`, `net_balance` (≠ 0 = selisih eliminasi yang perlu dijelaskan Finance).
- Tidak ada migrasi: DB dev dibuat ulang; ledger dev lama ber-`RTL`/`FNB` membuat halaman `loyalty_events` gagal (buang sesuai `docs/runbooks/dev-reset.md`). Rumus `ic_relation` dicerminkan di SQL; `tests/test_entities.py` memeriksa keselarasan.

### Salinan audit tamper-evident (ADR-031, SEC-43) — Gelombang 12
`efn_etl/audit.py` (logika murni) + `audit_job.py`. Setiap log Odoo disalin sekali (append-only) dengan `payload_hash = sha256(canonical_row)` (kolom log + digest baris) dan `row_hash = sha256(prev_hash || payload_hash)` berantai per company (`chain_company`, `chain_seq`). Late commit (id kecil commit belakangan) disalin dengan `ingest_kind=late`; log baru disalin setelah `ETL_AUDIT_SETTLE_SECONDS`. Kepala rantai dicatat ke log `EFN_AUDIT_CHAIN_HEAD` (Loki = jangkar eksternal). Isi log orang / baris ter-mask / ref ke model orang **tidak** disalin (hanya hash) agar erasure UU PDP di Odoo tidak tertahan di salinan. User ClickHouse `efn_etl` hanya `SELECT, INSERT` pada tabel ini (tanpa ALTER/DELETE/TRUNCATE/DROP/OPTIMIZE — diverifikasi ditolak 497 di dev).

Rekonsiliasi (`ETL_AUDIT_RECON_INTERVAL_SECONDS`, default harian) -> baris `audit_recon_run` + log `EFN_AUDIT_RECON {json}` (level WARNING bila anomali):

| Kelas | Arti | Alert |
|---|---|---|
| `retention` | log hilang di PG, umur ≥ 365 hari, dalam anggaran total catatan purge `retensi: N log` | tidak |
| `erasure` | log model orang hilang, ada purge `erasure: N log` model itu setelah log dibuat, dalam anggaran N | tidak |
| `erasure_redacted` | baris log kini kosong total (pola `_efn_audit_purge_records`) dan ada purge erasure | tidak |
| `unexplained` | hilang di luar pola di atas, termasuk log `purge` / model kontrol (tidak pernah dihapus sah) | **ya** |
| `modified` | isi log/baris di PG berbeda dari hash saat disalin | **ya** |
| `unseen` | ada di PG (id ≤ max tersalin) tetapi tidak di salinan (sisipan backdated / commit sangat terlambat) | **ya** |
| `chain_problems` | rantai salinan rusak (baris salinan diubah/dihapus admin ClickHouse) | **ya** |

Kebijakan: gap id **di PostgreSQL sendiri** (sequence) bukan indikasi — rollback transaksi Odoo menghabiskan id; yang dibandingkan hanya log yang pernah tersalin. Log yang dihapus sebelum sempat disalin (< settle + interval) tidak terdeteksi oleh salinan; jalur itu ditutup sink Loki `EFN_AUDIT_SINK` untuk model kontrol. Alert Loki yang diusulkan (devsecops): `{service="etl"} |= "EFN_AUDIT_RECON" |= "WARNING"` dan `|= "job=audit_copy gagal"`.

### Retensi (G18/W-19, PDP v7 §0a/§3 — Q-6/Q-49, Q-P7, Q-P8)
Diterapkan `infra/clickhouse/clickhouse-init.sh` setiap deploy (idempoten; env di service `clickhouse-init`):

| Env | Default | Rentang | Efek |
|---|---|---|---|
| `CH_MART_RETENTION_YEARS` | **10** (sebelumnya 5) | 1..30 | TTL baris semua mart (`competitor_prices`, `loyalty_events`, `fact_sales_line`, `fact_pos_payment`, snapshot stok) |
| `CH_PSEUDONYM_RETENTION_YEARS` | **5** | 1..`CH_MART_RETENTION_YEARS` | TTL kolom: `competitor_prices.user_hash` & `loyalty_events.member_hash` -> `''`, `fact_sales_line.customer_id` -> NULL |
| `CH_GEO_RETENTION_DAYS` | **90** | 1..3650 | TTL kolom: `competitor_prices.geo_lat/geo_lng` -> NULL |

- Penafsiran Q-P7 vs Q-6 (rencana G18 §3): *baris fakta 10 th, kolom pseudonim dikosongkan setelah 5 th*.
- TTL kolom diterapkan server saat merge. Bila definisi TTL berubah, init menjalankan `MATERIALIZE TTL` sekali per
  tabel (mutation async) agar part lama ikut diproses; deploy ulang dengan env sama = tanpa mutation.
- **Lapisan kedua di ETL** (`efn_etl/jobs.py` `AgeOut`): baris yang dimuat (ulang) sudah dikosongkan saat transformasi
  bila melewati batas yang sama, sehingga backfill tidak menghidupkan kembali hash/lokasi lama sampai merge berikutnya.
  ETL membaca env yang **sama** (`CH_PSEUDONYM_RETENTION_YEARS`, `CH_GEO_RETENTION_DAYS`) — set di service `etl` juga.
- `loyalty_events` kini `ORDER BY (event_id)` (TTL kolom tidak boleh pada kolom kunci; diuji 24.8.14) + skip index
  `bloom_filter` pada `member_hash` untuk erasure. Volume lama dimigrasi otomatis oleh init (salin -> `EXCHANGE TABLES`
  -> salin baris jendela migrasi -> `DROP` tabel lama). **Hentikan `etl` selama deploy pertama yang memuat migrasi ini**
  (rekomendasi; ETL yang tetap jalan sudah diuji di dev tanpa kehilangan baris).
- Sumber PostgreSQL: `platform.price_hunter_report.geo_*` di-NULL setelah 90 h oleh job retensi **BFF** (pemilik
  tabel, `PRICE_HUNTER_GEO_RETENTION_DAYS`), dengan `updated_at` diperbarui sehingga ETL membawa versi tanpa lokasi.
- Salinan audit: `CH_AUDIT_COPY_RETENTION_YEARS` (default 10, 2..30) — tidak diubah. `fact_gl_line` tanpa TTL (arsip keuangan).

### Chain epoch salinan audit — restore DB Odoo (Gelombang 18)
Setelah DB Odoo dipulihkan, id `efn.audit.log` mundur; tanpa epoch, log baru ber-id ≤ watermark tidak pernah tersalin.
`efn_etl/audit.py` `decide_epoch` + `audit_job.resolve_epoch` (setiap siklus, sebelum penyalinan):
- **Penanda runbook**: `ir.config_parameter` `efn_audit.chain_epoch` (`^[A-Za-z0-9_.:-]{1,64}$`), dibaca lewat view
  baris-tunggal `efn_etl_audit_epoch` (`sql/odoo-readonly-grants.sql`; efn_etl tidak punya akses ke
  `ir_config_parameter`). Penanda berubah -> **epoch baru**: rantai hash dari GENESIS + watermark baru, seluruh log
  sumber disalin ulang; salinan epoch lama tetap (bukti) dan rantainya tetap diverifikasi rekonsiliasi.
- **Deteksi otomatis**: `max(id)` sumber < watermark epoch (`id_regressed`), atau log tersalin terbaru (bukan model
  orang) ada di sumber dengan identitas lain (`create_date`/model/operasi; `head_reused` = id dipakai ulang).
  Tanpa perubahan penanda -> **diblokir**: ERROR `EFN_AUDIT_EPOCH {"event":"divergence_blocked",...}`, heartbeat
  `audit_copy` error, tidak ada penyalinan sampai runbook mengubah penanda. Log terbaru yang hanya HILANG (tanpa id
  mundur) bukan restore: penyalinan lanjut, rekonsiliasi menandai `unexplained`.
- `ETL_AUDIT_EPOCH_AUTO=true` (default false; **ditolak di production**) = epoch baru otomatis saat divergensi (reset DB
  dev). `ETL_AUDIT_EPOCH_ANCHORS` (20) = jumlah log terbaru yang dicek identitasnya.
- Epoch baru: WARNING `EFN_AUDIT_EPOCH {"event":"new_epoch","epoch":N,"reason":"marker",...}` (alert Loki yang
  diusulkan: `|= "EFN_AUDIT_EPOCH"`). Riwayat: tabel `audit_chain_epoch`; kolom `chain_epoch` di `audit_log_copy`,
  `audit_log_line_copy`, `audit_recon_run` (`infra/clickhouse/init/07-audit-epoch.sql`). Jangkar Loki epoch ≥ 1:
  `EFN_AUDIT_CHAIN_HEAD {"company":..,"seq":..,"row_hash":"..","epoch":N}` (epoch 0 = format lama).
- Runbook restore (setelah DB pulih, sebelum ETL jalan lagi): jalankan ulang `sql/odoo-readonly-grants.sql`, lalu
  `odoo shell`: `env['ir.config_parameter'].sudo().set_param('efn_audit.chain_epoch', 'restore-<UTC>'); env.cr.commit()`
  (lewat ORM agar tercatat di log audit sebagai model kontrol).

### Grant Odoo
`sql/odoo-readonly-grants.sql` — grant kolom minimum + index `(write_date, id)`; dijalankan devsecops pasca-install/upgrade Odoo sebagai `efn_odoo`.

Mekanisme: watermark per job di tabel ClickHouse `etl_watermark` (dibaca `argMax`). Run mulai dari `watermark - 5 menit` (overlap untuk late commit), lalu halaman keyset `(_cursor_ts, _cursor_key) > cursor ORDER BY ... LIMIT ETL_BATCH_SIZE`. Watermark ditulis setelah insert halaman sukses. Target `ReplacingMergeTree(<versi>)`, jadi baris yang terbaca ulang tidak menggandakan data setelah merge/`FINAL`; query analitik memakai view ber-`FINAL` (`infra/clickhouse/init/02-loyalty-etl.sql`).

PDP (SEC-16, docs/04 §7.2): ETL **tidak memegang `otp_pepper`** dan tidak menghitung hash. `competitor_prices.user_hash` disalin dari `platform.price_hunter_report.user_hash`, `loyalty_events.member_hash` dari `platform.loyalty_ledger.member_ref_hash` — keduanya sudah dihitung BFF dengan rumus §1 sehingga tetap bisa di-join. Nilai yang bukan hex sha256 64 karakter (mis. nomor HP dari skema lama) membatalkan halaman (fail closed, watermark tidak maju). Kolom `*_enc` dan `user_id` tidak pernah dibaca. Hash tetap data pribadi pseudonim menurut UU PDP. Koordinat dibulatkan 3 desimal. `loyalty_events.company_code` = PT penanggung liabilitas poin (ADR-020).

## Enkripsi in transit (docs/04 §7.1)

- PostgreSQL: `sslmode=verify-full` + `sslrootcert` CA internal (`PG_SSLMODE`, `PG_SSLROOTCERT`; Odoo replica `ODOO_PG_SSLMODE`/`ODOO_PG_SSLROOTCERT`, default ikut `PG_*`).
- ClickHouse: HTTPS `8443`, `verify=True`, `ca_cert=CH_CA_FILE` (bukan bundle certifi).
- RabbitMQ: `amqps://efn-etl@rabbitmq:5671` + `AMQP_TLS_CA_FILE` (hanya bila erasure aktif).
- ETL **gagal start** (`TlsConfigError`) bila TLS tidak terkonfigurasi/CA tidak terbaca. Plaintext hanya `EFN_ALLOW_PLAINTEXT=true` dengan `APP_ENV` ∈ {dev, development, local, test, ci}; `APP_ENV` kosong = production (SEC-27).

## Konfigurasi

| Env | Default |
|---|---|
| `APP_ENV`, `EFN_ALLOW_PLAINTEXT` | —, `false` |
| `PG_HOST`, `PG_PORT`, `PG_USER`, `PG_PASSWORD_FILE`, `PG_DB` (fallback `PLATFORM_DB`) | `postgres`, `5432`, `efn_etl`, secret `pg_password_etl`, `efn_platform` |
| `PG_SSLMODE`, `PG_SSLROOTCERT` | `verify-full`, `/run/secrets/efn_ca_crt` |
| `ODOO_PG_HOST`, `ODOO_PG_PORT`, `ODOO_PG_USER`, `ODOO_PG_PASSWORD_FILE`, `ODOO_DB`, `ODOO_PG_SSLMODE`, `ODOO_PG_SSLROOTCERT` | ikut `PG_*`; `efn_odoo` — arahkan ke read replica di produksi |
| `ETL_ENABLE_ODOO` | `false` |
| `ETL_ENABLE_GL` | `false` (butuh grant G12) |
| `ETL_PARTNER_REGION_ENABLED` | `false` (butuh `efn_region` + grant G21 + `ETL_ENABLE_ODOO=true`) |
| `ETL_LOYALTY_RECON_ONLINE_ENABLED` | `false` (G22; butuh recon aktif + mode `payment` + view G22) |
| `ETL_ENABLE_KDS`, `ETL_KDS_ONLINE_ENABLED` | `false`, `false` (G22; butuh `ETL_ENABLE_ODOO` + grant G22; online setelah E-29a) |
| `ETL_ENABLE_WASTE` | `false` (G32; butuh `ETL_ENABLE_ODOO` + `efn_ck_production` + grant G32) |
| `ETL_ENABLE_FORECAST_LEGACY` | `false` (G46; butuh `ETL_ENABLE_FORECAST` + `efn_legacy_history` + grant G46) |
| `ETL_ENABLE_FORECAST`, `ETL_FORECAST_ACCURACY_WEEKS`, `ETL_FORECAST_ACCURACY_INTERVAL_SECONDS` | `false`, `2` (1..12), `86400` (G44; butuh `ETL_ENABLE_ODOO` + model v2 `efn_demand_forecast` + grant G44) |
| `ETL_AUDIT_COPY_ENABLED`, `ETL_AUDIT_SETTLE_SECONDS`, `ETL_AUDIT_LATE_WINDOW_SECONDS`, `ETL_AUDIT_BATCH_SIZE` | `false`, `600`, `86400`, `2000` |
| `ETL_AUDIT_RECON_INTERVAL_SECONDS`, `ETL_AUDIT_RECON_CONTENT` | `86400`, `true` (bandingkan hash isi; `false` = hanya id) |
| `ETL_AUDIT_SINK_ENABLED`, `LOKI_URL`, `LOKI_CA_FILE`, `LOKI_CLIENT_CERT_FILE`, `LOKI_CLIENT_KEY_FILE`, `EFN_AUDIT_SINK_KEY_FILE` | aktif bila audit copy + `LOKI_URL`; secret `tls_etl_crt/key`, `efn_audit_sink_key` |
| `ETL_AUDIT_SINK_WINDOW_SECONDS`, `ETL_AUDIT_ANCHOR_LOOKBACK_SECONDS` | `90000`, `691200` |
| `ETL_LOYALTY_RECON_ENABLED`, `ETL_LOYALTY_RECON_INTERVAL_SECONDS`, `ETL_LOYALTY_RECON_LOOKBACK_HOURS`, `ETL_LOYALTY_RECON_SETTLE_HOURS`, `ETL_LOYALTY_RECON_AGED_HOURS`, `ETL_LOYALTY_RECON_OPEN_DAYS`, `ETL_LOYALTY_RECON_NOT_BEFORE` | `ETL_ENABLE_ODOO`, `86400`, `72`, `6`, `24`, `30`, — |
| `CH_HOST`, `CH_PORT`, `CH_USER`, `CH_PASSWORD_FILE`, `CH_DATABASE`, `CH_SECURE`, `CH_CA_FILE` | `clickhouse`, `8443`, `efn_etl`, secret `clickhouse_password_etl`, `efn_dwh`, `true`, `/run/secrets/efn_ca_crt` |
| `ETL_INTERVAL_SECONDS`, `ETL_OVERLAP_SECONDS`, `ETL_BATCH_SIZE`, `ETL_MAX_PAGES_PER_RUN` | `900`, `300`, `5000`, `200` |
| `ETL_STATEMENT_TIMEOUT_MS`, `ETL_RUN_ONCE`, `LOG_LEVEL` | `300000`, `false`, `INFO` |
| `ETL_ERASURE_ENABLED`, `ETL_ERASURE_BATCH_SIZE`, `ETL_ERASURE_MUTATION_TIMEOUT_SECONDS` | `true`, `100`, `600` |
| `AMQP_URL`, `RABBITMQ_PASSWORD_FILE`, `AMQP_TLS_CA_FILE` | `amqps://efn-etl@rabbitmq:5671`, secret `rabbitmq_password_etl`, `/run/secrets/efn_ca_crt` |

Koneksi PostgreSQL memakai `default_transaction_read_only=on`, `TimeZone=UTC`. User `efn_etl` (anggota `efn_readonly`, grant level kolom; butuh `price_hunter_report.user_hash` dan `loyalty_ledger.company_code`). Hak ClickHouse user `efn_etl`: `infra/clickhouse/access/etl-access.sql`.

## G50: perilaku visitor supermarket (ADR-047 Proposed, docs/04 §28.6/§28.7, L-152..L-155)

Kode: `efn_etl/behavior.py`. DDL: `infra/clickhouse/init/16-g50-behavior.sql`. Grant PG: `sql/platform-behavior-grants.sql`
(dijalankan sebagai pemilik tabel `behavior.*` setelah tabel BFF ada). **Production OFF** selama
`BEHAVIOR_TRACKING_ENABLED` OFF (DPO Q-SM16/17/26).

| Job | Sumber | Target | Cursor / jadwal |
|---|---|---|---|
| `behavior_erasure` (aktif bila `ETL_ENABLE_BEHAVIOR`) | PG `behavior.subject_erasure` (asumsi G50, milik BFF) | `ALTER TABLE fact_visitor_event DELETE WHERE subject_key IN (...)` + verifikasi count 0 | tiap siklus SEBELUM job incremental; mulai `watermark − ETL_BEHAVIOR_ERASURE_RECHECK_HOURS` (24) |
| `behavior_events` (`ETL_ENABLE_BEHAVIOR=false` default) | PG `behavior.event_raw` (staging 7 h) | `fact_visitor_event` (ReplacingMergeTree(ingested_at), partisi harian, TTL 90 h) | `ingested_at`, `subject_key:event_id` |
| `behavior_agg` | `fact_visitor_event` (INSERT ... SELECT di ClickHouse) | `agg_visitor_product_daily`, `agg_visitor_funnel_daily`, `agg_visitor_search_daily` (TTL 2 th, tanpa subject_key) | tiap `ETL_BEHAVIOR_AGG_INTERVAL_SECONDS` (3600), hitung ulang `ETL_BEHAVIOR_AGG_DAYS` (3) hari WIB terakhir |

- Fail closed: `subject_key` bukan hex sha256, PT tak dikenal, tipe event/kanal di luar kontrak -> halaman batal
  (heartbeat `error`). `query` disanitasi ulang (NFKC, lowercase, email & angka >= 6 digit -> `[redacted]`, <= 64).
- Erasure: job `behavior_erasure` gagal -> `behavior_events` dilewati siklus itu. DSAR (`privacy_erasure`):
  `privacy.erasure.completed` ditahan sampai subject_key milik `request_id` di `behavior.subject_erasure` hilang.
- k-anonim: istilah pencarian di agregat hanya bila >= `ETL_BEHAVIOR_K_MIN` (10) subjek berbeda. Agregat lain = hitungan
  tanpa pengenal.
- Ubah retensi (setelah DPO Q-SM17): `ALTER TABLE efn_dwh.fact_visitor_event MODIFY TTL event_date + INTERVAL <n> DAY`
  (admin ClickHouse) dan perbarui DDL 16.
- Env baru: `ETL_ENABLE_BEHAVIOR` (false), `ETL_BEHAVIOR_AGG_DAYS` (3, 1..7), `ETL_BEHAVIOR_AGG_INTERVAL_SECONDS`
  (3600, 900..86400), `ETL_BEHAVIOR_K_MIN` (10, 2..1000), `ETL_BEHAVIOR_ERASURE_RECHECK_HOURS` (24, 1..168),
  `ETL_BEHAVIOR_ERASURE_BATCH_SIZE` (500, 1..1000). Tidak ada secret baru (ETL tidak memegang `behavior_subject_pepper`).
- Belum: skema `behavior.*` dibuat BFF paralel (kolom diasumsikan, grant kolom = verifikasi saat deploy); event `purchase`
  belum ada di kontrak §28.6; pemetaan `outlet_code` -> `warehouse_id` untuk row policy Insight (G47) belum.

### V-01: log kunjungan anonim (keputusan pemilik proyek 23 Nov 2026)

- Staging `behavior.event_raw` + kolom `consented` (false = anonim, subject_key domain `anon:` dari BFF) dan `page` (enum
  halaman event `page_view`). ETL menyalin ke `fact_visitor_event.consented` (UInt8, baris lama = 1) dan `.page`
  (`ADD COLUMN IF NOT EXISTS` di DDL 16). Fail closed: anonim + `member` / fitur member (`wishlist_*`, `notify_me_request`,
  `price_alert_set`) / turunan server (`cart_abandon`, `purchase`) / `page` di luar enum -> halaman batal.
- Agregat `agg_visitor_*` dihitung dari SEMUA visitor. Baru: `agg_visitor_page_daily` (halaman x kanal x hari; baris
  `page = '*'` = semua visitor hari itu). Segmen (`v_seg_*` -> segment-worker) HANYA `consented = 1`.
- Insight: view `efn_dwh.v_vis_*` (`init/23-v01-visitor-insight.sql`) -> `efn_insight.v_vis_*`
  (`access/insight-visitor-access.sql`, row policy `access/insight-visitor-policy.sh`, setting `SQL_efn_vcodes`/`SQL_efn_vsig`).
- **Demo (SMD + PB)** — tidak ada env ETL baru; nyalakan:
  1. BFF: `BEHAVIOR_TRACKING_ENABLED=true` + `BEHAVIOR_ANON_VISIT_ENABLED=true` (`GET /v1/config` -> `features.visit_log`).
  2. ETL: `ETL_ENABLE_BEHAVIOR=true` (job `behavior_erasure`, `behavior_events`, `behavior_agg`). Agregat dihitung ulang tiap
     `ETL_BEHAVIOR_AGG_INTERVAL_SECONDS` (bawaan 3600; demo boleh 900 = minimum).
  3. Insight: tidak ada flag baru (`INSIGHT_ENABLED=true` saja); SMD butuh `INSIGHT_SM_ENABLED=true` + persona
     category/exec/marketing. PB tampil untuk sesi ber-kode PB tanpa pembatasan cabang (tidak bergantung
     `INSIGHT_FNB_PERSONA_ENABLED`).
  4. `clickhouse-init` dijalankan ulang (DDL 16/23 + access + policy) dan migrasi PG 20 (BFF) sebelum ETL baru jalan:
     ETL membaca `e.consented, e.page` -> tanpa kolom/grant itu job `behavior_events` gagal (heartbeat error, data tidak hilang).

## G47: EFN Insight supermarket (docs/04 §28.13 v20.3, ADR-041 §3.3-§3.4 Proposed, fit-gap G47 C-1..C-7)

- Modul: `efn_etl/sm.py` (SQL, transform, logika murni), `efn_etl/sm_cycle.py` (job khusus), `efn_etl/sm_kpi.py`
  (registri 39 kunci KPI = `docs/contracts/insight_sm_kpi_defaults.json`). DDL `infra/clickhouse/init/17-g47-insight-sm.sql`;
  view Insight `infra/clickhouse/access/insight-sm-access.sql`; row policy `infra/clickhouse/access/insight-sm-policy.sh`
  (disourcing clickhouse-init.sh); hak ETL `access/etl-sm-access.sql`; PG `infra/postgres/init/22-platform-g47.sql`.
- Job incremental (runner): `sm_dims_warehouse`, `sm_dims_online_outlet`, `sm_replenishment`, `sm_dc_purchase`,
  `sm_dc_supplier`, (+`ETL_ENABLE_SM_EXPIRY`) `sm_expiry`, `sm_expiry_markdown`. Job khusus: `sm_dims_kpi` (salin penuh,
  baris terhapus -> active 0), `sm_scraps` (deteksi kolom efn_*), `sm_replenishment_bias` (MergeTree + dedup log_id),
  `sm_dc_fill_rate` (jendela 14 hari, hanya baris berubah), `sm_stock_agg` (butuh `ETL_ENABLE_STOCK`), `sm_expiry_agg`,
  (+`ETL_ENABLE_SM_CAMPAIGN`) `sm_campaign`.
- Env baru (semua default aman): `ETL_ENABLE_SM` (false; butuh `ETL_ENABLE_ODOO`), `ETL_SM_COMPANIES` (`SMD`, ⊆ SM_CODES),
  `ETL_ENABLE_SM_EXPIRY` (false), `ETL_ENABLE_SM_CAMPAIGN` (false; production butuh `PROMO_CAMPAIGN_ENABLED=true`, L-180),
  `ETL_SM_FILL_RECALC_DAYS` (14, 1..120), `ETL_SM_CAMPAIGN_ATTR_DAYS` (30, 1..365), `ETL_SM_STOCK_BACKFILL_DAYS` (90, 1..400).
- Grant: blok "Gelombang 47" di `sql/odoo-readonly-grants.sql` (bersyarat per modul) + view `efn_etl.purchase_partner`.
- Backfill kategori produk (`dim_product.categ_id/categ_parent_path`): reset watermark job `products` sekali setelah
  deploy (admin ClickHouse): `INSERT INTO efn_dwh.etl_watermark (job, watermark, rows_loaded, updated_at) VALUES
  ('products', '1970-01-01 00:00:00', 0, now64(6))`.
- Uji perilaku row policy: `tests/clickhouse/g47_row_policy_harness.sh` (ClickHouse 24.8, dijalankan manual).

## G51: SMD end-to-end (docs/design/G51_SMD_E2E_LEAD_SPEC.md §B2/§B4/§B6/§A6)

- View baru (efn_dwh `infra/clickhouse/init/18-g51-insight-sm.sql`, efn_insight DEFINER + policy W): `v_sm_payment_daily`
  (exec, store), `v_sm_product_sales_daily` (category, exec, store), `v_sm_forecast_daily` (category, dc, exec, store;
  run `ok` terbaru per PT menurut generated_at), `v_sm_lot_stock` (category, exec, store; semua lot berstok snapshot
  terakhir). `v_sm_product_list` + `shelf_life_days` (job `products`, `product_template.expiration_time`). 33 policy SM.
- `sm_stock_reconstruct` (`efn_etl/sm_stock_hist.py`, `ETL_SM_STOCK_RECONSTRUCT_DAYS` 0..400, default 0 = mati, butuh
  `ETL_ENABLE_SM`): stok harian historis dari stock_move mundur dari quant sekarang, HPP sekarang, umur FIFO, hanya hari
  tanpa snapshot nyata, `is_reconstructed = 1`, `computed_at = 2000-01-01` (baris nyata selalu menang). Keterbatasan di
  docstring modul (lot, reservasi, konsinyasi, revaluasi).
- Env compose baru: `ETL_SM_STOCK_RECONSTRUCT_DAYS`, `ETL_FORECAST_ACCURACY_WEEKS`, `ETL_FORECAST_ACCURACY_INTERVAL_SECONDS`
  (sebelumnya tidak diteruskan compose). Histori akurasi demo (A6): runbook `docs/runbooks/demo-supermarket-seed.md` §8.

## G64: gudang SMD (docs/04 §28.17.2, ADR-052 Proposed)

- Modul `efn_etl/sm_wms.py` (murni) + `sm_cycle.run_sm_wms_*`. Flag `ETL_ENABLE_SM_WMS` (false; butuh `ETL_ENABLE_SM`).
  DDL `infra/clickhouse/init/21-g64-wms.sql`; view `efn_insight.v_sm_wms_picking_daily` / `v_sm_bin_occupancy` (W, dc+exec;
  35 policy SM). Grant blok "Gelombang 64" di `sql/odoo-readonly-grants.sql` (tanpa kolom pelaku).
- `sm_wms_dims`: lokasi/zona, storage category, berat produk (incremental) + kapasitas (salin penuh). `sm_wms_picking`:
  wave x zona, jendela 7 hari (+ terbuka <= 90 hari + semua picking wave tersentuh), hanya baris berubah, nisan
  `pickings = 0` untuk kunci yang hilang.
- Memindah induk lokasi di Odoo tidak menaikkan `write_date` lokasi turunan -> reset watermark `sm_wms_locations`
  (pola `products` di atas) setelah layout zona diubah.
- Grant: blok "Gelombang 51" (`product_template.expiration_time`; rekonstruksi memakai kolom yang sudah di-grant).

## Test

```
pip install -r requirements-dev.txt
pytest
```

## Belum / batasan

- Job Odoo: kolom dicek terhadap sumber 19.0 tetapi belum dijalankan ke DB nyata; perubahan yang hanya menyentuh `pos_order.write_date` tidak tertangkap; `sale_order_line` (online) belum.
- Hard delete di sumber tidak tersinkron (tabel platform tidak menghapus; ledger append-only).
- Salinan audit: satu instance ETL saja (dua instance = rantai bercabang, terdeteksi sebagai `seq_gap`). Rekonsiliasi harian membaca seluruh log + baris (cukup untuk volume ratusan ribu; untuk jutaan log, batasi `ETL_AUDIT_RECON_CONTENT=false` atau tambah jendela). Hash isi yang diredaksi bisa dikonfirmasi dengan tebakan (mis. nama) oleh pembaca salinan — akses dibatasi role `audit_copy_reader` (belum diikat ke user).
- GL: belum diuji dengan baris jurnal nyata (DB dev belum punya `account_move_line`); eliminasi inter-company hanya berbasis partner = company grup (kontak anak company tidak terdeteksi); akun company cabang memakai kode company root.
- Belum ada metrik Prometheus untuk ETL; heartbeat via log Loki + `etl_job_run` (G13). Endpoint `/metrics` bila nanti diperlukan.
- Zona waktu bisnis mart = WIB; outlet di WITA/WIT (mis. Bali) belum dibedakan per outlet.
- `dim_product`/`dim_outlet`: perubahan nama kategori/metode bayar tidak menimpa baris fakta lama (nama disalin saat muat).
