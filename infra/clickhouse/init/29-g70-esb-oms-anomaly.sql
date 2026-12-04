-- Gelombang 70 (docs/04 §34, amandemen ADR-040 §6d -- Proposed): anomali penjualan ESB OMS + brand Oriental Kopi.
-- Idempoten (ALTER ... ADD COLUMN IF NOT EXISTS / CREATE TABLE IF NOT EXISTS / CREATE OR REPLACE VIEW). Dijalankan
-- clickhouse-init.sh setiap deploy SETELAH 26-g69-esb-oms.sql (urutan nama; 27/28 dicadangkan PR lain) dan SEBELUM
-- access/*.sql (wrapper efn_insight membaca view di bawah). Penulis tabel: services/esb-extract (role esb_writer).
--
-- Kolom baru (diisi efn_esb/oms_transform.py; slice lama diisi ulang `python -m efn_esb oms-reparse` dari raw_doc):
--   fact_esb_oms_bill.esb_sales_date        = salesDate ESB struk (tanggal bisnis ESB); NULL bila kosong/tak terbaca.
--   fact_esb_oms_bill_line.other_tax_pct    = otherTax (persen service charge).
--   fact_esb_oms_bill_line.other_tax_value  = otherTaxValue (SC rupiah); NULL bila sumber tidak mengirim (extras[]).
--   fact_esb_oms_bill_line.other_tax_on_vat = otherTaxOnVat (0/1).
--   fact_esb_oms_bill_line.vat_pct          = vat (persen PB1).
-- Baris lama sebelum reparse: esb_sales_date NULL, other_tax_value NULL, persen 0 -> sc_value 0 -> TIDAK memicu
-- date_shift maupun retail_sc (fail quiet; halaman anomali baru boleh dinyalakan setelah reparse, §34.2). Urutan
-- line_no (§33.4) tidak berubah.
--
-- Konstanta (§34.4; berubah = rilis view):
--   BUSINESS_DAY_CUTOFF = 4 jam  -> business_date = toDate(sales_ts_in - INTERVAL 4 HOUR, 'Asia/Jakarta')
--   PPN_EFFECTIVE       = 0.11   (toDecimal128('0.1100', 4))
--   HIDDEN_TAX_MIN      = Rp0,5
--   Hari selesai saja: semua view anomali memuat sales_date < hari ini WIB (L-284, T-4).
-- Keputusan efn-lead 4 Des 2026: T-1 tax_on_sc = 0 bila other_tax_on_vat = 0; T-2 hidden_tax memakai price x qty -
-- discount_value dan sc_value (termasuk estimasi); T-3 summary_gap hanya cabang-hari ber-checkpoint oms_sales; T-5
-- payment_gap severity 'info' di ringkasan sampai semantik paymentTotal (kembalian tunai) terverifikasi.
-- [B] belum diverifikasi: arti otherTax*; payment_total vs uang diterima; pola bill_num selain brand ok.

-- ============================================================== kolom baru fakta
ALTER TABLE efn_dwh.fact_esb_oms_bill ADD COLUMN IF NOT EXISTS esb_sales_date Nullable(Date);
ALTER TABLE efn_dwh.fact_esb_oms_bill_line ADD COLUMN IF NOT EXISTS other_tax_pct Decimal(9, 4) DEFAULT 0;
ALTER TABLE efn_dwh.fact_esb_oms_bill_line ADD COLUMN IF NOT EXISTS other_tax_value Nullable(Decimal(18, 2));
ALTER TABLE efn_dwh.fact_esb_oms_bill_line ADD COLUMN IF NOT EXISTS other_tax_on_vat UInt8 DEFAULT 0;
ALTER TABLE efn_dwh.fact_esb_oms_bill_line ADD COLUMN IF NOT EXISTS vat_pct Decimal(9, 4) DEFAULT 0;

-- ============================================================== dimensi kategori retail (konfigurasi, §34.2)
-- Ditulis tiap siklus master OMS dari ESB_OMS_RETAIL_CATEGORIES (default ok:MERCHANDISE|PACKAGING). View = versi
-- terakhir per brand; brand OMS tanpa kategori menulis satu baris penanda menu_category_name '' (dibuang view).
CREATE TABLE IF NOT EXISTS efn_dwh.dim_esb_oms_retail_category
(
    brand               LowCardinality(String),
    menu_category_name  String,
    _version            DateTime64(3, 'UTC'),
    _loaded_at          DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree(_version)
ORDER BY (brand, menu_category_name)
SETTINGS storage_policy = 'encrypted';

-- ============================================================== view (semantic layer, §34.4)
-- Pembantu (tidak di-wrap ke efn_insight): struk versi slice ber-checkpoint, hari selesai saja, + tanggal bisnis.
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anom_bill AS
SELECT
    b.brand AS brand, b.company_code AS company_code, b.branch_id AS branch_id, b.branch_code AS branch_code,
    if(br.branch_name = '', b.branch_code, br.branch_name) AS branch_name, b.sales_date AS sales_date,
    b.sales_num AS sales_num, b.bill_num AS bill_num, b.parent_link_sales_num AS parent_link_sales_num,
    b.esb_sales_date AS esb_sales_date, toDate(b.sales_ts_in - INTERVAL 4 HOUR, 'Asia/Jakarta') AS business_date,
    b.sales_ts_in AS sales_ts_in, b.sales_ts_out AS sales_ts_out, b.visit_purpose_name AS visit_purpose_name,
    b.grand_total AS grand_total, b.payment_total AS payment_total, b.is_final AS is_final
FROM
(
    SELECT brand, company_code, branch_id, branch_code, sales_date, sales_num, bill_num, parent_link_sales_num,
           esb_sales_date, sales_ts_in, sales_ts_out, visit_purpose_name, grand_total, payment_total, is_final
    FROM efn_dwh.fact_esb_oms_bill FINAL
    WHERE sales_date < toDate(now(), 'Asia/Jakarta')
      AND (brand, branch_code, sales_date, _version) IN
          (SELECT brand, scope_key, day, finished_at FROM efn_esb.extract_checkpoint FINAL WHERE entity = 'oms_sales')
) AS b
LEFT JOIN (SELECT brand, branch_id, branch_name FROM efn_dwh.dim_esb_branch FINAL) AS br
    ON br.brand = b.brand AND br.branch_id = b.branch_id;

-- Struk final yang tanggal bisnis ESB-nya (salesDate) BERBEDA dari tanggal bisnis jam masuk (end-day terlambat/maju).
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anom_date_shift AS
SELECT
    a.brand AS brand, a.company_code AS company_code, a.branch_id AS branch_id, a.branch_code AS branch_code,
    a.branch_name AS branch_name, a.sales_date AS sales_date, a.sales_num AS sales_num, a.bill_num AS bill_num,
    assumeNotNull(a.esb_sales_date) AS esb_sales_date, assumeNotNull(a.business_date) AS business_date,
    a.sales_ts_in AS sales_ts_in, a.sales_ts_out AS sales_ts_out, a.visit_purpose_name AS visit_purpose_name,
    a.grand_total AS grand_total, a.payment_total AS payment_total
FROM efn_dwh.v_esb_oms_anom_bill AS a
WHERE a.is_final = 1 AND a.esb_sales_date IS NOT NULL AND a.sales_ts_in IS NOT NULL
  AND a.esb_sales_date != a.business_date;

-- Baris kategori retail brand (barang PPN, seharusnya tanpa SC) yang dikenai service charge (§34.4 butir 1).
-- sc_value = other_tax_value, atau round(price x qty x other_tax_pct / 100, 2) dengan sc_estimated = 1 (extras[]).
-- hidden_tax = total - (price x qty - discount_value) - sc_value - vat_value (T-2). tax_on_sc = 0 bila
-- other_tax_on_vat = 0 (T-1); selain itu round(sc_value x 0.11, 2) bila hidden_tax > 0.5 (baris kena PPN), atau
-- round(sc_value x vat_pct / 100, 2). over_total = sc_value + tax_on_sc. Struk final, baris tidak batal.
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anom_retail_sc AS
SELECT
    r.brand AS brand, r.company_code AS company_code, r.branch_id AS branch_id, r.branch_code AS branch_code,
    r.branch_name AS branch_name, r.sales_date AS sales_date, r.sales_num AS sales_num, r.bill_num AS bill_num,
    r.sales_ts_in AS sales_ts_in, r.visit_purpose_name AS visit_purpose_name, r.line_no AS line_no,
    r.line_kind AS line_kind, r.menu_code AS menu_code, r.menu_name AS menu_name,
    r.menu_category_name AS menu_category_name, r.menu_category_detail_name AS menu_category_detail_name,
    r.qty AS qty, r.price AS price, r.total AS total, r.vat_value AS vat_value, r.other_tax_pct AS other_tax_pct,
    r.other_tax_on_vat AS other_tax_on_vat, r.vat_pct AS vat_pct, r.sc AS sc_value, r.sc_est AS sc_estimated,
    r.hidden AS hidden_tax, r.tax_sc AS tax_on_sc, r.sc + r.tax_sc AS over_total
FROM
(
    SELECT h.brand AS brand, h.company_code AS company_code, h.branch_id AS branch_id, h.branch_code AS branch_code,
           h.branch_name AS branch_name, h.sales_date AS sales_date, h.sales_num AS sales_num, h.bill_num AS bill_num,
           h.sales_ts_in AS sales_ts_in, h.visit_purpose_name AS visit_purpose_name, h.line_no AS line_no,
           h.line_kind AS line_kind, h.menu_code AS menu_code, h.menu_name AS menu_name,
           h.menu_category_name AS menu_category_name, h.menu_category_detail_name AS menu_category_detail_name,
           h.qty AS qty, h.price AS price, h.total AS total, h.vat_value AS vat_value,
           h.other_tax_pct AS other_tax_pct, h.other_tax_on_vat AS other_tax_on_vat, h.vat_pct AS vat_pct,
           h.sc AS sc, h.sc_est AS sc_est, h.hidden AS hidden,
           if(h.other_tax_on_vat = 0, toDecimal64(0, 2),
              toDecimal64(round(if(toFloat64(h.hidden) > 0.5,
                                   toDecimal128(h.sc, 2) * toDecimal128('0.1100', 4),
                                   toDecimal128(h.sc, 2) * h.vat_pct / 100), 2), 2)) AS tax_sc
    FROM
    (
        SELECT x.brand AS brand, x.company_code AS company_code, x.branch_id AS branch_id,
               x.branch_code AS branch_code, x.branch_name AS branch_name, x.sales_date AS sales_date,
               x.sales_num AS sales_num, x.bill_num AS bill_num, x.sales_ts_in AS sales_ts_in,
               x.visit_purpose_name AS visit_purpose_name, x.line_no AS line_no, x.line_kind AS line_kind,
               x.menu_code AS menu_code, x.menu_name AS menu_name, x.menu_category_name AS menu_category_name,
               x.menu_category_detail_name AS menu_category_detail_name, x.qty AS qty, x.price AS price,
               x.total AS total, x.vat_value AS vat_value, x.other_tax_pct AS other_tax_pct,
               x.other_tax_on_vat AS other_tax_on_vat, x.vat_pct AS vat_pct, x.sc AS sc, x.sc_est AS sc_est,
               toDecimal64(round(toDecimal128(x.total, 2)
                                 - (toDecimal128(x.price, 2) * toDecimal128(x.qty, 3) - toDecimal128(x.disc, 2))
                                 - x.sc - x.vat_value, 2), 2) AS hidden
        FROM
        (
            SELECT l.brand AS brand, b.company_code AS company_code, b.branch_id AS branch_id,
                   l.branch_code AS branch_code, b.branch_name AS branch_name, l.sales_date AS sales_date,
                   l.sales_num AS sales_num, b.bill_num AS bill_num, b.sales_ts_in AS sales_ts_in,
                   b.visit_purpose_name AS visit_purpose_name, l.line_no AS line_no, l.line_kind AS line_kind,
                   l.menu_code AS menu_code, l.menu_name AS menu_name, l.menu_category_name AS menu_category_name,
                   l.menu_category_detail_name AS menu_category_detail_name, l.qty AS qty, l.price AS price,
                   l.total AS total, l.vat_value AS vat_value, l.discount_value AS disc,
                   l.other_tax_pct AS other_tax_pct, l.other_tax_on_vat AS other_tax_on_vat, l.vat_pct AS vat_pct,
                   if(l.other_tax_value IS NULL,
                      toDecimal64(round(toDecimal128(l.price, 2) * toDecimal128(l.qty, 3) * l.other_tax_pct / 100,
                                        2), 2),
                      assumeNotNull(l.other_tax_value)) AS sc,
                   toUInt8(l.other_tax_value IS NULL) AS sc_est
            FROM
            (
                SELECT brand, branch_code, sales_date, sales_num, line_no, line_kind, menu_code, menu_name,
                       menu_category_name, menu_category_detail_name, qty, price, total, vat_value, discount_value,
                       other_tax_pct, other_tax_value, other_tax_on_vat, vat_pct
                FROM efn_dwh.fact_esb_oms_bill_line FINAL
                WHERE sales_date < toDate(now(), 'Asia/Jakarta')
                  AND (brand, branch_code, sales_date, _version) IN
                      (SELECT brand, scope_key, day, finished_at FROM efn_esb.extract_checkpoint FINAL
                       WHERE entity = 'oms_sales')
                  AND is_cancelled = 0
                  AND (brand, upper(trimBoth(menu_category_name))) IN
                      (SELECT brand, menu_category_name FROM efn_dwh.dim_esb_oms_retail_category FINAL
                       WHERE menu_category_name != '' AND (brand, _version) IN
                             (SELECT brand, max(_version) FROM efn_dwh.dim_esb_oms_retail_category GROUP BY brand))
            ) AS l
            INNER JOIN efn_dwh.v_esb_oms_anom_bill AS b
                ON b.brand = l.brand AND b.branch_code = l.branch_code AND b.sales_date = l.sales_date
               AND b.sales_num = l.sales_num
            WHERE b.is_final = 1
        ) AS x
        WHERE x.sc > 0
    ) AS h
) AS r;

-- Selisih struk OMS vs sales-branch-summary per cabang-hari (dari v_esb_oms_recon_daily, TANPA kolom pembayaran Core
-- -> kelas BR). Hanya cabang-hari yang slice oms_sales-nya ber-checkpoint (T-3) dan hari selesai (T-4).
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anom_summary_gap AS
SELECT
    g.brand AS brand, g.company_code AS company_code, g.branch_id AS branch_id, g.branch_code AS branch_code,
    g.branch_name AS branch_name, g.sales_date AS sales_date, g.b_oms AS bills_oms, g.b_sum AS bills_summary,
    g.b_oms - g.b_sum AS diff_bills, g.gt_oms AS grand_total_oms, g.gt_sum AS grand_total_summary,
    g.gt_oms - g.gt_sum AS diff_grand_total
FROM
(
    SELECT r.brand AS brand, r.company_code AS company_code, r.branch_id AS branch_id, r.branch_code AS branch_code,
           r.branch_name AS branch_name, r.sales_date AS sales_date, toInt64(r.bills_oms) AS b_oms,
           toInt64(r.bills_summary) AS b_sum, toDecimal64(r.grand_total_oms, 2) AS gt_oms,
           toDecimal64(r.grand_total_summary, 2) AS gt_sum
    FROM efn_dwh.v_esb_oms_recon_daily AS r
    WHERE r.sales_date < toDate(now(), 'Asia/Jakarta')
      AND (r.brand, r.branch_code, r.sales_date) IN
          (SELECT brand, scope_key, day FROM efn_esb.extract_checkpoint FINAL WHERE entity = 'oms_sales')
) AS g
WHERE abs(g.b_oms - g.b_sum) >= 1 OR abs(g.gt_oms - g.gt_sum) >= 1000;

-- Grup pembayaran (induk + anak parent_link_sales_num, per cabang-hari) dengan |Σ grand_total - Σ payment_total| > 100.
-- Pembayaran gabungan lunas (anak payment_total 0, induk membayar grup) TIDAK muncul. parent_found = 0 bila induk tidak
-- ada di antara struk final slice itu (anak tanpa induk tetap dievaluasi). [B] T-5: payment_total vs kembalian tunai.
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anom_payment_gap AS
SELECT
    p.p_brand AS brand, p.c_code AS company_code, p.b_id AS branch_id, p.b_code AS branch_code,
    p.b_name AS branch_name, p.s_date AS sales_date, p.grp AS group_sales_num, p.found AS parent_found,
    p.n AS bills, p.gt AS grand_total_sum, p.pay AS payment_total_sum, p.gt - p.pay AS gap
FROM
(
    SELECT a.brand AS p_brand, any(a.company_code) AS c_code, any(a.branch_id) AS b_id, a.branch_code AS b_code,
           any(a.branch_name) AS b_name, a.sales_date AS s_date,
           if(a.parent_link_sales_num != '', a.parent_link_sales_num, a.sales_num) AS grp,
           toUInt8(max(a.sales_num = grp)) AS found, toUInt32(count()) AS n,
           toDecimal64(sum(a.grand_total), 2) AS gt, toDecimal64(sum(a.payment_total), 2) AS pay
    FROM efn_dwh.v_esb_oms_anom_bill AS a
    WHERE a.is_final = 1
    GROUP BY p_brand, b_code, s_date, grp
) AS p
WHERE abs(p.gt - p.pay) > 100;

-- Info (bukan peringatan, §34.4 butir 4): lubang nomor urut bill_num berpola `<branch_code><yyyymmdd><seq>` per
-- cabang x sales_date x seq_date. Semua struk slice (final dan non-final: void tetap memegang nomor). missing_count =
-- max_seq - min_seq + 1 - jumlah seq unik (nomor sebelum min_seq tidak dinilai). missing_seqs = <= 50 nomor pertama
-- (rentang dibatasi 100000 nomor). nonstandard_bills = struk cabang-hari yang tidak cocok pola (informasi).
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anom_bill_seq_gap AS
SELECT
    q.q_brand AS brand, q.c_code AS company_code, q.b_id AS branch_id, q.b_code AS branch_code,
    q.b_name AS branch_name, q.s_date AS sales_date, q.sd AS seq_date, q.lo AS min_seq, q.hi AS max_seq,
    q.seen AS bills_seen, q.miss AS missing_count,
    arrayStringConcat(arrayMap(m -> toString(m),
        arraySlice(arrayFilter(v -> NOT has(q.seqs, v), range(toUInt64(q.lo), toUInt64(least(q.hi, q.lo + 100000)) + 1)), 1, 50)), ',')
        AS missing_seqs,
    toUInt32(ns.ns_n) AS nonstandard_bills
FROM
(
    SELECT s.brand AS q_brand, any(s.company_code) AS c_code, any(s.branch_id) AS b_id, s.branch_code AS b_code,
           any(s.branch_name) AS b_name, s.sales_date AS s_date, s.seq_date AS sd, min(s.seq) AS lo,
           max(s.seq) AS hi, toUInt32(uniqExact(s.bill_num)) AS seen,
           toUInt32(max(s.seq) - min(s.seq) + 1 - uniqExact(s.seq)) AS miss, groupUniqArray(s.seq) AS seqs
    FROM
    (
        SELECT a.brand AS brand, a.company_code AS company_code, a.branch_id AS branch_id,
               a.branch_code AS branch_code, a.branch_name AS branch_name, a.sales_date AS sales_date,
               a.bill_num AS bill_num, substring(a.bill_num, length(a.branch_code) + 1, 8) AS seq_date,
               toUInt32OrZero(substring(a.bill_num, length(a.branch_code) + 9)) AS seq
        FROM efn_dwh.v_esb_oms_anom_bill AS a
        WHERE a.branch_code != '' AND startsWith(a.bill_num, a.branch_code)
          AND match(substring(a.bill_num, length(a.branch_code) + 1), '^[0-9]{12,}$')
          AND length(a.bill_num) - length(a.branch_code) <= 17
    ) AS s
    GROUP BY q_brand, b_code, s_date, sd
) AS q
LEFT JOIN
(
    SELECT brand, branch_code, sales_date, count() AS ns_n
    FROM efn_dwh.v_esb_oms_anom_bill
    WHERE NOT (branch_code != '' AND startsWith(bill_num, branch_code)
               AND match(substring(bill_num, length(branch_code) + 1), '^[0-9]{12,}$')
               AND length(bill_num) - length(branch_code) <= 17)
    GROUP BY brand, branch_code, sales_date
) AS ns
    ON ns.brand = q.q_brand AND ns.branch_code = q.b_code AND ns.sales_date = q.s_date
WHERE q.miss > 0;

-- Ringkasan per cabang-hari x jenis (§34.4 butir 5). payment_gap severity 'info' sampai T-5 terverifikasi (data tunai
-- PB); bill_seq_gap 'info'; lainnya 'warn'.
CREATE OR REPLACE VIEW efn_dwh.v_esb_oms_anomaly_daily AS
SELECT
    u.u_brand AS brand, u.u_code AS company_code, u.u_bid AS branch_id, u.u_bcode AS branch_code,
    u.u_bname AS branch_name, u.u_day AS day, u.u_kind AS kind, u.u_sev AS severity, u.u_items AS items,
    u.u_amount AS amount
FROM
(
    SELECT toString(d.brand) AS u_brand, toString(d.company_code) AS u_code, toUInt32(d.branch_id) AS u_bid,
           d.branch_code AS u_bcode, any(d.branch_name) AS u_bname, d.business_date AS u_day,
           'date_shift' AS u_kind, 'warn' AS u_sev, toUInt64(count()) AS u_items,
           CAST(sum(d.grand_total), 'Decimal(18, 2)') AS u_amount
    FROM efn_dwh.v_esb_oms_anom_date_shift AS d
    GROUP BY u_brand, u_code, u_bid, u_bcode, u_day
    UNION ALL
    SELECT toString(rs.brand) AS u_brand, toString(rs.company_code) AS u_code, toUInt32(rs.branch_id) AS u_bid,
           rs.branch_code AS u_bcode, any(rs.branch_name) AS u_bname, rs.sales_date AS u_day,
           'retail_sc' AS u_kind, 'warn' AS u_sev, toUInt64(count()) AS u_items,
           CAST(sum(rs.over_total), 'Decimal(18, 2)') AS u_amount
    FROM efn_dwh.v_esb_oms_anom_retail_sc AS rs
    GROUP BY u_brand, u_code, u_bid, u_bcode, u_day
    UNION ALL
    SELECT toString(sg.brand) AS u_brand, toString(sg.company_code) AS u_code, toUInt32(sg.branch_id) AS u_bid,
           sg.branch_code AS u_bcode, any(sg.branch_name) AS u_bname, sg.sales_date AS u_day,
           'summary_gap' AS u_kind, 'warn' AS u_sev, toUInt64(sum(abs(sg.diff_bills))) AS u_items,
           CAST(sum(abs(sg.diff_grand_total)), 'Decimal(18, 2)') AS u_amount
    FROM efn_dwh.v_esb_oms_anom_summary_gap AS sg
    GROUP BY u_brand, u_code, u_bid, u_bcode, u_day
    UNION ALL
    SELECT toString(pg.brand) AS u_brand, toString(pg.company_code) AS u_code, toUInt32(pg.branch_id) AS u_bid,
           pg.branch_code AS u_bcode, any(pg.branch_name) AS u_bname, pg.sales_date AS u_day,
           'payment_gap' AS u_kind, 'info' AS u_sev, toUInt64(count()) AS u_items,
           CAST(sum(abs(pg.gap)), 'Decimal(18, 2)') AS u_amount
    FROM efn_dwh.v_esb_oms_anom_payment_gap AS pg
    GROUP BY u_brand, u_code, u_bid, u_bcode, u_day
    UNION ALL
    SELECT toString(bs.brand) AS u_brand, toString(bs.company_code) AS u_code, toUInt32(bs.branch_id) AS u_bid,
           bs.branch_code AS u_bcode, any(bs.branch_name) AS u_bname, bs.sales_date AS u_day,
           'bill_seq_gap' AS u_kind, 'info' AS u_sev, toUInt64(sum(bs.missing_count)) AS u_items,
           CAST(0, 'Decimal(18, 2)') AS u_amount
    FROM efn_dwh.v_esb_oms_anom_bill_seq_gap AS bs
    GROUP BY u_brand, u_code, u_bid, u_bcode, u_day
) AS u;
