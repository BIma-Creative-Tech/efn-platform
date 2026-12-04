"""G71 "Bahan & produksi CK" (docs/04 §35, L-286..L-291; ADR-040/041 Proposed, tanpa ADR baru).

Kebutuhan bahan terkonsolidasi dari produksi Central Kitchen (CK) di-explode lewat BOM ESB, dibandingkan dengan kiriman
gudang -> CK, plus ABC/XYZ, lead time, safety stock/ROP dan produk CK. Sumber (sudah ada, tanpa panggilan ESB):
`efn_dwh.fact_esb_production` + `fact_esb_delivery` + `fact_esb_purchase_line` + `fact_esb_stock_opening` (FINAL + hanya
versi slice ber-checkpoint), `efn_esb.bom_ratio` (FINAL), resep `dim_esb_bom` + `dim_esb_bom_line` (versi snapshot
terakhir), waste `v_esb_item_journal_line` + `dim_esb_product_id`, nama `dim_esb_product`. Tujuan (dibuat admin di
infra/clickhouse/init/30-g71-esb-material.sql): `efn_dwh.mart_esb_mat_daily`, `mart_esb_mat_item`,
`mart_esb_ck_product`, `mart_esb_mat_issue`. Setiap refresh meng-INSERT VERSI BARU (`_version` = mulai run, UTC; pola
G67); view `efn_dwh.v_esb_*` = versi terakhir per brand (jangkar tabel item, ditulis terakhir).
esb_writer hanya SELECT + INSERT.

Jendela (`material_windows`): harian = `ESB_MATERIAL_DAYS` hari s.d. kemarin WIB; statistik = `ESB_MATERIAL_WEEKS`
minggu PENUH Senin-Minggu terakhir (minggu berjalan tidak ikut). Cabang CK = `ESB_CK_BRANCHES` brand itu.

Algoritme §35.2 (logika murni di bawah, diuji tanpa ClickHouse; I/O lewat `MaterialStore`):
1. Produksi harian per cabang CK x (product_code, uom). Produk antara = semua product_code yang diproduksi cabang itu.
2. BOM: `bom_ratio` (bom_id, ratio); tidak ada -> BOM Assembly aktif terbaru (bom_id terbesar) dengan product_code sama,
   rasio 1 (`assumed_1`). Tanpa keduanya / BOM tanpa baris -> `no_bom` (tidak di-explode).
3. Satuan BATCH (per PRODUK: uom BATCH di cabang CK mana pun berlaku untuk semua barisnya, juga production_result
   ber-"EA"): produk dikirim keluar CK mana pun dalam GR/ML dan massa BOM (Σ qty baris GR+ML) > 0 -> faktor 1/massa
   (`batch_scaled_by_mass`); selain itu dikeluarkan (`excluded_batch_unknown`). Selain BATCH: faktor 1/ratio
   (ratio <= 0 -> `bad_ratio`, dikeluarkan).
4. Outlier produksi: qty harian > 10 x median qty harian produk itu di jendela harian (min. 5 hari produksi) -> hari itu
   tidak di-explode dan tidak dihitung sebagai produksi (`prod_outlier`, L-289).
5. Explosion satu level: th_qty = qty x faktor x qty baris BOM (x convertion_qty bila > 0); bahan yang juga produk
   antara -> `internal_use` produk itu; sisanya bahan beli (th_value = th_qty x last_hpp).
6. Kiriman masuk = ke cabang CK dari cabang bukan-CK, is_fin = 0, satuan = satuan BOM. Hanya satuan lain ->
   `uom_mismatch` (implied_per_unit = th/kiriman). Status rasio: none | uom_mismatch | outlier (> 10) | much_lower
   (< 0,5) | lower (< 0,8) | ok (<= 1,25) | higher (<= 2) | much_higher.
7. ABC atas th_value (porsi kumulatif SEBELUM bahan itu < 80 % A, < 95 % B, sisanya C; bahan dominan tetap A);
   XYZ = CV qty mingguan (minggu kosong = 0; populasi): < 0,25 X, < 0,5 Y, sisanya Z (CV tak terdefinisi -> Z).
8. Lead time = median (required_date - purchase_date) baris PO brand 6 bulan terakhir (status Authorized/Receiving/
   Finished/Closed); kosong/<= 0 -> 3 hari (`default`). SS = 1,65 x (σ mingguan / √7) x √LT;
   ROP = rata2 harian x LT + SS.
   Stok = Σ qty_balance snapshot stock_opening terbaru (satuan sama) di cabang CK + cabang asal kiriman masuk bahan itu.
9. Produk CK (satuan produksi dominan): produced, prod_days, rata2 & CV per hari produksi,
   delivered_out (ke cabang lain, satuan kompatibel), internal_use, out_ratio, waste,
   rata2 per hari-minggu (total / jumlah minggu).
10. Tidak ada aturan berbasis nama/prefiks produk (L-262).

SQL = templat konstanta; yang disisipkan hanya nama database (identifier tervalidasi, SEC-AG-04); semua nilai lewat
parameter ClickHouse. Kunci = kunci heartbeat agregat (aggregates.RefreshLock, pola G67). Kesegaran:
`efn_esb.aggregate_refresh` name `material_<brand>`.
"""

import logging
import math
import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

from efn_esb.aggregates import (
    BUSY_ERROR,
    REFRESH_COLUMNS,
    REFRESH_TABLE,
    LockLost,
    RefreshLock,
    RefreshResult,
    RefreshStore,
    error_label,
)
from efn_esb.config import MaterialSettings
from efn_esb.margin import COMPANY_SQL, LAST_OK_SQL, render
from efn_esb.planning import wib_now
from efn_esb.records import version_now

log = logging.getLogger("efn_esb.material")

DAILY_TABLE = "mart_esb_mat_daily"
ITEM_TABLE = "mart_esb_mat_item"
PRODUCT_TABLE = "mart_esb_ck_product"
ISSUE_TABLE = "mart_esb_mat_issue"
# Urutan = kolom tabel/kontrak view §35.3 (diuji sama dengan 30-g71-esb-material.sql). `_loaded_at` = DEFAULT server.
DAILY_COLUMNS = (
    "brand",
    "company_code",
    "branch_id",
    "day",
    "material_code",
    "material_name",
    "uom",
    "th_qty",
    "th_value",
    "delivered_qty",
    "products",
    "_version",
)
ITEM_COLUMNS = (
    "brand",
    "company_code",
    "branch_id",
    "period_start",
    "period_end",
    "material_code",
    "material_name",
    "uom",
    "used_in_products",
    "th_qty",
    "th_value",
    "avg_daily",
    "cv_weekly",
    "abc",
    "xyz",
    "delivered_qty",
    "delivered_uom",
    "ratio",
    "implied_per_unit",
    "status",
    "waste_qty",
    "waste_value",
    "lead_days",
    "lead_src",
    "safety_stock",
    "rop",
    "stock_qty",
    "stock_date",
    "cover_days",
    "_version",
)
PRODUCT_COLUMNS = (
    "brand",
    "company_code",
    "branch_id",
    "period_start",
    "period_end",
    "product_code",
    "product_name",
    "uom",
    "ratio_src",
    "produced",
    "prod_days",
    "avg_per_prod_day",
    "cv_per_prod_day",
    "delivered_out",
    "outlets",
    "internal_use",
    "out_ratio",
    "waste_qty",
    "waste_value",
    "dow_avg",
    "_version",
)
ISSUE_COLUMNS = (
    "brand",
    "company_code",
    "branch_id",
    "kind",
    "code",
    "name",
    "day",
    "qty",
    "ref_qty",
    "value",
    "_version",
)
# Urutan dict = urutan tulis: item TERAKHIR (jangkar versi keempat view, init/30).
MART_TABLES: dict[str, tuple[str, ...]] = {
    ISSUE_TABLE: ISSUE_COLUMNS,
    PRODUCT_TABLE: PRODUCT_COLUMNS,
    DAILY_TABLE: DAILY_COLUMNS,
    ITEM_TABLE: ITEM_COLUMNS,
}

BATCH_UOM = "BATCH"
MASS_UOMS = frozenset({"GR", "ML"})
ASSEMBLY_TYPE = "ASSEMBLY"  # bom_type_name setelah huruf besar + spasi tunggal
OUTLIER_FACTOR = 10.0
OUTLIER_MIN_DAYS = 5
MAT_OUTLIER_RATIO = 10.0
ABC_A = 0.80
ABC_B = 0.95
XYZ_X = 0.25
XYZ_Y = 0.5
SERVICE_Z = 1.65
DEFAULT_LEAD_DAYS = 3.0
LEAD_LOOKBACK_DAYS = 182  # ± 6 bulan
IMBALANCE_LOW = 0.85
IMBALANCE_HIGH = 1.15
# fact_esb_purchase_line.status_id: 1 New, 3 Authorized, 4 Receiving, 8 Finished, 25 Closed (batal/New tidak ikut).
PURCHASE_STATUSES = (3, 4, 8, 25)
MAX_UINT16 = 65535
EPS = 1e-9

SRC_RATIO = "bom_ratio"
SRC_ASSUMED = "assumed_1"
SRC_BATCH_SCALED = "batch_scaled_by_mass"
SRC_BATCH_EXCLUDED = "excluded_batch_unknown"
SRC_NO_BOM = "no_bom"
SRC_BAD_RATIO = "bad_ratio"
EXCLUDED_SOURCES = frozenset({SRC_BATCH_EXCLUDED, SRC_NO_BOM, SRC_BAD_RATIO})

STATUS_NONE = "none"
STATUS_UOM_MISMATCH = "uom_mismatch"
STATUS_OUTLIER = "outlier"
STATUS_ISSUE = {
    STATUS_NONE: "mat_no_delivery",
    STATUS_UOM_MISMATCH: "mat_uom_mismatch",
    STATUS_OUTLIER: "mat_outlier",
    "much_lower": "mat_much_lower",
    "much_higher": "mat_much_higher",
}

REFRESH_PREFIX = "material_"
REFRESH_MIN_AGE = timedelta(hours=20)
_BRAND_RE = re.compile(r"^[a-z0-9]{2,16}$")

# ------------------------------------------------------------------------------------------------ SQL (templat)
# `$mart` / `$raw` = nama database (margin.render); nilai SELALU parameter ClickHouse. Fakta: FINAL + versi slice
# ber-checkpoint (§25.4). Tanpa subquery berkorelasi; alias agregat berbeda dari nama kolom (ClickHouse 24.8).
PRODUCTION_SQL = """
SELECT branch_id, prod_date, product_code, toString(uom) AS u, toFloat64(sum(qty_ea)) AS q
FROM $mart.fact_esb_production FINAL
WHERE brand = {brand:String} AND has({ck:Array(UInt32)}, branch_id)
  AND prod_date >= {start:Date} AND prod_date <= {end:Date} AND product_code != ''
  AND (brand, prod_date, _version) IN
      (SELECT brand, day, finished_at FROM $raw.extract_checkpoint FINAL
       WHERE entity = 'production' AND scope_key = '*' AND brand = {brand:String})
GROUP BY branch_id, prod_date, product_code, u
"""
DELIVERY_SQL = """
SELECT delivery_date, origin_branch_id, dest_branch_id, product_code, toString(uom) AS u, is_fin,
       toFloat64(sum(qty_ea)) AS q
FROM $mart.fact_esb_delivery FINAL
WHERE brand = {brand:String} AND delivery_date >= {start:Date} AND delivery_date <= {end:Date}
  AND (has({ck:Array(UInt32)}, origin_branch_id) OR has({ck:Array(UInt32)}, dest_branch_id))
  AND product_code != ''
  AND (brand, delivery_date, _version) IN
      (SELECT brand, day, finished_at FROM $raw.extract_checkpoint FINAL
       WHERE entity = 'delivery' AND scope_key = '*' AND brand = {brand:String})
GROUP BY delivery_date, origin_branch_id, dest_branch_id, product_code, u, is_fin
"""
RATIO_SQL = """
SELECT product_code, bom_id, ratio
FROM $raw.bom_ratio FINAL
WHERE brand = {brand:String} AND product_code != ''
"""
BOM_SQL = """
SELECT bom_id, bom_type_name, product_code, product_name, active
FROM $mart.dim_esb_bom FINAL
WHERE brand = {brand:String}
  AND _version = (SELECT max(_version) FROM $mart.dim_esb_bom WHERE brand = {brand:String})
"""
BOM_LINE_SQL = """
SELECT bom_id, product_code, product_name, qty, convertion_qty, toString(uom) AS u, last_hpp
FROM $mart.dim_esb_bom_line FINAL
WHERE brand = {brand:String}
  AND _version = (SELECT max(_version) FROM $mart.dim_esb_bom_line WHERE brand = {brand:String})
"""
PRODUCT_SQL = """
SELECT product_code, product_name
FROM $mart.dim_esb_product FINAL
WHERE brand = {brand:String} AND product_code != ''
"""
WASTE_SQL = """
SELECT l.branch_id AS b, m.product_code AS p, l.uom AS u, -toFloat64(sum(l.qty)) AS q,
       -toFloat64(sum(l.value)) AS v
FROM $mart.v_esb_item_journal_line AS l
INNER JOIN (SELECT product_id, product_code FROM $mart.dim_esb_product_id FINAL
            WHERE brand = {brand:String} AND product_code != '') AS m
    ON m.product_id = l.product_id
WHERE l.brand = {brand:String} AND l.is_counted = 1 AND l.usage_class = 'waste'
  AND has({ck:Array(UInt32)}, l.branch_id) AND l.journal_date >= {start:Date} AND l.journal_date <= {end:Date}
GROUP BY b, p, u
"""
LEAD_SQL = """
SELECT product_code, dateDiff('day', purchase_date, assumeNotNull(required_date)) AS lt, count() AS n
FROM $mart.fact_esb_purchase_line FINAL
WHERE brand = {brand:String} AND purchase_date >= {start:Date} AND purchase_date <= {end:Date}
  AND required_date IS NOT NULL AND has({statuses:Array(Int32)}, status_id) AND product_code != ''
  AND (brand, purchase_date, _version) IN
      (SELECT brand, day, finished_at FROM $raw.extract_checkpoint FINAL
       WHERE entity = 'purchase_line' AND scope_key = '*' AND brand = {brand:String})
GROUP BY product_code, lt
"""
STOCK_SQL = """
SELECT branch_id, product_code, toString(uom) AS u, toFloat64(sum(qty_balance)) AS q, opening_date
FROM $mart.fact_esb_stock_opening FINAL
WHERE brand = {brand:String} AND has({branches:Array(UInt32)}, branch_id) AND product_code != ''
  AND opening_date = (SELECT max(day) FROM $raw.extract_checkpoint FINAL
                      WHERE entity = 'stock_opening' AND brand = {brand:String} AND day <= {stock_end:Date})
  AND (brand, toString(branch_id), opening_date, _version) IN
      (SELECT brand, scope_key, day, finished_at FROM $raw.extract_checkpoint FINAL
       WHERE entity = 'stock_opening' AND brand = {brand:String})
GROUP BY branch_id, product_code, u, opening_date
"""
TEMPLATES = (
    PRODUCTION_SQL,
    DELIVERY_SQL,
    RATIO_SQL,
    BOM_SQL,
    BOM_LINE_SQL,
    PRODUCT_SQL,
    WASTE_SQL,
    LEAD_SQL,
    STOCK_SQL,
    COMPANY_SQL,
    LAST_OK_SQL,
)


def refresh_name(brand: str) -> str:
    if not _BRAND_RE.fullmatch(brand):
        raise ValueError("brand tidak valid")
    return f"{REFRESH_PREFIX}{brand}"


# ------------------------------------------------------------------------------------------------ data masukan
@dataclass(frozen=True)
class ProdRow:
    branch_id: int
    day: date
    product_code: str
    uom: str
    qty: float


@dataclass(frozen=True)
class DeliveryRow:
    day: date
    origin: int
    dest: int
    product_code: str
    uom: str
    is_fin: bool
    qty: float


@dataclass(frozen=True)
class BomHeader:
    bom_id: int
    bom_type: str
    product_code: str
    product_name: str
    active: bool


@dataclass(frozen=True)
class BomLine:
    bom_id: int
    product_code: str
    product_name: str
    qty: float  # per batch, sudah x convertion_qty (bila > 0)
    uom: str
    last_hpp: float


@dataclass(frozen=True)
class WasteRow:
    branch_id: int
    product_code: str
    uom: str
    qty: float  # positif = keluar
    value: float


@dataclass(frozen=True)
class StockRow:
    branch_id: int
    product_code: str
    uom: str
    qty: float
    day: date


@dataclass(frozen=True)
class Recipe:
    bom_id: int | None
    ratio: float
    src: str


@dataclass(frozen=True)
class Factor:
    value: float | None  # None = tidak di-explode
    src: str
    mass: float = 0.0


@dataclass(frozen=True)
class Windows:
    day_start: date
    end: date
    period_start: date
    period_end: date
    weeks: int

    @property
    def load_start(self) -> date:
        return min(self.day_start, self.period_start)

    @property
    def lead_start(self) -> date:
        return self.end - timedelta(days=LEAD_LOOKBACK_DAYS - 1)

    @property
    def stats_days(self) -> int:
        return 7 * self.weeks

    def in_daily(self, day: date) -> bool:
        return self.day_start <= day <= self.end

    def in_stats(self, day: date) -> bool:
        return self.period_start <= day <= self.period_end


@dataclass
class MaterialResult:
    daily: list[list[Any]]
    item: list[list[Any]]
    product: list[list[Any]]
    issue: list[list[Any]]

    @property
    def rows(self) -> int:
        return len(self.daily) + len(self.item) + len(self.product) + len(self.issue)

    def table(self, name: str) -> list[list[Any]]:
        tables = {DAILY_TABLE: self.daily, ITEM_TABLE: self.item, PRODUCT_TABLE: self.product, ISSUE_TABLE: self.issue}
        return tables[name]


def _uom(value: Any) -> str:
    return " ".join(str(value or "").split()).upper()


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def parse_production(rows: Iterable[Sequence[Any]]) -> list[ProdRow]:
    """Baris PRODUCTION_SQL: branch_id, prod_date, product_code, u, q."""
    return [ProdRow(int(r[0]), r[1], str(r[2]), _uom(r[3]), float(r[4])) for r in rows]


def parse_deliveries(rows: Iterable[Sequence[Any]]) -> list[DeliveryRow]:
    """Baris DELIVERY_SQL: delivery_date, origin, dest, product_code, u, is_fin, q."""
    return [DeliveryRow(r[0], int(r[1]), int(r[2]), str(r[3]), _uom(r[4]), bool(r[5]), float(r[6])) for r in rows]


def parse_headers(rows: Iterable[Sequence[Any]]) -> list[BomHeader]:
    """Baris BOM_SQL: bom_id, bom_type_name, product_code, product_name, active."""
    return [BomHeader(int(r[0]), str(r[1]), str(r[2]), _text(r[3]), bool(r[4])) for r in rows]


def parse_lines(rows: Iterable[Sequence[Any]]) -> list[BomLine]:
    """Baris BOM_LINE_SQL: bom_id, product_code, product_name, qty, convertion_qty, u, last_hpp. qty efektif = qty x
    convertion_qty bila convertion_qty > 0 (data saat ini semua 1), selain itu qty apa adanya."""
    out: list[BomLine] = []
    for r in rows:
        conv = float(r[4] or 0)
        qty = float(r[3] or 0) * (conv if conv > 0 else 1.0)
        out.append(BomLine(int(r[0]), str(r[1]), _text(r[2]), qty, _uom(r[5]), float(r[6] or 0)))
    return out


def parse_waste(rows: Iterable[Sequence[Any]]) -> list[WasteRow]:
    """Baris WASTE_SQL: b, p, u, q, v."""
    return [WasteRow(int(r[0]), str(r[1]), _uom(r[2]), float(r[3]), float(r[4])) for r in rows]


def parse_stock(rows: Iterable[Sequence[Any]]) -> list[StockRow]:
    """Baris STOCK_SQL: branch_id, product_code, u, q, opening_date."""
    return [StockRow(int(r[0]), str(r[1]), _uom(r[2]), float(r[3]), r[4]) for r in rows]


def parse_names(rows: Iterable[Sequence[Any]]) -> dict[str, str]:
    return {str(r[0]): _text(r[1]) for r in rows if str(r[0]) and _text(r[1])}


# ------------------------------------------------------------------------------------------------ logika murni
def material_windows(today: date, days: int, weeks: int) -> Windows:
    """Harian = `days` hari s.d. kemarin (WIB); statistik = `weeks` minggu PENUH Senin-Minggu yang berakhir pada Minggu
    terakhir <= kemarin."""
    if days < 1 or weeks < 1:
        raise ValueError("days dan weeks harus >= 1")
    end = today - timedelta(days=1)
    period_end = end - timedelta(days=(end.weekday() + 1) % 7)  # weekday(): Senin 0 .. Minggu 6
    period_start = period_end - timedelta(days=7 * weeks - 1)
    return Windows(end - timedelta(days=days - 1), end, period_start, period_end, weeks)


def ratio_index(rows: Iterable[Sequence[Any]]) -> dict[str, tuple[int, float]]:
    """Baris RATIO_SQL (product_code, bom_id, ratio) -> product_code -> (bom_id, ratio).

    Kode ganda -> bom_id terbesar."""
    out: dict[str, tuple[int, float]] = {}
    for code_raw, bom_raw, ratio_raw in rows:
        code, bom_id = str(code_raw), int(bom_raw)
        if code and (code not in out or bom_id > out[code][0]):
            out[code] = (bom_id, float(ratio_raw or 0))
    return out


def assembly_index(headers: Iterable[BomHeader]) -> dict[str, int]:
    """product_code hasil -> bom_id BOM Assembly AKTIF terbaru (bom_id terbesar)."""
    out: dict[str, int] = {}
    for header in headers:
        code = header.product_code
        if header.active and code and _uom(header.bom_type) == ASSEMBLY_TYPE and header.bom_id > out.get(code, -1):
            out[code] = header.bom_id
    return out


def resolve_recipe(code: str, ratios: Mapping[str, tuple[int, float]], assembly: Mapping[str, int]) -> Recipe:
    """Langkah 2: bom_ratio dulu; tidak ada -> Assembly aktif terbaru dengan rasio diasumsikan 1."""
    if code in ratios:
        bom_id, ratio = ratios[code]
        return Recipe(bom_id, ratio, SRC_RATIO)
    if code in assembly:
        return Recipe(assembly[code], 1.0, SRC_ASSUMED)
    return Recipe(None, 0.0, SRC_NO_BOM)


def explode_factor(prod_uom: str, recipe: Recipe, lines: Sequence[BomLine], ships_mass: bool) -> Factor:
    """Langkah 3: faktor qty produksi -> jumlah batch BOM. None = produk tidak di-explode."""
    if recipe.bom_id is None or not lines:
        return Factor(None, SRC_NO_BOM)
    if prod_uom == BATCH_UOM:
        mass = sum(line.qty for line in lines if line.uom in MASS_UOMS)
        if ships_mass and mass > 0:
            return Factor(1.0 / mass, SRC_BATCH_SCALED, mass)
        return Factor(None, SRC_BATCH_EXCLUDED, mass)
    if recipe.ratio <= 0:
        return Factor(None, SRC_BAD_RATIO)
    return Factor(1.0 / recipe.ratio, recipe.src)


def production_outliers(series: Mapping[date, float], start: date, end: date) -> tuple[float | None, frozenset[date]]:
    """Langkah 4: median qty harian hari produksi (qty > 0) di [start, end]; < OUTLIER_MIN_DAYS hari -> tanpa outlier.
    Hari mana pun (juga di luar jendela harian) dengan qty > 10 x median = outlier."""
    sample = [qty for day, qty in series.items() if start <= day <= end and qty > 0]
    if len(sample) < OUTLIER_MIN_DAYS:
        return None, frozenset()
    median = float(statistics.median(sample))
    if median <= 0:
        return median, frozenset()
    return median, frozenset(day for day, qty in series.items() if qty > OUTLIER_FACTOR * median)


def classify_ratio(ratio: float) -> str:
    if ratio > MAT_OUTLIER_RATIO:
        return STATUS_OUTLIER
    if ratio < 0.5:
        return "much_lower"
    if ratio < 0.8:
        return "lower"
    if ratio <= 1.25:
        return "ok"
    if ratio <= 2.0:
        return "higher"
    return "much_higher"


def delivery_status(th_qty: float, same_uom: float, other_uom: float) -> tuple[str, float | None, float | None]:
    """Langkah 6 -> (status, ratio, implied_per_unit). th_qty > 0 (dijamin pemanggil)."""
    if same_uom > 0:
        ratio = same_uom / th_qty
        return classify_ratio(ratio), ratio, None
    if other_uom > 0:
        return STATUS_UOM_MISMATCH, None, th_qty / other_uom
    return STATUS_NONE, None, None


def abc_classes[K](values: Mapping[K, float]) -> dict[K, str]:
    """Langkah 7: urut th_value menurun (seri: kunci); porsi kumulatif SEBELUM item itu < 0,80 -> A, < 0,95 -> B,
    sisanya C (item dominan tetap A). Total <= 0 -> semua C."""
    total = sum(value for value in values.values() if value > 0)
    out: dict[K, str] = {}
    cumulative = 0.0
    for key in sorted(values, key=lambda k: (-values[k], str(k))):
        if total <= 0:
            out[key] = "C"
            continue
        share = cumulative / total
        out[key] = "A" if share < ABC_A - EPS else "B" if share < ABC_B - EPS else "C"
        cumulative += max(values[key], 0.0)
    return out


def weekly_stats(weekly: Sequence[float]) -> tuple[float, float, float | None]:
    """(rata2, σ populasi, CV) qty mingguan; CV None bila rata2 <= 0."""
    if not weekly:
        return 0.0, 0.0, None
    mean = sum(weekly) / len(weekly)
    std = float(statistics.pstdev(weekly))
    return mean, std, (std / mean if mean > 0 else None)


def xyz_class(cv: float | None) -> str:
    if cv is None:
        return "Z"
    if cv < XYZ_X:
        return "X"
    if cv < XYZ_Y:
        return "Y"
    return "Z"


def weighted_median(pairs: Iterable[tuple[float, int]]) -> float | None:
    """Median nilai dengan frekuensi (nilai, n); jumlah genap -> rata2 dua nilai tengah."""
    items = sorted((float(value), int(n)) for value, n in pairs if int(n) > 0)
    total = sum(n for _value, n in items)
    if total == 0:
        return None

    def nth(k: int) -> float:
        seen = 0
        for value, n in items:
            seen += n
            if k < seen:
                return value
        return items[-1][0]

    if total % 2:
        return nth(total // 2)
    return (nth(total // 2 - 1) + nth(total // 2)) / 2


def lead_time(pairs: Iterable[tuple[float, int]]) -> tuple[float, str]:
    """Langkah 8: median selisih hari PO; kosong / <= 0 -> (3, 'default')."""
    median = weighted_median(pairs)
    if median is None or median <= 0:
        return DEFAULT_LEAD_DAYS, "default"
    return median, "po_median"


def safety_stock(std_weekly: float, lead_days: float) -> float:
    return SERVICE_Z * (std_weekly / math.sqrt(7)) * math.sqrt(lead_days)


def reorder_point(avg_daily: float, lead_days: float, ss: float) -> float:
    return avg_daily * lead_days + ss


def dow_avg(series: Mapping[date, float], win: Windows) -> list[float]:
    """7 nilai Senin..Minggu: total qty hari itu di jendela statistik / jumlah minggu."""
    sums = [0.0] * 7
    for day, qty in series.items():
        if win.in_stats(day):
            sums[day.weekday()] += qty
    return [value / win.weeks for value in sums]


def stock_branches(ck: Iterable[int], deliveries: Iterable[DeliveryRow], win: Windows) -> set[int]:
    """Cabang yang stoknya dibaca: CK + asal kiriman masuk (bukan-CK, non-FIN) di jendela statistik."""
    ck_set = set(ck)
    out = set(ck_set)
    for row in deliveries:
        if row.dest in ck_set and row.origin not in ck_set and not row.is_fin and win.in_stats(row.day):
            out.add(row.origin)
    return out


def pick_company(rows: Iterable[Sequence[Any]]) -> str:
    """PT brand dari cabang aktif dim_esb_branch; '' bila tidak ada. Brand multi-PT DITOLAK (pola SEC-MB-01)."""
    codes = sorted({str(code) for code, _count in rows if str(code)})
    if len(codes) > 1:
        raise MaterialError("multi_company")
    return codes[0] if codes else ""


def is_due(now: datetime, hour_wib: int, last_ok: datetime | None, attempted: date | None) -> bool:
    """Jadwal harian §35.2: jam WIB >= hour_wib, refresh ok terakhir > 20 jam (atau belum pernah), dan belum dicoba pada
    hari WIB ini (gagal tidak diulang setiap siklus; berikutnya besok atau CLI manual)."""
    local = wib_now(now)
    if local.hour < hour_wib or attempted == local.date():
        return False
    return last_ok is None or now - last_ok > REFRESH_MIN_AGE


# ------------------------------------------------------------------------------------------------ hitung
@dataclass(frozen=True)
class _Context:
    brand: str
    company: str
    ck: frozenset[int]
    win: Windows
    version: datetime
    ratios: Mapping[str, tuple[int, float]]
    assembly: Mapping[str, int]
    by_bom: Mapping[int, Sequence[BomLine]]
    names: Mapping[str, str]
    waste: Mapping[tuple[int, str, str], tuple[float, float]]
    leads: Mapping[str, Sequence[tuple[float, int]]]
    stock: Mapping[tuple[int, str, str], tuple[float, date]]
    # Produk ber-BOM per batch (uom BATCH di cabang CK mana pun) dan produk yang dikirim keluar CK dalam GR/ML:
    # keputusan langkah 3 per PRODUK, bukan per baris (production_result mencatat "EA" untuk qty massa).
    batch_products: frozenset[str]
    ships_mass: frozenset[str]


def _issue(ctx: _Context, branch: int, kind: str, code: str, name: str, **values: Any) -> list[Any]:
    return [
        ctx.brand,
        ctx.company,
        branch,
        kind,
        code,
        name,
        values.get("day"),
        values.get("qty"),
        values.get("ref_qty"),
        values.get("value"),
        ctx.version,
    ]


def compute(
    brand: str,
    company: str,
    ck: Iterable[int],
    win: Windows,
    production: Iterable[ProdRow],
    deliveries: Sequence[DeliveryRow],
    headers: Sequence[BomHeader],
    lines: Sequence[BomLine],
    ratios: Iterable[Sequence[Any]],
    names: Mapping[str, str],
    waste: Iterable[WasteRow],
    leads: Iterable[Sequence[Any]],
    stock: Iterable[StockRow],
    version: datetime,
) -> MaterialResult:
    """Langkah 1-9 per cabang CK -> baris keempat tabel (urutan kolom = *_COLUMNS)."""
    by_bom: dict[int, list[BomLine]] = defaultdict(list)
    all_names: dict[str, str] = {}
    for line in lines:
        by_bom[line.bom_id].append(line)
        if line.product_name:
            all_names.setdefault(line.product_code, line.product_name)
    for header in headers:
        if header.product_code and header.product_name:
            all_names.setdefault(header.product_code, header.product_name)
    all_names.update({code: name for code, name in names.items() if name})
    waste_idx: dict[tuple[int, str, str], tuple[float, float]] = {}
    for row in waste:
        key = (row.branch_id, row.product_code, row.uom)
        qty, value = waste_idx.get(key, (0.0, 0.0))
        waste_idx[key] = (qty + row.qty, value + row.value)
    lead_idx: dict[str, list[tuple[float, int]]] = defaultdict(list)
    for code, days, n in leads:
        lead_idx[str(code)].append((float(days), int(n)))
    stock_idx: dict[tuple[int, str, str], tuple[float, date]] = {}
    for row in stock:
        key = (row.branch_id, row.product_code, row.uom)
        qty, day = stock_idx.get(key, (0.0, row.day))
        stock_idx[key] = (qty + row.qty, max(day, row.day))
    production = list(production)
    ck_set = frozenset(int(b) for b in ck)
    batch_products = frozenset(r.product_code for r in production if r.uom == BATCH_UOM)
    ships_mass = frozenset(
        d.product_code
        for d in deliveries
        if d.origin in ck_set and d.dest != d.origin and d.uom in MASS_UOMS and d.qty > 0
    )
    ctx = _Context(
        brand=brand,
        company=company,
        ck=frozenset(int(b) for b in ck),
        win=win,
        version=version,
        ratios=ratio_index(ratios),
        assembly=assembly_index(headers),
        by_bom=by_bom,
        names=all_names,
        waste=waste_idx,
        leads=lead_idx,
        stock=stock_idx,
        batch_products=batch_products,
        ships_mass=ships_mass,
    )
    result = MaterialResult([], [], [], [])
    for branch in sorted(ctx.ck):
        _compute_branch(ctx, branch, [r for r in production if r.branch_id == branch], deliveries, result)
    return result


def _compute_branch(
    ctx: _Context, branch: int, production: Sequence[ProdRow], deliveries: Sequence[DeliveryRow], out: MaterialResult
) -> None:
    win = ctx.win
    series: dict[tuple[str, str], dict[date, float]] = defaultdict(lambda: defaultdict(float))
    for row in production:
        series[(row.product_code, row.uom)][row.day] += row.qty
    if not series:
        return
    intermediates = {code for code, _uom_ in series}
    outgoing = [d for d in deliveries if d.origin == branch and d.dest != branch]
    incoming = [d for d in deliveries if d.dest == branch and d.origin not in ctx.ck and not d.is_fin]

    def name(code: str) -> str:
        return ctx.names.get(code) or code

    # Langkah 2-5: faktor, outlier, explosion satu level.
    factors: dict[tuple[str, str], Factor] = {}
    outliers: dict[tuple[str, str], frozenset[date]] = {}
    mat_qty: dict[tuple[str, str], dict[date, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    mat_users: dict[tuple[str, str], dict[date, set[str]]] = defaultdict(lambda: defaultdict(set))
    internal: dict[tuple[str, str], dict[date, float]] = defaultdict(lambda: defaultdict(float))
    for key in sorted(series):
        code, uom = key
        recipe = resolve_recipe(code, ctx.ratios, ctx.assembly)
        lines = ctx.by_bom.get(recipe.bom_id, []) if recipe.bom_id is not None else []
        prod_uom = BATCH_UOM if code in ctx.batch_products else uom
        factor = explode_factor(prod_uom, recipe, lines, code in ctx.ships_mass)
        factors[key] = factor
        median, out_days = production_outliers(series[key], win.day_start, win.end)
        outliers[key] = out_days
        for day in sorted(out_days):
            out.issue.append(
                _issue(ctx, branch, "prod_outlier", code, name(code), day=day, qty=series[key][day], ref_qty=median)
            )
        kept = sum(qty for day, qty in series[key].items() if day not in out_days)
        if factor.src == SRC_ASSUMED:
            out.issue.append(_issue(ctx, branch, "ratio_assumed", code, name(code), qty=kept, ref_qty=1.0))
        elif factor.src == SRC_BATCH_SCALED:
            out.issue.append(_issue(ctx, branch, "bom_scaled", code, name(code), qty=kept, ref_qty=factor.mass))
        elif factor.src in EXCLUDED_SOURCES:
            out.issue.append(_issue(ctx, branch, "bom_excluded", code, name(code), qty=kept))
        if factor.value is None:
            continue
        for day, qty in series[key].items():
            if day in out_days or qty == 0:
                continue
            for line in lines:
                th = qty * factor.value * line.qty
                mkey = (line.product_code, line.uom)
                if line.product_code in intermediates:
                    internal[mkey][day] += th
                else:
                    acc = mat_qty[mkey][day]
                    acc[0] += th
                    acc[1] += th * line.last_hpp
                    mat_users[mkey][day].add(code)

    # Langkah 6: kiriman masuk per (kode, satuan) per hari; asal per kode (jendela statistik) untuk stok.
    incoming_by: dict[tuple[str, str], dict[date, float]] = defaultdict(lambda: defaultdict(float))
    origins: dict[str, set[int]] = defaultdict(set)
    for row in incoming:
        incoming_by[(row.product_code, row.uom)][row.day] += row.qty
        if win.in_stats(row.day):
            origins[row.product_code].add(row.origin)

    for mkey in sorted(mat_qty):
        code, uom = mkey
        per_day = mat_qty[mkey]
        received = incoming_by.get(mkey, {})
        for day in sorted({d for d in per_day if win.in_daily(d)} | {d for d in received if win.in_daily(d)}):
            qty, value = per_day.get(day, [0.0, 0.0])
            delivered = received.get(day, 0.0)
            if qty == 0 and delivered == 0:
                continue
            n_users = len(mat_users[mkey].get(day, ()))
            out.daily.append(
                [ctx.brand, ctx.company, branch, day, code, name(code), uom, qty, value, delivered,
                 min(n_users, MAX_UINT16), ctx.version]
            )  # fmt: skip

    # Langkah 6-8: per bahan beli dengan kebutuhan > 0 di jendela statistik.
    stats_values: dict[tuple[str, str], float] = {}
    stats_qty: dict[tuple[str, str], float] = {}
    for mkey, per_day in mat_qty.items():
        qty = sum(acc[0] for day, acc in per_day.items() if win.in_stats(day))
        if qty > 0:
            stats_qty[mkey] = qty
            stats_values[mkey] = sum(acc[1] for day, acc in per_day.items() if win.in_stats(day))
    abc = abc_classes(stats_values)
    for mkey in sorted(stats_qty):
        code, uom = mkey
        th_qty, th_value = stats_qty[mkey], stats_values[mkey]
        weekly = [0.0] * win.weeks
        users: set[str] = set()
        for day, acc in mat_qty[mkey].items():
            if win.in_stats(day):
                weekly[(day - win.period_start).days // 7] += acc[0]
                users |= mat_users[mkey].get(day, set())
        _mean, std, cv = weekly_stats(weekly)
        avg_daily = th_qty / win.stats_days
        same = sum(q for day, q in incoming_by.get(mkey, {}).items() if win.in_stats(day))
        others: dict[str, float] = defaultdict(float)
        for (other_code, other_uom), per_day_in in incoming_by.items():
            if other_code == code and other_uom != uom:
                others[other_uom] += sum(q for day, q in per_day_in.items() if win.in_stats(day))
        other_uom, other_qty = max(sorted(others.items()), key=lambda item: item[1], default=("", 0.0))
        status, ratio, implied = delivery_status(th_qty, same, other_qty)
        if same > 0:
            delivered_qty, delivered_uom = same, uom
        elif other_qty > 0:
            delivered_qty, delivered_uom = other_qty, other_uom
        else:
            delivered_qty, delivered_uom = 0.0, ""
        waste_qty, waste_value = ctx.waste.get((branch, code, uom), (0.0, 0.0))
        lead, lead_src = lead_time(ctx.leads.get(code, ()))
        ss = safety_stock(std, lead)
        rop = reorder_point(avg_daily, lead, ss)
        stock_qty: float | None = None
        stock_date: date | None = None
        for source in sorted({branch} | origins.get(code, set())):
            hit = ctx.stock.get((source, code, uom))
            if hit is not None:
                stock_qty = (stock_qty or 0.0) + hit[0]
                stock_date = hit[1] if stock_date is None else max(stock_date, hit[1])
        cover = stock_qty / avg_daily if stock_qty is not None and avg_daily > 0 else None
        out.item.append(
            [
                ctx.brand,
                ctx.company,
                branch,
                win.period_start,
                win.period_end,
                code,
                name(code),
                uom,
                min(len(users), MAX_UINT16),
                th_qty,
                th_value,
                avg_daily,
                cv,
                abc[mkey],
                xyz_class(cv),
                delivered_qty,
                delivered_uom,
                ratio,
                implied,
                status,
                waste_qty,
                waste_value,
                lead,
                lead_src,
                ss,
                rop,
                stock_qty,
                stock_date,
                cover,
                ctx.version,
            ]
        )
        kind = STATUS_ISSUE.get(status)
        if kind:
            out.issue.append(
                _issue(ctx, branch, kind, code, name(code), qty=th_qty, ref_qty=delivered_qty, value=th_value)
            )

    # Langkah 9: produk CK (satuan produksi dominan di jendela statistik).
    stats_series = {
        key: {d: q for d, q in per_day.items() if win.in_stats(d) and d not in outliers[key]}
        for key, per_day in series.items()
    }
    for code in sorted(intermediates):
        # Satuan dominan: hari produksi terbanyak, lalu qty terbesar, lalu nama satuan (deterministik).
        uom = max(
            (u for (c, u) in series if c == code),
            key=lambda u, c=code: (sum(1 for q in stats_series[(c, u)].values() if q > 0),
                                   sum(stats_series[(c, u)].values()), u),
        )  # fmt: skip
        kept = stats_series[(code, uom)]
        produced = sum(kept.values())
        if produced <= 0:
            continue
        factor = factors[(code, uom)]
        scaled = factor.src == SRC_BATCH_SCALED

        def compatible(other: str, uom: str = uom, scaled: bool = scaled) -> bool:
            """Satuan sama; produk BATCH berskala massa = qty massa -> kiriman/pemakaian GR/ML ikut."""
            return other == uom or (scaled and other in MASS_UOMS)

        positive = [q for q in kept.values() if q > 0]
        prod_days = len(positive)
        avg = produced / prod_days if prod_days else 0.0
        cv_day = float(statistics.pstdev(positive)) / avg if prod_days >= 2 and avg > 0 else None
        sent = [d for d in outgoing if d.product_code == code and win.in_stats(d.day) and compatible(d.uom)]
        delivered_out = sum(d.qty for d in sent)
        outlets = len({d.dest for d in sent if d.qty > 0})
        internal_use = sum(
            qty
            for (c, line_uom), per_day in internal.items()
            if c == code and compatible(line_uom)
            for day, qty in per_day.items()
            if win.in_stats(day)
        )
        out_ratio = (delivered_out + internal_use) / produced
        waste_qty = sum(v[0] for (b, c, u), v in ctx.waste.items() if b == branch and c == code and compatible(u))
        waste_value = sum(v[1] for (b, c, u), v in ctx.waste.items() if b == branch and c == code and compatible(u))
        out.product.append(
            [
                ctx.brand,
                ctx.company,
                branch,
                win.period_start,
                win.period_end,
                code,
                name(code),
                uom,
                factor.src,
                produced,
                min(prod_days, MAX_UINT16),
                avg,
                cv_day,
                delivered_out,
                min(outlets, MAX_UINT16),
                internal_use,
                out_ratio,
                waste_qty,
                waste_value,
                dow_avg(kept, win),
                ctx.version,
            ]
        )
        if out_ratio < IMBALANCE_LOW or out_ratio > IMBALANCE_HIGH:
            out.issue.append(
                _issue(ctx, branch, "prod_imbalance", code, name(code), qty=produced,
                       ref_qty=delivered_out + internal_use)
            )  # fmt: skip


# ------------------------------------------------------------------------------------------------ eksekusi (I/O)
class MaterialStore(RefreshStore, Protocol):
    def insert(self, table: str, columns: Sequence[str], rows: list[list[Any]]) -> None: ...


class MaterialError(RuntimeError):
    """Prasyarat data tidak terpenuhi; pesan = label tetap (aman dicatat): no_ck | no_company | multi_company |
    no_production | no_bom | no_material."""


def last_ok(store: RefreshStore, brand: str) -> datetime | None:
    """Waktu selesai refresh `ok` terakhir brand ini (aggregate_refresh), None bila belum pernah."""
    count, finished = store.query_rows(render(LAST_OK_SQL, store), {"name": refresh_name(brand)})[0]
    if not int(count):
        return None
    return finished if finished.tzinfo else finished.replace(tzinfo=UTC)


def refresh_brand(
    store: MaterialStore,
    brand: str,
    settings: MaterialSettings,
    today: date,
    lock: RefreshLock,
    clock: Callable[[], datetime] = version_now,
) -> RefreshResult:
    """Baca sumber, hitung, INSERT versi baru (pemanggil memegang kunci). Melempar MaterialError / LockLost / galat
    ClickHouse; tidak ada tulisan sebelum semua data terbaca dan dihitung."""
    started = clock()
    ck = sorted(settings.ck_branches.get(brand, frozenset()))
    if not ck:
        raise MaterialError("no_ck")
    win = material_windows(today, settings.days, settings.weeks)
    params: dict[str, Any] = {"brand": brand}

    def rows(template: str, values: dict[str, Any]) -> list[Sequence[Any]]:
        return store.query_rows(render(template, store), values)

    company = pick_company(rows(COMPANY_SQL, params))
    if not company:
        raise MaterialError("no_company")
    window = {"brand": brand, "ck": ck, "start": win.load_start, "end": win.end}
    production = parse_production(rows(PRODUCTION_SQL, window))
    if not production:
        raise MaterialError("no_production")
    headers = parse_headers(rows(BOM_SQL, params))
    lines = parse_lines(rows(BOM_LINE_SQL, params))
    if not lines:
        raise MaterialError("no_bom")
    ratios = rows(RATIO_SQL, params)
    deliveries = parse_deliveries(rows(DELIVERY_SQL, window))
    names = parse_names(rows(PRODUCT_SQL, params))
    waste = parse_waste(rows(WASTE_SQL, {"brand": brand, "ck": ck, "start": win.period_start, "end": win.period_end}))
    lead_params = {"brand": brand, "start": win.lead_start, "end": win.end, "statuses": list(PURCHASE_STATUSES)}
    leads = rows(LEAD_SQL, lead_params)
    branches = sorted(stock_branches(ck, deliveries, win))
    stock = parse_stock(rows(STOCK_SQL, {"brand": brand, "branches": branches, "stock_end": today}))
    result = compute(
        brand, company, ck, win, production, deliveries, headers, lines, ratios, names, waste, leads, stock, started
    )
    if not result.item:
        raise MaterialError("no_material")
    lock.ensure()
    # Satu INSERT per tabel; item terakhir = jangkar versi keempat view (init/30).
    for table, columns in MART_TABLES.items():
        store.insert(table, columns, result.table(table))
    return RefreshResult(refresh_name(brand), "ok", started, clock(), result.rows, 0, win.load_start, win.end)


def record(store: RefreshStore, result: RefreshResult) -> None:
    """Log tanpa isi data + baris aggregate_refresh (best effort)."""
    level = logging.INFO if result.status == "ok" else logging.ERROR
    log.log(
        level,
        "material=%s status=%s rows=%d seconds=%.1f%s",
        result.name,
        result.status,
        result.rows,
        (result.finished_at - result.started_at).total_seconds(),
        f" error={result.error}" if result.error else "",
    )
    try:
        store.insert_control(REFRESH_TABLE, REFRESH_COLUMNS, [result.row()])
    except Exception as exc:  # catatan kesegaran best effort; mart sudah tertulis
        log.error("material=%s aggregate_refresh tidak tersimpan error=%s", result.name, error_label(exc))


def refresh_material(
    store: MaterialStore,
    brand: str,
    settings: MaterialSettings,
    today: date,
    lock: RefreshLock | None = None,
    clock: Callable[[], datetime] = version_now,
) -> RefreshResult:
    """Satu brand di bawah kunci agregat. Tidak pernah melempar: busy / error dicatat (aggregate_refresh + log)."""
    name = refresh_name(brand)
    lock = lock or RefreshLock(store)
    started = clock()
    try:
        if lock.acquire():
            result = refresh_brand(store, brand, settings, today, lock, clock)
        else:
            result = RefreshResult(name, "busy", started, clock(), error=BUSY_ERROR)
    except MaterialError as exc:
        result = RefreshResult(name, "error", started, clock(), error=str(exc))
    except LockLost:
        result = RefreshResult(name, "error", started, clock(), error="lock_lost")
    except Exception as exc:  # galat ClickHouse: kelas + kode saja (pesan bisa memuat potongan query/nilai)
        result = RefreshResult(name, "error", started, clock(), error=error_label(exc))
    finally:
        lock.release()
    record(store, result)
    return result
