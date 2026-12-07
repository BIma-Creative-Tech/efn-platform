-- Hak user ClickHouse `efn_esb` (services/esb-extract, G41, docs/04 §25.7). Dijalankan clickhouse-init.sh (idempoten)
-- SETELAH user dibuat dari secret `clickhouse_password_esb`; pengikatan role -> user dilakukan di clickhouse-init.sh.
-- Role `esb_writer`: SELECT + INSERT pada efn_esb.* dan efn_dwh.*esb* SAJA. Tanpa CREATE/DROP/OPTIMIZE dan tanpa akses
-- tabel non-ESB (mart Odoo/platform, salinan audit). DDL skema (CREATE/DROP, engine, storage policy) hanya oleh
-- clickhouse-init (admin).
-- Pengecualian (tabel agregat Insight, 22 Nov 2026, init/20-esb-aggregates.sql, efn_esb/aggregates.py; SEC-AG-01):
--   build `efn_dwh.agg_esb_*_build` : SELECT, INSERT, TRUNCATE        (TRUNCATE TABLE build; INSERT bulan dari view)
--   agg   `efn_dwh.agg_esb_*`       : SELECT, INSERT, ALTER DELETE    (ALTER TABLE agg REPLACE PARTITION ID .. FROM build
--                                     = SELECT pada sumber + ALTER DELETE|INSERT pada tujuan; DROP PARTITION = ALTER
--                                     DELETE -- InterpreterAlterQuery::getRequiredAccessForCommand, ClickHouse 24.8)
-- TANPA CREATE TABLE / DROP TABLE: engine & storage policy tidak bisa dipilih esb_writer (temuan SEC-AG-01: CREATE tingkat
-- tabel mengizinkan ENGINE = Memory/Log dan SETTINGS storage_policy = 'default' tanpa enkripsi). allow_ddl tetap 1:
-- TRUNCATE dan ALTER termasuk kelompok DDL yang ditolak allow_ddl=0 walau di-grant; batas efektif = grant per tabel.
-- Data agregat = turunan view (dibangun ulang), jadi ALTER DELETE/TRUNCATE tidak menghilangkan data sumber.

CREATE SETTINGS PROFILE IF NOT EXISTS esb_writer_profile SETTINGS
    readonly = 0 CONST,
    allow_ddl = 1 CONST,
    allow_introspection_functions = 0 CONST,
    max_execution_time = 300 MAX 900,
    max_memory_usage = 2000000000 MAX 4000000000;
-- Profil dari deploy sebelumnya (CREATE ... IF NOT EXISTS tidak mengubahnya).
ALTER SETTINGS PROFILE esb_writer_profile SETTINGS
    readonly = 0 CONST,
    allow_ddl = 1 CONST,
    allow_introspection_functions = 0 CONST,
    max_execution_time = 300 MAX 900,
    max_memory_usage = 2000000000 MAX 4000000000;

CREATE ROLE IF NOT EXISTS esb_writer;
-- efn_esb: raw + kendali.
GRANT SELECT, INSERT ON efn_esb.raw_doc TO esb_writer;
GRANT SELECT, INSERT ON efn_esb.extract_checkpoint TO esb_writer;
GRANT SELECT, INSERT ON efn_esb.extract_run TO esb_writer;
GRANT SELECT, INSERT ON efn_esb.bom_ratio TO esb_writer;
-- efn_dwh: mart ESB (ReplacingMergeTree, idempoten lewat _version).
GRANT SELECT, INSERT ON efn_dwh.dim_esb_branch TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_product TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_menu TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_product_alias TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_supplier TO esb_writer;
-- map_esb_odoo: TIDAK PERNAH di-grant ke esb_writer (SEC-188, docs/04 §27.10 L-130); penulis tunggal = user efn_mig
-- (mig-access.sql). REVOKE = pertahanan berlapis bila grant lama pernah ada.
REVOKE ALL ON efn_dwh.map_esb_odoo FROM esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_sales_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_payment_daily TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_fin_sold_daily TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_production TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_delivery TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_transfer TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_stock_snapshot TO esb_writer;
-- G43 (14-g43-migration.sql, `python -m efn_esb snapshot`). Tidak di-grant ke metabase_reader (data keuangan/partner).
GRANT SELECT, INSERT ON efn_dwh.dim_esb_bom TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_bom_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_menu_price TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_customer TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_location TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_coa TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_stock_opname TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_ap_open TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_ar_open TO esb_writer;
-- G65 (23-g65-esb-purchase-stock.sql, docs/04 §27.13.3, L-258). Hanya esb_writer + mig_rw (mig-access.sql); tidak ke
-- metabase_reader / Insight / forecast. Kolom baru dim_esb_supplier.supplier_id tidak butuh grant baru.
GRANT SELECT, INSERT ON efn_dwh.fact_esb_purchase_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_stock_opening TO esb_writer;
-- G68 (25-g68-esb-pl-waste-fillrate.sql, docs/04 §32.7, L-277). Pembaca hanya efn_insight_definer (insight-access.sql);
-- TIDAK ke metabase_reader / text2sql / forecast / mig. Mode retransform membaca efn_esb.raw_doc (SELECT di atas).
GRANT SELECT, INSERT ON efn_dwh.fact_esb_profit_loss TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_item_journal_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_transfer_request_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_delivery_ref_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_product_id TO esb_writer;

-- Tabel agregat Insight (init/20-esb-aggregates.sql). Sumber refresh = 3 view (INVOKER: tabel dasarnya sudah di-grant
-- SELECT di atas). aggregate_refresh = catatan kesegaran; aggregate_refresh_lock = kunci refresh (SEC-AG-02).
GRANT SELECT, INSERT ON efn_esb.aggregate_refresh TO esb_writer;
GRANT SELECT, INSERT ON efn_esb.aggregate_refresh_lock TO esb_writer;
GRANT SELECT ON efn_dwh.v_esb_sales_branch_daily TO esb_writer;
GRANT SELECT ON efn_dwh.v_esb_sales_daily TO esb_writer;
GRANT SELECT ON efn_dwh.v_esb_flow_daily TO esb_writer;
-- Grant deploy sebelumnya (desain EXCHANGE): GRANT yang dihapus dari file ini TIDAK dicabut otomatis -> REVOKE eksplisit.
REVOKE CREATE TABLE, DROP TABLE ON efn_dwh.agg_esb_sales_branch_daily FROM esb_writer;
REVOKE CREATE TABLE, DROP TABLE ON efn_dwh.agg_esb_sales_branch_daily_build FROM esb_writer;
REVOKE CREATE TABLE, DROP TABLE ON efn_dwh.agg_esb_sales_daily FROM esb_writer;
REVOKE CREATE TABLE, DROP TABLE ON efn_dwh.agg_esb_sales_daily_build FROM esb_writer;
REVOKE CREATE TABLE, DROP TABLE ON efn_dwh.agg_esb_flow_daily FROM esb_writer;
REVOKE CREATE TABLE, DROP TABLE ON efn_dwh.agg_esb_flow_daily_build FROM esb_writer;
GRANT SELECT, INSERT, ALTER DELETE ON efn_dwh.agg_esb_sales_branch_daily TO esb_writer;
GRANT SELECT, INSERT, TRUNCATE ON efn_dwh.agg_esb_sales_branch_daily_build TO esb_writer;
GRANT SELECT, INSERT, ALTER DELETE ON efn_dwh.agg_esb_sales_daily TO esb_writer;
GRANT SELECT, INSERT, TRUNCATE ON efn_dwh.agg_esb_sales_daily_build TO esb_writer;
GRANT SELECT, INSERT, ALTER DELETE ON efn_dwh.agg_esb_flow_daily TO esb_writer;
GRANT SELECT, INSERT, TRUNCATE ON efn_dwh.agg_esb_flow_daily_build TO esb_writer;

-- G67 "Margin bahan" (init/24-margin-bahan.sql, docs/04 §31.3, L-263; efn_esb/margin.py): versi-insert -> SELECT +
-- INSERT saja (tanpa CREATE/DROP/ALTER/TRUNCATE; versi lama terbuang lewat TTL 60 hari). Sumber hitung sudah di-grant
-- SELECT di atas: dim_esb_bom, dim_esb_bom_line, fact_esb_purchase_line, dim_esb_branch, agg_esb_sales_daily,
-- extract_checkpoint; kesegaran + kunci = aggregate_refresh / aggregate_refresh_lock (sama dengan refresh agregat).
GRANT SELECT, INSERT ON efn_dwh.mart_esb_ing_price_monthly TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.mart_esb_menu_cost_monthly TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.mart_esb_ing_group_monthly TO esb_writer;

-- G71 "Bahan & produksi CK" (init/30-g71-esb-material.sql, docs/04 §35.3; efn_esb/material.py): versi-insert -> SELECT
-- + INSERT saja (tanpa CREATE/DROP/ALTER/TRUNCATE; versi lama terbuang lewat TTL 14 hari). Sumber hitung sudah di-grant
-- SELECT di atas (fact_esb_production, fact_esb_delivery, fact_esb_purchase_line, fact_esb_stock_opening, bom_ratio,
-- dim_esb_bom, dim_esb_bom_line, dim_esb_product, dim_esb_product_id, dim_esb_branch, fact_esb_item_journal_line,
-- extract_checkpoint) + view INVOKER v_esb_item_journal_line (satu sumber kelas waste G68, tidak diduplikasi di kode;
-- tabel dasarnya sudah dapat dibaca esb_writer -> tidak menambah jangkauan data).
GRANT SELECT ON efn_dwh.v_esb_item_journal_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.mart_esb_mat_daily TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.mart_esb_mat_item TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.mart_esb_ck_product TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.mart_esb_mat_issue TO esb_writer;

-- G69 ESB OMS (init/26-g69-esb-oms.sql, docs/04 §33.5; efn_esb/oms_runner.py): SELECT + INSERT saja (pola SEC-AG-01).
-- dim_esb_oms_menu_fin diturunkan dari resep G43 (dim_esb_bom/_line, dim_esb_menu_price, dim_esb_product: SELECT sudah
-- di-grant di atas). Tidak di-grant ke metabase_reader / text2sql / forecast (§33.5).
GRANT SELECT, INSERT ON efn_dwh.fact_esb_oms_bill TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_oms_bill_line TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_oms_bill_payment TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.fact_esb_oms_branch_daily TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_oms_visit_purpose TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_oms_payment_method TO esb_writer;
GRANT SELECT, INSERT ON efn_dwh.dim_esb_oms_menu_fin TO esb_writer;
-- G70 (init/29-g70-esb-oms-anomaly.sql): kategori retail per brand (konfigurasi ESB_OMS_RETAIL_CATEGORIES, siklus
-- master OMS). Kolom baru fakta OMS (ALTER ADD COLUMN) tercakup grant tabel di atas.
GRANT SELECT, INSERT ON efn_dwh.dim_esb_oms_retail_category TO esb_writer;

-- Analis (opsional, §25.7): view v_esb_* + tabel dasarnya (view INVOKER; v_esb_data_quality membaca extract_run).
-- Tanpa raw_doc (payload mentah) dan bom_ratio.
-- metabase-access.sql berjalan SETELAH file ini (urutan alfabet) -> role dibuat di sini juga (idempoten).
CREATE ROLE IF NOT EXISTS metabase_reader;
GRANT SELECT ON efn_dwh.v_esb_sales_daily TO metabase_reader;
GRANT SELECT ON efn_dwh.v_esb_payment_daily TO metabase_reader;
GRANT SELECT ON efn_dwh.v_esb_flow_daily TO metabase_reader;
GRANT SELECT ON efn_dwh.v_esb_menu_mix TO metabase_reader;
GRANT SELECT ON efn_dwh.v_esb_data_quality TO metabase_reader;
GRANT SELECT ON efn_dwh.dim_esb_branch TO metabase_reader;
GRANT SELECT ON efn_dwh.dim_esb_product TO metabase_reader;
GRANT SELECT ON efn_dwh.dim_esb_menu TO metabase_reader;
GRANT SELECT ON efn_dwh.dim_esb_product_alias TO metabase_reader;
GRANT SELECT ON efn_dwh.dim_esb_supplier TO metabase_reader;
GRANT SELECT ON efn_dwh.fact_esb_sales_line TO metabase_reader;
GRANT SELECT ON efn_dwh.fact_esb_payment_daily TO metabase_reader;
GRANT SELECT ON efn_dwh.fact_esb_fin_sold_daily TO metabase_reader;
GRANT SELECT ON efn_dwh.fact_esb_production TO metabase_reader;
GRANT SELECT ON efn_dwh.fact_esb_delivery TO metabase_reader;
GRANT SELECT ON efn_dwh.fact_esb_transfer TO metabase_reader;
GRANT SELECT ON efn_esb.extract_checkpoint TO metabase_reader;
GRANT SELECT ON efn_esb.extract_run TO metabase_reader;
