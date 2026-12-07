"""CLI `python -m efn_prodplan import-attributes --brand pb [--force] [--dry-run] <csv|->` (docs/04 §30.18.8).

ADR-051 §9 (amandemen A3, Proposed). Atribut bahan dari CSV analisis lokal (data klien: TIDAK di repo, dihapus setelah
impor) -> `prodplan.pack_rule`. Parser MURNI (`parse_csv`) dipisah dari tulis PG (`apply_rows`).

- Header persis berurutan `HEADER`, boleh ditambah satu kolom terakhir `product_name` (nama tampilan, ≤ 200 karakter);
  beda -> `CsvFormatError` (exit 2). ≤ 1 MiB, ≤ 5000 baris data.
- `product_name` hanya deskriptif: diisi juga pada baris yang dilewati (`manual`/`uom_conflict`) tanpa mengubah atribut.
- Baris tidak sah dilewati dan dihitung per alasan (tanpa kode/nilai); impor tidak batal.
- Baris DB `attr_source='manual'` tidak ditimpa tanpa `--force`; `base_uom` beda -> `uom_conflict` tanpa `--force`;
  `repack_override` tidak pernah disentuh. Pelaku `*_by_sub = 0`, nama `cli:import-attributes`.
- Keluaran stdout HANYA hitungan.
"""

import csv
import io
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from efn_prodplan.calc import q4

HEADER = (
    "product_code",
    "base_uom",
    "pack_qty",
    "opened_shelf_life_hours",
    "closed_shelf_life_days",
    "temperature",
    "daily_use_per_store",
    "attr_source",
)
NAME_COLUMN = "product_name"  # kolom opsional terakhir (§30.18.8)
MAX_NAME = 200
MAX_BYTES = 1024 * 1024
MAX_ROWS = 5000
CLI_SUB = 0
CLI_NAME = "cli:import-attributes"
IMPORT_SOURCES = ("esb", "inferred", "assumption")
TEMPERATURES = ("chiller", "frozen", "dry")
_CODE_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")  # sama dengan route PUT /v1/pack-rules
_DEC_MAX = Decimal("1000000000")


class CsvFormatError(ValueError):
    """Berkas tidak bisa diproses sama sekali (header/ukuran/encoding) -> exit 2. Pesan tanpa isi berkas."""


@dataclass(frozen=True)
class AttrRow:
    product_code: str
    base_uom: str
    pack_qty: Decimal
    opened_shelf_life_hours: int | None
    closed_shelf_life_days: int | None
    temperature: str | None
    daily_use_per_store: Decimal | None
    attr_source: str
    product_name: str | None = None


def _opt_int(text: str, low: int, high: int) -> int | None:
    if text == "":
        return None
    if not text.isdigit():
        raise ValueError
    value = int(text)
    if not low <= value <= high:
        raise ValueError
    return value


def _dec(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError from None
    if not value.is_finite() or value > _DEC_MAX:
        raise ValueError
    return q4(value)


def parse_row(cells: Sequence[str], width: int = len(HEADER)) -> tuple[AttrRow | None, str | None]:
    """Satu baris data -> (AttrRow, None) atau (None, alasan). `width` = jumlah kolom header. Murni."""
    if len(cells) != width:
        return None, "column_count"
    code, uom, pack, opened, closed, temp, daily, source = (c.strip() for c in cells[: len(HEADER)])
    name = cells[len(HEADER)].strip() if width > len(HEADER) else ""
    if len(name) > MAX_NAME:
        return None, "product_name"
    if not _CODE_RE.fullmatch(code):
        return None, "product_code"
    if not 1 <= len(uom) <= 20:
        return None, "base_uom"
    try:
        pack_qty = _dec(pack)
    except ValueError:
        return None, "pack_qty"
    if pack_qty <= 0:
        return None, "pack_qty"
    try:
        opened_h = _opt_int(opened, 1, 720)
    except ValueError:
        return None, "opened_shelf_life_hours"
    try:
        closed_d = _opt_int(closed, 1, 3650)
    except ValueError:
        return None, "closed_shelf_life_days"
    if temp and temp not in TEMPERATURES:
        return None, "temperature"
    daily_use: Decimal | None = None
    if daily:
        try:
            daily_use = _dec(daily)
        except ValueError:
            return None, "daily_use_per_store"
        if daily_use < 0:
            return None, "daily_use_per_store"
    if source == "manual":
        return None, "attr_source_manual"  # §30.18.8: `manual` hanya dari suntingan planner
    if source and source not in IMPORT_SOURCES:
        return None, "attr_source"
    return (
        AttrRow(code, uom, pack_qty, opened_h, closed_d, temp or None, daily_use, source or "import", name or None),
        None,
    )


def parse_csv(data: bytes) -> tuple[list[AttrRow], int, Counter[str]]:
    """-> (baris sah, jumlah baris data dibaca, alasan tolak). `CsvFormatError` bila berkas ditolak utuh."""
    if len(data) > MAX_BYTES:
        raise CsvFormatError("berkas melebihi 1 MiB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvFormatError("berkas bukan UTF-8") from None
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader)
    except (StopIteration, csv.Error):
        raise CsvFormatError("header tidak ada") from None
    names = tuple(h.strip() for h in header)
    if names not in (HEADER, (*HEADER, NAME_COLUMN)):
        raise CsvFormatError("header tidak sesuai kontrak")
    rows: list[AttrRow] = []
    rejected: Counter[str] = Counter()
    seen: set[str] = set()
    read = 0
    try:
        for cells in reader:
            if not cells or all(not c.strip() for c in cells):
                continue
            read += 1
            if read > MAX_ROWS:
                raise CsvFormatError("lebih dari 5000 baris data")
            row, reason = parse_row(cells, len(names))
            if row is None:
                rejected[reason or "invalid"] += 1
                continue
            if row.product_code in seen:
                rejected["duplicate"] += 1
                continue
            seen.add(row.product_code)
            rows.append(row)
    except csv.Error:
        raise CsvFormatError("format CSV rusak") from None
    return rows, read, rejected


def apply_rows(
    tx: Any, brand: str, company_code: str, rows: Sequence[AttrRow], *, force: bool, dry_run: bool
) -> dict[str, Any]:
    """Upsert per (esb_brand, product_code) dalam transaksi pemanggil. Kembalikan hitungan (tanpa kode/nilai)."""
    counts: dict[str, Any] = {"inserted": 0, "updated": 0, "skipped_manual": 0}
    rejected: Counter[str] = Counter()
    for row in rows:
        current = tx.one(
            "SELECT id, base_uom, attr_source FROM prodplan.pack_rule WHERE esb_brand = %s AND product_code = %s"
            " FOR UPDATE",
            (brand, row.product_code),
        )
        values = (
            row.base_uom,
            row.pack_qty,
            row.opened_shelf_life_hours,
            row.closed_shelf_life_days,
            row.temperature,
            row.daily_use_per_store,
            row.attr_source,
            row.product_name,
        )
        if current is None:
            counts["inserted"] += 1
            if not dry_run:
                tx.exec(
                    "INSERT INTO prodplan.pack_rule (company_code, esb_brand, product_code, base_uom, pack_qty,"
                    " opened_shelf_life_hours, closed_shelf_life_days, temperature, daily_use_per_store, attr_source,"
                    " product_name, active, created_by_sub, created_by_name, updated_by_sub)"
                    " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s)",
                    (company_code, brand, row.product_code, *values, CLI_SUB, CLI_NAME, CLI_SUB),
                )
            continue
        skip = None
        if current.get("attr_source") == "manual" and not force:
            skip = "manual"
        elif str(current.get("base_uom") or "").strip().upper() != row.base_uom.strip().upper() and not force:
            skip = "uom_conflict"
        if skip is not None:
            if skip == "manual":
                counts["skipped_manual"] += 1
            else:
                rejected["uom_conflict"] += 1
            if row.product_name and not dry_run:  # nama deskriptif saja; atribut & row_version tidak berubah
                tx.exec(
                    "UPDATE prodplan.pack_rule SET product_name = %s"
                    " WHERE id = %s AND product_name IS DISTINCT FROM %s",
                    (row.product_name, current["id"], row.product_name),
                )
            continue
        counts["updated"] += 1
        if not dry_run:
            tx.exec(
                "UPDATE prodplan.pack_rule SET base_uom = %s, pack_qty = %s, opened_shelf_life_hours = %s,"
                " closed_shelf_life_days = %s, temperature = %s, daily_use_per_store = %s, attr_source = %s,"
                " product_name = COALESCE(%s, product_name),"
                " updated_by_sub = %s, updated_at = now(), row_version = row_version + 1 WHERE id = %s",
                (*values, CLI_SUB, current["id"]),
            )
    counts["rejected"] = dict(rejected)
    return counts


def summary(read: int, parse_rejected: Mapping[str, int], applied: Mapping[str, Any]) -> dict[str, Any]:
    """Keluaran stdout: hanya hitungan (§30.18.8)."""
    rejected = Counter(dict(parse_rejected))
    rejected.update(applied.get("rejected") or {})
    return {
        "read": read,
        "inserted": int(applied.get("inserted", 0)),
        "updated": int(applied.get("updated", 0)),
        "skipped_manual": int(applied.get("skipped_manual", 0)),
        "rejected": dict(sorted(rejected.items())),
    }
