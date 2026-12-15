"""G72 (docs/04 §30.18, ADR-051 A3 Proposed): kontrak statis view prakiraan order toko -> pemasok.

Perilaku (median, lonjakan, aturan nol, jendela) diuji di ClickHouse 24.8 oleh
tests/clickhouse/g72_store_order_forecast_harness.sh (fixture sintetis).
"""

import re

from test_insight_access import ACCESS, DDL30, dwh_view_body, esb_policy_manifest, insight_views, output_columns

VIEW = "v_esb_store_order_forecast"
COLUMNS = (
    "brand company_code requester_branch_id requester_branch_name supplier_branch_id supplier_branch_name "
    "product_code product_name uom forecast_date weekday forecast_qty basis_days spike_days_excluded"
).split()


def test_view_idempotent_view_only() -> None:
    code = re.sub(r"--[^\n]*", "", DDL30)
    assert re.findall(r"CREATE OR REPLACE VIEW (efn_\w+\.\w+) AS", code) == [f"efn_dwh.{VIEW}"]
    assert not re.search(r"\b(DROP|TRUNCATE|ALTER|INSERT|CREATE TABLE|SQL SECURITY|DEFINER)\b", code)
    assert "SELECT *" not in code


def test_contract_columns_and_wrapper() -> None:
    assert output_columns(VIEW) == COLUMNS
    assert insight_views()[VIEW] == (COLUMNS, f"efn_dwh.{VIEW}")
    assert esb_policy_manifest()[VIEW] == "PT"
    assert f"GRANT SELECT ON efn_dwh.{VIEW} TO efn_insight_definer;" in ACCESS


def test_reads_latest_slice_and_method_constants() -> None:
    body = dwh_view_body(VIEW)
    # Pola §25.4 (sama v_esb_fill_rate_line): FINAL + versi slice ber-checkpoint.
    assert "FROM efn_dwh.fact_esb_transfer_request_line FINAL" in body
    assert "(brand, transfer_date, _version) IN" in body
    assert "WHERE entity = 'transfer_request' AND scope_key = '*'" in body
    # Jendela 56 hari sebelum hari ini WIB (hari ini tidak ikut), seri aktif 28 hari, prakiraan T0+1..T0+7.
    assert "transfer_date >= toDate(now(), 'Asia/Jakarta') - 56" in body
    assert "transfer_date < toDate(now(), 'Asia/Jakarta')" in body
    assert "HAVING max(d.o_day) >= any(d.t0) - 28" in body
    assert "ARRAY JOIN arrayMap(i -> s.t0 + i, range(1, 8)) AS fd" in body
    # Lonjakan = > 3 x median hari ber-order; rata-rata <= 4 kandidat terbaru non-lonjakan.
    assert "quantileExactInclusive(0.5)(d.qty_d) AS med" in body
    assert body.count("arrayFilter(v -> v <= 3 * c.med, c.vals)") == 2
    assert "arraySlice(arrayFilter(v -> v <= 3 * c.med, c.vals), 1, 4) AS used" in body
    # Aturan nol: hanya hari-dalam-minggu yang pernah dipesan di jendela.
    assert "WHERE arrayExists(v -> v > 0, c.vals)" in body
    # Status dihitung = GTR_COUNTED_STATUS G68; qty = request_qty; kode kosong dibuang; satuan ikut kunci.
    assert "status_id IN (3, 6, 8) AND request_qty > 0 AND product_code != ''" in body
    assert "GROUP BY brand, c_code, requester_branch_id, supplier_branch_id, product_code, uom_s, o_day" in body
