-- Gelombang 71 "Bahan & produksi CK" (docs/04 §35.3, L-286..L-291; turunan baca di atas ADR-040 + ADR-041, keduanya
-- Proposed). Idempoten (CREATE ... IF NOT EXISTS / CREATE OR REPLACE VIEW). Dijalankan clickhouse-init.sh setiap deploy
-- setelah 01..26 (glob /init/schema/*.sql, urutan nama) dan SEBELUM access/*.sql (wrapper efn_insight membaca view di
-- bawah).
--
-- Penulis: HANYA `python -m efn_esb refresh-material` / jadwal harian loop `run` (services/esb-extract/efn_esb/
-- material.py), role esb_writer = SELECT + INSERT (tanpa CREATE/DROP/ALTER/TRUNCATE, pola SEC-AG-01 / G67). Tabel dibuat
-- admin di sini: engine MergeTree + storage_policy 'encrypted' (ADR-022) tidak bisa dipilih esb_writer; clickhouse-init.sh
-- GAGAL (fail-closed, hak esb_writer dicabut) bila salah satu tabel bukan MergeTree/encrypted.
-- Versi-insert (pola G67 §31.3): setiap refresh satu brand meng-INSERT versi baru (`_version` = mulai run, UTC) ke
-- keempat tabel, urutan issue -> ck_product -> daily -> item. Keempat view efn_dwh.v_esb_* di bawah menampilkan versi
-- `max(_version)` per brand dari tabel ITEM (ditulis terakhir) -> keempat view berpindah versi bersamaan; refresh yang
-- gagal di tengah tidak pernah menampilkan campuran versi, dan versi tanpa isu (tabel issue tanpa baris versi itu) =
-- daftar isu kosong, bukan isu versi lama.
-- Kolom (urutan = kontrak view §35.3) diuji sama dengan efn_esb/material.py (*_COLUMNS) di tests/test_material.py.
-- company_code = PT brand dari dim_esb_branch (satu PT per brand; brand multi-PT ditolak, pola SEC-MB-01).
-- PDP/komersial: tanpa nama supplier (supplier perorangan = PII, §27.13) dan tanpa identitas orang. Nilai Rupiah teoretis
-- (HPP BOM) = data komersial sensitif (L-288): hanya esb_writer (tulis) + efn_insight_definer (baca, wrapper DEFINER +
-- row policy kelas PT); TIDAK di-grant ke metabase_reader / text2sql / forecast / mig / segment. insight-web hanya
-- men-SELECT kolom Rupiah untuk persona exec.
-- Retensi: TTL 14 hari per baris (refresh harian; versi lama terbuang sendiri). Bila refresh berhenti > 14 hari, view
-- menjadi kosong (fail-visible, bukan data basi diam-diam).

-- Langkah 1-6 §35.2: kebutuhan bahan beli teoretis per hari (jendela harian) + kiriman masuk bersatuan sama.
CREATE TABLE IF NOT EXISTS efn_dwh.mart_esb_mat_daily
(
    brand          LowCardinality(String),
    company_code   LowCardinality(String),
    branch_id      UInt32,                          -- cabang CK (ESB_CK_BRANCHES)
    day            Date,
    material_code  String,
    material_name  String,
    uom            LowCardinality(String),          -- satuan baris BOM
    th_qty         Float64,                         -- kebutuhan teoretis (satuan BOM)
    th_value       Float64,                         -- th_qty x last_hpp (Rupiah)
    delivered_qty  Float64,                         -- kiriman masuk dari cabang bukan-CK, satuan sama
    products       UInt16,                          -- jumlah produk CK yang memakai bahan itu hari itu
    _version       DateTime64(3, 'UTC'),
    _loaded_at     DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (brand, company_code, _version, branch_id, day, material_code)
TTL toDateTime(_loaded_at) + INTERVAL 14 DAY
SETTINGS storage_policy = 'encrypted';

-- Langkah 6-8: per bahan beli atas jendela statistik (minggu penuh Senin-Minggu): rasio kiriman/teoretis, ABC/XYZ,
-- lead time, SS/ROP, stok snapshot terbaru.
CREATE TABLE IF NOT EXISTS efn_dwh.mart_esb_mat_item
(
    brand             LowCardinality(String),
    company_code      LowCardinality(String),
    branch_id         UInt32,
    period_start      Date,                         -- Senin
    period_end        Date,                         -- Minggu
    material_code     String,
    material_name     String,
    uom               LowCardinality(String),
    used_in_products  UInt16,
    th_qty            Float64,
    th_value          Float64,
    avg_daily         Float64,                      -- th_qty / hari jendela statistik
    cv_weekly         Nullable(Float64),            -- CV qty mingguan (minggu tanpa produksi = 0)
    abc               LowCardinality(String),       -- A | B | C atas th_value
    xyz               LowCardinality(String),       -- X | Y | Z atas cv_weekly
    delivered_qty     Float64,
    delivered_uom     String,
    ratio             Nullable(Float64),            -- delivered / th (NULL bila none / uom_mismatch)
    implied_per_unit  Nullable(Float64),            -- uom_mismatch: th_qty / delivered_qty
    status            LowCardinality(String),       -- none|uom_mismatch|outlier|much_lower|lower|ok|higher|much_higher
    waste_qty         Float64,
    waste_value       Float64,
    lead_days         Float64,
    lead_src          LowCardinality(String),       -- po_median | default
    safety_stock      Float64,
    rop               Float64,
    stock_qty         Nullable(Float64),            -- NULL = tidak ada stok bersatuan sama di snapshot terbaru
    stock_date        Nullable(Date),
    cover_days        Nullable(Float64),
    _version          DateTime64(3, 'UTC'),
    _loaded_at        DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (brand, company_code, _version, branch_id, material_code)
TTL toDateTime(_loaded_at) + INTERVAL 14 DAY
SETTINGS storage_policy = 'encrypted';

-- Langkah 9: produk CK (diproduksi di jendela statistik) -- keluaran vs produksi, pola hari.
CREATE TABLE IF NOT EXISTS efn_dwh.mart_esb_ck_product
(
    brand             LowCardinality(String),
    company_code      LowCardinality(String),
    branch_id         UInt32,
    period_start      Date,
    period_end        Date,
    product_code      String,
    product_name      String,
    uom               LowCardinality(String),       -- satuan produksi dominan
    ratio_src         LowCardinality(String),       -- bom_ratio|assumed_1|batch_scaled_by_mass|excluded_batch_unknown|no_bom|bad_ratio
    produced          Float64,                      -- tanpa hari outlier
    prod_days         UInt16,
    avg_per_prod_day  Float64,
    cv_per_prod_day   Nullable(Float64),
    delivered_out     Float64,                      -- kiriman ke cabang lain, satuan kompatibel
    outlets           UInt16,
    internal_use      Float64,                      -- dipakai sebagai bahan antara produk CK lain (teoretis)
    out_ratio         Nullable(Float64),            -- (delivered_out + internal_use) / produced
    waste_qty         Float64,
    waste_value       Float64,
    dow_avg           Array(Float64),               -- 7 nilai Senin..Minggu: total hari itu / jumlah minggu
    _version          DateTime64(3, 'UTC'),
    _loaded_at        DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (brand, company_code, _version, branch_id, product_code)
TTL toDateTime(_loaded_at) + INTERVAL 14 DAY
SETTINGS storage_policy = 'encrypted';

-- Isu kualitas data (L-289: dibuang dari total, ditampilkan, tidak dikoreksi otomatis).
CREATE TABLE IF NOT EXISTS efn_dwh.mart_esb_mat_issue
(
    brand          LowCardinality(String),
    company_code   LowCardinality(String),
    branch_id      UInt32,
    kind           LowCardinality(String),          -- prod_outlier|bom_excluded|bom_scaled|ratio_assumed|prod_imbalance|mat_*
    code           String,
    name           String,
    day            Nullable(Date),                  -- hanya prod_outlier
    qty            Nullable(Float64),
    ref_qty        Nullable(Float64),
    value          Nullable(Float64),
    _version       DateTime64(3, 'UTC'),
    _loaded_at     DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (brand, company_code, _version, branch_id, kind, code)
TTL toDateTime(_loaded_at) + INTERVAL 14 DAY
SETTINGS storage_policy = 'encrypted';

-- Versi refresh terakhir per brand (jangkar = mart_esb_mat_item, ditulis terakhir), kolom = tabel tanpa
-- _version/_loaded_at (sumber wrapper efn_insight.* DEFINER).
CREATE OR REPLACE VIEW efn_dwh.v_esb_mat_daily AS
SELECT t.brand AS brand, t.company_code AS company_code, t.branch_id AS branch_id, t.day AS day,
       t.material_code AS material_code, t.material_name AS material_name, t.uom AS uom, t.th_qty AS th_qty,
       t.th_value AS th_value, t.delivered_qty AS delivered_qty, t.products AS products
FROM efn_dwh.mart_esb_mat_daily AS t
WHERE (t.brand, t._version) IN
      (SELECT brand, max(_version) FROM efn_dwh.mart_esb_mat_item GROUP BY brand);

CREATE OR REPLACE VIEW efn_dwh.v_esb_mat_item AS
SELECT t.brand AS brand, t.company_code AS company_code, t.branch_id AS branch_id, t.period_start AS period_start,
       t.period_end AS period_end, t.material_code AS material_code, t.material_name AS material_name, t.uom AS uom,
       t.used_in_products AS used_in_products, t.th_qty AS th_qty, t.th_value AS th_value, t.avg_daily AS avg_daily,
       t.cv_weekly AS cv_weekly, t.abc AS abc, t.xyz AS xyz, t.delivered_qty AS delivered_qty,
       t.delivered_uom AS delivered_uom, t.ratio AS ratio, t.implied_per_unit AS implied_per_unit, t.status AS status,
       t.waste_qty AS waste_qty, t.waste_value AS waste_value, t.lead_days AS lead_days, t.lead_src AS lead_src,
       t.safety_stock AS safety_stock, t.rop AS rop, t.stock_qty AS stock_qty, t.stock_date AS stock_date,
       t.cover_days AS cover_days
FROM efn_dwh.mart_esb_mat_item AS t
WHERE (t.brand, t._version) IN
      (SELECT brand, max(_version) FROM efn_dwh.mart_esb_mat_item GROUP BY brand);

CREATE OR REPLACE VIEW efn_dwh.v_esb_ck_product AS
SELECT t.brand AS brand, t.company_code AS company_code, t.branch_id AS branch_id, t.period_start AS period_start,
       t.period_end AS period_end, t.product_code AS product_code, t.product_name AS product_name, t.uom AS uom,
       t.ratio_src AS ratio_src, t.produced AS produced, t.prod_days AS prod_days,
       t.avg_per_prod_day AS avg_per_prod_day, t.cv_per_prod_day AS cv_per_prod_day,
       t.delivered_out AS delivered_out, t.outlets AS outlets, t.internal_use AS internal_use,
       t.out_ratio AS out_ratio, t.waste_qty AS waste_qty, t.waste_value AS waste_value, t.dow_avg AS dow_avg
FROM efn_dwh.mart_esb_ck_product AS t
WHERE (t.brand, t._version) IN
      (SELECT brand, max(_version) FROM efn_dwh.mart_esb_mat_item GROUP BY brand);

CREATE OR REPLACE VIEW efn_dwh.v_esb_mat_issue AS
SELECT t.brand AS brand, t.company_code AS company_code, t.branch_id AS branch_id, t.kind AS kind, t.code AS code,
       t.name AS name, t.day AS day, t.qty AS qty, t.ref_qty AS ref_qty, t.value AS value
FROM efn_dwh.mart_esb_mat_issue AS t
WHERE (t.brand, t._version) IN
      (SELECT brand, max(_version) FROM efn_dwh.mart_esb_mat_item GROUP BY brand);
