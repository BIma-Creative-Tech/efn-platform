"""Migrasi `infra/postgres/init/30-prodplan-g72.sql` (docs/04 §30.18.4).

Dua lapis:
- Statis (selalu jalan bila repo root terpasang): isi DDL sesuai kontrak.
- Integrasi PostgreSQL (opsional): jalankan 23 -> 24 -> 30 -> 30 pada DB kosong dan pada DB berdata 23+24.
  Hanya jalan bila `PRODPLAN_TEST_ADMIN_DSN` (superuser cluster SEKALI PAKAI, mis. container `postgres:17` baru) DAN
  `PRODPLAN_TEST_THROWAWAY=1` di-set dan `psql` tersedia, karena test menghapus database `efn_prodplan` di cluster itu.
  Contoh (Git Bash, MSYS_NO_PATHCONV=1):
    docker run -d --name pp-mig -e POSTGRES_PASSWORD=uji postgres:17
    PRODPLAN_TEST_ADMIN_DSN=postgresql://postgres:uji@pp-mig/postgres PRODPLAN_TEST_THROWAWAY=1 pytest ...
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

INIT = Path(__file__).resolve().parents[3] / "infra" / "postgres" / "init"
SQL_PATH = INIT / "30-prodplan-g72.sql"
if not SQL_PATH.exists():
    pytest.skip("infra/postgres/init tidak terpasang di container test", allow_module_level=True)
SQL = SQL_PATH.read_text(encoding="utf-8")


# ── statis ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_transaction_role_and_database():
    assert SQL.count("BEGIN;") == 1 and SQL.count("COMMIT;") == 1
    assert "\\connect efn_prodplan" in SQL
    assert "SET LOCAL ROLE efn_prodplan_owner;" in SQL
    assert SQL.index("SET LOCAL ROLE") < SQL.index("CREATE TABLE")


def test_no_destructive_statements():
    upper = SQL.upper()
    for bad in ("DROP TABLE", "DROP COLUMN", "TRUNCATE", "DELETE FROM", "SUPERUSER", "DROP INDEX"):
        assert bad not in upper
    # satu-satunya DROP: CHECK lama plan_demand yang memuat 'suggestion' (diganti _v2)
    assert re.findall(r"DROP CONSTRAINT", SQL) == ["DROP CONSTRAINT"]


def test_idempotent_constructs():
    assert "CREATE TABLE IF NOT EXISTS prodplan.order_moq" in SQL
    assert "CREATE UNIQUE INDEX IF NOT EXISTS ux_actor_odoo" in SQL
    adds = re.findall(r"ADD COLUMN(?! IF NOT EXISTS)", SQL)
    assert adds == []
    for con in ("plan_demand_source_check_v2", "plan_demand_forecast_lines_v1", "actor_kind_identity_v1"):
        assert f"conname = '{con}'" in SQL  # dicek di pg_constraint sebelum ADD CONSTRAINT


def test_order_moq_contract():
    ddl = SQL.split("CREATE TABLE IF NOT EXISTS prodplan.order_moq (", 1)[1].split(");", 1)[0]
    assert "moq integer NOT NULL CHECK (moq BETWEEN 1 AND 1000)" in ddl
    assert "source IN ('manual','suggested','import')" in ddl
    assert "PRIMARY KEY (esb_brand, product_code)" in ddl
    for forbidden in ("phone", "password", "token", "email"):
        assert forbidden not in ddl


def test_pack_rule_attributes_and_demand_forecast():
    for col in ("closed_shelf_life_days", "temperature", "daily_use_per_store", "repack_override", "attr_source"):
        assert f"ADD COLUMN IF NOT EXISTS {col}" in SQL
    assert "attr_source text NOT NULL DEFAULT 'manual'" in SQL
    assert "CHECK (source IN ('pr','manual','suggestion','forecast'))" in SQL
    assert "CHECK ((source = 'forecast') = (forecast_lines IS NOT NULL))" in SQL


def test_actor_kind_contract():
    assert "kind text NOT NULL DEFAULT 'esb' CHECK (kind IN ('esb','odoo'))" in SQL
    assert "ALTER COLUMN username_norm DROP NOT NULL" in SQL
    assert "(kind = 'esb' AND username_norm IS NOT NULL AND odoo_uid IS NULL)" in SQL
    assert "(kind = 'odoo' AND username_norm IS NULL AND odoo_uid IS NOT NULL)" in SQL
    assert "ON prodplan.actor (esb_env, esb_brand, odoo_uid) WHERE kind = 'odoo'" in SQL


def test_grants_least_privilege():
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON prodplan.order_moq TO efn_prodplan;" in SQL
    assert "GRANT ALL" not in SQL.upper() and "TRUNCATE ON" not in SQL


# ── integrasi (opsional) ────────────────────────────────────────────────────────────────────────────────────────────
ADMIN_DSN = os.environ.get("PRODPLAN_TEST_ADMIN_DSN", "")
THROWAWAY = os.environ.get("PRODPLAN_TEST_THROWAWAY") == "1"
pg = pytest.mark.skipif(
    not (ADMIN_DSN and THROWAWAY and shutil.which("psql")),
    reason="butuh PRODPLAN_TEST_ADMIN_DSN + PRODPLAN_TEST_THROWAWAY=1 + psql (cluster sekali pakai)",
)


def _psql(path: Path) -> None:
    subprocess.run(  # noqa: S603 - argumen tetap, DSN dari env test
        ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", ADMIN_DSN, "-f", str(path)],  # noqa: S607
        check=True,
        capture_output=True,
    )


def _connect(dbname: str):
    import psycopg
    from psycopg.conninfo import make_conninfo

    return psycopg.connect(make_conninfo(ADMIN_DSN, dbname=dbname), autocommit=True)


@pytest.fixture()
def fresh_cluster():
    with _connect("postgres") as conn:
        conn.execute("DROP DATABASE IF EXISTS efn_prodplan WITH (FORCE)")
    yield
    with _connect("postgres") as conn:
        conn.execute("DROP DATABASE IF EXISTS efn_prodplan WITH (FORCE)")


def _assert_schema(conn) -> None:
    cols = {
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema='prodplan' AND table_name='pack_rule'"
        )
    }
    assert {
        "closed_shelf_life_days",
        "temperature",
        "daily_use_per_store",
        "repack_override",
        "attr_source",
        "product_name",
    } <= cols
    cons = {r[0] for r in conn.execute("SELECT conname FROM pg_constraint WHERE connamespace='prodplan'::regnamespace")}
    assert {"plan_demand_source_check_v2", "plan_demand_forecast_lines_v1", "actor_kind_identity_v1"} <= cons
    old = conn.execute(
        "SELECT count(*) FROM pg_constraint WHERE conrelid='prodplan.plan_demand'::regclass AND contype='c'"
        " AND pg_get_constraintdef(oid) LIKE '%suggestion%'"
    ).fetchone()[0]
    assert old == 1  # hanya _v2
    privs = {
        r[0]
        for r in conn.execute(
            "SELECT privilege_type FROM information_schema.role_table_grants"
            " WHERE table_schema='prodplan' AND table_name='order_moq' AND grantee='efn_prodplan'"
        )
    }
    assert privs == {"SELECT", "INSERT", "UPDATE", "DELETE"}
    owner = conn.execute("SELECT tableowner FROM pg_tables WHERE schemaname='prodplan' AND tablename='order_moq'")
    assert owner.fetchone()[0] == "efn_prodplan_owner"
    assert conn.execute("SELECT to_regclass('prodplan.ux_actor_odoo')").fetchone()[0] is not None


def _assert_constraints_enforced(conn) -> None:
    import psycopg

    plan_id = conn.execute("SELECT id FROM prodplan.plan LIMIT 1").fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation):  # forecast tanpa forecast_lines
        conn.execute(
            "INSERT INTO prodplan.plan_demand (plan_id, product_detail_id, product_code, product_name, bom_id,"
            " uom_name, qty, source, created_by_sub) VALUES (%s, 9, 'X-9', 'X', 1, 'PCS', 1, 'forecast', 1)",
            (plan_id,),
        )
    conn.execute(
        "INSERT INTO prodplan.plan_demand (plan_id, product_detail_id, product_code, product_name, bom_id,"
        " uom_name, qty, source, forecast_lines, created_by_sub)"
        " VALUES (%s, 9, 'X-9', 'X', 1, 'PCS', 1, 'forecast', '[]'::jsonb, 1)",
        (plan_id,),
    )
    with pytest.raises(psycopg.errors.CheckViolation):  # aktor odoo dengan username
        conn.execute(
            "INSERT INTO prodplan.actor (esb_env, esb_brand, username_norm, display_name, kind, odoo_uid)"
            " VALUES ('staging','pb','x','X','odoo',5)"
        )
    conn.execute(
        "INSERT INTO prodplan.actor (esb_env, esb_brand, display_name, kind, odoo_uid)"
        " VALUES ('staging','pb','Uji Odoo','odoo',5)"
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO prodplan.actor (esb_env, esb_brand, display_name, kind, odoo_uid)"
            " VALUES ('staging','pb','Uji Odoo 2','odoo',5)"
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO prodplan.order_moq (company_code, esb_brand, product_code, moq, source, updated_by_sub,"
            " updated_by_name) VALUES ('PB','pb','X-9',0,'manual',1,'Uji')"
        )


@pg
def test_migration_on_empty_database(fresh_cluster):
    for name in ("23-prodplan-g66.sql", "24-prodplan-esb-login.sql", "30-prodplan-g72.sql", "30-prodplan-g72.sql"):
        _psql(INIT / name)
    with _connect("efn_prodplan") as conn:
        _assert_schema(conn)
        conn.execute(
            "INSERT INTO prodplan.plan (plan_no, company_code, esb_brand, esb_env, branch_id, production_location_id,"
            " production_date, created_by_sub, created_by_name) VALUES"
            " ('PP-PB-20261208-001','PB','pb','staging',4,7,'2026-12-08',1,'Uji')"
        )
        _assert_constraints_enforced(conn)


@pg
def test_migration_on_database_with_23_24_data(fresh_cluster):
    _psql(INIT / "23-prodplan-g66.sql")
    _psql(INIT / "24-prodplan-esb-login.sql")
    with _connect("efn_prodplan") as conn:  # data sintetis bentuk 23+24
        actor = conn.execute(
            "INSERT INTO prodplan.actor (esb_env, esb_brand, username_norm, display_name)"
            " VALUES ('staging','pb','planner.uji','Planner Uji') RETURNING id"
        ).fetchone()[0]
        plan_id = conn.execute(
            "INSERT INTO prodplan.plan (plan_no, company_code, esb_brand, esb_env, branch_id, production_location_id,"
            " production_date, created_by_sub, created_by_name) VALUES"
            " ('PP-PB-20261208-001','PB','pb','staging',4,7,'2026-12-08',%s,'Planner Uji') RETURNING id",
            (actor,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO prodplan.plan_demand (plan_id, product_detail_id, product_code, product_name, bom_id,"
            " uom_name, qty, source, created_by_sub) VALUES (%s, 1, 'A-1', 'A', 1, 'PCS', 2, 'suggestion', %s)",
            (plan_id, actor),
        )
        conn.execute(
            "INSERT INTO prodplan.pack_rule (company_code, esb_brand, product_code, base_uom, pack_qty,"
            " created_by_sub, created_by_name, updated_by_sub) VALUES ('PB','pb','B-1','GR',500,%s,'Planner Uji',%s)",
            (actor, actor),
        )
    _psql(INIT / "30-prodplan-g72.sql")
    _psql(INIT / "30-prodplan-g72.sql")  # idempoten
    with _connect("efn_prodplan") as conn:
        _assert_schema(conn)
        assert conn.execute("SELECT kind, odoo_uid FROM prodplan.actor WHERE id = %s", (actor,)).fetchone() == (
            "esb",
            None,
        )
        assert conn.execute("SELECT attr_source FROM prodplan.pack_rule").fetchone()[0] == "manual"
        assert conn.execute("SELECT count(*) FROM prodplan.plan_demand").fetchone()[0] == 1  # data lama utuh
        _assert_constraints_enforced(conn)
