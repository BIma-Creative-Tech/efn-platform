-- Gelombang 72 (docs/04 §30.18, ADR-051 amandemen A3 -- Proposed): prakiraan permintaan toko -> pemasok (CK 4, CKWH 38,
-- gudang, dst.) per produk per hari untuk pratinjau MOQ production planning. HANYA view (tanpa tabel baru, tanpa ALTER):
-- idempoten (CREATE OR REPLACE VIEW). Dijalankan clickhouse-init.sh setiap deploy SETELAH 25-g68-esb-pl-waste-
-- fillrate.sql (tabel fact_esb_transfer_request_line) dan SEBELUM access/*.sql (wrapper efn_insight membaca view ini).
-- Pembaca: efn_insight_definer -> efn_insight.v_esb_store_order_forecast (row policy kelas PT, insight-esb-policy.sh).
-- Tanpa data orang (PDP L-110): hanya cabang, produk, qty.
--
-- Sumber = efn_dwh.fact_esb_transfer_request_line (GTR ESB), pola baca §25.4 sama dengan v_esb_fill_rate_line: FINAL +
-- hanya versi slice ber-checkpoint (entity 'transfer_request', scope '*'). requester = destinationBranchID (toko),
-- supplier = originBranchID (CK/gudang) [B, sama G68].
--
-- Tanggal = transfer_date. Itu SATU-SATUNYA kolom tanggal di tabel fakta (tanggal dokumen permintaan transfer = hari
-- slice ESB). Tabel tidak menyimpan "tanggal dibutuhkan"/required date terpisah; bila ESB punya field itu, perlu kolom
-- baru di esb-extract (di luar G72) [B].
-- Qty = request_qty (yang diminta toko, bukan qty disetujui/dikirim). Baris dihitung bila status_id IN (3, 6, 8)
-- (GTR_COUNTED_STATUS G68 [B]; permintaan batal/draf tidak dihitung), request_qty > 0, product_code != ''.
-- bypass_gd TIDAK disaring (tetap permintaan toko). qty tidak pernah dijumlah lintas satuan (uom ikut kunci seri).
--
-- Metode (konstanta; berubah = rilis view):
--   hari ini   T0 = toDate(now(), 'Asia/Jakarta')
--   seri       = (brand, company_code, requester, supplier, product_code, uom); qty harian = Σ request_qty per
--                transfer_date
--   jendela    = 56 hari SEBELUM hari ini: [T0 - 56, T0 - 1] (8 tanggal per hari-dalam-minggu; hari ini tidak ikut
--                karena slice hari berjalan belum lengkap)
--   seri aktif = punya >= 1 hari ber-order di [T0 - 28, T0 - 1]; seri lain tidak menghasilkan baris
--   median     = quantileExactInclusive(0.5) atas qty harian hari BER-ORDER (qty > 0) di jendela, semua hari-dalam-
--                minggu (jumlah genap -> rata-rata dua nilai tengah)
--   hari lonjakan (spike) = qty harian > 3 x median
--   tanggal prakiraan = T0 + 1 .. T0 + 7 (tujuh hari ke depan, masing-masing satu hari-dalam-minggu)
--   kandidat   = 8 tanggal di jendela dengan hari-dalam-minggu SAMA dengan tanggal prakiraan, terbaru dulu; tanggal
--                tanpa order bernilai 0
--   ATURAN NOL = baris hanya dibuat bila seri punya >= 1 order pada hari-dalam-minggu itu di jendela; jadi hari tanpa
--                order dihitung 0 HANYA untuk hari-dalam-minggu yang pernah dipesan. Hari-dalam-minggu yang tidak pernah
--                dipesan -> tidak ada baris (= prakiraan 0, pembaca menganggap baris hilang sebagai 0).
--   forecast_qty        = rata-rata <= 4 kandidat terbaru yang BUKAN lonjakan, round(.., 2) (Float64)
--   basis_days          = jumlah kandidat yang dipakai rata-rata (0..4)
--   spike_days_excluded = jumlah kandidat (hari-dalam-minggu itu, seluruh jendela) yang dibuang sebagai lonjakan
-- Kolom company_code = PT peminta dari baris fakta (sama v_esb_fill_rate_line); dibutuhkan row policy efn_insight.
-- [B] belum diverifikasi dengan data nyata: daftar status, arti request_qty vs qty, apakah toko memesan harian.

CREATE OR REPLACE VIEW efn_dwh.v_esb_store_order_forecast AS
SELECT
    f.brand AS brand, f.c_code AS company_code, f.requester_branch_id AS requester_branch_id,
    if(rb.branch_name = '', concat('Cabang #', toString(f.requester_branch_id)), rb.branch_name)
        AS requester_branch_name,
    f.supplier_branch_id AS supplier_branch_id,
    if(sb.branch_name = '', concat('Cabang #', toString(f.supplier_branch_id)), sb.branch_name) AS supplier_branch_name,
    f.product_code AS product_code, f.p_name AS product_name, f.uom_s AS uom, f.fd AS forecast_date,
    toUInt8(toDayOfWeek(f.fd)) AS weekday,
    round(if(length(f.used) = 0, 0., arraySum(f.used) / length(f.used)), 2) AS forecast_qty,
    toUInt8(length(f.used)) AS basis_days,
    toUInt8(length(f.vals) - length(f.nonspike)) AS spike_days_excluded
FROM
(
    SELECT c.brand AS brand, c.c_code AS c_code, c.requester_branch_id AS requester_branch_id,
           c.supplier_branch_id AS supplier_branch_id, c.product_code AS product_code, c.p_name AS p_name,
           c.uom_s AS uom_s, c.fd AS fd, c.vals AS vals,
           arrayFilter(v -> v <= 3 * c.med, c.vals) AS nonspike,
           arraySlice(arrayFilter(v -> v <= 3 * c.med, c.vals), 1, 4) AS used
    FROM
    (
        -- Satu baris per seri x tanggal prakiraan, vals = qty harian 8 tanggal kandidat, terbaru dulu, tanpa order = 0.
        SELECT s.brand AS brand, s.c_code AS c_code, s.requester_branch_id AS requester_branch_id,
               s.supplier_branch_id AS supplier_branch_id, s.product_code AS product_code, s.p_name AS p_name,
               s.uom_s AS uom_s, s.med AS med, fd,
               arrayMap(x -> s.qmap[x],
                        arrayFilter(x -> x >= s.t0 - 56 AND x < s.t0, arrayMap(k -> fd - 7 * k, range(1, 10)))) AS vals
        FROM
        (
            SELECT d.brand AS brand, d.c_code AS c_code, d.requester_branch_id AS requester_branch_id,
                   d.supplier_branch_id AS supplier_branch_id, d.product_code AS product_code,
                   d.uom_s AS uom_s, argMax(d.p_name_d, d.o_day) AS p_name,
                   mapFromArrays(groupArray(d.o_day), groupArray(d.qty_d)) AS qmap,
                   quantileExactInclusive(0.5)(d.qty_d) AS med, any(d.t0) AS t0
            FROM
            (
                SELECT brand, CAST(company_code, 'String') AS c_code, requester_branch_id, supplier_branch_id,
                       product_code, CAST(uom, 'String') AS uom_s, transfer_date AS o_day,
                       sum(toFloat64(request_qty)) AS qty_d, any(product_name) AS p_name_d,
                       any(toDate(now(), 'Asia/Jakarta')) AS t0
                FROM efn_dwh.fact_esb_transfer_request_line FINAL
                WHERE transfer_date >= toDate(now(), 'Asia/Jakarta') - 56
                  AND transfer_date < toDate(now(), 'Asia/Jakarta')
                  AND status_id IN (3, 6, 8) AND request_qty > 0 AND product_code != ''
                  AND (brand, transfer_date, _version) IN
                      (SELECT brand, day, finished_at FROM efn_esb.extract_checkpoint FINAL
                       WHERE entity = 'transfer_request' AND scope_key = '*')
                GROUP BY brand, c_code, requester_branch_id, supplier_branch_id, product_code, uom_s, o_day
            ) AS d
            GROUP BY brand, c_code, requester_branch_id, supplier_branch_id, product_code, uom_s
            HAVING max(d.o_day) >= any(d.t0) - 28
        ) AS s
        ARRAY JOIN arrayMap(i -> s.t0 + i, range(1, 8)) AS fd
    ) AS c
    WHERE arrayExists(v -> v > 0, c.vals)
) AS f
LEFT JOIN (SELECT brand, branch_id, branch_name FROM efn_dwh.dim_esb_branch FINAL) AS rb
    ON rb.brand = f.brand AND rb.branch_id = f.requester_branch_id
LEFT JOIN (SELECT brand, branch_id, branch_name FROM efn_dwh.dim_esb_branch FINAL) AS sb
    ON sb.brand = f.brand AND sb.branch_id = f.supplier_branch_id;
