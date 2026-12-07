"""Amandemen A2 ADR-051 (docs/04 §30.18): persetujuan satu orang KHUSUS ESB staging."""

from pathlib import Path

import pytest

from efn_prodplan.config import ConfigError, Settings, check_self_approve, preflight
from efn_prodplan.service import Service
from efn_prodplan.workflow import ApiError, check_sod

STG = "https://stg7.esb.co.id/core-stg"
PROD = "https://services.esb.co.id/core"
HEX_KEY = "a" * 64


def _env(tmp_path, **over):
    for name, value in {"pg": "pg-secret", "ca": "ca", "key": HEX_KEY}.items():
        (tmp_path / name).write_text(value, encoding="utf-8")
    env = {
        "PRODPLAN_ENABLED": "true",
        "PRODPLAN_ESB_BASE_URL": STG,
        "PRODPLAN_BRANDS": "pb",
        "PRODPLAN_ESB_COMPANY_CODES": "pb=CORP-UJI",
        "PRODPLAN_ASSERT_KEY_FILE": str(tmp_path / "key"),
        "PG_PASSWORD_FILE": str(tmp_path / "pg"),
        "PG_SSLROOTCERT": str(tmp_path / "ca"),
    }
    env.update(over)
    return env


# ---------------------------------------------------------------- config
def test_default_is_off(tmp_path):
    assert Settings.from_env(_env(tmp_path)).staging_self_approve is False


@pytest.mark.parametrize("value", ["1", "TRUE", "yes", " true1"])
def test_only_exact_true_enables(tmp_path, value):
    assert Settings.from_env(_env(tmp_path, PRODPLAN_STAGING_SELF_APPROVE=value)).staging_self_approve is False


def test_staging_can_enable(tmp_path):
    assert Settings.from_env(_env(tmp_path, PRODPLAN_STAGING_SELF_APPROVE="true")).staging_self_approve is True


def test_production_refuses_to_start(tmp_path):
    with pytest.raises(ConfigError) as exc:
        Settings.from_env(_env(tmp_path, PRODPLAN_ESB_BASE_URL=PROD, PRODPLAN_STAGING_SELF_APPROVE="true"))
    assert exc.value.reason == "self_approve_not_staging"


def test_preflight_checks_it_even_when_disabled():
    with pytest.raises(ConfigError) as exc:
        preflight({"PRODPLAN_ESB_BASE_URL": PROD, "PRODPLAN_STAGING_SELF_APPROVE": "true", "PRODPLAN_ENABLED": "false"})
    assert exc.value.reason == "self_approve_not_staging"
    assert preflight({"PRODPLAN_ESB_BASE_URL": PROD}) == (PROD, "production")


def test_check_self_approve_matrix():
    check_self_approve(False, "production")
    check_self_approve(True, "staging")
    with pytest.raises(ConfigError):
        check_self_approve(True, "production")


# ---------------------------------------------------------------- check_sod
def test_check_sod_flags_self_approval_only_when_allowed():
    assert check_sod(1, 1, 1, staging_self_approve=True) is True
    assert check_sod(5, 1, 2, {3}, staging_self_approve=True) is False
    assert check_sod(5, 1, 2, {3}) is False
    with pytest.raises(ApiError) as exc:
        check_sod(1, 1, 1)
    assert (exc.value.status, exc.value.code) == (403, "sod_violation")
    with pytest.raises(ApiError):
        check_sod(3, 1, 2, {3})  # kontributor tetap ditolak tanpa flag


# ---------------------------------------------------------------- service._sod
class _Tx:
    def all(self, sql, params):
        return []


class _Settings:
    def __init__(self, flag):
        self.staging_self_approve = flag


class _Actor:
    sub = 1_000_001


def _service(flag):
    svc = object.__new__(Service)
    svc.settings = _Settings(flag)
    return svc


PLAN = {"id": "p", "created_by_sub": 1_000_001, "submitted_by_sub": 1_000_001}


def test_service_allows_and_reports_self_approval_on_staging_plan():
    assert _service(True)._sod(_Tx(), _Actor(), {**PLAN, "esb_env": "staging"}) is True


def test_service_never_allows_it_for_a_production_plan():
    with pytest.raises(ApiError) as exc:
        _service(True)._sod(_Tx(), _Actor(), {**PLAN, "esb_env": "production"})
    assert exc.value.code == "sod_violation"


def test_service_rejects_when_flag_off():
    with pytest.raises(ApiError):
        _service(False)._sod(_Tx(), _Actor(), {**PLAN, "esb_env": "staging"})


# ---------------------------------------------------------------- migrasi 25
SQL_PATH = Path(__file__).resolve().parents[3] / "infra" / "postgres" / "init" / "25-prodplan-staging-self-approve.sql"


@pytest.mark.skipif(not SQL_PATH.exists(), reason="infra/postgres/init tidak terpasang di container test")
def test_migration_keeps_production_guard():
    sql = SQL_PATH.read_text(encoding="utf-8")
    check = sql.split("ADD CONSTRAINT plan_sod_check_v2 CHECK (", 1)[1].split(");", 1)[0]
    assert "esb_env = 'staging'" in check
    assert "approved_by_sub <> created_by_sub AND approved_by_sub <> submitted_by_sub" in check
    assert "LIKE '%approved_by_sub <> created_by_sub%'" in sql  # yang dihapus hanya CHECK SoD lama
    assert sql.count("BEGIN;") == 1 and "COMMIT;" in sql and "GRANT" not in sql
