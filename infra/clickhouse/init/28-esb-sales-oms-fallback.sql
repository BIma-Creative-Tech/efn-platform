-- Cadangan penjualan OMS (30 Nov 2026, docs/04 §33.5b; ADR-040 amandemen §6c -- Proposed). Idempoten (CREATE OR
-- REPLACE VIEW). Dijalankan clickhouse-init.sh setiap deploy setelah 01..27 (butuh 20-esb-aggregates.sql + tabel G69
-- 26-g69-esb-oms.sql).
--
-- Masalah: akun ESB Im Donut (imd) mendapat HTTP 403 di /report/sales-menu-cogs(-detail) sejak 26 Nov 2026 -> entitas
-- `sales` Core IMD tidak pernah masuk -> semua halaman penjualan Insight kosong untuk IMD, padahal OMS sales-head IMD
-- jalan. Hal yang sama berlaku untuk hari mana pun ketika penjualan Core satu brand gagal total.
-- Solusi: untuk (brand, hari) TANPA baris di agg_esb_sales_branch_daily (Core), pakai baris OMS (struk final, baris
-- tidak batal). Uji PB 19-28 Nov 2026 (Core dan OMS sama-sama ada): trx_count sama persis; gross = Σ price x qty baris
-- OMS (selisih <= Rp 0,11/hari, pembulatan); discount = discount_total struk OMS (dialokasikan ke baris menurut porsi
-- price x qty di struk itu); qty OMS 0,2-4 % lebih kecil (baris FOC/WASTE Core tidak ada di OMS).
-- HPP TIDAK ADA di OMS -> cogs baris OMS = NULL (bukan 0): margin/HPP% brand-hari cadangan tampil kosong, bukan 100 %.
-- Kolom `source` = 'core' | 'oms'. Begitu Core berhasil ditarik dan refresh-aggregates berjalan untuk hari itu, baris
-- OMS hilang otomatis (Core menang). Hari berjalan (WIB) tidak di-fallback (OMS intraday parsial; Core baru H+1).
--
-- Pembaca: HANYA efn_insight_definer (wrapper efn_insight.v_esb_sales_daily, v_esb_sales_branch_daily,
-- v_esb_store_sales_daily, v_esb_store_menu_daily, v_esb_menu_mix). Tabel agg_esb_* dan view efn_dwh.v_esb_sales_*
-- (text2sql, forecast, migrasi, Metabase, margin bahan G67) TIDAK berubah: sumber Core murni.
-- PDP: agregat tanpa identitas orang (L-110); baris struk OMS tidak membawa data pelanggan ke view ini.

-- Grain baris OMS untuk brand-hari cadangan. Diskon struk dialokasikan proporsional (Float64) ke baris.
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_sales_line_fb AS
SELECT
    l.sales_date AS sales_date, l.brand AS brand, l.company_code AS company_code, l.branch_id AS branch_id,
    l.sales_num AS sales_num, l.menu_code AS menu_code, l.menu_name AS menu_name,
    l.menu_category_name AS menu_category_name, l.menu_category_detail_name AS menu_category_detail_name, l.qty AS qty,
    l.price * l.qty AS gross,
    if(sum(toFloat64(l.price * l.qty)) OVER w = 0, 0,
       toFloat64(h.discount_total) * toFloat64(l.price * l.qty) / sum(toFloat64(l.price * l.qty)) OVER w) AS discount
FROM
(
    SELECT brand, company_code, branch_id, branch_code, sales_date, sales_num, menu_code, menu_name, menu_category_name,
           menu_category_detail_name, qty, price
    FROM efn_dwh.fact_esb_oms_bill_line FINAL
    WHERE is_cancelled = 0
      AND (brand, branch_code, sales_date, _version) IN
          (SELECT brand, scope_key, day, finished_at FROM efn_esb.extract_checkpoint FINAL WHERE entity = 'oms_sales')
      AND sales_date < toDate(now('Asia/Jakarta'))  -- hari berjalan = OMS intraday parsial, Core baru H+1
      AND (brand, sales_date) NOT IN (SELECT DISTINCT brand, sales_date FROM efn_dwh.agg_esb_sales_branch_daily)
) AS l
INNER JOIN
(
    SELECT brand, branch_code, sales_date, sales_num, discount_total
    FROM efn_dwh.fact_esb_oms_bill FINAL
    WHERE is_final = 1
      AND (brand, branch_code, sales_date, _version) IN
          (SELECT brand, scope_key, day, finished_at FROM efn_esb.extract_checkpoint FINAL WHERE entity = 'oms_sales')
) AS h
    ON h.brand = l.brand AND h.branch_code = l.branch_code AND h.sales_date = l.sales_date AND h.sales_num = l.sales_num
WINDOW w AS (PARTITION BY l.brand, l.branch_code, l.sales_date, l.sales_num);

-- Grain menu: kolom = agg_esb_sales_daily + source; cogs Nullable. Kategori dari dim_esb_menu (sama dengan Core); bila
-- kode menu OMS tidak ada di master (IMD 30 Nov 2026: 0 dari 95 kode cocok) pakai kategori yang dibawa struk OMS.
CREATE OR REPLACE VIEW efn_dwh.v_esb_sales_daily_fb AS
SELECT
    c.sales_date AS sales_date, c.brand AS brand, c.company_code AS company_code, c.branch_id AS branch_id,
    c.branch_name AS branch_name, c.menu_code AS menu_code, c.menu_name AS menu_name, c.menu_category AS menu_category,
    c.menu_category_detail AS menu_category_detail, c.is_takeaway AS is_takeaway, c.qty AS qty, c.gross AS gross,
    c.discount AS discount, c.net AS net, CAST(c.cogs AS Nullable(Decimal(38, 2))) AS cogs, c.trx_count AS trx_count,
    'core' AS source
FROM efn_dwh.agg_esb_sales_daily AS c
UNION ALL
SELECT
    a.sales_date AS sales_date, a.brand AS brand, a.company_code AS company_code, a.branch_id AS branch_id,
    if(b.branch_name = '', concat('Cabang #', toString(a.branch_id)), b.branch_name) AS branch_name,
    a.menu_code AS menu_code, a.m_name AS menu_name, if(m.menu_category = '', a.m_cat, m.menu_category) AS menu_category,
    if(m.menu_category = '', a.m_cat_detail, m.menu_category_detail) AS menu_category_detail,
    toUInt8(m.is_takeaway) AS is_takeaway,
    CAST(a.qty_s AS Decimal(38, 3)) AS qty, CAST(a.gross_s AS Decimal(38, 2)) AS gross,
    CAST(a.disc_s AS Decimal(38, 2)) AS discount, CAST(a.gross_s - a.disc_s AS Decimal(38, 2)) AS net,
    CAST(NULL AS Nullable(Decimal(38, 2))) AS cogs, a.trx_s AS trx_count, 'oms' AS source
FROM
(
    SELECT sales_date, brand, company_code, branch_id, menu_code, any(menu_name) AS m_name,
           any(menu_category_name) AS m_cat, any(menu_category_detail_name) AS m_cat_detail,
           sum(qty) AS qty_s, sum(gross) AS gross_s, sum(discount) AS disc_s, uniqExact(sales_num) AS trx_s
    FROM efn_dwh.v_esb_oms_sales_line_fb
    GROUP BY sales_date, brand, company_code, branch_id, menu_code
) AS a
LEFT JOIN (SELECT brand, branch_id, branch_name FROM efn_dwh.dim_esb_branch FINAL) AS b
    ON b.brand = a.brand AND b.branch_id = a.branch_id
LEFT JOIN (SELECT brand, menu_code, menu_category, menu_category_detail, is_takeaway FROM efn_dwh.dim_esb_menu FINAL) AS m
    ON m.brand = a.brand AND m.menu_code = a.menu_code;

-- Grain cabang: kolom = agg_esb_sales_branch_daily + source; cogs Nullable.
CREATE OR REPLACE VIEW efn_dwh.v_esb_sales_branch_daily_fb AS
SELECT
    c.sales_date AS sales_date, c.brand AS brand, c.company_code AS company_code, c.branch_id AS branch_id,
    c.branch_name AS branch_name, c.trx_count AS trx_count, c.line_count AS line_count, c.qty AS qty, c.gross AS gross,
    c.discount AS discount, c.net AS net, CAST(c.cogs AS Nullable(Decimal(38, 2))) AS cogs, 'core' AS source
FROM efn_dwh.agg_esb_sales_branch_daily AS c
UNION ALL
SELECT
    a.sales_date AS sales_date, a.brand AS brand, a.company_code AS company_code, a.branch_id AS branch_id,
    if(b.branch_name = '', concat('Cabang #', toString(a.branch_id)), b.branch_name) AS branch_name,
    a.trx_s AS trx_count, a.lines_s AS line_count, CAST(a.qty_s AS Decimal(38, 3)) AS qty,
    CAST(a.gross_s AS Decimal(38, 2)) AS gross, CAST(a.disc_s AS Decimal(38, 2)) AS discount,
    CAST(a.gross_s - a.disc_s AS Decimal(38, 2)) AS net, CAST(NULL AS Nullable(Decimal(38, 2))) AS cogs,
    'oms' AS source
FROM
(
    SELECT sales_date, brand, company_code, branch_id, uniqExact(sales_num) AS trx_s, count() AS lines_s,
           sum(qty) AS qty_s, sum(gross) AS gross_s, sum(discount) AS disc_s
    FROM efn_dwh.v_esb_oms_sales_line_fb
    GROUP BY sales_date, brand, company_code, branch_id
) AS a
LEFT JOIN (SELECT brand, branch_id, branch_name FROM efn_dwh.dim_esb_branch FINAL) AS b
    ON b.brand = a.brand AND b.branch_id = a.branch_id;

-- Bauran menu: badan SAMA dengan efn_dwh.v_esb_menu_mix (12-g41-esb.sql), sumber v_esb_sales_daily_fb.
CREATE OR REPLACE VIEW efn_dwh.v_esb_menu_mix_fb AS
SELECT
    m.month AS month, m.brand AS brand, m.company_code AS company_code, m.branch_id AS branch_id,
    m.b_name AS branch_name, m.m_cat AS menu_category, m.m_takeaway AS is_takeaway,
    m.qty_m AS qty, m.net_m AS net,
    if(sum(m.qty_m) OVER (PARTITION BY m.month, m.brand, m.branch_id) = 0, NULL,
       round(m.qty_m / sum(m.qty_m) OVER (PARTITION BY m.month, m.brand, m.branch_id) * 100, 2)) AS share_qty,
    if(sum(m.net_m) OVER (PARTITION BY m.month, m.brand, m.branch_id) = 0, NULL,
       round(m.net_m / sum(m.net_m) OVER (PARTITION BY m.month, m.brand, m.branch_id) * 100, 2)) AS share_net
FROM
(
    SELECT toStartOfMonth(v.sales_date) AS month, v.brand AS brand, v.company_code AS company_code,
           v.branch_id AS branch_id, any(v.branch_name) AS b_name,
           if(v.menu_category = '', 'Tanpa kategori', v.menu_category) AS m_cat, v.is_takeaway AS m_takeaway,
           toFloat64(sum(v.qty)) AS qty_m, toFloat64(sum(v.net)) AS net_m
    FROM efn_dwh.v_esb_sales_daily_fb AS v
    GROUP BY month, brand, company_code, branch_id, m_cat, m_takeaway
) AS m;
