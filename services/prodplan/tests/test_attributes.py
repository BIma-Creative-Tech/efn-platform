"""CLI `import-attributes` (docs/04 §30.18.8): parser murni + upsert dengan tx palsu. Data sintetis saja."""

import io
import json
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from efn_prodplan.__main__ import cmd_import_attributes
from efn_prodplan.attributes import HEADER, MAX_ROWS, CsvFormatError, apply_rows, parse_csv, parse_row, summary
from efn_prodplan.config import BrandConfig

HEAD = ",".join(HEADER)


def csv_bytes(*lines: str) -> bytes:
    return ("\n".join((HEAD, *lines)) + "\n").encode()


class FakeTx:
    def __init__(self, existing: dict[str, dict] | None = None) -> None:
        self.existing = existing or {}
        self.execs: list[tuple[str, tuple]] = []

    def one(self, sql, params):
        assert "FOR UPDATE" in sql
        return self.existing.get(params[1])

    def exec(self, sql, params):
        self.execs.append((" ".join(sql.split()), params))
        return 1


class FakeDb:
    def __init__(self, tx: FakeTx) -> None:
        self._tx = tx

    def tx(self):
        tx = self._tx

        class _Ctx:
            def __enter__(self):
                return tx

            def __exit__(self, *exc):
                return False

        return _Ctx()


SETTINGS = SimpleNamespace(
    brand=lambda key: (
        BrandConfig(key="pb", company_code="PB", esb_company_code="CORP-UJI", ck={4: (7,)}) if key == "pb" else None
    ),
    pg=None,
)


# ── parser ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_parse_valid_rows_and_defaults():
    rows, read, rejected = parse_csv(csv_bytes("SUSU-UJI,LITER,1,24,180,chiller,0.3,esb", "TEPUNG-UJI,GR,1000,,,,,"))
    assert read == 2 and not rejected
    assert rows[0].pack_qty == D("1.0000") and rows[0].temperature == "chiller" and rows[0].attr_source == "esb"
    assert rows[1].attr_source == "import" and rows[1].opened_shelf_life_hours is None


def test_parse_bom_header_ok():
    rows, _, _ = parse_csv(b"\xef\xbb\xbf" + csv_bytes("A-1,GR,10,,,,,"))
    assert len(rows) == 1


@pytest.mark.parametrize(
    "line,reason",
    [
        ("A 1,GR,10,,,,,", "product_code"),
        ("A-1,,10,,,,,", "base_uom"),
        ("A-1,GR,0,,,,,", "pack_qty"),
        ("A-1,GR,abc,,,,,", "pack_qty"),
        ("A-1,GR,NaN,,,,,", "pack_qty"),
        ("A-1,GR,10,0,,,,", "opened_shelf_life_hours"),
        ("A-1,GR,10,721,,,,", "opened_shelf_life_hours"),
        ("A-1,GR,10,,-1,,,", "closed_shelf_life_days"),
        ("A-1,GR,10,,,hot,,", "temperature"),
        ("A-1,GR,10,,,,-2,", "daily_use_per_store"),
        ("A-1,GR,10,,,,,manual", "attr_source_manual"),
        ("A-1,GR,10,,,,,odoo", "attr_source"),
        ("A-1,GR,10", "column_count"),
    ],
)
def test_parse_row_rejections(line, reason):
    assert parse_row(line.split(",")) == (None, reason)


def test_duplicate_and_blank_lines():
    rows, read, rejected = parse_csv(csv_bytes("A-1,GR,10,,,,,", "", "A-1,GR,20,,,,,"))
    assert len(rows) == 1 and read == 2 and rejected == {"duplicate": 1}


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"product_code,base_uom\nA-1,GR\n",
        ("pack_qty," + HEAD.replace("pack_qty,", "") + "\n").encode(),  # urutan beda
        b"\xff\xfe\x00",
        b"x" * (1024 * 1024 + 1),
    ],
)
def test_file_rejected_whole(data):
    with pytest.raises(CsvFormatError):
        parse_csv(data)


def test_too_many_rows_rejected():
    lines = [f"P-{i},GR,1,,,,," for i in range(MAX_ROWS + 1)]
    with pytest.raises(CsvFormatError):
        parse_csv(csv_bytes(*lines))


# ── apply_rows ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _rows(*lines):
    return parse_csv(csv_bytes(*lines))[0]


def test_insert_and_update_import_rows():
    tx = FakeTx({"B-1": {"id": 11, "base_uom": "gr", "attr_source": "assumption"}})
    out = apply_rows(tx, "pb", "PB", _rows("A-1,GR,10,,,,,", "B-1,GR,20,,,dry,,esb"), force=False, dry_run=False)
    assert out == {"inserted": 1, "updated": 1, "skipped_manual": 0, "rejected": {}}
    insert, update = tx.execs
    assert insert[0].startswith("INSERT INTO prodplan.pack_rule") and insert[1][-3:] == (0, "cli:import-attributes", 0)
    assert update[0].startswith("UPDATE prodplan.pack_rule") and update[1][-1] == 11
    assert all("repack_override" not in sql for sql, _ in tx.execs)  # tidak pernah disentuh


def test_manual_row_not_overwritten_without_force():
    tx = FakeTx({"A-1": {"id": 1, "base_uom": "GR", "attr_source": "manual"}})
    out = apply_rows(tx, "pb", "PB", _rows("A-1,GR,10,,,,,"), force=False, dry_run=False)
    assert out["skipped_manual"] == 1 and tx.execs == []
    out = apply_rows(tx, "pb", "PB", _rows("A-1,GR,10,,,,,"), force=True, dry_run=False)
    assert out["updated"] == 1 and len(tx.execs) == 1


def test_uom_conflict_without_force():
    tx = FakeTx({"A-1": {"id": 1, "base_uom": "KG", "attr_source": "esb"}})
    out = apply_rows(tx, "pb", "PB", _rows("A-1,GR,10,,,,,"), force=False, dry_run=False)
    assert out["rejected"] == {"uom_conflict": 1} and tx.execs == []
    assert apply_rows(tx, "pb", "PB", _rows("A-1,GR,10,,,,,"), force=True, dry_run=False)["updated"] == 1


def test_optional_product_name_column():
    head = HEAD + ",product_name"
    data = f"{head}\nA-1,GR,10,,,,,,Tepung Uji\nB-1,GR,5,,,,,,\nC-1,GR,5,,,,,\n".encode()
    rows, read, rejected = parse_csv(data)
    assert read == 3 and rejected == {"column_count": 1}
    assert [r.product_name for r in rows] == ["Tepung Uji", None]
    assert parse_row(["A-1", "GR", "10", "", "", "", "", "", "x" * 201], 9) == (None, "product_name")
    assert parse_csv(csv_bytes("A-1,GR,10,,,,,"))[0][0].product_name is None  # header lama tetap sah


def test_product_name_written_even_when_attributes_skipped():
    tx = FakeTx(
        {
            "A-1": {"id": 1, "base_uom": "GR", "attr_source": "manual"},
            "B-1": {"id": 2, "base_uom": "KG", "attr_source": "esb"},
            "C-1": {"id": 3, "base_uom": "GR", "attr_source": "esb"},
        }
    )
    rows = parse_csv(
        f"{HEAD},product_name\nA-1,GR,10,,,,,,Nama A\nB-1,GR,10,,,,,,Nama B\nC-1,GR,10,,,,,,Nama C\n".encode()
    )[0]
    out = apply_rows(tx, "pb", "PB", rows, force=False, dry_run=False)
    assert out == {"inserted": 0, "updated": 1, "skipped_manual": 1, "rejected": {"uom_conflict": 1}}
    name_a, name_b, full_c = tx.execs
    assert name_a[0].startswith("UPDATE prodplan.pack_rule SET product_name = %s WHERE id = %s")
    assert name_a[1] == ("Nama A", 1, "Nama A") and name_b[1] == ("Nama B", 2, "Nama B")
    assert "row_version" not in name_a[0] and "COALESCE(%s, product_name)" in full_c[0] and "Nama C" in full_c[1]


def test_dry_run_counts_without_writes():
    tx = FakeTx({"B-1": {"id": 2, "base_uom": "GR", "attr_source": "esb"}})
    out = apply_rows(tx, "pb", "PB", _rows("A-1,GR,10,,,,,", "B-1,GR,5,,,,,"), force=False, dry_run=True)
    assert (out["inserted"], out["updated"]) == (1, 1) and tx.execs == []


def test_summary_merges_rejections():
    assert summary(3, {"pack_qty": 1}, {"inserted": 1, "rejected": {"uom_conflict": 1}})["rejected"] == {
        "pack_qty": 1,
        "uom_conflict": 1,
    }


# ── CLI ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_cli_stdout_counts_only(capsys):
    tx = FakeTx()
    data = csv_bytes("RAHASIA-KODE,GR,123.5,,,,,", "RAHASIA-B,GR,0,,,,,")
    rc = cmd_import_attributes(
        "pb", "-", force=False, dry_run=False, settings=SETTINGS, db=FakeDb(tx), stdin=io.BytesIO(data)
    )
    out, err = capsys.readouterr()
    assert rc == 0
    payload = json.loads(out)
    assert payload == {
        "dry_run": False,
        "inserted": 1,
        "read": 2,
        "rejected": {"pack_qty": 1},
        "skipped_manual": 0,
        "updated": 0,
    }
    assert "RAHASIA" not in out + err and "123.5" not in out + err
    assert any(sql.startswith("INSERT INTO prodplan.audit_event") for sql, _ in tx.execs)


def test_cli_dry_run_writes_no_audit(capsys):
    tx = FakeTx()
    stdin = io.BytesIO(csv_bytes("A-1,GR,1,,,,,"))
    rc = cmd_import_attributes("pb", "-", force=False, dry_run=True, settings=SETTINGS, db=FakeDb(tx), stdin=stdin)
    assert rc == 0 and tx.execs == [] and json.loads(capsys.readouterr().out)["dry_run"] is True


def test_cli_wrong_header_exit_2(capsys):
    tx = FakeTx()
    rc = cmd_import_attributes(
        "pb", "-", force=False, dry_run=False, settings=SETTINGS, db=FakeDb(tx), stdin=io.BytesIO(b"a,b\n1,2\n")
    )
    assert rc == 2 and tx.execs == [] and capsys.readouterr().out == ""


def test_cli_inactive_brand_exit_2(capsys):
    rc = cmd_import_attributes(
        "wtz", "-", force=False, dry_run=False, settings=SETTINGS, db=FakeDb(FakeTx()), stdin=io.BytesIO(b"")
    )
    assert rc == 2 and capsys.readouterr().out == ""


def test_cli_missing_file_exit_2(tmp_path, capsys):
    rc = cmd_import_attributes(
        "pb", str(tmp_path / "tidak-ada.csv"), force=False, dry_run=False, settings=SETTINGS, db=FakeDb(FakeTx())
    )
    assert rc == 2
