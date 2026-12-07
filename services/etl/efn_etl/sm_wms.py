"""Gelombang 64 (docs/04 §28.17.2, ADR-052 Proposed, fit-gap docs/fit-gap/G64_SMD_WMS.md): mart gudang EFN Insight
supermarket. Logika murni (SQL + transform + agregasi wave x zona); I/O ada di efn_etl/sm_cycle.py.

Job (flag `ETL_ENABLE_SM_WMS`, butuh `ETL_ENABLE_SM`):
- `sm_wms_dims`    : tiga job incremental runner umum (cursor write_date, ReplacingMergeTree -> idempoten)
                     stock_location -> dim_sm_location, stock_storage_category -> dim_sm_storage_category,
                     product_product.weight -> dim_sm_product_weight; plus salin penuh
                     stock_storage_category_capacity ->
                     dim_sm_storage_capacity (baris yang dihapus di Odoo -> active 0, pola sm_dims_kpi).
- `sm_wms_picking` : hitung ulang jendela (picking dibuat/selesai <= 7 hari, atau masih terbuka <= 90 hari, plus SEMUA
                     picking wave yang tersentuh) -> fact_sm_wms_picking agregat (wave | picking tanpa wave) x zona.
                     Hanya baris berubah yang ditulis; kunci yang hilang (baris pindah zona, wave batal) -> baris nisan
                     `pickings = 0` (view memfilter `pickings > 0`).

Zona = anak langsung `lot_stock_id` warehouse (fit-gap G64 §3: DRY/CHL/FRZ/FRS/ALC/IMP di bawah SMDDC/Stock; zona outlet
juga di bawah Stock), diturunkan dari `stock_location.parent_path`. Lokasi di luar Stock (Input, Output, lane) = zona 0.

PDP (L-297, R-L01): TANPA kolom pelaku (`stock_picking_batch.user_id`, `stock_picking.user_id`, `create_uid`,
`write_uid`, `stock_move_line.picked`/user) -- grant per kolom tidak memuatnya. Tanpa partner. Hanya company
`ETL_SM_COMPANIES`. Tidak membaca data/modul ESB (L-196).
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

from efn_etl.jobs import Job
from efn_etl.sm import Q3, ZERO3, company_filter, wib_date
from efn_etl.watermark import to_utc

JOB_WMS_DIMS: Final = "sm_wms_dims"
JOB_WMS_PICKING: Final = "sm_wms_picking"
# Nama watermark job runner di dalam sm_wms_dims (heartbeat tetap satu: sm_wms_dims).
JOB_WMS_LOCATIONS: Final = "sm_wms_locations"
JOB_WMS_CATEGORIES: Final = "sm_wms_storage_categories"
JOB_WMS_WEIGHT: Final = "sm_wms_product_weight"

RECALC_DAYS: Final = 7  # docs/04 §28.17.2: jendela hitung ulang
OPEN_DAYS: Final = 90  # picking/wave yang masih terbuka lebih tua dari ini tidak dihitung ulang (data basi)
MAX_CAPACITY_ROWS: Final = 20_000
LINES_CHUNK: Final = 500
_UINT32_MAX = 2**32 - 1


# ---------------------------------------------------------------- helper
def _label(value: Any, size: int = 128) -> str:
    if isinstance(value, dict):  # field terjemahan jsonb -> id_ID lalu en_US
        value = value.get("id_ID") or value.get("en_US") or next(iter(value.values()), "")
    return ("" if value is None else str(value).strip())[:size]


def _dec(value: Any) -> Decimal:
    number = Decimal(str(value if value is not None else 0))
    if not number.is_finite():
        raise ValueError("angka tidak valid")
    return number.quantize(Q3)


def _float(value: Any) -> float:
    number = float(value or 0)
    if not math.isfinite(number):
        raise ValueError("angka tidak valid")
    return number


def _ts0(value: datetime) -> datetime:
    return to_utc(value).replace(microsecond=0)


def _opt_ts(value: Any) -> datetime | None:
    return _ts0(value) if isinstance(value, datetime) else None


def _opt_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def _zone_expr(loc: str) -> str:
    """id zona = segmen parent_path tepat setelah lot_stock_id warehouse (`w`); NULL bila lokasi di luar Stock atau
    lokasi itu sendiri lot_stock. parent_path CE = '1/7/8/20/' (id sendiri ikut di akhir)."""
    return f"(substring('/' || {loc}.parent_path FROM ('/' || w.lot_stock_id::text || '/([0-9]+)/')))::integer"


# ---------------------------------------------------------------- stock_location -> dim_sm_location
def _sql_locations(codes: Sequence[str]) -> str:
    # Catatan: memindah induk lokasi di Odoo memperbarui parent_path turunan TANPA menaikkan
    # write_date-nya (_parent_store
    # CE) -> zona bin turunan tertinggal sampai bin itu diubah atau watermark sm_wms_locations di-reset (README ETL).
    return f"""
SELECT l.id AS location_id, w.company_id, l.warehouse_id, l.name, COALESCE(l.complete_name, '') AS complete_name,
       COALESCE(l.usage, '') AS usage, COALESCE({_zone_expr("l")}, 0) AS zone_location_id,
       COALESCE(l.storage_category_id, 0) AS storage_category_id, COALESCE(l.active, FALSE) AS active, l.write_date,
       l.write_date AS _cursor_ts, l.id::text AS _cursor_key
FROM stock_location l
JOIN stock_warehouse w ON w.id = l.warehouse_id
JOIN res_company c ON c.id = w.company_id
WHERE {company_filter("c", codes)}
  AND l.write_date >= %(cursor_ts)s
  AND (l.write_date, l.id::text) > (%(cursor_ts)s, %(cursor_key)s)
ORDER BY l.write_date, l.id::text
LIMIT %(limit)s
"""  # noqa: S608 - kode PT tervalidasi (company_filter)


LOCATION_COLUMNS: Final = (
    "location_id",
    "company_id",
    "warehouse_id",
    "name",
    "complete_name",
    "usage",
    "zone_location_id",
    "storage_category_id",
    "active",
    "write_date",
)


def transform_location(row: dict[str, Any]) -> list[Any]:
    return [
        int(row["location_id"]),
        int(row["company_id"]),
        int(row["warehouse_id"]),
        _label(row.get("name")),
        _label(row.get("complete_name"), 256),
        _label(row.get("usage"), 16),
        int(row.get("zone_location_id") or 0),
        int(row.get("storage_category_id") or 0),
        1 if row.get("active") else 0,
        to_utc(row["write_date"]),
    ]


# ---------------------------------------------------------------- stock_storage_category -> dim_sm_storage_category
def _sql_categories(codes: Sequence[str]) -> str:
    # Hanya kategori ber-company PT SM (efn_setup_supermarket mengisi company_id); kategori tanpa company tidak dimuat.
    return f"""
SELECT sc.id AS storage_category_id, sc.company_id, sc.name, COALESCE(sc.max_weight, 0) AS max_weight,
       COALESCE(sc.allow_new_product, '') AS allow_new_product, sc.write_date,
       sc.write_date AS _cursor_ts, sc.id::text AS _cursor_key
FROM stock_storage_category sc
JOIN res_company c ON c.id = sc.company_id
WHERE {company_filter("c", codes)}
  AND sc.write_date >= %(cursor_ts)s
  AND (sc.write_date, sc.id::text) > (%(cursor_ts)s, %(cursor_key)s)
ORDER BY sc.write_date, sc.id::text
LIMIT %(limit)s
"""  # noqa: S608 - kode PT tervalidasi


CATEGORY_COLUMNS: Final = ("storage_category_id", "company_id", "name", "max_weight", "allow_new_product", "write_date")
ALLOW_NEW_PRODUCT: Final = frozenset({"empty", "same", "mixed", ""})


def transform_category(row: dict[str, Any]) -> list[Any]:
    allow = str(row.get("allow_new_product") or "")
    if allow not in ALLOW_NEW_PRODUCT:
        raise ValueError("stock_storage_category.allow_new_product di luar kontrak")
    return [
        int(row["storage_category_id"]),
        int(row["company_id"]),
        _label(row.get("name")),
        max(_float(row.get("max_weight")), 0.0),
        allow,
        to_utc(row["write_date"]),
    ]


# ---------------------------------------------------------------- product_product.weight -> dim_sm_product_weight
def _sql_weights(codes: Sequence[str]) -> str:
    # Berat per satuan UoM produk (kg = UoM berat default CE). Hanya produk ber-company PT SM (pola v_sm_product_list).
    return f"""
SELECT pp.id AS product_id, pt.company_id, COALESCE(pp.weight, 0) AS weight_kg, pp.write_date,
       pp.write_date AS _cursor_ts, pp.id::text AS _cursor_key
FROM product_product pp
JOIN product_template pt ON pt.id = pp.product_tmpl_id
JOIN res_company c ON c.id = pt.company_id
WHERE {company_filter("c", codes)}
  AND pp.write_date >= %(cursor_ts)s
  AND (pp.write_date, pp.id::text) > (%(cursor_ts)s, %(cursor_key)s)
ORDER BY pp.write_date, pp.id::text
LIMIT %(limit)s
"""  # noqa: S608 - kode PT tervalidasi


WEIGHT_COLUMNS: Final = ("product_id", "company_id", "weight_kg", "write_date")


def transform_weight(row: dict[str, Any]) -> list[Any]:
    return [
        int(row["product_id"]),
        int(row["company_id"]),
        max(_float(row.get("weight_kg")), 0.0),
        to_utc(row["write_date"]),
    ]


def wms_dim_jobs(codes: Sequence[str]) -> tuple[Job, ...]:
    return (
        Job(JOB_WMS_LOCATIONS, "odoo", _sql_locations(codes), "dim_sm_location", LOCATION_COLUMNS, transform_location),
        Job(
            JOB_WMS_CATEGORIES,
            "odoo",
            _sql_categories(codes),
            "dim_sm_storage_category",
            CATEGORY_COLUMNS,
            transform_category,
        ),
        Job(JOB_WMS_WEIGHT, "odoo", _sql_weights(codes), "dim_sm_product_weight", WEIGHT_COLUMNS, transform_weight),
    )


# ---------------------------------------------------------------- stock_storage_category_capacity (salin penuh)
def sql_capacity(codes: Sequence[str]) -> str:
    """Tabel kecil tanpa write_date yang berguna (baris one2many dihapus saat diedit) -> salin penuh tiap siklus."""
    return f"""
SELECT cap.id AS capacity_id, cap.storage_category_id, sc.company_id, COALESCE(cap.product_id, 0) AS product_id,
       COALESCE(cap.package_type_id, 0) AS package_type_id, cap.quantity
FROM stock_storage_category_capacity cap
JOIN stock_storage_category sc ON sc.id = cap.storage_category_id
JOIN res_company c ON c.id = sc.company_id
WHERE {company_filter("c", codes)}
ORDER BY cap.id
LIMIT %(limit)s
"""  # noqa: S608 - kode PT tervalidasi


CAPACITY_COLUMNS: Final = (
    "capacity_id",
    "storage_category_id",
    "company_id",
    "product_id",
    "package_type_id",
    "quantity",
    "active",
    "synced_at",
)
SQL_CAPACITY_EXISTING: Final = """
SELECT capacity_id, storage_category_id, company_id, product_id, package_type_id, quantity, active, synced_at
FROM efn_dwh.dim_sm_storage_capacity FINAL
"""


def capacity_sync_rows(
    odoo_rows: Iterable[Mapping[str, Any]],
    existing: Mapping[int, tuple[Any, ...]],
    now: datetime,
) -> list[list[Any]]:
    """Baris baru/berubah (versi = now) + baris aktif di ClickHouse yang tidak ada lagi di Odoo -> active 0.
    `existing[capacity_id]` = (storage_category_id, company_id, product_id, package_type_id, quantity,
    active, synced_at).
    Baris identik tidak ditulis ulang (tanpa part baru tiap siklus)."""
    stamp = to_utc(now)
    out: list[list[Any]] = []
    seen: set[int] = set()
    for row in odoo_rows:
        cap_id = int(row["capacity_id"])
        seen.add(cap_id)
        sig = (
            int(row["storage_category_id"]),
            int(row["company_id"]),
            int(row.get("product_id") or 0),
            int(row.get("package_type_id") or 0),
            _dec(row.get("quantity")),
            1,
        )
        old = existing.get(cap_id)
        if old is not None and (int(old[0]), int(old[1]), int(old[2]), int(old[3]), _dec(old[4]), int(old[5])) == sig:
            continue
        version = stamp if old is None else max(stamp, to_utc(old[6]) + timedelta(microseconds=1))
        out.append([cap_id, *sig, version])
    for cap_id, old in sorted(existing.items()):
        if cap_id in seen or not int(old[5]):
            continue
        version = max(stamp, to_utc(old[6]) + timedelta(microseconds=1))
        out.append([cap_id, int(old[0]), int(old[1]), int(old[2]), int(old[3]), _dec(old[4]), 0, version])
    return out


# ---------------------------------------------------------------- picking/wave -> fact_sm_wms_picking
# stock_picking_batch (modul CE stock_picking_batch) + kolom batch_id harus terlihat (ada + di-grant G64). Tanpa itu
# sm_wms_picking gagal jelas (heartbeat error -> kartu "Bermasalah"), bukan diam-diam kosong.
SQL_WMS_VISIBLE: Final = """
SELECT count(*) AS n FROM information_schema.columns
WHERE table_schema = 'public'
  AND ((table_name = 'stock_picking' AND column_name = 'batch_id')
       OR (table_name = 'stock_picking_batch' AND column_name = 'is_wave'))
"""
# Kolom efn_wms (W-06) hanya ada bila modul efn_wms terpasang (dan di-grant). Tanpa itu delivery_date/cutoff_at NULL.
SQL_WMS_EFN_MOVE_COLUMNS: Final = """
SELECT column_name FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'stock_move' AND column_name IN ('efn_delivery_date', 'efn_cutoff_at')
"""

_WINDOW = (
    "({a}.create_date >= %(since)s OR {a}.date_done >= %(since)s"
    " OR ({a}.state NOT IN ('done', 'cancel') AND {a}.create_date >= %(open_since)s))"
)


def sql_wms_pickings(codes: Sequence[str]) -> str:
    """Header picking yang tersentuh jendela + SEMUA picking wave yang tersentuh (agregat wave tidak parsial). Termasuk
    picking `cancel` (agar baris lama wave/picking yang dibatalkan menjadi nisan). Paging keyset sp.id."""
    sp_window = _WINDOW.format(a="sp")
    t_window = _WINDOW.format(a="t")
    return f"""
SELECT sp.id AS picking_id, COALESCE(sp.batch_id, 0) AS wave_id, COALESCE(b.is_wave, FALSE) AS is_wave,
       b.create_date AS wave_created_at, b.scheduled_date AS wave_scheduled_at,
       sp.picking_type_id, COALESCE(spt.code, '') AS picking_type_code, spt.warehouse_id, w.company_id,
       sp.state, sp.create_date AS created_at, sp.scheduled_date, sp.date_done
FROM stock_picking sp
JOIN stock_picking_type spt ON spt.id = sp.picking_type_id
JOIN stock_warehouse w ON w.id = spt.warehouse_id
JOIN res_company c ON c.id = w.company_id
LEFT JOIN stock_picking_batch b ON b.id = sp.batch_id
WHERE {company_filter("c", codes)}
  AND ({sp_window}
       OR sp.batch_id IN (SELECT t.batch_id FROM stock_picking t WHERE t.batch_id IS NOT NULL AND {t_window}))
  AND sp.id > %(after_id)s
ORDER BY sp.id
LIMIT %(limit)s
"""  # noqa: S608 - kode PT tervalidasi


def sql_wms_lines(has_efn_move: bool) -> str:
    """Agregat stock_move_line per (picking, zona). Zona = zona lokasi asal (pick/ship) bila di dalam Stock, selain itu
    zona tujuan (putaway/penerimaan). qty dikonversi ke UoM produk (rumus L-208: qty x uom.factor / uom_produk.factor).
    `quantity` CE 19 = qty dipesan/diambil; untuk baris `done` = qty selesai."""
    delivery = "MIN(m.efn_delivery_date)" if has_efn_move else "CAST(NULL AS date)"
    cutoff = "MIN(m.efn_cutoff_at)" if has_efn_move else "CAST(NULL AS timestamp)"
    move_join = "LEFT JOIN stock_move m ON m.id = ml.move_id\n" if has_efn_move else ""
    qty = "ml.quantity * mu.factor / pu.factor"
    return f"""
SELECT ml.picking_id, COALESCE({_zone_expr("ls")}, {_zone_expr("ld")}, 0) AS zone_location_id,
       COUNT(*) AS lines, COUNT(*) FILTER (WHERE ml.state = 'done') AS lines_done,
       COALESCE(SUM({qty}), 0) AS qty, COALESCE(SUM({qty}) FILTER (WHERE ml.state = 'done'), 0) AS qty_done,
       {delivery} AS delivery_date, {cutoff} AS cutoff_at
FROM stock_move_line ml
JOIN stock_picking sp ON sp.id = ml.picking_id
JOIN stock_picking_type spt ON spt.id = sp.picking_type_id
JOIN stock_warehouse w ON w.id = spt.warehouse_id
JOIN stock_location ls ON ls.id = ml.location_id
JOIN stock_location ld ON ld.id = ml.location_dest_id
JOIN uom_uom mu ON mu.id = ml.product_uom_id
JOIN product_product pp ON pp.id = ml.product_id
JOIN product_template pt ON pt.id = pp.product_tmpl_id
JOIN uom_uom pu ON pu.id = pt.uom_id
{move_join}WHERE ml.picking_id = ANY(%(pickings)s) AND ml.state <> 'cancel'
GROUP BY 1, 2
"""  # noqa: S608 - tanpa nilai masukan (potongan SQL konstanta)


WMS_PICKING_COLUMNS: Final = (
    "day",
    "company_id",
    "warehouse_id",
    "wave_id",
    "picking_id",
    "zone_location_id",
    "is_wave",
    "picking_type_id",
    "picking_type_code",
    "delivery_date",
    "cutoff_at",
    "pickings",
    "pickings_done",
    "lines",
    "lines_done",
    "qty",
    "qty_done",
    "created_at",
    "deadline_at",
    "done_at",
    "lead_time_min",
    "on_time",
    "computed_at",
)
KEY_LEN: Final = 6  # day .. zone_location_id = ORDER BY tabel (urutan berbeda, isi sama)
SIG_END: Final = len(WMS_PICKING_COLUMNS) - 1  # tanpa computed_at
SQL_WMS_EXISTING: Final = """
SELECT day, company_id, warehouse_id, wave_id, picking_id, zone_location_id, is_wave, picking_type_id,
       toString(picking_type_code) AS picking_type_code, delivery_date, cutoff_at, pickings, pickings_done, lines,
       lines_done, qty, qty_done, created_at, deadline_at, done_at, lead_time_min, on_time
FROM efn_dwh.fact_sm_wms_picking FINAL
WHERE day >= {since:Date} AND pickings > 0
"""


def picking_window(now: datetime) -> tuple[datetime, datetime]:
    current = to_utc(now)
    return current - timedelta(days=RECALC_DAYS), current - timedelta(days=OPEN_DAYS)


@dataclass(frozen=True)
class WmsPicking:
    picking_id: int
    wave_id: int
    is_wave: bool
    wave_created_at: datetime | None
    wave_scheduled_at: datetime | None
    picking_type_id: int
    picking_type_code: str
    warehouse_id: int
    company_id: int
    state: str
    created_at: datetime
    scheduled_at: datetime | None
    done_at: datetime | None


def wms_picking(row: Mapping[str, Any]) -> WmsPicking:
    created = row.get("created_at")
    if not isinstance(created, datetime):
        raise ValueError("stock_picking.create_date kosong")
    return WmsPicking(
        int(row["picking_id"]),
        int(row.get("wave_id") or 0),
        bool(row.get("is_wave")),
        _opt_ts(row.get("wave_created_at")),
        _opt_ts(row.get("wave_scheduled_at")),
        int(row["picking_type_id"]),
        _label(row.get("picking_type_code"), 16),
        int(row["warehouse_id"]),
        int(row["company_id"]),
        str(row.get("state") or ""),
        _ts0(created),
        _opt_ts(row.get("scheduled_date")),
        _opt_ts(row.get("date_done")),
    )


@dataclass(frozen=True)
class _Group:
    created_at: datetime
    deadline_at: datetime | None


def _groups(pickings: Sequence[WmsPicking]) -> dict[tuple[int, int], _Group]:
    """Kunci grup (wave_id, picking_id): wave -> (wave_id, 0); picking tanpa wave -> (0, picking_id). created_at = waktu
    dibuat wave (atau picking); batas tepat waktu = scheduled_date wave CE (atau picking). Hari grup = tanggal WIB
    created_at: TIDAK berubah sepanjang umur wave sehingga kunci ReplacingMergeTree stabil."""
    members: dict[tuple[int, int], list[WmsPicking]] = {}
    for p in pickings:
        members.setdefault(_group_key(p), []).append(p)
    out: dict[tuple[int, int], _Group] = {}
    for key, group in members.items():
        first = group[0]
        if key[0]:
            created = first.wave_created_at or min(p.created_at for p in group)
            scheduled = [p.scheduled_at for p in group if p.scheduled_at is not None]
            deadline = first.wave_scheduled_at or (min(scheduled) if scheduled else None)
        else:
            created, deadline = first.created_at, first.scheduled_at
        out[key] = _Group(created, deadline)
    return out


def _group_key(p: WmsPicking) -> tuple[int, int]:
    return (p.wave_id, 0) if p.wave_id else (0, p.picking_id)


def min_group_day(pickings: Sequence[WmsPicking]) -> date | None:
    days = [wib_date(g.created_at) for g in _groups(pickings).values()]
    return min(days) if days else None


@dataclass
class _Acc:
    head: WmsPicking
    pickings: set[int] = field(default_factory=set)
    done: set[int] = field(default_factory=set)
    lines: int = 0
    lines_done: int = 0
    qty: Decimal = ZERO3
    qty_done: Decimal = ZERO3
    delivery: date | None = None
    cutoff: datetime | None = None
    last_done: datetime | None = None


def _min_opt(a: Any, b: Any) -> Any:
    """min dua nilai date/datetime yang boleh None."""
    if a is None:
        return b
    return a if b is None or a <= b else b


def wms_picking_rows(
    pickings: Sequence[WmsPicking], lines: Sequence[Mapping[str, Any]], computed_at: datetime
) -> list[list[Any]]:
    """Baris fact_sm_wms_picking per (grup, zona). `done_at` = date_done terakhir bila SEMUA picking grup yang punya
    baris di zona itu `done` (selain itu NULL); `lead_time_min` = menit created_at -> done_at; `on_time` = done_at <=
    deadline_at (NULL bila belum selesai atau batas tidak diketahui). Picking `cancel` tidak dihitung."""
    by_id = {p.picking_id: p for p in pickings}
    groups = _groups([p for p in pickings if p.state != "cancel"])
    accs: dict[tuple[int, int, int, int], _Acc] = {}
    for ln in lines:
        p = by_id.get(int(ln["picking_id"]))
        if p is None or p.state == "cancel":
            continue
        gkey = _group_key(p)
        zone = int(ln.get("zone_location_id") or 0)
        acc = accs.setdefault((*gkey, p.warehouse_id, zone), _Acc(head=p))
        acc.pickings.add(p.picking_id)
        lines_n = int(ln.get("lines") or 0)
        lines_done = int(ln.get("lines_done") or 0)
        acc.lines += lines_n
        acc.lines_done += lines_done
        acc.qty += _dec(ln.get("qty"))
        acc.qty_done += _dec(ln.get("qty_done"))
        acc.delivery = _min_opt(acc.delivery, _opt_date(ln.get("delivery_date")))
        acc.cutoff = _min_opt(acc.cutoff, _opt_ts(ln.get("cutoff_at")))
        if p.state == "done":
            acc.done.add(p.picking_id)
            if p.done_at is not None and (acc.last_done is None or p.done_at > acc.last_done):
                acc.last_done = p.done_at
    ts = to_utc(computed_at)
    out: list[list[Any]] = []
    for (wave_id, picking_id, warehouse_id, zone), acc in sorted(accs.items()):
        group = groups[(wave_id, picking_id)]
        done_at = acc.last_done if acc.done == acc.pickings else None
        lead = None
        on_time = None
        if done_at is not None:
            lead = min(max(int((done_at - group.created_at).total_seconds() // 60), 0), _UINT32_MAX)
            on_time = None if group.deadline_at is None else int(done_at <= group.deadline_at)
        out.append(
            [
                wib_date(group.created_at),
                acc.head.company_id,
                warehouse_id,
                wave_id,
                picking_id,
                zone,
                1 if acc.head.is_wave else 0,
                acc.head.picking_type_id,
                acc.head.picking_type_code,
                acc.delivery,
                acc.cutoff,
                len(acc.pickings),
                len(acc.done),
                acc.lines,
                acc.lines_done,
                acc.qty.quantize(Q3),
                acc.qty_done.quantize(Q3),
                group.created_at,
                group.deadline_at,
                done_at,
                lead,
                on_time,
                ts,
            ]
        )
    return out


def _norm_ts(value: Any) -> datetime | None:
    return _ts0(value) if isinstance(value, datetime) else None


def _norm_key(values: Sequence[Any]) -> tuple[Any, ...]:
    day = values[0]
    day = day.date() if isinstance(day, datetime) else day
    if not isinstance(day, date):
        day = date.fromisoformat(str(day))
    return (day, *(int(v) for v in values[1:KEY_LEN]))


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


# Normalisasi kolom is_wave .. on_time (urutan WMS_PICKING_COLUMNS) agar nilai Python dan ClickHouse sebanding.
_SIG_NORMALIZERS: Final = (
    int,
    int,
    str,
    _opt_date,
    _norm_ts,
    int,
    int,
    int,
    int,
    _dec,
    _dec,
    _norm_ts,
    _norm_ts,
    _norm_ts,
    _opt_int,
    _opt_int,
)


def _norm_sig(values: Sequence[Any]) -> tuple[Any, ...]:
    if len(values) != len(_SIG_NORMALIZERS):
        raise ValueError("jumlah kolom fact_sm_wms_picking tidak cocok")
    return tuple(fn(v) for fn, v in zip(_SIG_NORMALIZERS, values, strict=True))


def wms_changes(
    rows: Sequence[list[Any]],
    existing: Iterable[Sequence[Any]],
    pickings: Sequence[WmsPicking],
    computed_at: datetime,
) -> list[list[Any]]:
    """Baris yang perlu ditulis: baris baru/berubah + nisan (`pickings = 0`) untuk kunci lama milik grup yang tersentuh
    tetapi tidak dihasilkan lagi (baris pindah zona, picking/wave batal). Kunci grup yang tidak tersentuh dibiarkan."""
    waves = {p.wave_id for p in pickings if p.wave_id}
    singles = {p.picking_id for p in pickings if not p.wave_id}
    new = {_norm_key(r[:KEY_LEN]): r for r in rows}
    old: dict[tuple[Any, ...], tuple[Any, ...]] = {}
    for e in existing:
        key = _norm_key(e[:KEY_LEN])
        wave_id, picking_id = key[3], key[4]
        if (wave_id and not picking_id and wave_id in waves) or (not wave_id and picking_id in singles):
            old[key] = _norm_sig(e[KEY_LEN:SIG_END])
    ts = to_utc(computed_at)
    out = [r for key, r in new.items() if old.get(key) != _norm_sig(r[KEY_LEN:SIG_END])]
    for key, sig in sorted(old.items()):
        if key in new:
            continue
        # Nisan: identitas & waktu lama, semua hitungan 0, belum selesai.
        out.append([*key, *sig[:5], 0, 0, 0, 0, ZERO3, ZERO3, sig[11], sig[12], None, None, None, ts])
    return out
