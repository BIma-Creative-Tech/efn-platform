#!/bin/sh
# G72 (docs/04 §30.18, ADR-051 A3 Proposed): uji PERILAKU efn_dwh.v_esb_store_order_forecast di ClickHouse 24.8 dengan
# fixture SINTETIS (kode TST-*, cabang 901/902; bukan data klien). Badan tabel + view = infra/clickhouse/init/
# 25-g68-esb-pl-waste-fillrate.sql + 30-g72-store-order-forecast.sql APA ADANYA (efn_dwh./efn_esb. diganti ke database
# uji `efn_g72_fc_test`). Semua objek uji dihapus di akhir. Row policy kelas PT TIDAK diuji di sini (predikat sama
# dengan view PT lain; diuji g52_row_policy_harness.sh / g68_views_harness.sh).
#
# Tanggal relatif ke T0 = toDate(now(), 'Asia/Jakarta'); jangan dijalankan tepat di pergantian hari WIB.
# Seri utama TST-001/PCS (toko 901 -> CK 902), hari order positif: T0-7:10, T0-14:100, T0-21:12, T0-35:14, T0-42:8,
# T0-49:10, T0-56:6 (hari-dalam-minggu = T0) dan T0-6:5, T0-13:2+3, T0-27:5 (hari-dalam-minggu = T0+1).
#   median 10 hari positif {5,5,5,6,8,10,10,12,14,100} = (8 + 10) / 2 = 9 -> lonjakan = qty > 27 -> hanya T0-14 (100).
#   T0+7: kandidat [10, 100, 12, 0, 14, 8, 10, 6] -> buang 100 -> 4 terbaru [10, 12, 0, 14] -> 9, basis 4, spike 1.
#   T0+1: kandidat [5, 5, 0, 5, 0, 0, 0, 0] -> [5, 5, 0, 5] -> 3.75, basis 4, spike 0.
#   T0+2..T0+6: hari-dalam-minggu tanpa order di jendela -> tidak ada baris (aturan nol).
# Seri TST-001/BOX (satuan beda = seri terpisah): T0-7:2 -> T0+7: [2, 0, 0, 0] -> 0.5, basis 4, spike 0.
# Seri TST-002/PCS: hanya T0-35 (tidak ada order 28 hari terakhir) -> tidak ada baris.
# Dibuang (negatif): status batal (9), hari ini (T0), di luar jendela (T0-63), versi slice lama (tanpa checkpoint),
# product_code ''.
#
# Cara jalan A -- container sekali pakai (tanpa port host; Git Bash: MSYS_NO_PATHCONV=1 + pwd -W), dari root repo:
#   IMG='clickhouse/clickhouse-server:24.8-alpine@sha256:b002e56ed5c16e224c312527f6fcba7e77216fec5d7a88a7828f59efc614feb5'
#   MSYS_NO_PATHCONV=1 docker run -d --name efn-g72-ch \
#     -v "$(pwd -W)/infra/clickhouse/init:/schema:ro" \
#     -v "$(pwd -W)/services/esb-extract/tests/clickhouse:/harness:ro" "$IMG"
#   until docker exec efn-g72-ch clickhouse-client -q 'SELECT 1' >/dev/null 2>&1; do sleep 1; done
#   MSYS_NO_PATHCONV=1 docker exec -e CH=clickhouse-client \
#     -e DDL25=/schema/25-g68-esb-pl-waste-fillrate.sql -e DDL30=/schema/30-g72-store-order-forecast.sql \
#     efn-g72-ch sh /harness/g72_store_order_forecast_harness.sh
#   docker rm -f efn-g72-ch
# Cara jalan B -- stack dev (pola g68_views_harness.sh): CH="clickhouse-client --config-file /tmp/efn-clickhouse-client.xml"
#   DDL25=/init/schema/25-g68-esb-pl-waste-fillrate.sql DDL30=/init/schema/30-g72-store-order-forecast.sql
set -eu

: "${CH:?CH = perintah klien admin ClickHouse}"
HERE="$(dirname "$0")"
DDL25="${DDL25:-${HERE}/../../../../infra/clickhouse/init/25-g68-esb-pl-waste-fillrate.sql}"
DDL30="${DDL30:-${HERE}/../../../../infra/clickhouse/init/30-g72-store-order-forecast.sql}"
DB=efn_g72_fc_test
FAILS=0

cleanup() {
  $CH --query "DROP DATABASE IF EXISTS ${DB} SYNC" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM
cleanup

SCHEMA_SQL="$(cat "$DDL25" "$DDL30" | grep -v '^--' | sed -e "s/efn_dwh\./${DB}./g" -e "s/efn_esb\./${DB}./g")"
case "$SCHEMA_SQL" in
  *efn_dwh.*|*efn_esb.*) echo "g72_harness: masih ada rujukan efn_dwh/efn_esb" >&2; exit 1 ;;
esac
case "$SCHEMA_SQL" in
  *"CREATE OR REPLACE VIEW ${DB}.v_esb_store_order_forecast AS"*) ;;
  *) echo "g72_harness: view prakiraan tidak ditemukan di ${DDL30}" >&2; exit 1 ;;
esac

T0="toDate(now(), 'Asia/Jakarta')"
V0="toDateTime64('2026-10-01 00:00:00.000', 3, 'UTC')"
V1="toDateTime64('2026-11-01 00:00:00.000', 3, 'UTC')"

$CH --multiquery <<EOF
CREATE DATABASE ${DB};
-- Tabel G41 yang dirujuk view (kolom = 12-g41-esb.sql).
CREATE TABLE ${DB}.extract_checkpoint (brand LowCardinality(String), entity LowCardinality(String), scope_key String,
    day Date, status LowCardinality(String), rows UInt64, calls UInt32, finished_at DateTime64(3, 'UTC'),
    written_at DateTime64(3, 'UTC') DEFAULT now64(3))
    ENGINE = ReplacingMergeTree(finished_at) ORDER BY (brand, entity, scope_key, day);
CREATE TABLE ${DB}.dim_esb_branch (brand LowCardinality(String), company_code LowCardinality(String),
    branch_id UInt32, branch_code String, branch_name String, is_ck UInt8, is_store UInt8, active UInt8,
    _version DateTime64(3, 'UTC'), _loaded_at DateTime64(3, 'UTC') DEFAULT now64(3))
    ENGINE = ReplacingMergeTree(_version) ORDER BY (brand, branch_id);
EOF
printf '%s\n' "$SCHEMA_SQL" | $CH --multiquery

$CH --multiquery <<EOF
INSERT INTO ${DB}.dim_esb_branch (brand, company_code, branch_id, branch_code, branch_name, is_ck, is_store, active,
    _version) VALUES
    ('pb', 'PB', 901, 'TST901', 'Toko Uji', 0, 1, 1, ${V1}), ('pb', 'PB', 902, 'TST902', 'CK Uji', 1, 0, 1, ${V1});

INSERT INTO ${DB}.fact_esb_transfer_request_line (brand, company_code, transfer_date, transfer_num,
    requester_branch_id, supplier_branch_id, status_id, status_name, category_type, bypass_gd, finished,
    purchase_request_num, product_id, product_detail_id, product_code, product_name, uom, request_qty, qty,
    pending_qty, available_qty, stock_qty, _version) VALUES
    ('pb', 'PB', ${T0} - 7,  'TF-A07', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 10, 10, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 14, 'TF-A14', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 100, 100, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 21, 'TF-A21', 901, 902, 6, 'Finished', 'C', 0, 1, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 12, 12, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 35, 'TF-A35', 901, 902, 8, 'Finished', 'C', 0, 1, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 14, 14, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 42, 'TF-A42', 901, 902, 3, 'Authorized', 'C', 1, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 8, 8, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 49, 'TF-A49', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 10, 10, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 56, 'TF-A56', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 6, 6, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 6,  'TF-B06', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 5, 5, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 13, 'TF-B13A', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 2, 2, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 13, 'TF-B13B', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 3, 3, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 27, 'TF-B27', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 5, 5, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 7,  'TF-C07', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'BOX', 2, 2, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 35, 'TF-D35', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 2, 2, 'TST-002', 'Produk Uji 2', 'PCS', 7, 7, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 7,  'TF-X07', 901, 902, 9, 'Cancelled', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 50, 50, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0},      'TF-X00', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 999, 999, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 63, 'TF-X63', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 999, 999, 0, 0, 0, ${V1}),
    ('pb', 'PB', ${T0} - 7,  'TF-X07V', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 1, 1, 'TST-001', 'Produk Uji', 'PCS', 500, 500, 0, 0, 0, ${V0}),
    ('pb', 'PB', ${T0} - 7,  'TF-X07E', 901, 902, 3, 'Authorized', 'C', 0, 0, '', 77, 1, '', 'Tak Terpetakan', 'PCS', 40, 40, 0, 0, 0, ${V1});

INSERT INTO ${DB}.extract_checkpoint (brand, entity, scope_key, day, status, rows, calls, finished_at)
SELECT 'pb', 'transfer_request', '*', ${T0} - toUInt16(n), 'done', 0, 0, ${V1}
FROM (SELECT arrayJoin([0, 6, 7, 13, 14, 21, 27, 35, 42, 49, 56, 63]) AS n);
EOF

a() {
  # $1 query -> hasil (baris dipisah newline)
  $CH --query "$1" 2>&1 || echo ERR
}

expect() {
  # $1 nama uji, $2 hasil, $3 harapan
  if [ "$2" = "$3" ]; then echo "OK   $1"; else printf 'FAIL %s\n  dapat: %s\n  harap: %s\n' "$1" "$2" "$3"; FAILS=$((FAILS + 1)); fi
}

F="${DB}.v_esb_store_order_forecast"
ROWS="SELECT concat(brand, '|', company_code, '|', toString(requester_branch_id), '|', requester_branch_name, '|',
    toString(supplier_branch_id), '|', supplier_branch_name, '|', product_code, '|', product_name, '|', uom, '|',
    concat('T0+', toString(dateDiff('day', ${T0}, forecast_date))), '|',
    toString(weekday = toDayOfWeek(forecast_date)), '|', toString(forecast_qty), '|', toString(basis_days), '|',
    toString(spike_days_excluded))
  FROM ${F} ORDER BY product_code, uom, forecast_date"

echo "--- kolom view (urutan:tipe)"
a "SELECT arrayStringConcat(groupArray(concat(name, ':', type)), ', ') FROM
     (SELECT name, type FROM system.columns WHERE database = '${DB}' AND table = 'v_esb_store_order_forecast'
      ORDER BY position)"
echo "--- baris aktual"
ACTUAL="$(a "$ROWS")"
printf '%s\n' "$ACTUAL"

EXPECTED="pb|PB|901|Toko Uji|902|CK Uji|TST-001|Produk Uji|BOX|T0+7|1|0.5|4|0
pb|PB|901|Toko Uji|902|CK Uji|TST-001|Produk Uji|PCS|T0+1|1|3.75|4|0
pb|PB|901|Toko Uji|902|CK Uji|TST-001|Produk Uji|PCS|T0+7|1|9|4|1"
echo "--- baris harapan"
printf '%s\n' "$EXPECTED"
expect "forecast: semua baris (seri PCS + BOX, TST-002 tidak aktif, negatif dibuang)" "$ACTUAL" "$EXPECTED"
expect "kolom: 14 kolom kontrak berurutan" \
  "$(a "SELECT arrayStringConcat(groupArray(name), ',') FROM (SELECT name FROM system.columns
        WHERE database = '${DB}' AND table = 'v_esb_store_order_forecast' ORDER BY position)")" \
  "brand,company_code,requester_branch_id,requester_branch_name,supplier_branch_id,supplier_branch_name,product_code,product_name,uom,forecast_date,weekday,forecast_qty,basis_days,spike_days_excluded"
expect "forecast: tanggal prakiraan hanya T0+1..T0+7" \
  "$(a "SELECT countIf(forecast_date <= ${T0} OR forecast_date > ${T0} + 7) FROM ${F}")" 0

if [ "$FAILS" -ne 0 ]; then
  echo "g72_store_order_forecast_harness: ${FAILS} uji GAGAL" >&2
  exit 1
fi
echo "g72_store_order_forecast_harness: semua uji lulus"
