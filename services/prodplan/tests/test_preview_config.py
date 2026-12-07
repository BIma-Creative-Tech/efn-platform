"""Cek start mode pratinjau (docs/04 §30.18.1): tiap `reason`, check-config, env pratinjau diabaikan di mode esb."""

import pytest  # noqa: I001 - modul tetangga test_* (bukan first-party), urutan blok sengaja

from efn_prodplan import __main__ as cli
from efn_prodplan.config import ConfigError, Settings, auth_mode, preflight
from test_config import STG, _env


def _insight(tmp_path, **over):
    (tmp_path / "readpw").write_text("pw-rekaan-baca", encoding="utf-8")
    base = {
        "PRODPLAN_AUTH_MODE": "insight",
        "PRODPLAN_ESB_READ_USER_PB": "akun.baca.rekaan",
        "PRODPLAN_ESB_READ_PASSWORD_PB_FILE": str(tmp_path / "readpw"),
        "PRODPLAN_CK_BRANCHES": "pb:4=7;38=99",
        "PRODPLAN_SOURCE_LOCATIONS": "pb:4=8|9;12=21",
    }
    base.update(over)
    return _env(tmp_path, **base)


def test_default_mode_is_esb_and_unknown_mode_rejected():
    assert auth_mode({}) == "esb"
    assert auth_mode({"PRODPLAN_AUTH_MODE": " insight "}) == "insight"
    for bad in ("INSIGHT", "odoo", "esb,insight"):
        with pytest.raises(ConfigError) as exc:
            preflight({"PRODPLAN_ESB_BASE_URL": STG, "PRODPLAN_AUTH_MODE": bad})
        assert exc.value.reason == "auth_mode_invalid"


def test_insight_settings(tmp_path):
    s = Settings.from_env(_insight(tmp_path))
    assert s.preview and s.auth_mode == "insight" and not s.write_enabled
    assert s.source_locations == {"pb": {4: (8, 9), 12: (21,)}}
    acct = s.read_accounts["pb"]
    assert acct.password_file.endswith("readpw")
    assert "akun.baca.rekaan" not in repr(s) and "pw-rekaan-baca" not in repr(s)
    assert not hasattr(acct, "password")  # password tidak disimpan, dibaca ulang tiap login
    assert s.brand("pb").is_ck(38, 99)  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"PRODPLAN_WRITE_ENABLED": "true"}, "preview_write_conflict"),
        ({"PRODPLAN_ODOO_PROVISION_ENABLED": "true"}, "preview_provision_conflict"),
        ({"PRODPLAN_BRANDS": "pb,wtz", "PRODPLAN_ESB_COMPANY_CODES": "pb=A;wtz=B"}, "preview_brand_not_allowed"),
        ({"PRODPLAN_BRANDS": "wtz", "PRODPLAN_ESB_COMPANY_CODES": "wtz=B"}, "preview_brand_not_allowed"),
        ({"PRODPLAN_ESB_READ_USER_PB": ""}, "secret_missing"),
        ({"PRODPLAN_ESB_READ_USER_PB": "changeme"}, "secret_placeholder"),
        ({"PRODPLAN_ESB_READ_PASSWORD_PB_FILE": "/nonexistent/prodplan_esb_read_password_pb"}, "secret_unreadable"),
        ({"PRODPLAN_ESB_COMPANY_CODES": ""}, "esb_company_code_missing"),
        ({"PRODPLAN_SOURCE_LOCATIONS": "pb:4=x"}, "invalid_location_map"),
    ],
)
def test_insight_start_checks(tmp_path, over, reason):
    with pytest.raises(ConfigError) as exc:
        Settings.from_env(_insight(tmp_path, **over))
    assert exc.value.reason == reason


def test_insight_password_placeholder_and_empty(tmp_path):
    env = _insight(tmp_path)
    (tmp_path / "readpw").write_text("disabled\n", encoding="utf-8")  # placeholder scripts/secrets.list host:disabled
    with pytest.raises(ConfigError) as exc:
        Settings.from_env(env)
    assert exc.value.reason == "secret_placeholder"
    (tmp_path / "readpw").write_text("  \n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        Settings.from_env(env)
    assert exc.value.reason == "secret_empty"


def test_write_conflict_checked_in_preflight_even_when_disabled():
    env = {"PRODPLAN_ESB_BASE_URL": STG, "PRODPLAN_AUTH_MODE": "insight", "PRODPLAN_WRITE_ENABLED": "true"}
    with pytest.raises(ConfigError) as exc:
        preflight(env)  # PRODPLAN_ENABLED tidak di-set
    assert exc.value.reason == "preview_write_conflict"


def test_esb_mode_ignores_preview_env_with_warning(tmp_path):
    s = Settings.from_env(
        _env(tmp_path, PRODPLAN_ESB_READ_USER_PB="x", PRODPLAN_SOURCE_LOCATIONS="pb:4=8", PRODPLAN_WRITE_ENABLED="true")
    )
    assert s.auth_mode == "esb" and s.write_enabled  # mode esb tidak berubah
    assert s.source_locations == {} and s.read_accounts == {}
    assert s.config_warnings == ("ignored_preview_env",)
    assert Settings.from_env(_env(tmp_path)).config_warnings == ()


def test_check_config_cli(tmp_path, monkeypatch, capsys):
    for key, value in _insight(tmp_path).items():
        monkeypatch.setenv(key, value)
    assert cli.main(["check-config"]) == 0
    monkeypatch.setenv("PRODPLAN_WRITE_ENABLED", "true")
    assert cli.main(["check-config"]) == 2
    assert "preview_write_conflict" in capsys.readouterr().err
    monkeypatch.delenv("PRODPLAN_WRITE_ENABLED")
    monkeypatch.setenv("PRODPLAN_ESB_READ_USER_PB", "")
    assert cli.main(["check-config"]) == 2
    assert "secret_missing" in capsys.readouterr().err


def test_background_tasks_per_mode():
    assert "outbox" not in cli.background_tasks("insight", False)
    assert "session-sweep" not in cli.background_tasks("insight", False)
    assert cli.background_tasks("esb", False) == ("jobs", "outbox", "purge", "session-sweep")
    assert cli.background_tasks("esb", True)[-1] == "odoo-provision"
