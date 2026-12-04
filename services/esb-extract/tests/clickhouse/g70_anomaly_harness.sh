#!/bin/sh
# G70 (docs/04 §34.4-§34.5, §34.9 butir 4-5): uji PERILAKU view anomali OMS di ClickHouse 24.8 dengan fixture SINTETIS.
# BELUM PERNAH DIJALANKAN oleh penulis (sesi tanpa shell) -- dijalankan lead, hasil dicatat di laporan
# efn-data-ai-engineer (bagian G70).
#
# Badan tabel + view = infra/clickhouse/init/26-g69-esb-oms.sql + 29-g70-esb-oms-anomaly.sql APA ADANYA (efn_dwh./efn_esb.
# diganti ke database uji). Kasus: date_shift (03:59 vs 04:00 WIB), retail_sc (SC nyata + estimasi extras, Print
# Cancelled, kategori bukan retail, versi kategori lama, ambang pajak tersembunyi 0,50 vs 0,51, T-1 on_vat 0, T-2
# diskon), summary_gap (999 vs 1000, cabang tanpa checkpoint), payment_gap (gabungan lunas tidak muncul, 100 vs 101,
# anak tanpa induk), bill_seq_gap (lubang, void ikut, non-standar), hari berjalan tidak muncul, row policy BR (predikat
# PRODUKSI access/insight-esb-policy.sh). Semua objek uji dihapus di akhir.
#
# Contoh (dev; pola g68_views_harness.sh):
#   docker compose run --rm --entrypoint sh \
#     -v "$(pwd -W)/services/esb-extract/tests/clickhouse:/harness:ro" clickhouse-init \
#     -c 'CH="clickhouse-client --config-file /tmp/efn-clickhouse-client.xml" \
#         POLICY_SH=/init/access/insight-esb-policy.sh DDL26=/init/schema/26-g69-esb-oms.sql \
#         DDL29=/init/schema/29-g70-esb-oms-anomaly.sql sh /harness/g70_anomaly_harness.sh'
set -eu

: "${CH:?CH = perintah klien admin ClickHouse (TLS)}"
HERE="$(dirname "$0")"
POLICY_SH="${POLICY_SH:-${HERE}/../../../../infra/clickhouse/access/insight-esb-policy.sh}"
DDL26="${DDL26:-${HERE}/../../../../infra/clickhouse/init/26-g69-esb-oms.sql}"
DDL29="${DDL29:-${HERE}/../../../../infra/clickhouse/init/29-g70-esb-oms-anomaly.sql}"
# shellcheck disable=SC2034 # dibaca file yang di-source di bawah
ESB_POLICY_DEFINE_ONLY=1
# shellcheck source=/dev/null
. "$POLICY_SH"

KEY="abababababababababababababababababababababababababababababababab"
DB=efn_g70_a_test
TUSER=g70_a_user
TPW="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
FAILS=0

cleanup() {
  $CH --multiquery <<EOF >/dev/null 2>&1 || true
DROP USER IF EXISTS ${TUSER};
DROP ROLE IF EXISTS g70_a_reader;
DROP DATABASE IF EXISTS ${DB} SYNC;
EOF
}
trap cleanup EXIT INT TERM
cleanup

schema() {
  grep -v '^--' "$1" | sed -e "s/efn_dwh\./${DB}./g" -e "s/efn_esb\./${DB}./g"
}
SCHEMA_SQL="$(schema "$DDL26"; schema "$DDL29")"
case "$SCHEMA_SQL" in
  *efn_dwh.*|*efn_esb.*) echo "g70_anomaly_harness: masih ada rujukan efn_dwh/efn_esb" >&2; exit 1 ;;
esac

D0="toDate(now(), 'Asia/Jakarta')"
D1="(${D0} - 1)"
D2="(${D0} - 2)"
V0="toDateTime64('2026-11-01 00:00:00.000', 3, 'UTC')"
V1="toDateTime64('2026-11-02 00:00:00.000', 3, 'UTC')"
ts() { echo "(toDateTime($1, 'Asia/Jakarta') + INTERVAL $2 MINUTE)"; }   # $1 hari, $2 menit sejak 00:00 WIB
bn() { echo "concat('OK01', formatDateTime(${D2}, '%Y%m%d'), '$1')"; }  # bill_num standar cabang OK01 hari D2

$CH --multiquery <<EOF
CREATE DATABASE ${DB};
-- Tabel lain yang dirujuk view G69 (kolom minimum yang dibaca).
CREATE TABLE ${DB}.extract_checkpoint (brand LowCardinality(String), entity LowCardinality(String), scope_key String,
    day Date, status LowCardinality(String), rows UInt64, calls UInt32, finished_at DateTime64(3, 'UTC'),
    written_at DateTime64(3, 'UTC') DEFAULT now64(3))
    ENGINE = ReplacingMergeTree(finished_at) ORDER BY (brand, entity, scope_key, day);
CREATE TABLE ${DB}.dim_esb_branch (brand LowCardinality(String), company_code LowCardinality(String),
    branch_id UInt32, branch_code String, branch_name String, is_ck UInt8, is_store UInt8, active UInt8,
    _version DateTime64(3, 'UTC'), _loaded_at DateTime64(3, 'UTC') DEFAULT now64(3))
    ENGINE = ReplacingMergeTree(_version) ORDER BY (brand, branch_id);
CREATE TABLE ${DB}.fact_esb_payment_daily (brand LowCardinality(String), branch_code String, sales_date Date,
    amount Decimal(18, 2), _version DateTime64(3, 'UTC'))
    ENGINE = ReplacingMergeTree(_version) ORDER BY (brand, branch_code, sales_date);
CREATE TABLE ${DB}.fact_esb_fin_sold_daily (brand LowCardinality(String), branch_id UInt32, sales_date Date,
    qty_ea Decimal(18, 3), _version DateTime64(3, 'UTC'))
    ENGINE = ReplacingMergeTree(_version) ORDER BY (brand, branch_id, sales_date);
EOF
printf '%s\n' "$SCHEMA_SQL" | $CH --multiquery

$CH --multiquery <<EOF
INSERT INTO ${DB}.dim_esb_branch (brand, company_code, branch_id, branch_code, branch_name, is_ck, is_store, active,
    _version) VALUES
    ('ok', 'OK', 3, 'OK01', 'Toko OK Satu', 0, 1, 1, ${V1}), ('ok', 'OK', 4, 'OK02', 'Toko OK Dua', 0, 1, 1, ${V1}),
    ('ok', 'OK', 5, 'OK03', 'Toko OK Tiga', 0, 1, 1, ${V1});
-- Kategori retail: versi lama (FOOD) tidak berlaku; versi terbaru MERCHANDISE + PACKAGING (T-6).
INSERT INTO ${DB}.dim_esb_oms_retail_category (brand, menu_category_name, _version) VALUES
    ('ok', 'FOOD', ${V0}), ('ok', 'MERCHANDISE', ${V1}), ('ok', 'PACKAGING', ${V1});
INSERT INTO ${DB}.fact_esb_oms_bill (brand, company_code, branch_id, branch_code, sales_date, sales_num, bill_num,
    parent_link_sales_num, sales_ts_in, grand_total, payment_total, status_name, is_final, esb_sales_date, _version)
    VALUES
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', $(bn 0001), '', $(ts "$D2" 600), 10000, 10000, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S2', $(bn 0002), '', $(ts "$D1" 300), 10000, 10000, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S3', $(bn 0003), '', $(ts "$D1" 239), 10000, 10000, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S4', $(bn 0004), '', $(ts "$D1" 240), 10000, 10000, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S5', $(bn 0005), '', $(ts "$D2" 700), 20000, 30000, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S6', $(bn 0006), 'S5', $(ts "$D2" 700), 10000, 0, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S7', $(bn 0007), '', $(ts "$D2" 710), 10000, 9899, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S8', $(bn 0008), '', $(ts "$D2" 720), 10000, 9900, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S9', $(bn 0009), 'SX', $(ts "$D2" 730), 5000, 0, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S10', $(bn 0011), '', $(ts "$D2" 740), 10000, 10000, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S11', $(bn 0012), '', $(ts "$D2" 750), 10000, 0, 'Void', 0, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S12', 'X-1', '', $(ts "$D2" 760), 0, 0, 'Paid', 1, ${D2}, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'OLD', $(bn 0099), '', $(ts "$D1" 300), 1, 0, 'Paid', 1, ${D2}, ${V0}),
    ('ok', 'OK', 3, 'OK01', ${D0}, 'T1', 'X-T', '', $(ts "$D0" 600), 7000, 1, 'Paid', 1, ${D1}, ${V1});
INSERT INTO ${DB}.fact_esb_oms_bill_line (brand, company_code, branch_id, branch_code, sales_date, sales_num, line_no,
    line_kind, menu_name, menu_category_name, qty, price, discount_value, total, vat_value, is_cancelled, status_name,
    other_tax_pct, other_tax_value, other_tax_on_vat, vat_pct, _version) VALUES
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 1, 'menu', 'Kaos', 'MERCHANDISE', 1, 100000, 0, 122100, 0, 0, 'Active', 10, 10000, 1, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 2, 'extra', 'Tas', ' packaging ', 2, 2000, 0, 4400, 0, 0, 'Active', 10, NULL, 0, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 3, 'menu', 'Kaos Batal', 'MERCHANDISE', 1, 100000, 0, 110000, 0, 1, 'Print Cancelled', 10, 10000, 1, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 4, 'menu', 'Roti', 'FOOD', 1, 20000, 0, 24200, 2000, 0, 'Active', 10, 2000, 1, 10, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 5, 'menu', 'Mug', 'MERCHANDISE', 1, 50000, 0, 55500, 0, 0, 'Active', 0, 0, 0, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 6, 'menu', 'Topi A', 'MERCHANDISE', 1, 10000, 0, 11000.50, 0, 0, 'Active', 10, 1000, 1, 10, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 7, 'menu', 'Topi B', 'MERCHANDISE', 1, 10000, 0, 11000.51, 0, 0, 'Active', 10, 1000, 1, 10, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 8, 'menu', 'Topi C', 'MERCHANDISE', 1, 10000, 0, 11110, 0, 0, 'Active', 10, 1000, 0, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S1', 9, 'menu', 'Topi D', 'MERCHANDISE', 1, 10000, 1000, 10989, 0, 0, 'Active', 10, 900, 1, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D2}, 'S11', 1, 'menu', 'Kaos Void', 'MERCHANDISE', 1, 100000, 0, 110000, 0, 0, 'Active', 10, 10000, 1, 0, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D0}, 'T1', 1, 'menu', 'Kaos Hari Ini', 'MERCHANDISE', 1, 100000, 0, 110000, 0, 0, 'Active', 10, 10000, 1, 0, ${V1});
-- Ringkasan: OK01 selisih 999 (tidak muncul), OK02 selisih 1000 dengan slice kosong ber-checkpoint (muncul),
-- OK03 tanpa checkpoint oms_sales (tidak muncul, T-3), hari ini (tidak muncul, T-4).
INSERT INTO ${DB}.fact_esb_oms_branch_daily (brand, company_code, branch_id, branch_code, sales_date, pax_total,
    bill_total, subtotal, discount_total, sc_total, tax_total, grand_total, _version) VALUES
    ('ok', 'OK', 3, 'OK01', ${D2}, 0, 11, 0, 0, 0, 0, 105999, ${V1}),
    ('ok', 'OK', 4, 'OK02', ${D2}, 0, 0, 0, 0, 0, 0, 1000, ${V1}),
    ('ok', 'OK', 5, 'OK03', ${D2}, 0, 5, 0, 0, 0, 0, 50000, ${V1}),
    ('ok', 'OK', 3, 'OK01', ${D0}, 0, 9, 0, 0, 0, 0, 99999, ${V1});
INSERT INTO ${DB}.extract_checkpoint (brand, entity, scope_key, day, status, rows, calls, finished_at) VALUES
    ('ok', 'oms_sales', 'OK01', ${D2}, 'done', 0, 0, ${V1}),
    ('ok', 'oms_sales', 'OK02', ${D2}, 'done', 0, 0, ${V1}),
    ('ok', 'oms_sales', 'OK01', ${D0}, 'done', 0, 0, ${V1}),
    ('ok', 'oms_branch_daily', '*', ${D2}, 'done', 0, 0, ${V1}),
    ('ok', 'oms_branch_daily', '*', ${D0}, 'done', 0, 0, ${V1});
EOF

a() {
  $CH --query "$1" 2>/dev/null || echo ERR
}
expect() {
  if [ "$2" = "$3" ]; then echo "OK   $1 ($2)"; else echo "FAIL $1 (dapat $2, harap $3)"; FAILS=$((FAILS + 1)); fi
}
list() {
  # $1 view, $2 kolom, $3 WHERE -> nilai terurut dipisah koma
  a "SELECT arrayStringConcat(arraySort(groupArray(toString($2))), ',') FROM ${DB}.$1 WHERE $3"
}

expect "date_shift: 04:00 WIB H+1 & 05:00 masuk, 03:59 tidak, versi lama & hari ini tidak" \
  "$(list v_esb_oms_anom_date_shift sales_num 1)" "S2,S4"
expect "date_shift: business_date = H+1" \
  "$(a "SELECT count() FROM ${DB}.v_esb_oms_anom_date_shift WHERE business_date = ${D1}")" 2
expect "retail_sc: baris (Print Cancelled, FOOD versi lama, sc 0, struk void, hari ini dikecualikan)" \
  "$(list v_esb_oms_anom_retail_sc line_no 1)" "1,2,6,7,8,9"
retail() {
  a "SELECT concat(toString(toFloat64(sc_value)), '|', toString(sc_estimated), '|', toString(toFloat64(hidden_tax)),
     '|', toString(toFloat64(tax_on_sc)), '|', toString(toFloat64(over_total)))
     FROM ${DB}.v_esb_oms_anom_retail_sc WHERE line_no = $1"
}
expect "retail_sc: PPN tersembunyi -> 11% SC" "$(retail 1)" "10000|0|12100|1100|11100"
expect "retail_sc: extras tanpa nilai -> SC estimasi, kategori dirapikan" "$(retail 2)" "400|1|0|0|400"
expect "retail_sc: hidden 0,50 -> vat_pct" "$(retail 6)" "1000|0|0.5|100|1100"
expect "retail_sc: hidden 0,51 -> 11%" "$(retail 7)" "1000|0|0.51|110|1110"
expect "retail_sc: T-1 other_tax_on_vat 0 -> tax 0" "$(retail 8)" "1000|0|110|0|1000"
expect "retail_sc: T-2 diskon baris" "$(retail 9)" "900|0|1089|99|999"
expect "summary_gap: 999 tidak, 1000 ya, tanpa checkpoint tidak, hari ini tidak" \
  "$(list v_esb_oms_anom_summary_gap branch_code 1)" "OK02"
expect "summary_gap: nilai" \
  "$(a "SELECT concat(toString(diff_bills), '|', toString(toFloat64(diff_grand_total))) FROM ${DB}.v_esb_oms_anom_summary_gap")" \
  "0|-1000"
expect "payment_gap: gabungan lunas & 100 tidak; 101 dan anak tanpa induk ya" \
  "$(list v_esb_oms_anom_payment_gap group_sales_num 1)" "S7,SX"
expect "payment_gap: anak tanpa induk parent_found 0, gap" \
  "$(a "SELECT concat(toString(parent_found), '|', toString(toFloat64(gap))) FROM ${DB}.v_esb_oms_anom_payment_gap WHERE group_sales_num = 'SX'")" \
  "0|5000"
expect "payment_gap: grup induk S5 tidak muncul" \
  "$(a "SELECT count() FROM ${DB}.v_esb_oms_anom_payment_gap WHERE group_sales_num = 'S5'")" 0
expect "bill_seq_gap: lubang 10 (void 12 ikut), non-standar dihitung" \
  "$(a "SELECT concat(toString(min_seq), '|', toString(max_seq), '|', toString(bills_seen), '|',
        toString(missing_count), '|', missing_seqs, '|', toString(nonstandard_bills))
        FROM ${DB}.v_esb_oms_anom_bill_seq_gap")" "1|12|11|1|10|1"
daily() {
  a "SELECT concat(severity, '|', toString(items), '|', toString(toFloat64(amount))) FROM ${DB}.v_esb_oms_anomaly_daily
     WHERE kind = '$1'"
}
expect "daily date_shift" "$(daily date_shift)" "warn|2|20000"
expect "daily retail_sc" "$(daily retail_sc)" "warn|6|15709"
expect "daily summary_gap (items = |diff_bills|)" "$(daily summary_gap)" "warn|0|1000"
expect "daily payment_gap (T-5 info)" "$(daily payment_gap)" "info|2|5101"
expect "daily bill_seq_gap" "$(daily bill_seq_gap)" "info|1|0"
expect "hari berjalan tidak muncul di ringkasan" \
  "$(a "SELECT count() FROM ${DB}.v_esb_oms_anomaly_daily WHERE day >= ${D0}")" 0

# ---------------------------------------------------------------- row policy §34.5 (predikat produksi, kelas BR)
P_BR="$(esb_policy_predicate "$KEY" BR)"
VIEWS="v_esb_oms_anom_date_shift v_esb_oms_anom_retail_sc v_esb_oms_anom_summary_gap v_esb_oms_anom_payment_gap
v_esb_oms_anom_bill_seq_gap v_esb_oms_anomaly_daily"
{
  for v in $VIEWS; do echo "CREATE VIEW ${DB}.w_${v} AS SELECT * FROM ${DB}.${v};"; done
  echo "CREATE ROLE g70_a_reader;"
  echo "GRANT SELECT ON ${DB}.* TO g70_a_reader;"
  echo "CREATE USER ${TUSER} IDENTIFIED WITH sha256_password BY '${TPW}' HOST ANY;"
  echo "GRANT g70_a_reader TO ${TUSER};"
  echo "SET DEFAULT ROLE g70_a_reader TO ${TUSER};"
  for v in $VIEWS; do echo "CREATE ROW POLICY efn_insight_scope ON ${DB}.w_${v} USING ${P_BR} TO g70_a_reader;"; done
} | $CH --log_queries=0 --multiquery

sig3() {
  $CH --log_queries=0 --query "SELECT lower(hex(SHA256(concat('${KEY}', '|', '$1', '|', '$2', '|', '$3'))))"
}
scope() {
  printf "SQL_efn_cids='%s', SQL_efn_codes='%s', SQL_efn_brs='%s', SQL_efn_sig3='%s'" "$1" "$2" "$3" "$4"
}
u() {
  $CH --user "$TUSER" --password "$TPW" --query "SELECT count() FROM ${DB}.$1 WHERE $2 SETTINGS $3" 2>/dev/null \
    || echo ERR
}
OK_EXEC="$(scope 12 OK '' "$(sig3 12 OK '')")"
OK_S3="$(scope 12 OK ok:3 "$(sig3 12 OK ok:3)")"
PB_EXEC="$(scope 5 PB '' "$(sig3 5 PB '')")"
for v in $VIEWS; do
  w="w_${v}"
  expect "policy ${v}: exec OK melihat semua baris" "$(u "$w" 1 "$OK_EXEC")" "$(a "SELECT count() FROM ${DB}.${w}")"
  expect "policy ${v}: sesi ok:3 hanya cabang 3" "$(u "$w" "branch_id != 3" "$OK_S3")" 0
  expect "policy ${v}: scope PB tidak melihat OK" "$(u "$w" 1 "$PB_EXEC")" 0
done
expect "policy summary_gap: ok:3 tidak melihat OK02" "$(u w_v_esb_oms_anom_summary_gap 1 "$OK_S3")" 0
expect "policy retail_sc: ok:3 melihat cabangnya (kontrol positif)" "$(u w_v_esb_oms_anom_retail_sc 1 "$OK_S3")" 6

if [ "$FAILS" -ne 0 ]; then
  echo "g70_anomaly_harness: ${FAILS} uji GAGAL" >&2
  exit 1
fi
echo "g70_anomaly_harness: semua uji lulus"
