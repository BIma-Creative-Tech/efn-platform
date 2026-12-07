"""Service mode `insight` + endpoint G72 (docs/04 §30.18.4, §30.18.7) dengan DB palsu berbasis SQL dan ESB palsu.

Semua kode produk/angka sintetis. Kasus kopi susu: 1 porsi = 1 espresso (15 g kopi + air) + 50 ml susu + es;
pack susu 500 ml, kopi 150 g -> saran MOQ 10 porsi (= 1 pack susu + 1 pack kopi).
"""

from datetime import UTC, date, datetime, timedelta  # noqa: I001 - modul tetangga test_* (bukan first-party)
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from efn_prodplan import metrics
from efn_prodplan.actor import Actor
from efn_prodplan.config import BrandConfig
from efn_prodplan.esb import CallBudgetExceeded
from efn_prodplan.service import (
    Service,
    aggregate_forecast,
    demand_moq_view,
    order_code,
    parse_forecast_lines,
)
from efn_prodplan.workflow import CONTENT_ACTIONS, ApiError
from preview_fakes import PLAN_ID, ScriptDb, plan_row
from test_jobs import FakeReader

NOW = datetime(2026, 12, 7, 3, 0, tzinfo=UTC)  # WIB 7 Des 2026
T = date(2026, 12, 7)
PB = BrandConfig(key="pb", company_code="PB", esb_company_code="CORP-UJI", ck={4: (7,), 38: (99,)})
PLANNER = Actor(
    sub=2_000_000, name="Planner", roles=frozenset({"pp_planner"}), brand="pb", branch_ids=frozenset({4, 12, 38})
)
WAREHOUSE = Actor(
    sub=2_000_001, name="Gudang", roles=frozenset({"pp_warehouse"}), brand="pb", branch_ids=frozenset({4, 12, 38})
)


def settings(mode="insight"):
    return SimpleNamespace(
        auth_mode=mode,
        esb_env="staging",
        brands=[PB],
        brand=lambda key: PB if key == "pb" else None,
        apply_yield=False,
        write_enabled=False,
        mfg_mode="actual",
        source_locations={"pb": {4: (8,), 12: (21,)}},
    )


def esb_routes():
    return {
        "/product/bom": {"data": [{"bomID": 201}, {"bomID": 202}, {"bomID": 301}]},
        "/product/bom/201": {
            "bomID": 201,
            "productDetailID": 2001,
            "productCode": "KOPI-SUSU",
            "productName": "Kopi Susu",
            "uomName": "PORSI",
        },
        "/product/bom/202": {
            "bomID": 202,
            "productDetailID": 2002,
            "productCode": "ESPRESSO",
            "productName": "Espresso",
            "uomName": "SHOT",
        },
        "/product/bom/301": {
            "bomID": 301,
            "productDetailID": 3001,
            "productCode": "ROTI-A",
            "productName": "Roti A",
            "uomName": "PCS",
        },
        "/product/bom/detail/201": [
            {"productDetailID": 2002, "productCode": "ESPRESSO", "uomName": "SHOT", "qty": 1},
            {"productDetailID": 5001, "productCode": "SUSU", "uomName": "ML", "qty": 50},
            {"productDetailID": 5003, "productCode": "ES-BATU", "uomName": "GR", "qty": 100},
        ],
        "/product/bom/detail/202": [
            {"productDetailID": 5002, "productCode": "KOPI", "uomName": "GR", "qty": 15},
            {"productDetailID": 5004, "productCode": "AIR", "uomName": "ML", "qty": 30},
        ],
        "/product": {
            "data": [
                {"productCode": "SUSU", "uomName": "ML"},
                {"productCode": "KOPI", "uomName": "GR"},
                {"productCode": "ES-BATU", "uomName": "GR"},
                {"productCode": "AIR", "uomName": "ML"},
            ]
        },
    }


def service(db=None, reader=None, mode="insight"):
    reader = reader or FakeReader(esb_routes())
    return Service(
        settings(mode),  # type: ignore[arg-type]
        db,  # type: ignore[arg-type]
        lambda _actor: reader,
        lambda: NOW,
        budget_clients=lambda _actor, _n: reader,
    )


def code_of(fn, *args):
    with pytest.raises(ApiError) as exc:
        fn(*args)
    return exc.value.status, exc.value.code


# ---------------------------------------------------------------- aksi tulis ESB diblokir
@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("post", (PLANNER, PLAN_ID, {"phase": "transfers"}, "rid")),
        ("resume_posting", (PLANNER, PLAN_ID, {"row_version": 1}, "rid")),
        ("resend", (PLANNER, PLAN_ID, "rid")),
    ],
)
def test_esb_writes_are_403_preview_mode_without_db(method, args):
    before = metrics.PREVIEW_BLOCKED.value(method)
    assert code_of(getattr(service(None), method), *args) == (403, "preview_mode")
    assert metrics.PREVIEW_BLOCKED.value(method) == before + 1


def test_cancel_needing_delete_is_403_preview_mode():
    db = ScriptDb()
    db.outbox = [
        {
            "id": "o1",
            "status": "confirmed",
            "doc_kind": "simple_transfer",
            "attempts": 1,
            "esb_doc_number": "ST1",
            "origin_branch_id": 4,
            "dest_branch_id": 4,
        }
    ]
    body = {"reason": "uji", "row_version": 1}
    assert code_of(service(db).cancel, PLANNER, PLAN_ID, body, "rid") == (403, "preview_mode")


@pytest.mark.parametrize("mode", ["esb", "insight"])
def test_mode_flag_does_not_shadow_preview_method(mode):
    """Regresi: flag mode pernah bernama `_preview` dan menutupi method `_preview(tx, plan, phase)` -> `post-preview`
    dan `post` gagal `'bool' object is not callable` (500) di KEDUA mode."""
    svc = service(None, mode=mode)
    assert callable(svc._preview)
    assert svc._insight is (mode == "insight")


# ---------------------------------------------------------------- batas mode
def test_plan_of_other_mode_is_409_for_mutation():
    db = ScriptDb(kinds={2_000_000: "esb"})
    body = {"row_version": 1, "lines": []}
    assert code_of(service(db).put_demand, PLANNER, PLAN_ID, body, "rid") == (409, "plan_auth_mode_mismatch")
    db_esb = ScriptDb(kinds={2_000_000: "odoo"})
    esb_actor = Actor(sub=1_000_001, name="E", roles=frozenset({"pp_planner"}), brand="pb", branch_ids=frozenset({4}))
    assert code_of(service(db_esb, mode="esb").put_demand, esb_actor, PLAN_ID, body, "rid") == (
        409,
        "plan_auth_mode_mismatch",
    )


def test_esb_mode_tolerates_actor_without_row():
    db = ScriptDb(kinds={})
    svc = service(db, mode="esb")
    with db.tx() as tx:
        svc._check_auth_mode(tx, plan_row())  # data pra-24: tanpa baris aktor -> perilaku lama
    svc_insight = service(ScriptDb(kinds={}))
    with pytest.raises(ApiError) as exc, db.tx() as tx:
        svc_insight._check_auth_mode(tx, plan_row())
    assert exc.value.code == "plan_auth_mode_mismatch"


# ---------------------------------------------------------------- demand-forecast
def _line(code, branch, day, qty):
    return {"product_code": code, "requester_branch_id": branch, "forecast_date": day.isoformat(), "qty": qty}


def test_demand_forecast_rounds_to_moq_aggregates_and_rejects():
    db = ScriptDb()
    db.order_moq["KOPI-SUSU"] = {"moq": 10}
    body = {
        "row_version": 1,
        "lines": [
            _line("KOPI-SUSU", 101, T + timedelta(days=1), 12),  # -> 20
            _line("KOPI-SUSU", 102, T + timedelta(days=1), "10"),  # -> 10
            _line("ROTI-A", 101, T + timedelta(days=2), "7.5"),  # tanpa MOQ -> 7.5
            _line("TIDAK-ADA", 101, T, 3),
            _line("SUSU", 101, T, 1),  # produk ada tapi tanpa BOM Assembly
        ],
    }
    out = service(db).demand_forecast(PLANNER, PLAN_ID, body, "rid")
    assert out["imported"] == {"products": 2, "lines": 3, "rounded_lines": 1}
    assert out["rejected"] == [
        {"product_code": "SUSU", "reason": "bom_not_assembly"},
        {"product_code": "TIDAK-ADA", "reason": "unknown_product"},
    ]
    rows = {d["product_code"]: d for d in db.demand}
    assert rows["KOPI-SUSU"]["qty"] == D("30") and rows["KOPI-SUSU"]["bom_id"] == 201
    assert rows["ROTI-A"]["qty"] == D("7.5")
    assert rows["KOPI-SUSU"]["forecast_lines"][0] == {
        "requester_branch_id": 101,
        "forecast_date": "2026-12-08",
        "qty_in": "12",
        "qty": "20",
    }
    assert db.plan["calc_status"] == "stale" and db.plan["row_version"] == 2
    assert db.audits[-1][0] == "demand_forecast_saved" and db.audits[-1][1]["rounded_lines"] == 1
    assert "demand_forecast_saved" in CONTENT_ACTIONS  # SoD: pengimpor tidak boleh menyetujui

    # ganti-semua idempoten: impor ulang mengganti baris forecast, tidak menambah
    again = {"row_version": 2, "lines": [_line("ROTI-A", 101, T, 4)]}
    service(db).demand_forecast(PLANNER, PLAN_ID, again, "rid")
    assert [(d["product_code"], d["qty"]) for d in db.demand] == [("ROTI-A", D("4"))]


def test_demand_forecast_validation():
    svc = service(ScriptDb())
    many = {"row_version": 1, "lines": [_line(f"P{i}", 101, T, 1) for i in range(501)]}
    assert code_of(svc.demand_forecast, PLANNER, PLAN_ID, many, "rid") == (422, "bad_input")
    dup = {"row_version": 1, "lines": [_line("ROTI-A", 101, T, 1), _line("ROTI-A", 101, T, 2)]}
    assert code_of(svc.demand_forecast, PLANNER, PLAN_ID, dup, "rid") == (422, "duplicate_line")
    for bad in (
        [_line("ROTI-A", 101, T + timedelta(days=8), 1)],
        [_line("ROTI-A", 101, T - timedelta(days=1), 1)],
        [_line("ROTI-A", 101, T, "1.2345")],
        [_line("ROTI-A", 101, T, 0)],
        [_line("ROTI-A", 101, T, 1_000_001)],
        [_line("ROTI-A", 0, T, 1)],
        [_line("ROTI A", 101, T, 1)],
        [],
    ):
        assert code_of(svc.demand_forecast, PLANNER, PLAN_ID, {"row_version": 1, "lines": bad}, "rid") == (
            422,
            "bad_input",
        ), bad
    assert code_of(svc.demand_forecast, WAREHOUSE, PLAN_ID, {"row_version": 1, "lines": []}, "rid") == (
        403,
        "forbidden",
    )


def test_demand_forecast_all_rejected_and_state_checks():
    db = ScriptDb()
    body = {"row_version": 1, "lines": [_line("TIDAK-ADA", 101, T, 1)]}
    assert code_of(service(db).demand_forecast, PLANNER, PLAN_ID, body, "rid") == (422, "no_valid_lines")
    assert db.demand == []
    stale = {"row_version": 9, "lines": [_line("ROTI-A", 101, T, 1)]}
    assert code_of(service(db).demand_forecast, PLANNER, PLAN_ID, stale, "rid") == (409, "conflict_version")
    db.plan["status"] = "submitted"
    assert code_of(service(db).demand_forecast, PLANNER, PLAN_ID, body, "rid") == (409, "invalid_state")


def test_demand_forecast_budget_exceeded_is_503():
    class Exhausted(FakeReader):
        def get_all(self, path, params=None, *, limit=200, max_pages=100):
            raise CallBudgetExceeded("habis")

    body = {"row_version": 1, "lines": [_line("ROTI-A", 101, T, 1)]}
    svc = service(ScriptDb(), reader=Exhausted({}))
    assert code_of(svc.demand_forecast, PLANNER, PLAN_ID, body, "rid") == (503, "call_budget_exceeded")


def test_put_demand_keeps_forecast_rows_and_rejects_forecast_source():
    db = ScriptDb()
    db.demand = [
        {"product_detail_id": 3001, "product_code": "ROTI-A", "qty": D("4"), "source": "forecast"},
        {"product_detail_id": 3001, "product_code": "ROTI-A", "qty": D("2"), "source": "manual"},
        {"product_detail_id": 2001, "product_code": "KOPI-SUSU", "qty": D("1"), "source": "suggestion"},
    ]
    service(db).put_demand(PLANNER, PLAN_ID, {"row_version": 1, "lines": []}, "rid")
    assert sorted(d["source"] for d in db.demand) == ["forecast", "suggestion"]
    bad = {"row_version": 2, "lines": [{"source": "forecast", "product_detail_id": 1, "bom_id": 1, "qty": 1}]}
    assert code_of(service(db).put_demand, PLANNER, PLAN_ID, bad, "rid") == (422, "bad_input")


# ---------------------------------------------------------------- murni
def test_parse_and_aggregate_forecast_pure():
    lines = parse_forecast_lines({"lines": [_line("A/B", 1, T, "2.125")]}, T)
    assert lines[0]["qty"] == D("2.125") and lines[0]["forecast_date"] == T
    grouped, rounded = aggregate_forecast(lines, {"A/B": 3})
    assert grouped["A/B"]["qty"] == D("3") and rounded == 1


def test_demand_moq_view():
    row = demand_moq_view({"product_code": "KOPI-SUSU", "qty": "25.0000"}, {"KOPI-SUSU": 10})
    assert (row["moq"], row["packages"], row["flags"]) == (10, "2.5000", ["not_moq_multiple"])
    row = demand_moq_view({"product_code": "KOPI-SUSU", "qty": "10.0000"}, {"KOPI-SUSU": 10})
    assert row["packages"] == "1.0000" and row["flags"] == []  # 10 porsi = 1 paket MOQ
    row = demand_moq_view({"product_code": "X", "qty": "3"}, {})
    assert (row["moq"], row["packages"], row["flags"]) == (None, None, [])


def test_order_code_decoding():
    assert order_code("A%2FB") == "A/B"
    assert order_code("A/B") == "A/B"
    for bad in ("A%20B", "x" * 41, "A%FF", "A%2"):
        with pytest.raises(ApiError) as exc:
            order_code(bad)
        assert exc.value.status == 422


# ---------------------------------------------------------------- order-moq
def test_order_moq_put_and_delete():
    db = ScriptDb()
    svc = service(db)
    out = svc.put_order_moq(PLANNER, "pb", "KOPI-SUSU", {"moq": 10, "source": "suggested"}, "rid")
    assert out["moq"] == 10 and out["source"] == "suggested" and db.order_moq["KOPI-SUSU"]["moq"] == 10
    assert db.audits[-1][0] == "order_moq_saved"
    svc.put_order_moq(PLANNER, "pb", "A%2FB", {"moq": 6, "source": "manual"}, "rid")
    assert "A/B" in db.order_moq
    assert svc.put_order_moq(PLANNER, "pb", "KOPI-SUSU", {"moq": None}, "rid") == {"deleted": True}
    assert "KOPI-SUSU" not in db.order_moq
    for body in (
        {"moq": 0, "source": "manual"},
        {"moq": 1001, "source": "manual"},
        {"moq": 5, "source": "import"},
        {"moq": True, "source": "manual"},
        {"moq": 5, "source": "manual", "x": 1},
    ):
        assert code_of(svc.put_order_moq, PLANNER, "pb", "KOPI-SUSU", body, "rid") == (422, "bad_input"), body
    assert code_of(svc.put_order_moq, WAREHOUSE, "pb", "KOPI-SUSU", {"moq": 5, "source": "manual"}, "rid") == (
        403,
        "forbidden",
    )
    assert code_of(svc.put_order_moq, PLANNER, "wtz", "KOPI-SUSU", {"moq": 5, "source": "manual"}, "rid") == (
        403,
        "forbidden",
    )


# ---------------------------------------------------------------- moq-suggestions (kopi susu)
def test_moq_suggestions_kopi_susu_is_10():
    db = ScriptDb()
    db.pack_rules = [{"product_code": "SUSU", "pack_qty": D("500")}, {"product_code": "KOPI", "pack_qty": D("150")}]
    db.order_moq["KOPI-SUSU"] = {"moq": 12}
    out = service(db).moq_suggestions(WAREHOUSE, {"brand": "pb", "codes": "KOPI-SUSU,TIDAK-ADA"})
    kopi, missing = out["items"]
    assert kopi["suggested_moq"] == 10 and not kopi["capped"]
    assert kopi["limiting_codes"] == ["KOPI", "SUSU"] and kopi["flags"] == []
    assert (kopi["bom_id"], kopi["product_name"], kopi["current_moq"]) == (201, "Kopi Susu", 12)
    assert missing["flags"] == ["no_assembly_bom"] and missing["suggested_moq"] is None


def test_moq_suggestions_without_pack_rules_and_validation():
    db = ScriptDb()
    out = service(db).moq_suggestions(PLANNER, {"brand": "pb", "codes": "KOPI-SUSU"})
    assert out["items"][0]["suggested_moq"] == 1 and out["items"][0]["flags"] == ["no_pack_rules"]
    many = ",".join(f"P{i}" for i in range(51))
    assert code_of(service(db).moq_suggestions, PLANNER, {"brand": "pb", "codes": many}) == (422, "bad_input")
    assert code_of(service(db).moq_suggestions, PLANNER, {"brand": "pb", "codes": ""}) == (422, "bad_input")
    assert code_of(service(db).moq_suggestions, PLANNER, {"brand": "pb", "codes": "A B"}) == (422, "bad_input")


def test_moq_suggestions_uom_mismatch_flag():
    routes = esb_routes()
    routes["/product"] = {
        "data": [{"productCode": "SUSU", "uomName": "LITER"}, {"productCode": "KOPI", "uomName": "GR"}]
    }
    db = ScriptDb()
    db.pack_rules = [{"product_code": "SUSU", "pack_qty": D("500")}, {"product_code": "KOPI", "pack_qty": D("150")}]
    svc = service(db, FakeReader(routes))
    item = svc.moq_suggestions(PLANNER, {"brand": "pb", "codes": "KOPI-SUSU"})["items"][0]
    assert "uom_mismatch" in item["flags"] and item["suggested_moq"] == 10  # SUSU dibuang, KOPI saja -> 10
    assert item["limiting_codes"] == ["KOPI"]


# ---------------------------------------------------------------- pack rules + meta
def test_pack_rules_list_has_advice():
    db = ScriptDb()
    db.pack_rule_rows = [
        {
            "id": 1,
            "company_code": "PB",
            "esb_brand": "pb",
            "product_code": "SUSU",
            "product_detail_id": None,
            "base_uom": "ML",
            "pack_qty": D("1000"),
            "opened_shelf_life_hours": 48,
            "notes": None,
            "active": True,
            "created_by_name": "cli:import-attributes",
            "created_at": NOW,
            "updated_at": NOW,
            "row_version": 1,
            "closed_shelf_life_days": 10,
            "temperature": "chiller",
            "daily_use_per_store": D("200"),
            "repack_override": None,
            "attr_source": "import",
        },
    ]
    item = service(db).list_pack_rules(PLANNER, {"brand": "pb"})["items"][0]
    assert item["advice"] == {
        "advice": "repack",
        "reason": "exceeds_opened_shelf_life",
        "reasons": ["exceeds_opened_shelf_life"],
        "suggested_pouch_qty": "250.0000",
    }
    assert item["attr_source"] == "import" and item["temperature"] == "chiller"


def test_meta_insight_fields():
    out = service(ScriptDb()).meta(PLANNER)
    assert out["auth_mode"] == "insight" and out["preview"] is True and out["write_enabled"] is False
    assert out["source_locations"] == [{"branch_id": 4, "location_ids": [8]}, {"branch_id": 12, "location_ids": [21]}]
    assert [c["branch_id"] for c in out["brands"][0]["ck"]] == [4, 38]
    assert service(ScriptDb()).meta(None) == {"esb_env": "staging", "auth_mode": "insight"}
    esb = service(ScriptDb(), mode="esb").meta(None)
    assert esb == {"esb_env": "staging", "auth_mode": "esb"}
