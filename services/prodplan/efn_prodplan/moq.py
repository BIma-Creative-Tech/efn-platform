"""Fungsi murni G72: saran MOQ per produk pesanan, saran repack bahan, paket per permintaan (docs/04 §30.18.6).

ADR-051 §9 (amandemen A3, Proposed). MURNI: tanpa I/O, aritmetika `Decimal` eksak (bilangan bulat untuk gcd/lcm).
Angka ambang (MOQ maks 50, kemasan curah 5 kg / 5 L, daftar pouch) = default kontrak, menunggu Q-PPA3-4.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

MOQ_CAP_DEFAULT = 50
BULK_THRESHOLD_DEFAULT = 5000  # gram / ml (5 kg / 5 L)
POUCH_SIZES = (10, 25, 50, 100, 150, 200, 250, 500, 1000, 2000)  # gram / ml
LIMITING_MAX = 5
_Q4 = Decimal("0.0001")
_SCALE = 10_000  # semua qty dikuantisasi 4 desimal -> 10^4 membuat semuanya bilangan bulat
# Satuan yang dinormalisasi: nama (huruf kecil) -> (dimensi, faktor ke gram/ml).
_UNITS: Mapping[str, tuple[str, int]] = {
    "kg": ("g", 1000),
    "g": ("g", 1),
    "l": ("ml", 1000),
    "liter": ("ml", 1000),
    "ml": ("ml", 1),
}


def _q4(value: Decimal) -> Decimal:
    return Decimal(value).quantize(_Q4, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class MoqSuggestion:
    moq: int
    limiting_codes: tuple[str, ...]
    capped: bool


def suggest_moq(
    per_unit: Mapping[str, Decimal], packs: Mapping[str, Decimal], cap: int = MOQ_CAP_DEFAULT
) -> MoqSuggestion:
    """MOQ terkecil agar setiap bahan berkemasan habis dalam kemasan utuh.

    `per_unit` = kebutuhan bahan daun untuk 1 unit produk (hasil ledakan BOM). Bahan tanpa `pack` atau qty <= 0
    diabaikan. Qty dan pack dikuantisasi 4 desimal (ROUND_HALF_UP) lalu diskalakan 10^4 -> bilangan bulat P (pack) dan
    Q (per unit); `n_c = P / gcd(P, Q)`; `moq = lcm(n_c)` (tanpa bahan -> 1). Hasil > `cap` -> (`cap`, ..., True).
    Rasio P/gcd(P, Q) tidak bergantung pada skala, jadi skala tetap 10^4 = skala "desimal terbanyak" kontrak.
    """
    n_by_code: dict[str, int] = {}
    for code in sorted(per_unit):
        pack = packs.get(code)
        if pack is None:
            continue
        q = _q4(per_unit[code])
        p = _q4(pack)
        if q <= 0 or p <= 0:
            continue
        big_p = int(p * _SCALE)
        big_q = int(q * _SCALE)
        n_by_code[code] = big_p // math.gcd(big_p, big_q)
    if not n_by_code:
        return MoqSuggestion(1, (), False)
    moq = math.lcm(*n_by_code.values())
    ranked = sorted(((c, n) for c, n in n_by_code.items() if n > 1), key=lambda x: (-x[1], x[0]))
    limiting = tuple(c for c, _ in ranked[:LIMITING_MAX])
    if moq > cap:
        return MoqSuggestion(cap, limiting, True)
    return MoqSuggestion(moq, limiting, False)


@dataclass(frozen=True)
class RepackAdvice:
    advice: str  # whole | repack | unknown
    reason: str  # override | bulk_pack | missing_data | consumed_within_shelf_life | exceeds_opened_shelf_life
    suggested_pouch_qty: Decimal | None = None
    reasons: tuple[str, ...] = ()  # `reason` + alasan tambahan (`pouch_too_small`)

    def as_dict(self) -> dict[str, object]:
        return {
            "advice": self.advice,
            "reason": self.reason,
            "reasons": list(self.reasons or (self.reason,)),
            "suggested_pouch_qty": self.suggested_pouch_qty,
        }


def _unit(base_uom: str | None) -> tuple[str, int] | None:
    return _UNITS.get((base_uom or "").strip().lower())


def _pouch(daily_use: Decimal, opened_hours: int, base_uom: str | None) -> Decimal | None:
    """`daily_use × opened_hours/24`, dibulatkan KE BAWAH ke pouch (satuan ternormalisasi) lalu dikembalikan dalam
    `base_uom`; satuan lain -> floor bilangan bulat. Terlalu kecil -> None."""
    with localcontext() as ctx:
        ctx.prec = 28
        raw = Decimal(daily_use) * Decimal(opened_hours) / Decimal(24)
        unit = _unit(base_uom)
        if unit is None:
            whole = raw.to_integral_value(rounding=ROUND_FLOOR)
            return whole if whole >= 1 else None
        _, factor = unit
        normalized = raw * factor
        fitting = [size for size in POUCH_SIZES if Decimal(size) <= normalized]
        if not fitting:
            return None
        return Decimal(fitting[-1]) / Decimal(factor)


def repack_advice(
    pack_qty: Decimal,
    base_uom: str | None,
    opened_shelf_life_hours: int | None,
    daily_use_per_store: Decimal | None,
    override: str | None,
    bulk_threshold_g: int = BULK_THRESHOLD_DEFAULT,
) -> RepackAdvice:
    """Urutan kontrak §30.18.6: override -> kemasan curah -> data kurang -> habis dalam umur buka -> repack."""
    if override in ("whole", "repack"):
        return RepackAdvice(override, "override", None, ("override",))
    pack = Decimal(pack_qty)
    has_data = (
        daily_use_per_store is not None and opened_shelf_life_hours is not None and Decimal(daily_use_per_store) > 0
    )
    unit = _unit(base_uom)
    if unit is not None and pack * unit[1] >= bulk_threshold_g:
        if not has_data:
            return RepackAdvice("repack", "bulk_pack", None, ("bulk_pack",))
        pouch = _pouch(Decimal(daily_use_per_store), int(opened_shelf_life_hours), base_uom)  # type: ignore[arg-type]
        extra = () if pouch is not None else ("pouch_too_small",)
        return RepackAdvice("repack", "bulk_pack", pouch, ("bulk_pack", *extra))
    if not has_data:
        return RepackAdvice("unknown", "missing_data", None, ("missing_data",))
    daily = Decimal(daily_use_per_store)  # type: ignore[arg-type]
    hours = int(opened_shelf_life_hours)  # type: ignore[arg-type]
    # pack / daily <= hours / 24  <=>  pack * 24 <= hours * daily (tanpa pembagian)
    if pack * 24 <= Decimal(hours) * daily:
        return RepackAdvice("whole", "consumed_within_shelf_life", None, ("consumed_within_shelf_life",))
    pouch = _pouch(daily, hours, base_uom)
    extra = () if pouch is not None else ("pouch_too_small",)
    return RepackAdvice("repack", "exceeds_opened_shelf_life", pouch, ("exceeds_opened_shelf_life", *extra))


def packages(qty: Decimal, moq: int | None) -> tuple[Decimal | None, bool]:
    """Paket per permintaan = `qty / moq`; bukan bilangan bulat -> flag `not_moq_multiple` (tampil, tidak memblokir)."""
    if moq is None or moq <= 0:
        return None, False
    with localcontext() as ctx:
        ctx.prec = 28
        value = Decimal(qty) / Decimal(moq)
    return _q4(value), value != value.to_integral_value()


def round_up_to_moq(qty: Decimal, moq: int | None) -> Decimal:
    """`ceil(qty / moq) × moq` bila MOQ ada (impor forecast §30.18.7), selain itu `qty`."""
    if moq is None or moq <= 0:
        return Decimal(qty)
    with localcontext() as ctx:
        ctx.prec = 28
        units = (Decimal(qty) / Decimal(moq)).to_integral_value(rounding=ROUND_CEILING)
    return units * Decimal(moq)
