"""G71 "Bahan & produksi CK" (docs/04 §35): algoritme §35.2 dengan data SINTETIS (kode `RM-*` / `WIP-*`, tanpa nama
produk/supplier/angka klien), refresh lewat ClickHouse palsu (versi-insert, kunci, parameter), jadwal harian, CLI,
konfigurasi, serta DDL / grant / row policy (statis, tanpa ClickHouse)."""

import math
import re
import threading
import uuid
from collections.abc import Sequence
from dataclasses import astuple
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import efn_esb.__main__ as cli
from efn_esb import aggregates, material
from efn_esb.aggregates import REFRESH_COLUMNS, REFRESH_TABLE, RefreshLock
from efn_esb.config import MaterialSettings
from efn_esb.material import (
    DAILY_COLUMNS,
    ISSUE_COLUMNS,
    ITEM_COLUMNS,
    MART_TABLES,
    PRODUCT_COLUMNS,
    TEMPLATES,
    BomHeader,
    DeliveryRow,
    MaterialError,
    ProdRow,
    Recipe,
    StockRow,
    WasteRow,
    abc_classes,
    assembly_index,
    classify_ratio,
    compute,
    delivery_status,
    dow_avg,
    explode_factor,
    is_due,
    lead_time,
    material_windows,
    parse_lines,
    pick_company,
    production_outliers,
    ratio_index,
    refresh_material,
    reorder_point,
    resolve_recipe,
    safety_stock,
    stock_branches,
    weekly_stats,
    weighted_median,
    xyz_class,
)
from efn_esb.runner import MaterialSchedule

ROOT = Path(__file__).resolve().parents[3]
CH = ROOT / "infra" / "clickhouse"
DDL = (CH / "init" / "30-g71-esb-material.sql").read_text(encoding="utf-8")
ESB_ACCESS = (CH / "access" / "esb-access.sql").read_text(encoding="utf-8")
INSIGHT_ACCESS = (CH / "access" / "insight-access.sql").read_text(encoding="utf-8")
POLICY_SH = (CH / "access" / "insight-esb-policy.sh").read_text(encoding="utf-8")
INIT_SH = (CH / "clickhouse-init.sh").read_text(encoding="utf-8")
SOURCE = (ROOT / "services" / "esb-extract" / "efn_esb" / "material.py").read_text(encoding="utf-8")


def oct_(day: int) -> date:
    return date(2026, 10, day)


TODAY = date(2026, 11, 3)  # Selasa -> kemarin Senin 2 Nov; minggu penuh terakhir = 26 Okt..1 Nov
NOV1, NOV2 = date(2026, 11, 1), date(2026, 11, 2)
WIN = material_windows(TODAY, 28, 4)  # harian 6 Okt..2 Nov; statistik 5 Okt..1 Nov (4 minggu)
V = datetime(2026, 11, 2, 21, 30, tzinfo=UTC)
NOW = datetime(2026, 11, 2, 21, 30, tzinfo=UTC)  # Selasa 3 Nov 04:30 WIB
RUN = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
OTHER = uuid.UUID("00000000-0000-4000-8000-0000000000bb")
SETTINGS = MaterialSettings(brands=("pb",), days=28, weeks=4, ck_branches={"pb": frozenset({4, 38})})

# CK 4 + CK 38 (tanpa produksi); 90 = gudang bukan-CK; 10/11 = outlet; 77 = cabang lain.
PRODUCTION = [
    *(ProdRow(4, oct_(d), "WIP-1", "EA", 20.0) for d in (5, 12, 19, 26)),  # bom_ratio, rasio 2
    *(ProdRow(4, oct_(d), "WIP-2", "EA", 40.0) for d in (5, 12, 19, 26)),  # Assembly, rasio diasumsikan 1
    *(ProdRow(4, oct_(d), "WIP-3", "BATCH", 5000.0) for d in range(6, 11)),  # BATCH, dikirim GR -> skala massa
    ProdRow(4, oct_(13), "WIP-3", "BATCH", 100000.0),  # 20x median -> outlier
    ProdRow(4, oct_(7), "WIP-4", "BATCH", 3.0),  # BATCH, dikirim EA -> dikeluarkan
    ProdRow(4, oct_(8), "WIP-5", "EA", 7.0),  # tanpa BOM
    ProdRow(10, oct_(8), "WIP-1", "EA", 999.0),  # bukan cabang CK -> diabaikan
]
HEADERS = [
    BomHeader(100, "Production", "WIP-1", "Produk Satu", True),
    BomHeader(200, "Assembly", "WIP-2", "Produk Dua", True),
    BomHeader(201, "Assembly", "WIP-2", "Produk Dua Lama", False),  # nonaktif
    BomHeader(202, "Production", "WIP-2", "Produk Dua", True),  # bukan Assembly
    BomHeader(150, "ASSEMBLY", "WIP-2", "", True),  # Assembly lebih lama
    BomHeader(300, "Production", "WIP-3", "", True),
    BomHeader(400, "Production", "WIP-4", "", True),
]
LINE_ROWS = [
    (100, "RM-1", "Bahan Satu", 4.0, 1.0, "GR", 10.0),
    (100, "WIP-2", "Produk Dua", 1.0, 1.0, "EA", 50.0),  # bahan antara
    (200, "RM-2", "Bahan Dua", 0.5, 1.0, "KG", 4000.0),
    (201, "RM-9", "Bahan Lama", 1.0, 1.0, "KG", 1.0),
    (202, "RM-9", "Bahan Lama", 1.0, 1.0, "KG", 1.0),
    (300, "RM-1", "Bahan Satu", 600.0, 1.0, "GR", 10.0),
    (300, "RM-3", "Bahan Tiga", 400.0, 1.0, "ML", 5.0),
    (300, "RM-4", "Bahan Empat", 2.0, 1.0, "EA", 100.0),
    (400, "RM-1", "Bahan Satu", 10.0, 1.0, "GR", 10.0),
]
LINES = parse_lines(LINE_ROWS)
RATIOS = [("WIP-1", 100, 2.0), ("WIP-3", 300, 1.0), ("WIP-4", 400, 1.0)]
DELIVERIES = [
    DeliveryRow(oct_(6), 90, 4, "RM-1", "GR", False, 15000.0),
    DeliveryRow(oct_(12), 90, 4, "RM-1", "GR", False, 160.0),
    DeliveryRow(NOV2, 90, 4, "RM-1", "GR", False, 500.0),  # jendela harian saja
    DeliveryRow(oct_(14), 90, 4, "RM-1", "GR", True, 99999.0),  # is_fin = 1 -> bukan kiriman bahan
    DeliveryRow(oct_(5), 90, 4, "RM-2", "BOX", False, 4.0),  # satuan beda -> uom_mismatch
    DeliveryRow(oct_(7), 90, 4, "RM-3", "ML", False, 200000.0),  # rasio 20 -> outlier
    DeliveryRow(oct_(7), 38, 4, "RM-4", "EA", False, 50.0),  # antar-CK -> bukan kiriman masuk
    DeliveryRow(oct_(6), 4, 10, "WIP-2", "EA", False, 60.0),
    DeliveryRow(oct_(13), 4, 11, "WIP-2", "EA", False, 60.0),
    DeliveryRow(oct_(9), 4, 10, "WIP-3", "GR", False, 25000.0),
    DeliveryRow(oct_(8), 4, 11, "WIP-4", "EA", False, 3.0),
    DeliveryRow(oct_(20), 4, 10, "WIP-1", "EA", False, 80.0),
]
WASTE = [
    WasteRow(4, "RM-1", "GR", 100.0, 1000.0),
    WasteRow(4, "WIP-2", "EA", 4.0, 200.0),
    WasteRow(4, "RM-2", "BOX", 1.0, 50.0),  # satuan beda dari BOM -> tidak dihitung
]
LEADS = [("RM-1", 2, 3), ("RM-1", 4, 1)]
STOCK = [
    StockRow(4, "RM-1", "GR", 1000.0, NOV1),
    StockRow(90, "RM-1", "GR", 2000.0, NOV1),
    StockRow(77, "RM-1", "GR", 99999.0, NOV1),  # bukan CK / asal kiriman -> diabaikan
    StockRow(90, "RM-2", "BOX", 5.0, NOV1),  # satuan beda -> stok NULL
    StockRow(4, "RM-3", "ML", 500.0, NOV1),
]
NAMES = {"RM-1": "Bahan Satu", "WIP-1": "Produk Satu"}


def run_compute() -> material.MaterialResult:
    return compute(
        "pb", "PB", [4, 38], WIN, PRODUCTION, DELIVERIES, HEADERS, LINES, RATIOS, NAMES, WASTE, LEADS, STOCK, V
    )


def as_dicts(rows: list[list[Any]], columns: Sequence[str]) -> list[dict[str, Any]]:
    assert all(len(row) == len(columns) for row in rows)
    return [dict(zip(columns, row, strict=True)) for row in rows]


# ------------------------------------------------------------------------------------------------ logika murni
def test_windows_full_weeks_and_daily_until_yesterday() -> None:
    assert (WIN.day_start, WIN.end) == (oct_(6), NOV2)
    assert (WIN.period_start, WIN.period_end) == (oct_(5), NOV1)
    assert WIN.period_start.weekday() == 0 and WIN.period_end.weekday() == 6
    assert WIN.load_start == oct_(5) and WIN.stats_days == 28
    assert WIN.lead_start == NOV2 - timedelta(days=181)
    # Hari ini Senin: kemarin Minggu = akhir minggu penuh terakhir.
    monday = material_windows(NOV2, 182, 12)
    assert monday.period_end == NOV1 and monday.end == NOV1
    assert monday.period_start == NOV1 - timedelta(days=83) and monday.day_start == NOV1 - timedelta(days=181)
    with pytest.raises(ValueError):
        material_windows(TODAY, 0, 4)


def test_recipe_bom_ratio_first_then_latest_active_assembly_assumed_1() -> None:
    ratios = ratio_index([*RATIOS, ("WIP-1", 90, 9.0), ("", 1, 1.0)])  # kode ganda -> bom_id terbesar
    assert ratios["WIP-1"] == (100, 2.0) and "" not in ratios
    assembly = assembly_index([*HEADERS, BomHeader(500, "Assembly", "WIP-1", "", True)])
    assert assembly == {"WIP-2": 200, "WIP-1": 500}  # 201 nonaktif, 202 bukan Assembly, 150 lebih lama
    assert resolve_recipe("WIP-1", ratios, assembly) == Recipe(100, 2.0, "bom_ratio")  # bom_ratio menang
    assert resolve_recipe("WIP-2", ratios, assembly) == Recipe(200, 1.0, "assumed_1")
    assert resolve_recipe("WIP-9", ratios, assembly) == Recipe(None, 0.0, "no_bom")


def test_parse_lines_applies_convertion_qty_when_positive() -> None:
    lines = parse_lines([(1, "RM-1", " Bahan  Satu ", 2.0, 3.0, "gr ", 10.0), (1, "RM-2", "", 2.0, 0, "KG", None)])
    assert [(line.qty, line.uom, line.product_name, line.last_hpp) for line in lines] == [
        (6.0, "GR", "Bahan Satu", 10.0),
        (2.0, "KG", "", 0.0),  # convertion_qty 0 -> qty apa adanya
    ]


def test_batch_normalization_by_mass_or_excluded() -> None:
    batch = [line for line in LINES if line.bom_id == 300]  # GR 600 + ML 400 = massa 1000; EA tidak ikut
    recipe = Recipe(300, 1.0, "bom_ratio")
    scaled = explode_factor("BATCH", recipe, batch, ships_mass=True)
    assert scaled == material.Factor(0.001, "batch_scaled_by_mass", 1000.0)
    assert explode_factor("BATCH", recipe, batch, ships_mass=False).value is None
    assert explode_factor("BATCH", recipe, batch, ships_mass=False).src == "excluded_batch_unknown"
    no_mass = [line for line in LINES if line.bom_id == 100 and line.uom == "EA"]
    assert explode_factor("BATCH", recipe, no_mass, ships_mass=True).src == "excluded_batch_unknown"
    # Selain BATCH: 1 / ratio; ratio <= 0 / tanpa BOM / BOM tanpa baris -> tidak di-explode.
    ea = [line for line in LINES if line.bom_id == 100]
    assert explode_factor("EA", Recipe(100, 2.0, "bom_ratio"), ea, False) == material.Factor(0.5, "bom_ratio")
    assert explode_factor("EA", Recipe(100, 1.0, "assumed_1"), ea, False) == material.Factor(1.0, "assumed_1")
    assert explode_factor("EA", Recipe(100, 0.0, "bom_ratio"), ea, False).src == "bad_ratio"
    assert explode_factor("EA", Recipe(None, 0.0, "no_bom"), ea, False).src == "no_bom"
    assert explode_factor("EA", Recipe(100, 2.0, "bom_ratio"), [], False).src == "no_bom"


def test_production_outlier_rule() -> None:
    series = {oct_(d): q for d, q in zip(range(6, 12), (10.0, 12.0, 8.0, 10.0, 10.0, 500.0), strict=True)}
    median, days = production_outliers(series, oct_(6), NOV2)
    assert median == 10.0 and days == {oct_(11)}
    series[oct_(12)] = 100.0  # tepat 10x median -> bukan outlier (aturan "> 10x")
    series[oct_(1)] = 1000.0  # di luar jendela harian: tidak ikut median, tetap dinilai
    median, days = production_outliers(series, oct_(6), NOV2)
    assert median == 10.0 and days == {oct_(11), oct_(1)}
    # < 5 hari produksi di jendela harian -> tanpa pemeriksaan outlier.
    few = {oct_(6): 10.0, oct_(7): 500.0, oct_(8): 10.0, oct_(9): 10.0, oct_(10): 0.0}
    assert production_outliers(few, oct_(6), NOV2) == (None, frozenset())


@pytest.mark.parametrize(
    ("ratio", "status"),
    [
        (0.49, "much_lower"),
        (0.5, "lower"),
        (0.79, "lower"),
        (0.8, "ok"),
        (1.25, "ok"),
        (1.26, "higher"),
        (2.0, "higher"),
        (2.01, "much_higher"),
        (10.0, "much_higher"),
        (10.01, "outlier"),
    ],
)
def test_ratio_status_boundaries(ratio: float, status: str) -> None:
    assert classify_ratio(ratio) == status


def test_delivery_status_none_and_uom_mismatch() -> None:
    assert delivery_status(100.0, 0.0, 0.0) == ("none", None, None)
    assert delivery_status(100.0, 0.0, 5.0) == ("uom_mismatch", None, 20.0)
    status, ratio, implied = delivery_status(100.0, 90.0, 50.0)  # satuan sama diutamakan
    assert (status, implied) == ("ok", None) and ratio == pytest.approx(0.9)
    assert delivery_status(10.0, 200.0, 0.0)[0] == "outlier"


def test_abc_cumulative_boundaries() -> None:
    # Porsi kumulatif SEBELUM item (§35.2 langkah 7): item yang melewati batas 80 % tetap A.
    assert abc_classes({"a": 70.0, "b": 15.0, "c": 10.0, "d": 5.0}) == {"a": "A", "b": "A", "c": "B", "d": "C"}
    assert abc_classes({"a": 80.0, "b": 15.0, "c": 5.0}) == {"a": "A", "b": "B", "c": "C"}  # tepat 80 % / 95 %
    # Satu bahan dominan (> 95 %) tetap A.
    assert abc_classes({"a": 96.0, "b": 4.0}) == {"a": "A", "b": "C"}
    assert abc_classes({"a": 0.0, "b": 0.0}) == {"a": "C", "b": "C"}
    assert abc_classes({}) == {}


def test_abc_ties_sorted_by_key() -> None:
    # Seri nilai: urutan kunci menentukan kumulatif (deterministik): sebelum x 0 % A, y 40 % A, z 80 % B.
    assert abc_classes({"y": 40.0, "x": 40.0, "z": 20.0}) == {"x": "A", "y": "A", "z": "B"}
    assert abc_classes({"y": 45.0, "x": 45.0, "z": 10.0}) == {"x": "A", "y": "A", "z": "B"}


def test_xyz_weekly_cv_boundaries() -> None:
    assert xyz_class(weekly_stats([10.0, 10.0, 10.0, 10.0])[2]) == "X"
    assert weekly_stats([7.5, 12.5, 7.5, 12.5])[2] == pytest.approx(0.25)
    assert xyz_class(0.25) == "Y" and xyz_class(0.2499) == "X"
    assert xyz_class(0.5) == "Z" and xyz_class(0.4999) == "Y"
    mean, std, cv = weekly_stats([5.0, 15.0, 5.0, 15.0])
    assert (mean, std, cv) == (10.0, 5.0, 0.5)
    assert weekly_stats([0.0, 0.0]) == (0.0, 0.0, None) and xyz_class(None) == "Z"
    assert weekly_stats([]) == (0.0, 0.0, None)


def test_lead_time_median_and_default() -> None:
    assert weighted_median([(2, 3), (4, 1)]) == 2.0
    assert weighted_median([(1, 1), (5, 1)]) == 3.0
    assert weighted_median([(10, 1), (3, 2)]) == 3.0
    assert weighted_median([(1, 0)]) is None
    assert lead_time([(2, 3), (4, 1)]) == (2.0, "po_median")
    assert lead_time([]) == (3.0, "default")
    assert lead_time([(0, 5)]) == (3.0, "default")
    assert lead_time([(-1, 3), (2, 1)]) == (3.0, "default")  # median negatif (data salah) -> default


def test_safety_stock_and_rop() -> None:
    assert safety_stock(math.sqrt(7), 4.0) == pytest.approx(1.65 * 2)
    assert safety_stock(0.0, 3.0) == 0.0
    assert reorder_point(2.0, 4.0, 3.3) == pytest.approx(11.3)


def test_dow_avg_monday_first_divided_by_weeks() -> None:
    series = {oct_(5): 10.0, oct_(12): 20.0, oct_(7): 7.0, NOV1: 4.0, NOV2: 99.0}  # 2 Nov di luar jendela statistik
    assert dow_avg(series, WIN) == pytest.approx([7.5, 0.0, 1.75, 0.0, 0.0, 0.0, 1.0])


def test_stock_branches_ck_plus_non_ck_origins_in_stats_window() -> None:
    assert stock_branches([4, 38], DELIVERIES, WIN) == {4, 38, 90}
    late = [DeliveryRow(NOV2, 91, 4, "RM-1", "GR", False, 1.0)]  # di luar jendela statistik
    assert stock_branches([4], late, WIN) == {4}


def test_pick_company_single_pt_only() -> None:
    assert pick_company([("PB", 3)]) == "PB"
    assert pick_company([("", 2)]) == "" and pick_company([]) == ""
    with pytest.raises(MaterialError, match="multi_company"):
        pick_company([("BCF", 5), ("BCR", 2)])


def test_daily_schedule_wib() -> None:
    assert is_due(NOW, 4, None, None)
    assert not is_due(NOW - timedelta(minutes=31), 4, None, None)  # 03:59 WIB
    assert not is_due(NOW, 4, NOW - timedelta(hours=19), None)  # ok terakhir < 20 jam
    assert is_due(NOW, 4, NOW - timedelta(hours=21), None)
    assert not is_due(NOW, 4, None, date(2026, 11, 3))  # sudah dicoba hari WIB ini


# --------------------------------------------------------------------------------------------- compute (ujung ke ujung)
def test_compute_daily_rows() -> None:
    result = run_compute()
    daily = as_dicts(result.daily, DAILY_COLUMNS)
    assert {row["branch_id"] for row in daily} == {4}  # CK 38 tanpa produksi; cabang 10 bukan CK
    assert all(row["brand"] == "pb" and row["company_code"] == "PB" and row["_version"] == V for row in daily)
    keyed = {(row["material_code"], row["day"]): row for row in daily}
    assert len(daily) == 22
    assert {code for code, _day in keyed} == {"RM-1", "RM-2", "RM-3", "RM-4"}  # WIP-2 = bahan antara, bukan beli
    assert all(WIN.in_daily(day) for _code, day in keyed)  # 5 Okt (statistik saja) tidak ada di harian
    # RM-1: WIP-3 (5000 x 1/1000 x 600) dan WIP-1 (20 x 1/2 x 4) + kiriman bersatuan sama.
    assert keyed[("RM-1", oct_(6))]["th_qty"] == pytest.approx(3000.0)
    assert keyed[("RM-1", oct_(6))]["delivered_qty"] == 15000.0
    assert keyed[("RM-1", oct_(12))]["th_qty"] == pytest.approx(40.0)
    assert keyed[("RM-1", oct_(12))]["th_value"] == pytest.approx(400.0)
    assert keyed[("RM-1", oct_(12))]["products"] == 1
    assert keyed[("RM-1", NOV2)]["th_qty"] == 0.0 and keyed[("RM-1", NOV2)]["delivered_qty"] == 500.0
    assert ("RM-1", oct_(13)) not in keyed  # hari outlier WIP-3 tidak di-explode
    assert ("RM-1", oct_(14)) not in keyed  # kiriman is_fin = 1 diabaikan
    assert keyed[("RM-2", oct_(12))]["uom"] == "KG" and keyed[("RM-2", oct_(12))]["delivered_qty"] == 0.0
    assert keyed[("RM-4", oct_(7))]["delivered_qty"] == 0.0  # kiriman antar-CK bukan kiriman masuk


def test_compute_material_items_status_abc_xyz_rop_stock() -> None:
    items = {row["material_code"]: row for row in as_dicts(run_compute().item, ITEM_COLUMNS)}
    assert set(items) == {"RM-1", "RM-2", "RM-3", "RM-4"}
    rm1, rm2, rm3, rm4 = items["RM-1"], items["RM-2"], items["RM-3"], items["RM-4"]
    assert (rm1["period_start"], rm1["period_end"]) == (oct_(5), NOV1)
    # RM-1: 4 x 40 (WIP-1) + 5 x 3000 (WIP-3) = 15160 GR; kiriman 15000 + 160 -> rasio 1.
    assert rm1["th_qty"] == pytest.approx(15160.0) and rm1["th_value"] == pytest.approx(151600.0)
    assert rm1["used_in_products"] == 2 and rm1["material_name"] == "Bahan Satu"
    assert (rm1["status"], rm1["delivered_uom"]) == ("ok", "GR") and rm1["ratio"] == pytest.approx(1.0)
    assert rm1["delivered_qty"] == pytest.approx(15160.0) and rm1["implied_per_unit"] is None
    std = math.sqrt(((15040 - 3790) ** 2 + 3 * (40 - 3790) ** 2) / 4)  # mingguan [15040, 40, 40, 40]
    assert rm1["cv_weekly"] == pytest.approx(std / 3790) and rm1["xyz"] == "Z"
    assert rm1["avg_daily"] == pytest.approx(15160 / 28)
    assert (rm1["lead_days"], rm1["lead_src"]) == (2.0, "po_median")
    assert rm1["safety_stock"] == pytest.approx(1.65 * std / math.sqrt(7) * math.sqrt(2))
    assert rm1["rop"] == pytest.approx(15160 / 28 * 2 + rm1["safety_stock"])
    assert (rm1["waste_qty"], rm1["waste_value"]) == (100.0, 1000.0)
    # Stok = CK 4 + asal kiriman 90 (cabang 77 bukan asal kiriman).
    assert (rm1["stock_qty"], rm1["stock_date"]) == (3000.0, NOV1)
    assert rm1["cover_days"] == pytest.approx(3000 / (15160 / 28))
    # RM-2: hanya kiriman BOX -> uom_mismatch, implied = 80 KG / 4 BOX; stok BOX tidak dihitung; LT default 3.
    assert (rm2["status"], rm2["ratio"]) == ("uom_mismatch", None)
    assert (rm2["delivered_qty"], rm2["delivered_uom"]) == (4.0, "BOX")
    assert rm2["implied_per_unit"] == pytest.approx(20.0) and rm2["th_value"] == pytest.approx(320000.0)
    assert (rm2["cv_weekly"], rm2["xyz"], rm2["safety_stock"]) == (0.0, "X", 0.0)
    assert (rm2["lead_days"], rm2["lead_src"]) == (3.0, "default")
    assert rm2["rop"] == pytest.approx(80 / 28 * 3)
    assert (rm2["stock_qty"], rm2["stock_date"], rm2["cover_days"]) == (None, None, None)
    assert (rm2["waste_qty"], rm2["waste_value"]) == (0.0, 0.0)  # waste BOX tidak dicampur dengan KG
    # RM-3: kiriman 200000 ML / 10000 teoretis = 20 -> outlier (tidak ikut total). RM-4: tanpa kiriman.
    assert rm3["status"] == "outlier" and rm3["ratio"] == pytest.approx(20.0) and rm3["stock_qty"] == 500.0
    assert (rm4["status"], rm4["ratio"], rm4["delivered_qty"], rm4["delivered_uom"]) == ("none", None, 0.0, "")
    # ABC (porsi sebelum item): RM-2 0 % A, RM-1 61 % A, RM-3 90 % B, RM-4 > 95 % C.
    assert {code: row["abc"] for code, row in items.items()} == {"RM-1": "A", "RM-2": "A", "RM-3": "B", "RM-4": "C"}


def test_compute_ck_products() -> None:
    products = {row["product_code"]: row for row in as_dicts(run_compute().product, PRODUCT_COLUMNS)}
    assert set(products) == {"WIP-1", "WIP-2", "WIP-3", "WIP-4", "WIP-5"}
    assert {code: row["ratio_src"] for code, row in products.items()} == {
        "WIP-1": "bom_ratio",
        "WIP-2": "assumed_1",
        "WIP-3": "batch_scaled_by_mass",
        "WIP-4": "excluded_batch_unknown",
        "WIP-5": "no_bom",
    }
    wip1, wip2, wip3 = products["WIP-1"], products["WIP-2"], products["WIP-3"]
    assert wip1["product_name"] == "Produk Satu" and wip2["product_name"] == "Produk Dua"
    assert (wip1["produced"], wip1["prod_days"]) == (80.0, 4)
    assert (wip1["avg_per_prod_day"], wip1["cv_per_prod_day"]) == (20.0, 0.0)
    assert (wip1["delivered_out"], wip1["outlets"], wip1["out_ratio"]) == (80.0, 1, 1.0)
    assert wip1["dow_avg"] == pytest.approx([20.0, 0, 0, 0, 0, 0, 0])
    # WIP-2: bahan antara WIP-1 (4 x 20 x 1/2 x 1 = 40) + kiriman 120 ke 2 outlet = produksi 160.
    assert (wip2["produced"], wip2["internal_use"], wip2["delivered_out"], wip2["outlets"]) == (160.0, 40.0, 120.0, 2)
    assert wip2["out_ratio"] == pytest.approx(1.0) and (wip2["waste_qty"], wip2["waste_value"]) == (4.0, 200.0)
    # WIP-3: hari outlier tidak dihitung; kiriman GR kompatibel (skala massa); pola hari Selasa..Sabtu.
    assert (wip3["uom"], wip3["produced"], wip3["prod_days"], wip3["delivered_out"]) == ("BATCH", 25000.0, 5, 25000.0)
    assert wip3["out_ratio"] == pytest.approx(1.0)
    assert wip3["dow_avg"] == pytest.approx([0, 1250, 1250, 1250, 1250, 1250, 0])
    # WIP-4 (BATCH dikirim EA) dan WIP-5 (tanpa BOM, tanpa kiriman): keluaran 0 -> out_ratio 0.
    assert products["WIP-4"]["delivered_out"] == 0.0 and products["WIP-4"]["out_ratio"] == 0.0
    assert products["WIP-5"]["cv_per_prod_day"] is None and products["WIP-5"]["out_ratio"] == 0.0


def test_compute_issues() -> None:
    issues = as_dicts(run_compute().issue, ISSUE_COLUMNS)
    assert {(row["kind"], row["code"]) for row in issues} == {
        ("prod_outlier", "WIP-3"),
        ("bom_scaled", "WIP-3"),
        ("ratio_assumed", "WIP-2"),
        ("bom_excluded", "WIP-4"),
        ("bom_excluded", "WIP-5"),
        ("prod_imbalance", "WIP-4"),
        ("prod_imbalance", "WIP-5"),
        ("mat_uom_mismatch", "RM-2"),
        ("mat_outlier", "RM-3"),
        ("mat_no_delivery", "RM-4"),
    }
    assert len(issues) == 10
    keyed = {(row["kind"], row["code"]): row for row in issues}
    outlier = keyed[("prod_outlier", "WIP-3")]
    assert (outlier["day"], outlier["qty"], outlier["ref_qty"]) == (oct_(13), 100000.0, 5000.0)
    assert (keyed[("bom_scaled", "WIP-3")]["qty"], keyed[("bom_scaled", "WIP-3")]["ref_qty"]) == (25000.0, 1000.0)
    mismatch = keyed[("mat_uom_mismatch", "RM-2")]
    assert (mismatch["day"], mismatch["ref_qty"]) == (None, 4.0) and mismatch["value"] == pytest.approx(320000.0)
    assert all(row["branch_id"] == 4 and row["_version"] == V for row in issues)


def test_batch_decision_is_per_product_across_ck_branches() -> None:
    # production_result di CK lain mencatat "EA" untuk qty massa produk yang di CK 4 ber-BATCH: tetap skala massa
    # (WIP-3, dikirim GR dari CK 4) atau dikeluarkan (WIP-4, dikirim EA); tidak di-explode sebagai rasio 1.
    extra = [ProdRow(38, oct_(d), "WIP-3", "EA", 2000.0) for d in (6, 7)] + [ProdRow(38, oct_(7), "WIP-4", "EA", 9.0)]
    production = [*PRODUCTION, *extra]
    result = compute(
        "pb", "PB", [4, 38], WIN, production, DELIVERIES, HEADERS, LINES, RATIOS, NAMES, WASTE, LEADS, STOCK, V
    )
    issues = {(r["branch_id"], r["kind"], r["code"]) for r in as_dicts(result.issue, ISSUE_COLUMNS)}
    assert (38, "bom_scaled", "WIP-3") in issues and (38, "bom_excluded", "WIP-4") in issues
    daily = [r for r in as_dicts(result.daily, DAILY_COLUMNS) if r["branch_id"] == 38]
    rm1 = sum(r["th_qty"] for r in daily if r["material_code"] == "RM-1")
    assert rm1 == pytest.approx(2 * 2000.0 / 1000.0 * 600.0)  # massa BOM 300 = 1000 g; WIP-4 tidak ikut


def test_compute_without_name_rules() -> None:
    # L-262: tidak ada aturan berbasis nama/prefiks produk di kode (kode sintetis berawalan apa pun diperlakukan sama).
    code = re.sub(r'"""[\s\S]*?"""', "", SOURCE)
    assert not re.search(r"startswith|startsWith|endswith|\bLIKE\b|\bmatch\(|removeprefix", code)
    assert "WIP" not in code and "RM-" not in code


# ------------------------------------------------------------------------------------------------ I/O (palsu)
ROUTES = (
    ("lock", "aggregate_refresh_lock"),
    ("refresh", "aggregate_refresh\n"),
    ("branch", "dim_esb_branch"),
    ("production", "fact_esb_production"),
    ("delivery", "fact_esb_delivery"),
    ("lines", "dim_esb_bom_line"),
    ("bom", "dim_esb_bom FINAL"),
    ("ratio", "bom_ratio"),
    ("waste", "v_esb_item_journal_line"),
    ("product", "dim_esb_product FINAL"),
    ("lead", "fact_esb_purchase_line"),
    ("stock", "fact_esb_stock_opening"),
)


class FakeStore:
    """ClickHouse palsu: query_rows dijawab menurut objek yang dirujuk SQL; mencatat SQL + parameter + tulisan."""

    def __init__(self, holder: uuid.UUID = RUN, fail_on: str = "", lose_on: str = "", **data: Any) -> None:
        self.holder = holder
        self.fail_on = fail_on
        self.lose_on = lose_on
        self.data: dict[str, list[Sequence[Any]]] = {"refresh": [(0, datetime(1970, 1, 1, tzinfo=UTC))], **data}
        self.queries: list[tuple[str, dict[str, Any] | None]] = []
        self.inserts: dict[str, tuple[tuple[str, ...], list[list[Any]]]] = {}
        self.order: list[str] = []
        self.records: list[list[Any]] = []
        self.lock_rows: list[list[Any]] = []

    @property
    def mart_db(self) -> str:
        return "efn_dwh"

    @property
    def raw_db(self) -> str:
        return "efn_esb"

    def command(
        self, sql: str, parameters: dict[str, Any] | None = None, settings: dict[str, Any] | None = None
    ) -> None:
        raise AssertionError("refresh material tidak boleh menjalankan DDL/ALTER/TRUNCATE")

    def query_rows(self, sql: str, parameters: dict[str, Any] | None = None) -> list[Sequence[Any]]:
        self.queries.append((sql, parameters))
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("Code: 241. DB::Exception: Memory limit exceeded nilai-rahasia")
        if self.lose_on and self.lose_on in sql:
            self.holder = OTHER
        for key, needle in ROUTES:
            if needle in sql:
                return [[self.holder]] if key == "lock" else list(self.data.get(key, []))
        raise AssertionError(f"query tak terduga: {sql}")

    def insert(self, table: str, columns: Sequence[str], rows: list[list[Any]]) -> None:
        self.inserts[table] = (tuple(columns), rows)
        self.order.append(table)

    def insert_control(self, table: str, columns: Sequence[str], rows: list[list[Any]]) -> None:
        if table == REFRESH_TABLE:
            assert tuple(columns) == REFRESH_COLUMNS
            self.records.extend(rows)
        else:
            self.lock_rows.extend(rows)

    def params(self, needle: str) -> dict[str, Any]:
        found = [params for sql, params in self.queries if needle in sql]
        assert found and found[0] is not None, needle
        return found[0]


def store_rows() -> dict[str, list[Any]]:
    """Baris dalam bentuk keluaran SQL (urutan field dataclass = urutan kolom SELECT)."""
    return {
        "branch": [("PB", 4), ("", 1)],
        "production": [astuple(r) for r in PRODUCTION],
        "delivery": [astuple(d) for d in DELIVERIES],
        "bom": [astuple(h) for h in HEADERS],
        "lines": list(LINE_ROWS),
        "ratio": list(RATIOS),
        "product": list(NAMES.items()),
        "waste": [astuple(w) for w in WASTE],
        "lead": list(LEADS),
        "stock": [astuple(s) for s in STOCK],
    }


def _lock(store: FakeStore) -> RefreshLock:
    return RefreshLock(store, run_id=RUN, sleep=lambda _s: None, settle=0.0)


def test_refresh_writes_new_version_item_last_with_parameters_only() -> None:
    store = FakeStore(**store_rows())
    result = refresh_material(store, "pb", SETTINGS, TODAY, lock=_lock(store), clock=lambda: V)
    assert (result.status, result.rows) == ("ok", 41)
    assert (result.first_day, result.last_day) == (oct_(5), NOV2)
    assert store.order == ["mart_esb_mat_issue", "mart_esb_ck_product", "mart_esb_mat_daily", "mart_esb_mat_item"]
    for table, (columns, rows) in store.inserts.items():
        assert columns == MART_TABLES[table] and rows, table
        assert all(row[:2] == ["pb", "PB"] and row[-1] == V for row in rows), table  # _version = mulai run
    assert store.records[-1][:2] == ["material_pb", "ok"]
    assert store.lock_rows[-1] == [RUN, 1]  # kunci dilepas
    production = store.params("fact_esb_production")
    assert production == {"brand": "pb", "ck": [4, 38], "start": oct_(5), "end": NOV2}
    assert store.params("v_esb_item_journal_line")["start"] == oct_(5)
    assert store.params("v_esb_item_journal_line")["end"] == NOV1
    lead = store.params("fact_esb_purchase_line")
    assert lead["statuses"] == [3, 4, 8, 25] and lead["start"] == NOV2 - timedelta(days=181)
    stock = store.params("fact_esb_stock_opening")
    assert stock["branches"] == [4, 38, 90] and stock["stock_end"] == TODAY
    # Nilai hanya lewat parameter ClickHouse: brand tidak pernah muncul di teks SQL.
    assert not any(re.search(r"\bpb\b", sql) for sql, _params in store.queries)


def test_refresh_busy_when_other_holds_lock() -> None:
    store = FakeStore(holder=OTHER, **store_rows())
    result = refresh_material(store, "pb", SETTINGS, TODAY, lock=_lock(store))
    assert result.status == "busy" and not store.inserts
    assert store.records[-1][1] == "busy" and store.lock_rows[-1] == [RUN, 1]


@pytest.mark.parametrize(
    ("drop", "label"),
    [("branch", "no_company"), ("production", "no_production"), ("lines", "no_bom")],
)
def test_refresh_missing_source_is_error_without_writes(drop: str, label: str) -> None:
    rows = store_rows()
    rows[drop] = []
    store = FakeStore(**rows)
    result = refresh_material(store, "pb", SETTINGS, TODAY, lock=_lock(store))
    assert (result.status, result.error) == ("error", label)
    assert not store.inserts and store.records[-1][-1] == label


def test_refresh_rejects_multi_company_no_ck_and_no_material() -> None:
    rows = store_rows()
    rows["branch"] = [("BCF", 5), ("BCR", 2)]
    store = FakeStore(**rows)
    assert refresh_material(store, "pb", SETTINGS, TODAY, lock=_lock(store)).error == "multi_company"
    assert not store.inserts
    store = FakeStore(**store_rows())
    no_ck = MaterialSettings(brands=("pb",), ck_branches={"wtz": frozenset({5})})
    assert refresh_material(store, "pb", no_ck, TODAY, lock=_lock(store)).error == "no_ck"
    # Semua produk tanpa BOM (tidak ada bom_ratio / Assembly) -> tidak ada bahan -> error, tanpa tulisan.
    rows = store_rows()
    rows["ratio"] = []
    rows["bom"] = [astuple(BomHeader(100, "Production", "WIP-1", "", True))]
    store = FakeStore(**rows)
    assert refresh_material(store, "pb", SETTINGS, TODAY, lock=_lock(store)).error == "no_material"
    assert not store.inserts


def test_refresh_clickhouse_error_and_lock_lost_do_not_write() -> None:
    store = FakeStore(fail_on="fact_esb_delivery", **store_rows())
    result = refresh_material(store, "pb", SETTINGS, TODAY, lock=_lock(store))
    assert (result.status, result.error) == ("error", "RuntimeError code=241")
    assert "rahasia" not in repr(store.records) and not store.inserts
    lost = FakeStore(lose_on="fact_esb_stock_opening", **store_rows())
    result = refresh_material(lost, "pb", SETTINGS, TODAY, lock=_lock(lost))
    assert (result.status, result.error) == ("error", "lock_lost") and not lost.inserts


def test_templates_use_parameters_and_validated_db_names() -> None:
    for template in TEMPLATES:
        sql = material.render(template, FakeStore())
        assert "$" not in sql and re.search(r"\{(brand|name):String\}", sql), template
        assert "'pb'" not in sql and "SELECT *" not in sql
    # Fakta ReplacingMergeTree dibaca FINAL + versi slice ber-checkpoint.
    for template, entity in (
        (material.PRODUCTION_SQL, "production"),
        (material.DELIVERY_SQL, "delivery"),
        (material.LEAD_SQL, "purchase_line"),
        (material.STOCK_SQL, "stock_opening"),
    ):
        assert " FINAL\n" in template and f"WHERE entity = '{entity}'" in template, entity

    class BadStore(FakeStore):
        @property
        def raw_db(self) -> str:
            return "efn_esb; DROP TABLE x"

    with pytest.raises(ValueError):
        material.render(TEMPLATES[0], BadStore())
    with pytest.raises(ValueError):
        material.refresh_name("pb'")


def test_templates_only_read_objects_granted_to_esb_writer() -> None:
    granted = set(re.findall(r"^GRANT SELECT[^;]* ON (efn_\w+\.\w+) TO esb_writer;$", ESB_ACCESS, re.MULTILINE))
    used: set[str] = set()
    for template in TEMPLATES:
        used |= set(re.findall(r"\b(efn_\w+\.\w+)", material.render(template, FakeStore())))
    assert used <= granted, used - granted
    assert {"efn_dwh.fact_esb_production", "efn_esb.bom_ratio", "efn_dwh.v_esb_item_journal_line"} <= used


# ------------------------------------------------------------------------------------------------ jadwal + CLI + config
def test_schedule_daily_once_per_wib_day(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, date]] = []

    def fake_refresh(store: Any, brand: str, settings: MaterialSettings, today: date) -> aggregates.RefreshResult:
        calls.append((brand, today))
        return aggregates.RefreshResult(f"material_{brand}", "ok", V, V)

    monkeypatch.setattr(material, "refresh_material", fake_refresh)
    schedule = MaterialSchedule(SETTINGS)
    results = schedule.run_due(FakeStore(), NOW, threading.Event())
    assert calls == [("pb", date(2026, 11, 3))] and [r.status for r in results] == ["ok"]
    assert schedule.run_due(FakeStore(), NOW + timedelta(hours=1), threading.Event()) == []  # hari WIB sama
    assert len(calls) == 1


def test_schedule_skips_not_due_recent_unreachable_and_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(material, "refresh_material", lambda *args: calls.append(args))
    stop = threading.Event()
    assert MaterialSchedule(SETTINGS).run_due(FakeStore(), NOW - timedelta(hours=1), stop) == []  # 03:30 WIB
    recent = FakeStore(refresh=[(1, NOW - timedelta(hours=5))])
    assert MaterialSchedule(SETTINGS).run_due(recent, NOW, stop) == []  # ok terakhir 5 jam lalu
    assert MaterialSchedule(SETTINGS).run_due(FakeStore(fail_on="aggregate_refresh"), NOW, stop) == []  # tidak melempar
    off = FakeStore()
    assert MaterialSchedule(MaterialSettings()).run_due(off, NOW, stop) == [] and off.queries == []  # fitur mati
    stop.set()
    assert MaterialSchedule(SETTINGS).run_due(FakeStore(), NOW, stop) == []
    assert calls == []


def test_cli_refresh_material(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("ESB_ENABLED", "false")  # hanya ClickHouse: jalan walau ESB mati
    for name in ("ESB_MATERIAL_BRANDS", "ESB_MATERIAL_DAYS", "ESB_MATERIAL_WEEKS", "ESB_CK_BRANCHES"):
        monkeypatch.delenv(name, raising=False)

    def no_store(_env: Any) -> Any:
        raise AssertionError("fitur mati: ClickHouse tidak boleh dibuka")

    monkeypatch.setattr(cli, "_store", no_store)
    assert cli.main(["refresh-material"]) == 0
    assert "fitur mati" in capsys.readouterr().out
    seen: list[tuple[str, int]] = []

    def fake_refresh(store: Any, brand: str, settings: MaterialSettings, today: date) -> aggregates.RefreshResult:
        seen.append((brand, settings.weeks))
        return aggregates.RefreshResult(f"material_{brand}", "ok" if brand == "pb" else "error", V, V)

    monkeypatch.setattr(cli, "_store", lambda _env: FakeStore())
    monkeypatch.setattr(material, "refresh_material", fake_refresh)
    monkeypatch.setenv("ESB_MATERIAL_WEEKS", "6")
    assert cli.main(["refresh-material", "--brand", "pb"]) == 0
    monkeypatch.setenv("ESB_MATERIAL_BRANDS", "pb,wtz")
    assert cli.main(["refresh-material"]) == 1
    assert seen == [("pb", 6), ("pb", 6), ("wtz", 6)]
    monkeypatch.setenv("ESB_MATERIAL_WEEKS", "99")
    assert cli.main(["refresh-material"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["refresh-material", "--brand", "xyz"])


def test_material_settings_defaults_and_parsing() -> None:
    default = MaterialSettings.from_env({})
    assert default == MaterialSettings()
    assert (default.brands, default.days, default.weeks, default.hour_wib) == ((), 182, 12, 4)
    assert default.ck_branches["pb"] == frozenset({4, 38})  # = DEFAULT_CK_BRANCHES (config.py)
    settings = MaterialSettings.from_env(
        {"ESB_MATERIAL_BRANDS": " PB ; wtz,pb", "ESB_MATERIAL_DAYS": "400", "ESB_CK_BRANCHES": "pb:4,wtz:5|6"}
    )
    assert settings.brands == ("pb", "wtz") and settings.days == 400
    assert settings.ck_branches == {"pb": frozenset({4}), "wtz": frozenset({5, 6})}


@pytest.mark.parametrize(
    "env",
    [
        {"ESB_MATERIAL_BRANDS": "pb,xyz"},
        {"ESB_MATERIAL_BRANDS": "bacha"},  # brand tanpa CK (default ESB_CK_BRANCHES)
        {"ESB_MATERIAL_BRANDS": "pb", "ESB_CK_BRANCHES": "wtz:5"},
        {"ESB_MATERIAL_DAYS": "401"},
        {"ESB_MATERIAL_DAYS": "27"},
        {"ESB_MATERIAL_DAYS": "dua"},
        {"ESB_MATERIAL_WEEKS": "3"},
        {"ESB_MATERIAL_WEEKS": "27"},
        {"ESB_MATERIAL_HOUR_WIB": "24"},
        {"ESB_CK_BRANCHES": "pb:x"},
    ],
)
def test_material_settings_rejects_invalid(env: dict[str, str]) -> None:
    with pytest.raises(RuntimeError):
        MaterialSettings.from_env(env)


# ------------------------------------------------------------------------------------------------ DDL / grant / policy
TYPES = {
    "branch_id": "UInt32",
    "day": "Date",
    "period_start": "Date",
    "period_end": "Date",
    "th_qty": "Float64",
    "th_value": "Float64",
    "delivered_qty": "Float64",
    "products": "UInt16",
    "used_in_products": "UInt16",
    "avg_daily": "Float64",
    "cv_weekly": "Nullable(Float64)",
    "abc": "LowCardinality(String)",
    "xyz": "LowCardinality(String)",
    "delivered_uom": "String",
    "ratio": "Nullable(Float64)",
    "implied_per_unit": "Nullable(Float64)",
    "status": "LowCardinality(String)",
    "waste_qty": "Float64",
    "waste_value": "Float64",
    "lead_days": "Float64",
    "lead_src": "LowCardinality(String)",
    "safety_stock": "Float64",
    "rop": "Float64",
    "stock_qty": "Nullable(Float64)",
    "stock_date": "Nullable(Date)",
    "cover_days": "Nullable(Float64)",
    "ratio_src": "LowCardinality(String)",
    "produced": "Float64",
    "prod_days": "UInt16",
    "avg_per_prod_day": "Float64",
    "cv_per_prod_day": "Nullable(Float64)",
    "delivered_out": "Float64",
    "outlets": "UInt16",
    "internal_use": "Float64",
    "out_ratio": "Nullable(Float64)",
    "dow_avg": "Array(Float64)",
    "kind": "LowCardinality(String)",
    "qty": "Nullable(Float64)",
    "ref_qty": "Nullable(Float64)",
    "value": "Nullable(Float64)",
    "_version": "DateTime64(3, 'UTC')",
}
TABLE_TYPES = {"mart_esb_mat_issue": {"day": "Nullable(Date)"}}  # isu: hari hanya untuk prod_outlier


def table_block(name: str) -> str:
    return DDL.split(f"CREATE TABLE IF NOT EXISTS efn_dwh.{name}\n", 1)[1].split(";", 1)[0]


def view_body(name: str) -> str:
    return DDL.split(f"CREATE OR REPLACE VIEW efn_dwh.{name} AS\n", 1)[1].split(";", 1)[0]


def column_type(block: str, column: str) -> str:
    match = re.search(rf"^\s{{4}}{column}\s+(.+?),?(?:\s+--.*)?$", block, re.MULTILINE)
    assert match, column
    return match.group(1).rstrip(",").strip()


def test_ddl_tables_columns_engine_policy_ttl() -> None:
    code = re.sub(r"--[^\n]*", "", DDL)
    assert not re.search(r"\b(DROP|TRUNCATE|ALTER|INSERT|EXCHANGE|RENAME|OPTIMIZE)\b", code)
    assert set(re.findall(r"CREATE TABLE IF NOT EXISTS efn_dwh\.(\w+)", code)) == set(MART_TABLES)
    assert len(re.findall(r"CREATE TABLE ", code)) == len(MART_TABLES)  # semua IF NOT EXISTS
    for table, columns in MART_TABLES.items():
        block = table_block(table)
        body = block.split("\nENGINE", 1)[0]
        assert re.findall(r"^\s{4}(\w+)\s", body, re.MULTILINE) == [*columns, "_loaded_at"], table
        assert "\nENGINE = MergeTree\n" in block, table  # versi-insert (pola G67)
        assert "\nSETTINGS storage_policy = 'encrypted'" in block, table
        assert "\nTTL toDateTime(_loaded_at) + INTERVAL 14 DAY\n" in block, table
        assert "\nORDER BY (brand, company_code, _version, branch_id, " in block, table
        types = {**TYPES, **TABLE_TYPES.get(table, {})}
        for column in columns:
            if column in types:
                assert column_type(block, column) == types[column], (table, column)
        assert column_type(block, "_loaded_at") == "DateTime64(3, 'UTC') DEFAULT now64(3)"
    assert "supplier" not in code  # tanpa nama supplier (PII perorangan, §27.13)


def test_views_latest_version_anchored_on_item_table() -> None:
    for table, columns in MART_TABLES.items():
        view = table.replace("mart_esb_", "v_esb_")
        body = view_body(view)
        head = body.split("\nFROM ", 1)[0]
        assert re.findall(r"\bAS (\w+)", head) == [c for c in columns if c != "_version"], view
        assert f"\nFROM efn_dwh.{table} AS t\n" in body, view
        subquery = "(SELECT brand, max(_version) FROM efn_dwh.mart_esb_mat_item GROUP BY brand)"
        assert f"WHERE (t.brand, t._version) IN\n      {subquery}" in body, view


def test_esb_writer_select_insert_only_on_material_tables() -> None:
    code = re.sub(r"--[^\n]*", "", ESB_ACCESS)
    for table in MART_TABLES:
        lines = [line for line in code.splitlines() if f"efn_dwh.{table} " in line]
        assert lines == [f"GRANT SELECT, INSERT ON efn_dwh.{table} TO esb_writer;"], table
    assert not re.search(r"GRANT [^;]*(CREATE|DROP|ALTER|TRUNCATE)[^;]*mart_esb_(mat|ck)_", code)


def test_insight_wrappers_definer_grants_and_pt_policy() -> None:
    code = re.sub(r"--[^\n]*", "", INSIGHT_ACCESS)
    for table, columns in MART_TABLES.items():
        view = table.replace("mart_esb_", "v_esb_")
        header = f"CREATE OR REPLACE VIEW efn_insight.{view} DEFINER = efn_insight_definer SQL SECURITY DEFINER AS\n"
        stmt = code.split(header, 1)[1].split(";", 1)[0]
        cols = [c.strip() for c in stmt.split("\nFROM ", 1)[0].removeprefix("SELECT ").replace("\n", " ").split(",")]
        assert cols == [c for c in columns if c != "_version"], view
        assert stmt.rstrip().endswith(f"FROM efn_dwh.{view}"), view
        assert f"GRANT SELECT ON efn_dwh.{view} TO efn_insight_definer;" in code, view
        assert f"GRANT SELECT ON efn_dwh.{table} TO efn_insight_definer;" in code, table
    block = POLICY_SH.split('ESB_POLICY_VIEWS="\n', 1)[1].split('\n"\n', 1)[0]
    policy = dict(line.split() for line in block.splitlines() if line.strip())
    assert all(policy[table.replace("mart_esb_", "v_esb_")] == "PT" for table in MART_TABLES)
    assert "\nESB_POLICY_EXPECTED=42\n" in INIT_SH  # 38 + 4 view G71 (§35.4)


def test_material_objects_not_granted_to_other_roles() -> None:
    names = [*MART_TABLES, *(table.replace("mart_esb_", "v_esb_") for table in MART_TABLES)]
    for path in sorted((CH / "access").glob("*.sql")):
        text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        if path.name not in ("esb-access.sql", "insight-access.sql"):
            assert not any(name in text for name in names), path.name  # metabase/text2sql/forecast/mig/segment
        for grant in re.findall(r"GRANT [^;]*;", text):
            if any(name in grant for name in names):
                assert re.search(r" TO (esb_writer|efn_insight_definer);$", grant), (path.name, grant)
    # esb_writer tidak membaca wrapper efn_insight; insight_reader tidak membaca efn_dwh langsung.
    assert not re.search(r"efn_insight\.v_esb_(mat|ck)_\w+ TO esb_writer", ESB_ACCESS)


def _ts_keys(block_name: str) -> set[str]:
    """Kunci literal objek `export const <block_name> ... = { ... };` di insight-web/lib/bahan.ts."""
    text = (ROOT / "services" / "insight-web" / "lib" / "bahan.ts").read_text(encoding="utf-8")
    body = text.split(f"export const {block_name}", 1)[1].split("};", 1)[0]
    return set(re.findall(r"^\s*(\w+):", body.replace("{", "{\n").replace(",", ",\n"), re.MULTILINE))


def test_enum_values_match_insight_web_labels() -> None:
    # Kontrak dua sisi: nilai enum yang ditulis material.py = kunci label insight-web
    # (nilai tak berlabel = teks mentah).
    ratio_src = {
        material.SRC_RATIO,
        material.SRC_ASSUMED,
        material.SRC_BATCH_SCALED,
        material.SRC_BATCH_EXCLUDED,
        material.SRC_NO_BOM,
        material.SRC_BAD_RATIO,
    }
    assert ratio_src == _ts_keys("RATIO_SRC_LABEL")
    assert lead_time([]) == (3.0, "default") and lead_time([(2.0, 1)])[1] == "po_median"
    assert {"default", "po_median"} == _ts_keys("LEAD_SRC_LABEL")
    statuses = {classify_ratio(r) for r in (11.0, 0.1, 0.6, 1.0, 1.5, 3.0)} | {material.STATUS_NONE}
    statuses |= {material.STATUS_UOM_MISMATCH}
    assert statuses == _ts_keys("MAT_STATUS_LABEL")
    kinds = {
        "prod_outlier", "bom_excluded", "bom_scaled", "ratio_assumed", "prod_imbalance",
        *material.STATUS_ISSUE.values(),
    }  # fmt: skip
    assert kinds == _ts_keys("MAT_ISSUE_LABEL")
    # Setiap kind yang ditulis `_issue(...)` di kode ada di daftar di atas.
    assert set(re.findall(r'_issue\(ctx, branch, "(\w+)"', SOURCE)) <= kinds


def test_bad_ratio_product_is_excluded_and_reported() -> None:
    # rasio BOM <= 0 -> tidak di-explode, ratio_src bad_ratio, isu bom_excluded (bukan kebutuhan bahan).
    production = [ProdRow(4, oct_(d), "WIP-1", "EA", 10.0) for d in (6, 7, 8)]
    result = compute("pb", "PB", [4], WIN, production, [], HEADERS, LINES, [("WIP-1", 100, 0.0)], NAMES, [], [], [], V)
    assert result.item == [] and result.daily == []
    product = as_dicts(result.product, PRODUCT_COLUMNS)
    assert [row["ratio_src"] for row in product] == ["bad_ratio"]
    assert [(r["kind"], r["code"]) for r in as_dicts(result.issue, ISSUE_COLUMNS) if r["kind"] == "bom_excluded"] == [
        ("bom_excluded", "WIP-1")
    ]


def test_init_fail_closed_guard_covers_material_tables() -> None:
    start = INIT_SH.index("MATERIAL_TABLES=")
    line = INIT_SH[start:].split("\n", 1)[0]
    assert all(f"'{table}'" in line for table in MART_TABLES)
    assert "arrayJoin([${AGG_ALL},${MARGIN_TABLES},${MATERIAL_TABLES}])" in INIT_SH
    assert "agg_esb_*|mart_esb_*) ;;" in INIT_SH  # nama tabel material lolos pola pencabutan hak
    assert start > INIT_SH.index("system.row_policies WHERE database = 'efn_insight'")
