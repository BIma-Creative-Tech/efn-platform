"""G70 (docs/04 §34): brand Oriental Kopi (`ok` / PT `OK`), kolom pajak/SC + esb_sales_date OMS, kategori retail,
`oms-reparse`, DDL + akses view anomali. Fixture SINTETIS saja (tanpa angka/nama/nomor struk klien).

Perilaku view (ambang, tepi, row policy) = tests/clickhouse/g70_anomaly_harness.sh (ClickHouse 24.8, data sintetis).
"""

import argparse
import json
import re
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from test_insight_access import ACCESS, DDL29, ESB_POLICY_SH, INIT_SH, insight_views, output_columns, strip_comments
from test_oms import CFG, DAY, VERSION, FakeApi, FakeStore, bill, key, menu

from efn_esb.config import (
    ALLOWED_COMPANY_CODES,
    DEFAULT_COMPANY,
    KNOWN_BRANDS,
    EsbSettings,
    OmsSettings,
    parse_retail_categories,
)
from efn_esb.extract import RawDoc
from efn_esb.oms_runner import E_SALES, EP_SALES, OmsContext, parse_sales_doc_key, run_master, run_oms_reparse
from efn_esb.oms_transform import (
    G70_ADDED_COLUMNS,
    OMS_TABLES,
    RETAIL_CATEGORY_COLUMNS,
    opt_decimal,
    prepare_bill,
    retail_category_rows,
    transform_bills,
)
from efn_esb.planning import wib_today
from efn_esb.records import raw_rows

ROOT = Path(__file__).resolve().parents[3]


# ================================================================== brand ok / PT OK (§34.1)
def test_brand_ok_known_with_company_ok_and_no_default_ck(tmp_path: Path) -> None:
    assert "ok" in KNOWN_BRANDS and DEFAULT_COMPANY["ok"] == "OK" and "OK" in ALLOWED_COMPANY_CODES
    secret = tmp_path / "esb_core_password_ok"
    secret.write_text("sintetis-Rahasia-ok-1\n", encoding="utf-8")
    env = {"ESB_BRANDS": "ok", "ESB_USER_OK": "user-sintetis", "ESB_PASSWORD_OK_FILE": str(secret), "APP_ENV": "dev"}
    cfg = EsbSettings.from_env(env).brand("ok")
    assert cfg.company_code == "OK" and cfg.ck_branches == frozenset()
    assert "sintetis-Rahasia" not in repr(cfg)
    secret.write_text("disabled\n", encoding="utf-8")  # host:disabled dari scripts/secrets.list -> gagal start
    with pytest.raises(RuntimeError, match="esb_core_password_ok"):
        EsbSettings.from_env(env)


def test_ok_in_policy_brs_regex_and_compose_secret() -> None:
    assert "(bacha|cup|imd|ok|pb|wtz):[1-9]" in ESB_POLICY_SH
    overlay = (ROOT / "infra" / "compose" / "docker-compose.esb.yml").read_text(encoding="utf-8")
    assert "ESB_OMS_RETAIL_CATEGORIES: ${ESB_OMS_RETAIL_CATEGORIES:-ok:MERCHANDISE|PACKAGING}" in overlay
    example = (ROOT / "infra" / "compose" / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^ESB_USER_OK=$", example, re.M)  # SEC-180: username tidak di repo


def test_company_code_ok_in_clickhouse_lists() -> None:
    entities = (ROOT / "infra" / "clickhouse" / "init" / "08-g20-entities.sql").read_text(encoding="utf-8")
    assert entities.count("'CUP', 'OK', 'FARM'") == 2
    forecast = (ROOT / "infra" / "clickhouse" / "init" / "22-g53-insight-fnb-forecast.sql").read_text(encoding="utf-8")
    assert "IN ('PB', 'WTZ', 'BCF', 'BCR', 'IMD', 'CUP', 'OK')" in forecast


# ================================================================== konfigurasi kategori retail (§34.2)
def test_retail_categories_default_and_valid() -> None:
    assert OmsSettings.from_env({}).retail_categories == {"ok": ("MERCHANDISE", "PACKAGING")}
    assert OmsSettings().retail_categories == {"ok": ("MERCHANDISE", "PACKAGING")}
    parsed = parse_retail_categories(" ok: MERCHANDISE | PACKAGING ;pb:RETAIL & GIFT/2,imd:A.B_C-D")
    assert parsed == {"ok": ("MERCHANDISE", "PACKAGING"), "pb": ("RETAIL & GIFT/2",), "imd": ("A.B_C-D",)}


@pytest.mark.parametrize(
    "text",
    [
        "xyz:MERCHANDISE",  # brand tak dikenal
        "smd:MERCHANDISE",
        "ok:merchandise",  # huruf kecil
        "ok:MERCH'X",  # karakter di luar regex (anti injeksi)
        "ok:MERCHANDISE,ok:PACKAGING",  # brand ganda
        "ok",  # tanpa ':'
        "ok:",  # kategori kosong
        "ok:A||B",
        "ok:" + "A" * 65,
    ],
)
def test_retail_categories_invalid_fail_closed(text: str) -> None:
    with pytest.raises(RuntimeError, match="ESB_OMS_RETAIL_CATEGORIES"):
        parse_retail_categories(text)
    with pytest.raises(RuntimeError):
        OmsSettings.from_env({"ESB_OMS_RETAIL_CATEGORIES": text})


def test_retail_category_rows_and_marker() -> None:
    assert retail_category_rows("ok", ("PACKAGING", "MERCHANDISE", "PACKAGING"), VERSION) == [
        ["ok", "MERCHANDISE", VERSION],
        ["ok", "PACKAGING", VERSION],
    ]
    assert retail_category_rows("pb", (), VERSION) == [["pb", "", VERSION]]  # penanda versi terbaru


def _master_rows(oms: OmsSettings) -> list[list[Any]]:
    store = FakeStore()
    ctx = OmsContext(EsbSettings(enabled=True, brands=(CFG,)), oms, CFG, FakeApi(), store, threading.Event())
    run_master(ctx, DAY)
    return [r for _k, t, rows in store.ops if t == "dim_esb_oms_retail_category" for r in rows]


def test_master_cycle_writes_retail_categories_same_version() -> None:
    rows = _master_rows(OmsSettings(enabled=True, retail_categories={"pb": ("RETAIL",)}))
    assert [r[:2] for r in rows] == [["pb", "RETAIL"]]
    marker = _master_rows(OmsSettings(enabled=True))  # pb tanpa kategori (default hanya ok)
    assert [r[:2] for r in marker] == [["pb", ""]]


# ================================================================== transform (§34.2, §34.9 butir 1)
def _g70_bill() -> dict[str, Any]:
    raw = bill("S1")
    raw["salesDate"] = "2026-01-05"
    raw["salesDateIn"] = "2026-01-06 09:00:00"  # end-day terlambat: salesDate != tanggal jam masuk
    raw["salesMenus"] = [
        menu("10", "Kaos Sintetis", otherTax="10.0000", otherTaxValue="500.00", otherTaxOnVat="1", vat="10",
             extras=[{"menuName": "Bungkus Sintetis", "otherTax": "10", "vat": "10"}]),
        menu("20", "Kopi Sintetis", statusName="Print Cancelled"),
    ]  # fmt: skip
    return raw


def _rows(raw: dict[str, Any], table: str) -> list[dict[str, Any]]:
    out = transform_bills([prepare_bill(raw)], key())
    return [dict(zip(OMS_TABLES[table], r, strict=True)) for r in out.tables[table]]


def test_transform_fills_g70_columns() -> None:
    raw = _g70_bill()
    head = _rows(raw, "fact_esb_oms_bill")[0]
    assert head["esb_sales_date"] == date(2026, 1, 5) and head["_version"] == VERSION
    lines = {r["menu_name"]: r for r in _rows(raw, "fact_esb_oms_bill_line")}
    kaos = lines["Kaos Sintetis"]
    assert (kaos["other_tax_pct"], kaos["other_tax_value"], kaos["other_tax_on_vat"], kaos["vat_pct"]) == (
        Decimal("10.0000"), Decimal("500.00"), 1, Decimal("10.0000"),
    )  # fmt: skip
    extra = lines["Bungkus Sintetis"]  # extras[] hanya membawa persen -> nilai NULL
    assert extra["line_kind"] == "extra" and extra["other_tax_value"] is None and extra["other_tax_on_vat"] == 0
    assert extra["other_tax_pct"] == Decimal("10.0000")
    plain = lines["Kopi Sintetis"]
    assert plain["other_tax_value"] is None and plain["other_tax_pct"] == Decimal("0.0000")
    assert plain["is_cancelled"] == 1  # 'Print Cancelled' = batal (penanda 'cancel')
    for table in ("fact_esb_oms_bill", "fact_esb_oms_bill_line"):
        assert OMS_TABLES[table][-1] == "_version"


def test_transform_line_no_unchanged_by_g70_keys() -> None:
    with_tax = _g70_bill()
    without = _g70_bill()
    for item in without["salesMenus"]:
        for k in ("otherTax", "otherTaxValue", "otherTaxOnVat", "vat"):
            item.pop(k, None)
        for child in item.get("extras", []):
            child.pop("otherTax", None)
            child.pop("vat", None)

    def shape(raw: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [(r["line_no"], r["parent_line_no"], r["line_kind"], r["menu_id"], r["menu_name"])
                for r in _rows(raw, "fact_esb_oms_bill_line")]  # fmt: skip

    assert shape(with_tax) == shape(without)
    assert shape(with_tax)[0][:3] == (1, 0, "menu")


@pytest.mark.parametrize("value", ["", None, "24/11/2026", "x"])
def test_unreadable_sales_date_is_null(value: Any) -> None:
    raw = bill("S1")
    raw["salesDate"] = value
    assert _rows(raw, "fact_esb_oms_bill")[0]["esb_sales_date"] is None


def test_opt_decimal_strict() -> None:
    assert opt_decimal(None, 2) is None and opt_decimal("", 2) is None
    assert opt_decimal("1.005", 2) == Decimal("1.01")
    with pytest.raises(ValueError):
        opt_decimal("Rp 1", 2)
    raw = _g70_bill()
    raw["salesMenus"][0]["otherTaxValue"] = "abc"
    with pytest.raises(ValueError):  # angka rusak = slice gagal (§33.2)
        transform_bills([prepare_bill(raw)], key())


# ================================================================== oms-reparse (§34.2, §34.9 butir 3)
class ReparseStore(FakeStore):
    def __init__(self, checkpoints: dict[tuple[str, str, date], datetime], raw: list[Any], members: list[Any]):
        super().__init__(checkpoints)
        self.raw = raw
        self.members = members
        self.sql: list[str] = []

    def query_rows(self, sql: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        self.sql.append(sql)
        if "raw_doc" in sql:
            return self.raw
        if "max(has_member)" in sql:
            return self.members
        return super().query_rows(sql, parameters)


def _raw_doc(day: date, code: str, bills: list[dict[str, Any]]) -> tuple[Any, ...]:
    """Baris raw_doc persis seperti ditulis G69 (payload ter-strip + redaksi ulang L-110)."""
    doc = RawDoc(EP_SALES, f"{day.isoformat()}|{code}", day, [prepare_bill(b).payload for b in bills])
    row = raw_rows("pb", [doc], VERSION)[0]
    return row[2], row[3], row[4]


def test_reparse_writes_mart_then_new_checkpoint_without_raw_or_api() -> None:
    raw = [_raw_doc(DAY, "BR01", [_g70_bill(), bill("S2", member=False)])]
    checkpoints = {
        (E_SALES, "BR01", DAY): VERSION,
        (E_SALES, "BR02", DAY): VERSION,  # ber-checkpoint tanpa raw -> raw_missing
        (E_SALES, "BR01", DAY - timedelta(days=1)): VERSION,  # di luar rentang -> tidak disentuh
    }
    store = ReparseStore(checkpoints, raw, [("BR01", DAY, "S1", 1), ("BR01", DAY, "S2", 0)])
    run, missing = run_oms_reparse(CFG, store, DAY, DAY, threading.Event())
    assert missing == [(DAY, "BR02")]
    assert run.status == "partial" and run.slices == 1 and run.calls == 0
    tables = [t for _k, t, _r in store.ops]
    assert "raw_doc" not in tables
    assert tables[:4] == [
        "fact_esb_oms_bill", "fact_esb_oms_bill_line", "fact_esb_oms_bill_payment", "extract_checkpoint",
    ]  # fmt: skip
    cps = store.written_checkpoints()
    assert len(cps) == 1 and cps[0][1:5] == [E_SALES, "BR01", DAY, "done"] and cps[0][6] == 0
    new_version = cps[0][7]
    assert new_version > VERSION
    bills = {r[5]: dict(zip(OMS_TABLES["fact_esb_oms_bill"], r, strict=True)) for r in store.ops[0][2]}
    assert {n: b["has_member"] for n, b in bills.items()} == {"S1": 1, "S2": 0}  # dari mart, bukan raw
    assert bills["S1"]["esb_sales_date"] == date(2026, 1, 5) and bills["S1"]["branch_id"] == 7
    for _kind, table, rows in store.ops[:3]:
        assert all(r[-1] == new_version for r in rows), table  # _version mart = finished_at checkpoint baru
    line_cols = OMS_TABLES["fact_esb_oms_bill_line"]
    lines = {r[line_cols.index("menu_name")]: r for r in store.ops[1][2]}
    assert lines["Kaos Sintetis"][line_cols.index("other_tax_value")] == Decimal("500.00")
    assert all("$raw" not in sql and "$mart" not in sql for sql in store.sql)


def test_reparse_skips_raw_without_checkpoint_and_bad_payload() -> None:
    raw = [_raw_doc(DAY, "BR01", [bill("S1")]), ("2026-01-05|BR03", DAY, json.dumps({"bukan": "list"}))]
    store = ReparseStore({(E_SALES, "BR03", DAY): VERSION}, raw, [])
    run, missing = run_oms_reparse(CFG, store, DAY, DAY, threading.Event())
    assert missing == [] and run.slices == 0 and run.errors == 1  # BR01 tanpa checkpoint dilewati; BR03 rusak
    assert store.written_checkpoints() == []


def test_parse_sales_doc_key() -> None:
    assert parse_sales_doc_key("2026-01-05|BR01") == (DAY, "BR01")
    for bad in ("2026-01-05", "2026-01-05|", "x|BR01", "05-01-2026|BR01"):
        assert parse_sales_doc_key(bad) is None


def test_reparse_cli_rejects_today_before_any_io() -> None:
    from efn_esb.__main__ import _cmd_oms_reparse

    today = wib_today(datetime.now(UTC))
    args = argparse.Namespace(brand="pb", start=today, end=today)
    settings = EsbSettings(enabled=True, brands=(CFG,))
    assert _cmd_oms_reparse(settings, OmsSettings(enabled=True), args, threading.Event()) == 2


def test_reparse_cli_idle_when_disabled(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from efn_esb.__main__ import main

    monkeypatch.delenv("ESB_ENABLED", raising=False)
    monkeypatch.delenv("ESB_OMS_ENABLED", raising=False)
    assert main(["oms-reparse", "--brand", "pb", "--from", "2026-01-01", "--to", "2026-01-02"]) == 0
    assert "dinonaktifkan" in capsys.readouterr().out  # tanpa ClickHouse/ESB


# ================================================================== DDL 29 + akses (§34.3-§34.5)
ANOM_COLUMNS = {
    "v_esb_oms_anom_date_shift": (
        "brand company_code branch_id branch_code branch_name sales_date sales_num bill_num esb_sales_date "
        "business_date sales_ts_in sales_ts_out visit_purpose_name grand_total payment_total"
    ).split(),
    "v_esb_oms_anom_retail_sc": (
        "brand company_code branch_id branch_code branch_name sales_date sales_num bill_num sales_ts_in "
        "visit_purpose_name line_no line_kind menu_code menu_name menu_category_name menu_category_detail_name qty "
        "price total vat_value other_tax_pct other_tax_on_vat vat_pct sc_value sc_estimated hidden_tax tax_on_sc "
        "over_total"
    ).split(),
    "v_esb_oms_anom_summary_gap": (
        "brand company_code branch_id branch_code branch_name sales_date bills_oms bills_summary diff_bills "
        "grand_total_oms grand_total_summary diff_grand_total"
    ).split(),
    "v_esb_oms_anom_payment_gap": (
        "brand company_code branch_id branch_code branch_name sales_date group_sales_num parent_found bills "
        "grand_total_sum payment_total_sum gap"
    ).split(),
    "v_esb_oms_anom_bill_seq_gap": (
        "brand company_code branch_id branch_code branch_name sales_date seq_date min_seq max_seq bills_seen "
        "missing_count missing_seqs nonstandard_bills"
    ).split(),
    "v_esb_oms_anomaly_daily": (
        "brand company_code branch_id branch_code branch_name day kind severity items amount"
    ).split(),
}
CODE29 = strip_comments(DDL29)


def _view(name: str) -> str:
    return CODE29.split(f"CREATE OR REPLACE VIEW efn_dwh.{name} AS", 1)[1].split(";", 1)[0]


def test_ddl29_idempotent_statements_only() -> None:
    statements = [s.strip() for s in CODE29.split(";") if s.strip()]
    allowed = ("ALTER TABLE efn_dwh.", "CREATE TABLE IF NOT EXISTS efn_dwh.", "CREATE OR REPLACE VIEW efn_dwh.")
    assert statements and all(s.startswith(allowed) for s in statements)
    for s in statements:
        if s.startswith("ALTER"):
            assert " ADD COLUMN IF NOT EXISTS " in s and "DROP" not in s and "MODIFY" not in s, s
    assert not re.search(r"\b(DROP|TRUNCATE|INSERT|EXCHANGE|RENAME|OPTIMIZE|DELETE)\b", CODE29)
    assert "SELECT *" not in CODE29 and "raw_doc" not in CODE29 and "member" not in CODE29


def test_ddl29_columns_match_transform() -> None:
    added: dict[str, list[str]] = {}
    for table, column in re.findall(r"ALTER TABLE efn_dwh\.(\w+) ADD COLUMN IF NOT EXISTS (\w+) ", CODE29):
        added.setdefault(table, []).append(column)
    assert {t: tuple(c) for t, c in added.items()} == G70_ADDED_COLUMNS
    assert "esb_sales_date Nullable(Date)" in CODE29 and "other_tax_value Nullable(Decimal(18, 2))" in CODE29
    body = CODE29.split("CREATE TABLE IF NOT EXISTS efn_dwh.dim_esb_oms_retail_category", 1)[1].split(";", 1)[0]
    head = body.split("ENGINE", 1)[0]
    assert re.findall(r"^\s{4}(\w+)\s", head, re.MULTILINE) == [*RETAIL_CATEGORY_COLUMNS, "_loaded_at"]
    assert "ReplacingMergeTree(_version)" in body and "ORDER BY (brand, menu_category_name)" in body
    assert "storage_policy = 'encrypted'" in body


def test_anomaly_views_columns_and_rules() -> None:
    assert set(re.findall(r"CREATE OR REPLACE VIEW efn_dwh\.(\w+) AS", CODE29)) == set(ANOM_COLUMNS) | {
        "v_esb_oms_anom_bill"
    }
    for name, columns in ANOM_COLUMNS.items():
        assert output_columns(name) == columns, name
    helper = _view("v_esb_oms_anom_bill")
    cutoff = "toDate(b.sales_ts_in - INTERVAL 4 HOUR, 'Asia/Jakarta') AS business_date"  # BUSINESS_DAY_CUTOFF
    assert cutoff in helper
    assert "WHERE entity = 'oms_sales'" in helper
    today = "sales_date < toDate(now(), 'Asia/Jakarta')"  # T-4: hari berjalan tidak pernah muncul
    for name in ("v_esb_oms_anom_bill", "v_esb_oms_anom_retail_sc", "v_esb_oms_anom_summary_gap"):
        assert today in _view(name), name
    for name in ("v_esb_oms_anom_date_shift", "v_esb_oms_anom_payment_gap", "v_esb_oms_anom_bill_seq_gap"):
        assert "FROM efn_dwh.v_esb_oms_anom_bill" in _view(name), name
    retail = _view("v_esb_oms_anom_retail_sc")
    assert "is_cancelled = 0" in retail and "WHERE b.is_final = 1" in retail and "WHERE x.sc > 0" in retail
    assert "upper(trimBoth(menu_category_name))" in retail and "max(_version)" in retail  # T-6
    assert "if(h.other_tax_on_vat = 0, toDecimal64(0, 2)," in retail  # T-1
    assert "toFloat64(h.hidden) > 0.5" in retail and "toDecimal128('0.1100', 4)" in retail
    assert "- toDecimal128(x.disc, 2))" in retail  # T-2: price x qty - discount_value
    summary = _view("v_esb_oms_anom_summary_gap")
    assert "core_payment" not in summary and "diff_core" not in summary  # kelas BR: tanpa data Core
    assert ">= 1 OR abs(g.gt_oms - g.gt_sum) >= 1000" in summary
    assert "(r.brand, r.branch_code, r.sales_date) IN" in summary  # T-3
    assert "WHERE abs(p.gt - p.pay) > 100" in _view("v_esb_oms_anom_payment_gap")
    seq = _view("v_esb_oms_anom_bill_seq_gap")
    assert "'^[0-9]{12,}$'" in seq and "WHERE q.miss > 0" in seq and "a.is_final" not in seq  # void ikut dihitung
    daily = _view("v_esb_oms_anomaly_daily")
    kinds = re.findall(r"'(\w+)' AS u_kind, '(\w+)' AS u_sev", daily)
    assert kinds == [
        ("date_shift", "warn"), ("retail_sc", "warn"), ("summary_gap", "warn"), ("payment_gap", "info"),
        ("bill_seq_gap", "info"),
    ]  # fmt: skip  # T-5: payment_gap info sampai paymentTotal vs kembalian terverifikasi


def test_anomaly_wrappers_br_policy_and_count() -> None:
    views = insight_views()
    block = ESB_POLICY_SH.split('ESB_POLICY_VIEWS="\n', 1)[1].split('\n"\n', 1)[0]
    policy = dict(line.split() for line in block.splitlines() if line.strip())
    for name, columns in ANOM_COLUMNS.items():
        assert views[name] == (columns, f"efn_dwh.{name}"), name
        assert policy[name] == "BR", name
    assert "v_esb_oms_anom_bill" not in views and "v_esb_oms_anom_bill" not in policy  # pembantu tidak di-wrap
    assert "\nESB_POLICY_EXPECTED=39\n" in INIT_SH  # + 1 PT G72 (§30.18)
    assert sum(1 for c in policy.values() if c == "BR") == 17 and len(policy) == 39
    assert "GRANT SELECT ON efn_dwh.dim_esb_oms_retail_category TO efn_insight_definer;" in ACCESS
    for path in sorted((ROOT / "infra" / "clickhouse" / "access").glob("*.sql")):
        if path.name in ("esb-access.sql", "insight-access.sql"):
            continue
        assert "_oms_anom" not in path.read_text(encoding="utf-8"), path.name  # metabase/text2sql/forecast
