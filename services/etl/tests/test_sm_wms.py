"""G64 (docs/04 §28.17.2): logika murni mart gudang (efn_etl/sm_wms.py) + job sm_wms_* dengan fake I/O."""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from efn_etl import sm_cycle, sm_wms
from efn_etl.config import Settings
from efn_etl.heartbeat import JobRun
from efn_etl.watermark import Cursor, to_utc

ROOT = Path(__file__).resolve().parents[3]
GRANTS = (ROOT / "services" / "etl" / "sql" / "odoo-readonly-grants.sql").read_text(encoding="utf-8")
NOW = datetime(2026, 11, 21, 6, 0, tzinfo=UTC)
CODES = ("SMD",)

FORBIDDEN = ("user_id", "create_uid", "write_uid", "partner_id", "picked", "origin", "note", "lot_name", "member_id")


# ---------------------------------------------------------------- konfigurasi
@pytest.fixture
def tls_env(tmp_path: Path) -> dict[str, str]:
    ca = tmp_path / "ca.crt"
    ca.write_text("-----BEGIN CERTIFICATE-----\ndummy\n-----END CERTIFICATE-----\n", encoding="utf-8")
    return {"APP_ENV": "production", "PG_SSLROOTCERT": str(ca), "CH_CA_FILE": str(ca), "AMQP_TLS_CA_FILE": str(ca)}


def test_settings_wms_default_off_and_requires_sm(tls_env: dict[str, str]) -> None:
    assert Settings.from_env(tls_env).sm_wms_enabled is False
    with pytest.raises(RuntimeError):
        Settings.from_env({**tls_env, "ETL_ENABLE_ODOO": "true", "ETL_ENABLE_SM_WMS": "true"})
    ok = Settings.from_env({**tls_env, "ETL_ENABLE_ODOO": "true", "ETL_ENABLE_SM": "true", "ETL_ENABLE_SM_WMS": "true"})
    assert ok.sm_wms_enabled and ok.sm_enabled


# ---------------------------------------------------------------- higiene SQL
def _all_sql() -> dict[str, str]:
    out = {j.name: j.sql for j in sm_wms.wms_dim_jobs(CODES)}
    out.update(
        {
            "capacity": sm_wms.sql_capacity(CODES),
            "pickings": sm_wms.sql_wms_pickings(CODES),
            "lines_efn": sm_wms.sql_wms_lines(True),
            "lines_plain": sm_wms.sql_wms_lines(False),
        }
    )
    return out


@pytest.mark.parametrize("name", sorted(_all_sql()))
def test_sql_minimised(name: str) -> None:
    sql = _all_sql()[name]
    words = set(re.findall(r"[a-z_]+", sql))
    assert not words & set(FORBIDDEN), (name, words & set(FORBIDDEN))
    assert "select *" not in sql.lower() and "{" not in sql and "res_partner" not in sql


def test_company_filter_and_keyset() -> None:
    for job in sm_wms.wms_dim_jobs(CODES):
        for token in ("%(cursor_ts)s", "%(cursor_key)s", "LIMIT %(limit)s", "_cursor_ts", "_cursor_key", "ORDER BY"):
            assert token in job.sql, (job.name, token)
        assert "efn_brand_code IN ('SMD')" in job.sql, job.name
    for sql in (sm_wms.sql_capacity(CODES), sm_wms.sql_wms_pickings(CODES)):
        assert "efn_brand_code IN ('SMD')" in sql
    with pytest.raises(ValueError):
        sm_wms.sql_wms_pickings(("PB",))  # bukan PT supermarket


def test_zone_from_parent_path_and_efn_columns_optional() -> None:
    zone = "substring('/' || l.parent_path FROM ('/' || w.lot_stock_id::text || '/([0-9]+)/'))"
    assert zone in next(j.sql for j in sm_wms.wms_dim_jobs(CODES) if j.name == sm_wms.JOB_WMS_LOCATIONS)
    lines = sm_wms.sql_wms_lines(True)
    assert "ls.parent_path" in lines and "ld.parent_path" in lines and "MIN(m.efn_cutoff_at)" in lines
    assert "efn_" not in sm_wms.sql_wms_lines(False)  # tanpa efn_wms: tidak membaca kolom yang mungkin tidak ada
    pickings = sm_wms.sql_wms_pickings(CODES)
    assert "sp.batch_id IN (SELECT t.batch_id" in pickings and "%(open_since)s" in pickings
    assert "sp.state <> 'cancel'" not in pickings  # picking batal ikut (sumber nisan)


def _granted(table: str) -> set[str]:
    cols: set[str] = set()
    for found in re.findall(rf"GRANT SELECT \(([^)]*)\)\s+ON public\.{table} TO efn_etl", GRANTS):
        cols |= {c.strip() for c in found.split(",")}
    return cols


ALIASES = {
    sm_wms.JOB_WMS_LOCATIONS: {"l": "stock_location", "w": "stock_warehouse", "c": "res_company"},
    sm_wms.JOB_WMS_CATEGORIES: {"sc": "stock_storage_category", "c": "res_company"},
    sm_wms.JOB_WMS_WEIGHT: {"pp": "product_product", "pt": "product_template", "c": "res_company"},
    "capacity": {"cap": "stock_storage_category_capacity", "sc": "stock_storage_category"},
    "pickings": {
        "sp": "stock_picking",
        "t": "stock_picking",
        "spt": "stock_picking_type",
        "w": "stock_warehouse",
        "b": "stock_picking_batch",
    },
    "lines_efn": {
        "ml": "stock_move_line",
        "sp": "stock_picking",
        "spt": "stock_picking_type",
        "w": "stock_warehouse",
        "ls": "stock_location",
        "ld": "stock_location",
        "mu": "uom_uom",
        "pu": "uom_uom",
        "pp": "product_product",
        "pt": "product_template",
        "m": "stock_move",
    },
}


@pytest.mark.parametrize("name", sorted(ALIASES))
def test_odoo_grants_cover_columns_read(name: str) -> None:
    sql = _all_sql()[name]
    for alias, table in ALIASES[name].items():
        read = set(re.findall(rf"(?<![\w.]){re.escape(alias)}\.([a-z_]+)", sql))
        assert read, (name, alias)
        granted = _granted(table) | {"id"}
        assert read <= granted, (name, table, read - granted)


def test_g64_grants_exclude_actor_columns_and_are_conditional() -> None:
    block = GRANTS.split("Gelombang 64 (efn-data-ai-engineer)", 1)[1]
    granted: set[str] = set()
    for found in re.findall(r"GRANT SELECT \(([^)]*)\)", block):
        granted |= {c.strip() for c in found.split(",")}
    assert not granted & set(FORBIDDEN)
    assert "name" not in _granted("stock_picking_batch") and "user_id" not in _granted("stock_picking")
    for flag in ("\\if :efn_g64_wms_dims", "\\if :efn_g64_wms_batch", "\\if :efn_g64_wms_move"):
        assert flag in block


# ---------------------------------------------------------------- transform dimensi
def test_transform_dims() -> None:
    wd = datetime(2026, 11, 20, 3, 0)
    loc = sm_wms.transform_location(
        {
            "location_id": 31,
            "company_id": 11,
            "warehouse_id": 20,
            "name": "DRY-A-01-01",
            "complete_name": "SMDDC/Stock/DRY - Dry/DRY-A-01-01",
            "usage": "internal",
            "zone_location_id": 30,
            "storage_category_id": None,
            "active": True,
            "write_date": wd,
        }
    )
    assert dict(zip(sm_wms.LOCATION_COLUMNS, loc, strict=True))["storage_category_id"] == 0
    cat = sm_wms.transform_category(
        {
            "storage_category_id": 4,
            "company_id": 11,
            "name": {"en_US": "Dry"},
            "max_weight": -1,
            "allow_new_product": "same",
            "write_date": wd,
        }
    )
    assert cat[2] == "Dry" and cat[3] == 0.0
    with pytest.raises(ValueError):
        sm_wms.transform_category({**dict(zip(sm_wms.CATEGORY_COLUMNS, cat, strict=True)), "allow_new_product": "x"})
    with pytest.raises(ValueError):
        sm_wms.transform_weight({"product_id": 7, "company_id": 11, "weight_kg": float("nan"), "write_date": wd})
    assert sm_wms.transform_weight({"product_id": 7, "company_id": 11, "weight_kg": None, "write_date": wd})[2] == 0.0


def test_capacity_sync_rows() -> None:
    old_ts = datetime(2026, 11, 20, tzinfo=UTC)
    existing = {
        1: (4, 11, 7, 0, Decimal("10.000"), 1, old_ts),  # identik -> dilewati
        2: (4, 11, 8, 0, Decimal("5.000"), 1, old_ts),  # berubah
        3: (4, 11, 9, 0, Decimal("2.000"), 1, old_ts),  # dihapus di Odoo -> active 0
        4: (4, 11, 6, 0, Decimal("1.000"), 0, old_ts),  # sudah nonaktif -> tidak ditulis ulang
    }
    odoo = [
        {"capacity_id": 1, "storage_category_id": 4, "company_id": 11, "product_id": 7, "package_type_id": None,
         "quantity": 10},
        {"capacity_id": 2, "storage_category_id": 4, "company_id": 11, "product_id": 8, "package_type_id": 0,
         "quantity": "6"},
        {"capacity_id": 5, "storage_category_id": 4, "company_id": 11, "product_id": 0, "package_type_id": 2,
         "quantity": 40},
    ]  # fmt: skip
    synced = sm_wms.capacity_sync_rows(odoo, existing, NOW)
    rows = {r[0]: dict(zip(sm_wms.CAPACITY_COLUMNS, r, strict=True)) for r in synced}
    assert set(rows) == {2, 3, 5}
    assert rows[2]["quantity"] == Decimal("6.000") and rows[2]["active"] == 1
    assert rows[3]["active"] == 0 and rows[3]["synced_at"] == NOW
    assert rows[5]["package_type_id"] == 2


# ---------------------------------------------------------------- agregasi wave x zona
def _pick(
    pid: int, wave: int, state: str, created: datetime, done: datetime | None = None, **kw: Any
) -> dict[str, Any]:
    return {
        "picking_id": pid,
        "wave_id": wave,
        "is_wave": bool(wave),
        "wave_created_at": kw.get("wave_created_at"),
        "wave_scheduled_at": kw.get("wave_scheduled_at"),
        "picking_type_id": kw.get("type_id", 5),
        "picking_type_code": kw.get("code", "internal"),
        "warehouse_id": 20,
        "company_id": 11,
        "state": state,
        "created_at": created,
        "scheduled_date": kw.get("scheduled"),
        "date_done": done,
    }


W9 = {"wave_created_at": datetime(2026, 11, 20, 17, 30), "wave_scheduled_at": datetime(2026, 11, 21, 3, 0)}
HEADERS = [
    _pick(101, 9, "done", datetime(2026, 11, 20, 17, 0), datetime(2026, 11, 21, 1, 0), **W9),
    _pick(102, 9, "done", datetime(2026, 11, 20, 17, 5), datetime(2026, 11, 21, 2, 0), **W9),
    _pick(103, 0, "assigned", datetime(2026, 11, 21, 5, 0), code="incoming", type_id=1,
          scheduled=datetime(2026, 11, 21, 8, 0)),
    _pick(104, 9, "cancel", datetime(2026, 11, 20, 17, 6), **W9),
    _pick(105, 10, "assigned", datetime(2026, 11, 21, 4, 0), wave_created_at=datetime(2026, 11, 21, 4, 1)),
]  # fmt: skip


def _ln(pid: int, zone: int, lines: int, done: int, qty: str, qty_done: str, **kw: Any) -> dict[str, Any]:
    return {
        "picking_id": pid,
        "zone_location_id": zone,
        "lines": lines,
        "lines_done": done,
        "qty": qty,
        "qty_done": qty_done,
        "delivery_date": kw.get("delivery"),
        "cutoff_at": kw.get("cutoff"),
    }


LINES = [
    _ln(101, 300, 2, 2, "5", "5", delivery=date(2026, 11, 22), cutoff=datetime(2026, 11, 20, 10, 0)),
    _ln(102, 300, 1, 1, "3.5", "3.5", delivery=date(2026, 11, 22), cutoff=datetime(2026, 11, 20, 9, 0)),
    _ln(102, 301, 1, 1, "1", "1"),
    _ln(103, 302, 4, 0, "10", "0"),
    _ln(104, 300, 9, 0, "99", "0"),  # picking batal -> diabaikan
    _ln(105, 300, 1, 0, "2", "0"),
]


def _rows() -> dict[tuple[int, int, int], dict[str, Any]]:
    pickings = [sm_wms.wms_picking(h) for h in HEADERS]
    out = {}
    for r in sm_wms.wms_picking_rows(pickings, LINES, NOW):
        d = dict(zip(sm_wms.WMS_PICKING_COLUMNS, r, strict=True))
        out[(d["wave_id"], d["picking_id"], d["zone_location_id"])] = d
    return out


def test_wave_rows_done_lead_time_and_on_time() -> None:
    rows = _rows()
    assert set(rows) == {(9, 0, 300), (9, 0, 301), (0, 103, 302), (10, 0, 300)}
    w = rows[(9, 0, 300)]
    assert w["day"] == date(2026, 11, 21)  # 17:30 UTC = 00:30 WIB tanggal 21
    assert (w["pickings"], w["pickings_done"], w["lines"], w["lines_done"]) == (2, 2, 3, 3)
    assert w["qty"] == Decimal("8.500") and w["is_wave"] == 1
    assert w["done_at"] == datetime(2026, 11, 21, 2, 0, tzinfo=UTC)
    assert w["lead_time_min"] == 510 and w["on_time"] == 1
    assert w["cutoff_at"] == datetime(2026, 11, 20, 9, 0, tzinfo=UTC) and w["delivery_date"] == date(2026, 11, 22)
    assert w["deadline_at"] == datetime(2026, 11, 21, 3, 0, tzinfo=UTC)
    assert rows[(9, 0, 301)]["pickings"] == 1 and rows[(9, 0, 301)]["on_time"] == 1


def test_open_wave_and_single_picking_have_no_done_metrics() -> None:
    rows = _rows()
    open_wave = rows[(10, 0, 300)]
    assert open_wave["done_at"] is None and open_wave["lead_time_min"] is None and open_wave["on_time"] is None
    assert open_wave["deadline_at"] is None  # tanpa scheduled_date -> on_time tidak dapat dinilai
    single = rows[(0, 103, 302)]
    assert single["is_wave"] == 0 and single["picking_type_code"] == "incoming" and single["pickings_done"] == 0
    assert single["deadline_at"] == datetime(2026, 11, 21, 8, 0, tzinfo=UTC) and single["delivery_date"] is None


def test_late_wave_is_not_on_time() -> None:
    late = [dict(h, date_done=datetime(2026, 11, 21, 4, 0)) if h["picking_id"] == 102 else h for h in HEADERS]
    pickings = [sm_wms.wms_picking(h) for h in late]
    row = next(
        dict(zip(sm_wms.WMS_PICKING_COLUMNS, r, strict=True))
        for r in sm_wms.wms_picking_rows(pickings, LINES, NOW)
        if r[3] == 9 and r[5] == 300
    )
    assert row["on_time"] == 0


def _zone300_of_wave9(headers: list[dict[str, Any]]) -> dict[str, Any]:
    pickings = [sm_wms.wms_picking(h) for h in headers]
    return next(
        dict(zip(sm_wms.WMS_PICKING_COLUMNS, r, strict=True))
        for r in sm_wms.wms_picking_rows(pickings, LINES, NOW)
        if r[3] == 9 and r[5] == 300
    )


def test_on_time_boundary_is_inclusive_and_one_minute_late_is_not() -> None:
    """QA G64: selesai tepat di jadwal wave (03:00 UTC) = tepat waktu; semenit lewat = telat."""
    at = [dict(h, date_done=datetime(2026, 11, 21, 3, 0)) if h["picking_id"] == 102 else h for h in HEADERS]
    row = _zone300_of_wave9(at)
    assert row["on_time"] == 1 and row["lead_time_min"] == 570
    over = [dict(h, date_done=datetime(2026, 11, 21, 3, 1)) if h["picking_id"] == 102 else h for h in HEADERS]
    assert _zone300_of_wave9(over)["on_time"] == 0


def test_wave_zone_with_one_picking_not_done_has_no_done_at() -> None:
    """Satu picking wave di zona itu belum selesai -> zona belum selesai.

    done_at/lead/on_time NULL, hitungan done benar.
    """
    partial = [dict(h, state="assigned", date_done=None) if h["picking_id"] == 102 else h for h in HEADERS]
    row = _zone300_of_wave9(partial)
    assert (row["pickings"], row["pickings_done"]) == (2, 1)
    assert row["done_at"] is None and row["lead_time_min"] is None and row["on_time"] is None


def test_picking_without_create_date_fails_closed() -> None:
    with pytest.raises(ValueError):
        sm_wms.wms_picking({**HEADERS[0], "created_at": None})


def test_changes_skip_identical_write_changed_and_tombstone_missing() -> None:
    pickings = [sm_wms.wms_picking(h) for h in HEADERS]
    rows = sm_wms.wms_picking_rows(pickings, LINES, NOW)
    by_key = {(r[3], r[4], r[5]): r for r in rows}
    same = list(by_key[(9, 0, 300)][: sm_wms.SIG_END])
    changed = list(by_key[(0, 103, 302)][: sm_wms.SIG_END])
    changed[13] = 1  # lines berbeda di ClickHouse
    gone = list(same)
    gone[5] = 399  # zona lama wave 9 yang tidak dihasilkan lagi
    untouched = list(same)
    untouched[3] = 77  # wave lain, tidak tersentuh -> dibiarkan
    out = sm_wms.wms_changes(rows, [same, changed, gone, untouched], pickings, NOW)
    keys = {(r[3], r[4], r[5]) for r in out}
    assert (9, 0, 300) not in keys and (0, 103, 302) in keys and (77, 0, 300) not in keys
    tomb = dict(zip(sm_wms.WMS_PICKING_COLUMNS, next(r for r in out if r[5] == 399), strict=True))
    assert (tomb["pickings"], tomb["lines"], tomb["qty"], tomb["done_at"]) == (0, 0, Decimal("0.000"), None)
    assert tomb["computed_at"] == NOW and tomb["day"] == date(2026, 11, 21)
    assert len(out[0]) == len(sm_wms.WMS_PICKING_COLUMNS)


def test_min_group_day() -> None:
    pickings = [sm_wms.wms_picking(h) for h in HEADERS]
    assert sm_wms.min_group_day(pickings) == date(2026, 11, 21)
    assert sm_wms.min_group_day([]) is None


# ---------------------------------------------------------------- fake I/O
class FakeSink:
    def __init__(self) -> None:
        self.inserts: list[tuple[str, list[list[Any]]]] = []

    def insert(self, table: str, columns: Any, rows: list[list[Any]]) -> None:
        if rows:
            self.inserts.append((table, rows))


class FakeStore:
    def __init__(self) -> None:
        self.marks: dict[str, datetime] = {}

    def get(self, job: str) -> datetime | None:
        return self.marks.get(job)

    def set(self, job: str, watermark: datetime, rows_loaded: int) -> None:
        self.marks[job] = watermark


class FakeCh:
    def __init__(self, rows: dict[str, list[Any]] | None = None) -> None:
        self.data = rows or {}

    def rows(self, sql: str, parameters: dict[str, Any] | None = None) -> list[Any]:
        return next((v for needle, v in self.data.items() if needle in sql), [])

    def execute(self, sql: str, parameters: dict[str, Any]) -> None:
        raise AssertionError("tidak dipakai")


class FakeOdoo:
    def __init__(self, fetches: dict[str, list[dict[str, Any]]] | None = None, queries: dict[str, Any] | None = None):
        self.fetches = fetches or {}
        self.queries = queries or {}

    def fetch(self, sql: str, cursor: Cursor, limit: int) -> list[dict[str, Any]]:
        rows = next((v for needle, v in self.fetches.items() if needle in sql), [])
        out = [
            r
            for r in sorted(rows, key=lambda r: (r["_cursor_ts"], r["_cursor_key"]))
            if (to_utc(r["_cursor_ts"]), r["_cursor_key"]) > (cursor.ts, cursor.key)
        ]
        return out[:limit]

    def query(self, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        for needle, value in self.queries.items():
            if needle in sql:
                return value(params) if callable(value) else value
        return []


def _picking_odoo(visible: int = 2) -> FakeOdoo:
    return FakeOdoo(
        queries={
            "column_name = 'batch_id'": [{"n": visible}],
            "LEFT JOIN stock_picking_batch b": lambda p: HEADERS if p["after_id"] == 0 else [],
            "column_name IN ('efn_delivery_date'": [
                {"column_name": "efn_delivery_date"},
                {"column_name": "efn_cutoff_at"},
            ],
            "FROM stock_move_line ml": LINES,
        }
    )


def test_run_wms_picking_end_to_end_and_idempotent() -> None:
    sink = FakeSink()
    res = sm_cycle.run_sm_wms_picking(_picking_odoo(), FakeCh(), sink, CODES, NOW, 100, 5)
    assert res.rows == 4 and sink.inserts[0][0] == "fact_sm_wms_picking"
    written = sink.inserts[0][1]
    # Re-run: ClickHouse sudah berisi baris yang sama -> tidak ada yang ditulis (tanpa part baru).
    existing = FakeCh({"fact_sm_wms_picking FINAL": [r[: sm_wms.SIG_END] for r in written]})
    sink2 = FakeSink()
    assert sm_cycle.run_sm_wms_picking(_picking_odoo(), existing, sink2, CODES, NOW, 100, 5).rows == 0
    assert sink2.inserts == []


def test_run_wms_picking_fails_without_batch_grant_or_page_limit() -> None:
    with pytest.raises(RuntimeError):
        sm_cycle.run_sm_wms_picking(_picking_odoo(visible=1), FakeCh(), FakeSink(), CODES, NOW, 100, 5)
    with pytest.raises(RuntimeError):
        sm_cycle.run_sm_wms_picking(_picking_odoo(), FakeCh(), FakeSink(), CODES, NOW, 2, 1)  # 5 picking, 1 halaman


def test_run_wms_dims_loads_dims_and_capacity() -> None:
    wd = datetime(2026, 11, 20, 3, 0)
    loc = {
        "location_id": 31, "company_id": 11, "warehouse_id": 20, "name": "DRY-A-01-01", "complete_name": "x",
        "usage": "internal", "zone_location_id": 30, "storage_category_id": 4, "active": True, "write_date": wd,
        "_cursor_ts": wd, "_cursor_key": "31",
    }  # fmt: skip
    odoo = FakeOdoo(
        fetches={"FROM stock_location l": [loc]},
        queries={
            "FROM stock_storage_category_capacity cap": [
                {"capacity_id": 1, "storage_category_id": 4, "company_id": 11, "product_id": 7, "package_type_id": 0,
                 "quantity": 12}
            ]
        },
    )  # fmt: skip
    sink, store = FakeSink(), FakeStore()
    res = sm_cycle.run_sm_wms_dims(odoo, FakeCh(), sink, store, CODES, NOW, timedelta(minutes=5), 100, 5)
    assert res.rows == 2
    assert {t for t, _ in sink.inserts} == {"dim_sm_location", "dim_sm_storage_capacity"}
    assert store.marks[sm_wms.JOB_WMS_LOCATIONS] == wd.replace(tzinfo=UTC)


def test_capacity_copy_over_limit_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sm_wms, "MAX_CAPACITY_ROWS", 1)
    odoo = FakeOdoo(queries={"FROM stock_storage_category_capacity cap": [{"capacity_id": 1}]})
    with pytest.raises(RuntimeError):
        sm_cycle.run_sm_wms_capacity(odoo, FakeCh(), FakeSink(), CODES, NOW)


def test_run_sm_cycle_wms_flag_and_isolation() -> None:
    cfg = sm_cycle.SmCycleConfig(
        CODES,
        stock=False,
        expiry=False,
        campaign=False,
        fill_recalc_days=14,
        campaign_attr_days=30,
        stock_backfill_days=90,
        overlap=timedelta(minutes=5),
        batch_size=100,
        max_pages=5,
        wms=True,
    )
    beats: list[JobRun] = []
    status = sm_cycle.run_sm_cycle(
        cfg, _picking_odoo(visible=0), FakeOdoo(), FakeCh(), FakeSink(), FakeStore(), beats.append, now=NOW
    )
    assert status[sm_wms.JOB_WMS_DIMS] is True and status[sm_wms.JOB_WMS_PICKING] is False
    assert {b.job: b.status for b in beats}[sm_wms.JOB_WMS_PICKING] == "error"
    off = sm_cycle.SmCycleConfig(**{**cfg.__dict__, "wms": False})
    status_off = sm_cycle.run_sm_cycle(
        off, FakeOdoo(), FakeOdoo(), FakeCh(), FakeSink(), FakeStore(), beats.append, now=NOW
    )
    assert sm_wms.JOB_WMS_DIMS not in status_off and sm_wms.JOB_WMS_PICKING not in status_off
