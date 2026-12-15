"""DB palsu berbasis pola SQL untuk test service G72 (bukan file test; diimpor test_preview_service.py).

Hanya memahami SQL yang dipakai alur yang diuji; SQL lain -> AssertionError agar test tidak lolos diam-diam.
"""

import copy
from datetime import UTC, date, datetime
from typing import Any

PLAN_ID = "0b6f1c1e-1111-4222-8333-444455556666"


def plan_row(**over: Any) -> dict[str, Any]:
    row = {
        "id": PLAN_ID,
        "plan_no": "PP-PB-20261208-001",
        "company_code": "PB",
        "esb_brand": "pb",
        "esb_env": "staging",
        "branch_id": 4,
        "production_location_id": 7,
        "production_date": date(2026, 12, 8),
        "status": "draft",
        "calc_status": "none",
        "calculated_at": None,
        "stock_snapshot_id": None,
        "notes": None,
        "created_by_sub": 2_000_000,
        "created_by_name": "Planner",
        "created_at": datetime(2026, 12, 7, tzinfo=UTC),
        "submitted_by_sub": None,
        "submitted_by_name": None,
        "submitted_at": None,
        "approved_by_sub": None,
        "approved_by_name": None,
        "approved_at": None,
        "posted_by_sub": None,
        "posted_by_name": None,
        "posted_at": None,
        "cancelled_by_sub": None,
        "cancelled_at": None,
        "cancel_reason": None,
        "row_version": 1,
        "updated_at": datetime(2026, 12, 7, tzinfo=UTC),
    }
    row.update(over)
    return row


class ScriptDb:
    def __init__(self, plan: dict[str, Any] | None = None, kinds: dict[int, str] | None = None) -> None:
        self.plan = plan or plan_row()
        self.kinds = kinds if kinds is not None else {2_000_000: "odoo", 2_000_001: "odoo"}
        self.order_moq: dict[str, dict[str, Any]] = {}
        self.pack_rules: list[dict[str, Any]] = []
        self.pack_rule_rows: list[dict[str, Any]] = []
        self.demand: list[dict[str, Any]] = []
        self.outbox: list[dict[str, Any]] = []
        self.audits: list[tuple[str, Any]] = []
        self.sql: list[str] = []

    def tx(self) -> "ScriptDb._Ctx":
        return ScriptDb._Ctx(self)

    class _Ctx:
        def __init__(self, db: "ScriptDb") -> None:
            self.db = db

        def __enter__(self) -> "ScriptTx":
            return ScriptTx(self.db)

        def __exit__(self, *exc: Any) -> bool:
            return False


class ScriptTx:
    def __init__(self, db: ScriptDb) -> None:
        self.db = db

    def _log(self, sql: str) -> str:
        self.db.sql.append(sql)
        return " ".join(sql.split())

    def one(self, sql: str, params: Any = None) -> dict[str, Any] | None:
        s = self._log(sql)
        db = self.db
        if s.startswith("SELECT id, plan_no") and "FROM prodplan.plan WHERE id = %s" in s:
            return copy.deepcopy(db.plan) if params[0] == db.plan["id"] else None
        if s.startswith("SELECT kind FROM prodplan.actor"):
            kind = db.kinds.get(params[0])
            return {"kind": kind} if kind else None
        if s.startswith("UPDATE prodplan.plan SET row_version = row_version + 1"):
            db.plan["row_version"] += 1
            if "calc_status = 'stale'" in s:
                db.plan["calc_status"] = "stale"
            return {"row_version": db.plan["row_version"]}
        if s.startswith("INSERT INTO prodplan.order_moq"):
            company, brand, code, moq, source, sub, name = params
            row = {"product_code": code, "moq": moq, "source": source, "updated_by_name": name, "updated_at": None}
            db.order_moq[code] = row
            return dict(row)
        raise AssertionError(f"SQL one tidak dikenal: {s[:80]}")

    def all(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        s = self._log(sql)
        db = self.db
        if s.startswith("SELECT product_code, moq FROM prodplan.order_moq"):
            codes = params[1] if len(params) > 1 else None
            return [
                {"product_code": c, "moq": r["moq"]} for c, r in db.order_moq.items() if codes is None or c in codes
            ]
        if s.startswith("SELECT product_code, pack_qty FROM prodplan.pack_rule"):
            return [dict(r) for r in db.pack_rules]
        if s.startswith("SELECT o.id, o.status, o.doc_kind"):
            return [dict(r) for r in db.outbox]
        if s.startswith("SELECT id, company_code, esb_brand, product_code, product_detail_id"):
            return [dict(r) for r in db.pack_rule_rows]
        raise AssertionError(f"SQL all tidak dikenal: {s[:80]}")

    def exec(self, sql: str, params: Any = None) -> int:
        s = self._log(sql)
        db = self.db
        if s.startswith("DELETE FROM prodplan.plan_demand WHERE plan_id = %s AND source = 'forecast'"):
            before = len(db.demand)
            db.demand = [d for d in db.demand if d["source"] != "forecast"]
            return before - len(db.demand)
        if s.startswith("DELETE FROM prodplan.plan_demand") and "NOT IN ('suggestion','forecast')" in s:
            before = len(db.demand)
            db.demand = [d for d in db.demand if d["source"] in ("suggestion", "forecast")]
            return before - len(db.demand)
        if s.startswith("INSERT INTO prodplan.plan_demand") and "'forecast'" in s:
            plan_id, pd, code, name, bom, uom, qty, lines, sub = params
            db.demand.append(
                {
                    "product_detail_id": pd,
                    "product_code": code,
                    "bom_id": bom,
                    "qty": qty,
                    "source": "forecast",
                    "forecast_lines": lines.obj,
                    "created_by_sub": sub,
                }
            )
            return 1
        if s.startswith("INSERT INTO prodplan.plan_demand"):
            plan_id, pd, code, name, bom, uom, qty, source, pr_nums, sub = params
            db.demand.append({"product_detail_id": pd, "product_code": code, "qty": qty, "source": source})
            return 1
        if s.startswith("INSERT INTO prodplan.audit_event"):
            db.audits.append((params[4], params[5].obj))
            return 1
        if s.startswith("DELETE FROM prodplan.order_moq"):
            return 1 if db.order_moq.pop(params[1], None) else 0
        if s.startswith("UPDATE prodplan.outbox"):
            return 0
        raise AssertionError(f"SQL exec tidak dikenal: {s[:80]}")
