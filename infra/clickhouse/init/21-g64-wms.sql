-- Gelombang 64 (efn-data-ai-engineer): mart gudang EFN Insight supermarket (docs/04 §28.17.2, ADR-052 Proposed,
-- L-297..L-299, fit-gap docs/fit-gap/G64_SMD_WMS.md). Idempoten (CREATE TABLE IF NOT EXISTS / CREATE OR REPLACE VIEW).
-- Dijalankan clickhouse-init.sh setiap deploy setelah 01..21-g52 (butuh tabel 04-fase1 fact_stock_snapshot /
-- stock_snapshot_run dan 17-g47 dim_sm_warehouse).
--
-- Arah data (ADR-003): Odoo replica -> ETL 15 menit (services/etl/efn_etl/sm_wms.py, flag ETL_ENABLE_SM_WMS default
-- false, butuh ETL_ENABLE_SM) -> tabel di bawah -> view efn_dwh.v_sm_wms_picking_daily / v_sm_bin_occupancy (INVOKER,
-- FINAL di subquery) -> view efn_insight.* DEFINER (access/insight-sm-access.sql) + row policy efn_insight_scope kelas
-- W persona dc,exec (access/insight-sm-policy.sh).
--
-- PDP (L-297, R-L01): grain agregat wave x zona; TANPA kolom pelaku (user/picker/create_uid), tanpa partner, tanpa nama
-- wave/picking (teks bebas). L-196: tidak membaca efn_esb / data legacy. Hanya company/warehouse di dim_sm_warehouse.
-- qty Decimal(18,3) di tabel; view mengeluarkan Float64 (pola 18-g51). Waktu UTC.

-- ============================================================== Dimensi gudang (job sm_wms_dims)
-- Lokasi warehouse SM (semua usage; view memakai usage = 'internal'). zone_location_id = anak langsung lot_stock_id
-- warehouse yang menjadi leluhur lokasi (lokasi zona: id dirinya sendiri); 0 = di luar Stock (Input, Output, lane) atau
-- lot_stock itu sendiri. storage_category_id 0 = tanpa kategori.
CREATE TABLE IF NOT EXISTS efn_dwh.dim_sm_location
(
    location_id          UInt32,
    company_id           UInt32,
    warehouse_id         UInt32,
    name                 String,
    complete_name        String,
    usage                LowCardinality(String),
    zone_location_id     UInt32,
    storage_category_id  UInt32,
    active               UInt8,
    write_date           DateTime64(6, 'UTC'),
    _loaded_at           DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(write_date)
ORDER BY location_id;

-- Storage category CE (stock.storage.category). max_weight kg (0 = tanpa batas berat); allow_new_product
-- empty|same|mixed.
CREATE TABLE IF NOT EXISTS efn_dwh.dim_sm_storage_category
(
    storage_category_id  UInt32,
    company_id           UInt32,
    name                 String,
    max_weight           Float64,
    allow_new_product    LowCardinality(String),
    write_date           DateTime64(6, 'UTC'),
    _loaded_at           DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(write_date)
ORDER BY storage_category_id;

-- Kapasitas per produk / tipe paket (stock.storage.category.capacity). Salin penuh tiap siklus; baris yang dihapus di
-- Odoo -> active 0 dengan versi synced_at lebih baru. View hanya memakai baris produk aktif.
CREATE TABLE IF NOT EXISTS efn_dwh.dim_sm_storage_capacity
(
    capacity_id          UInt32,
    storage_category_id  UInt32,
    company_id           UInt32,
    product_id           UInt32,
    package_type_id      UInt32,
    quantity             Decimal(18, 3),
    active               UInt8,
    synced_at            DateTime64(6, 'UTC'),
    _loaded_at           DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(synced_at)
ORDER BY capacity_id;

-- Berat per satuan UoM produk (product_product.weight, kg). 0 = belum diisi (fit-gap W-16: seed wajib mengisi berat).
CREATE TABLE IF NOT EXISTS efn_dwh.dim_sm_product_weight
(
    product_id   UInt32,
    company_id   UInt32,
    weight_kg    Float64,
    write_date   DateTime64(6, 'UTC'),
    _loaded_at   DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(write_date)
ORDER BY product_id;

-- ============================================================== Fakta wave x zona (job sm_wms_picking)
-- Satu baris per (grup, zona). Grup = wave/batch CE (wave_id = stock_picking_batch.id, picking_id = 0) ATAU picking tanpa
-- batch (wave_id = 0, picking_id = stock_picking.id; pembanding/penerimaan/putaway). day = tanggal WIB created_at grup
-- (stabil -> kunci RMT tidak berubah saat wave selesai). Baris yang tidak dihasilkan lagi untuk grup yang dihitung ulang
-- (baris pindah zona, picking/wave batal) ditulis sebagai nisan pickings = 0; view memfilter pickings > 0.
-- deadline_at = scheduled_date wave CE (atau picking); on_time = done_at <= deadline_at (NULL bila belum selesai).
-- delivery_date/cutoff_at = MIN efn_delivery_date/efn_cutoff_at move (efn_wms W-06; NULL tanpa modul itu).
CREATE TABLE IF NOT EXISTS efn_dwh.fact_sm_wms_picking
(
    day                Date,
    company_id         UInt32,
    warehouse_id       UInt32,
    wave_id            UInt32,
    picking_id         UInt32,
    zone_location_id   UInt32,
    is_wave            UInt8,
    picking_type_id    UInt32,
    picking_type_code  LowCardinality(String),
    delivery_date      Nullable(Date),
    cutoff_at          Nullable(DateTime64(0, 'UTC')),
    pickings           UInt32,
    pickings_done      UInt32,
    lines              UInt32,
    lines_done         UInt32,
    qty                Decimal(18, 3),
    qty_done           Decimal(18, 3),
    created_at         DateTime64(0, 'UTC'),
    deadline_at        Nullable(DateTime64(0, 'UTC')),
    done_at            Nullable(DateTime64(0, 'UTC')),
    lead_time_min      Nullable(UInt32),
    on_time            Nullable(UInt8),
    computed_at        DateTime64(6, 'UTC'),
    _loaded_at         DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(computed_at)
PARTITION BY toYYYYMM(day)
ORDER BY (company_id, warehouse_id, day, wave_id, picking_id, zone_location_id)
TTL day + INTERVAL 3 YEAR
SETTINGS ttl_only_drop_parts = 1;

-- ============================================================== View semantik (INVOKER; dibungkus efn_insight DEFINER)
-- WH-1 wave tepat waktu %, WH-2 lead time per zona, WH-3 lines/qty per zona per hari. zone_name '' = di luar zona.
CREATE OR REPLACE VIEW efn_dwh.v_sm_wms_picking_daily AS
SELECT
    f.day AS day,
    f.company_id AS company_id,
    f.warehouse_id AS warehouse_id,
    if(w.is_dc = 1, 'dc', 'outlet') AS outlet_type,
    f.wave_id AS wave_id,
    f.picking_id AS picking_id,
    f.is_wave AS is_wave,
    f.picking_type_id AS picking_type_id,
    toString(f.picking_type_code) AS picking_type_code,
    f.zone_location_id AS zone_location_id,
    if(ifNull(z.found, 0) = 1, z.zname, '') AS zone_name,
    f.delivery_date AS delivery_date,
    f.cutoff_at AS cutoff_at,
    f.pickings AS pickings,
    f.pickings_done AS pickings_done,
    f.lines AS lines,
    f.lines_done AS lines_done,
    toFloat64(f.qty) AS qty,
    toFloat64(f.qty_done) AS qty_done,
    f.created_at AS created_at,
    f.deadline_at AS deadline_at,
    f.done_at AS done_at,
    f.lead_time_min AS lead_time_min,
    f.on_time AS on_time
FROM
(
    SELECT day, company_id, warehouse_id, wave_id, picking_id, zone_location_id, is_wave, picking_type_id,
           picking_type_code, delivery_date, cutoff_at, pickings, pickings_done, lines, lines_done, qty, qty_done,
           created_at, deadline_at, done_at, lead_time_min, on_time
    FROM efn_dwh.fact_sm_wms_picking FINAL
    WHERE pickings > 0
) AS f
INNER JOIN (SELECT warehouse_id, company_id, is_dc FROM efn_dwh.dim_sm_warehouse FINAL) AS w
    ON w.warehouse_id = f.warehouse_id AND w.company_id = f.company_id
LEFT JOIN (SELECT location_id, name AS zname, toUInt8(1) AS found FROM efn_dwh.dim_sm_location FINAL) AS z
    ON z.location_id = f.zone_location_id;

-- WH-4 utilisasi bin per zona, WH-5 bin kosong/penuh. Satu baris per lokasi internal aktif DI DALAM zona (zona itu
-- sendiri ikut, is_zone = 1) pada snapshot stok selesai TERAKHIR (stock_snapshot_run). Isi = quant positif snapshot.
-- utilization_weight = Σ qty x berat produk / max_weight kategori (NULL bila kategori tanpa batas berat);
-- utilization_qty = Σ_produk qty / kapasitas produk kategori (hanya produk ber-kapasitas; NULL bila tidak ada);
-- utilization = yang lebih besar dari keduanya. weight_missing_skus = SKU di bin tanpa berat (berat terhitung kurang).
-- capacity_qty = Σ kapasitas produk yang ada di bin (bermakna untuk kategori `same`, satu SKU per bin).
CREATE OR REPLACE VIEW efn_dwh.v_sm_bin_occupancy AS
SELECT
    r.ts AS snapshot_ts,
    w.company_id AS company_id,
    l.warehouse_id AS warehouse_id,
    if(w.is_dc = 1, 'dc', 'outlet') AS outlet_type,
    l.zone_location_id AS zone_location_id,
    if(ifNull(z.found, 0) = 1, z.zname, '') AS zone_name,
    l.location_id AS location_id,
    l.complete_name AS location_name,
    toUInt8(l.location_id = l.zone_location_id) AS is_zone,
    l.storage_category_id AS storage_category_id,
    if(ifNull(sc.found, 0) = 1, sc.cname, '') AS storage_category,
    if(ifNull(sc.found, 0) = 1, toString(sc.allow_new_product), '') AS allow_new_product,
    if(ifNull(sc.found, 0) = 1 AND sc.max_weight > 0, toNullable(sc.max_weight), NULL) AS max_weight_kg,
    if(ifNull(oc.any_cap, 0) = 1, toNullable(oc.cap_sum), NULL) AS capacity_qty,
    ifNull(oc.qty_sum, 0) AS qty,
    ifNull(oc.wsum, 0) AS weight_kg,
    ifNull(oc.wmiss, 0) AS weight_missing_skus,
    ifNull(oc.skus, 0) AS sku_count,
    if(ifNull(sc.found, 0) = 1 AND sc.max_weight > 0, toNullable(ifNull(oc.wsum, 0) / sc.max_weight), NULL)
        AS utilization_weight,
    if(ifNull(oc.any_cap, 0) = 1, toNullable(oc.util_q), NULL) AS utilization_qty,
    multiIf(isNull(utilization_weight), utilization_qty, isNull(utilization_qty), utilization_weight,
            greatest(utilization_weight, utilization_qty)) AS utilization,
    toUInt8(ifNull(oc.skus, 0) = 0) AS is_empty
FROM
(
    SELECT location_id, warehouse_id, complete_name, zone_location_id, storage_category_id
    FROM efn_dwh.dim_sm_location FINAL
    WHERE active = 1 AND usage = 'internal' AND zone_location_id != 0
) AS l
INNER JOIN (SELECT warehouse_id, company_id, is_dc FROM efn_dwh.dim_sm_warehouse FINAL) AS w
    ON w.warehouse_id = l.warehouse_id
LEFT JOIN (SELECT location_id, name AS zname, toUInt8(1) AS found FROM efn_dwh.dim_sm_location FINAL) AS z
    ON z.location_id = l.zone_location_id
LEFT JOIN
(
    SELECT storage_category_id, name AS cname, max_weight, allow_new_product, toUInt8(1) AS found
    FROM efn_dwh.dim_sm_storage_category FINAL
) AS sc ON sc.storage_category_id = l.storage_category_id
LEFT JOIN
(
    SELECT
        a.location_id AS location_id,
        sum(a.q) AS qty_sum,
        toUInt32(count()) AS skus,
        sum(a.q * a.wkg) AS wsum,
        toUInt32(countIf(a.wkg <= 0)) AS wmiss,
        sumIf(a.cap, a.cap_found = 1) AS cap_sum,
        sumIf(a.q / a.cap, a.cap_found = 1 AND a.cap > 0) AS util_q,
        max(a.cap_found) AS any_cap
    FROM
    (
        SELECT
            s.location_id AS location_id, s.product_id AS product_id, s.qp AS q, ifNull(pw.weight_kg, 0) AS wkg,
            ifNull(c.cap_qty, 0) AS cap, toUInt8(ifNull(c.found, 0)) AS cap_found
        FROM
        (
            SELECT location_id, product_id, toFloat64(sum(quantity)) AS qp
            FROM efn_dwh.fact_stock_snapshot
            WHERE snapshot_date = (SELECT max(snapshot_date) FROM efn_dwh.stock_snapshot_run)
              AND snapshot_ts = (SELECT max(snapshot_ts) FROM efn_dwh.stock_snapshot_run)
              AND warehouse_id IN (SELECT warehouse_id FROM efn_dwh.dim_sm_warehouse FINAL)
            GROUP BY location_id, product_id
            HAVING qp > 0
        ) AS s
        INNER JOIN (SELECT location_id, storage_category_id FROM efn_dwh.dim_sm_location FINAL) AS lc
            ON lc.location_id = s.location_id
        LEFT JOIN (SELECT product_id, weight_kg FROM efn_dwh.dim_sm_product_weight FINAL) AS pw
            ON pw.product_id = s.product_id
        LEFT JOIN
        (
            SELECT storage_category_id, product_id, toFloat64(sum(quantity)) AS cap_qty, toUInt8(1) AS found
            FROM efn_dwh.dim_sm_storage_capacity FINAL
            WHERE active = 1 AND product_id != 0
            GROUP BY storage_category_id, product_id
        ) AS c ON c.storage_category_id = lc.storage_category_id AND c.product_id = s.product_id
    ) AS a
    GROUP BY a.location_id
) AS oc ON oc.location_id = l.location_id
CROSS JOIN
(
    SELECT if(count() = 0, NULL, toNullable(max(snapshot_ts))) AS ts FROM efn_dwh.stock_snapshot_run
) AS r;
