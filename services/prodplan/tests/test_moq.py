"""Fungsi murni G72 (docs/04 §30.18.6): vektor kontrak `suggest_moq`, `repack_advice`, paket per permintaan.

Semua angka sintetis (bukan data klien).
"""

from decimal import Decimal as D

import pytest

from efn_prodplan.moq import MoqSuggestion, packages, repack_advice, round_up_to_moq, suggest_moq


# ---------------------------------------------------------------- suggest_moq (vektor kontrak)
def test_vector_pack_1000_per_unit_50_is_20():
    assert suggest_moq({"A": D("50")}, {"A": D("1000")}) == MoqSuggestion(20, ("A",), False)


def test_vector_pack_1000_per_unit_45_is_capped():
    out = suggest_moq({"A": D("45")}, {"A": D("1000")})
    assert out == MoqSuggestion(50, ("A",), True)  # lcm 200 > cap 50


def test_vector_lcm_4_and_10_is_20():
    out = suggest_moq({"A": D("250"), "B": D("0.3")}, {"A": D("1000"), "B": D("1")})
    assert out.moq == 20 and not out.capped
    assert out.limiting_codes == ("B", "A")  # n_c turun: B=10, A=4


def test_without_packs_or_non_positive_qty_is_one():
    assert suggest_moq({}, {}) == MoqSuggestion(1, (), False)
    assert suggest_moq({"A": D("5")}, {}) == MoqSuggestion(1, (), False)  # tanpa pack -> diabaikan
    assert suggest_moq({"A": D("0")}, {"A": D("10")}) == MoqSuggestion(1, (), False)
    assert suggest_moq({"A": D("-1")}, {"A": D("10")}) == MoqSuggestion(1, (), False)
    assert suggest_moq({"A": D("1")}, {"A": D("0")}) == MoqSuggestion(1, (), False)


def test_exact_divisor_has_no_limiting_code():
    assert suggest_moq({"A": D("250")}, {"A": D("1000")}).moq == 4
    assert suggest_moq({"A": D("1000")}, {"A": D("1000")}) == MoqSuggestion(1, (), False)
    assert suggest_moq({"A": D("2000")}, {"A": D("1000")}) == MoqSuggestion(1, (), False)  # 1 unit = 2 pack utuh


def test_quantize_4_decimals_half_up():
    # 0.33335 -> 0.3334; pack 1 -> P=10000, Q=3334 -> gcd 2 -> n=5000 -> capped
    out = suggest_moq({"A": D("0.33335")}, {"A": D("1")})
    assert out.capped and out.moq == 50
    # 0.00004 -> 0.0000 -> diabaikan
    assert suggest_moq({"A": D("0.00004")}, {"A": D("1")}).moq == 1


def test_limiting_codes_max_5_sorted():
    per_unit = {c: D("1") for c in "ABCDEFG"}
    packs = {"A": D("2"), "B": D("3"), "C": D("2"), "D": D("5"), "E": D("7"), "F": D("2"), "G": D("1")}
    out = suggest_moq(per_unit, packs, cap=1000)
    assert out.moq == 210 and out.limiting_codes == ("E", "D", "B", "A", "C")


def test_custom_cap():
    assert suggest_moq({"A": D("45")}, {"A": D("1000")}, cap=500) == MoqSuggestion(200, ("A",), False)


def test_kopi_susu_ten_portions_use_whole_packs():
    """Kasus kopi susu (sintetis): 1 porsi = 50 ml susu (pack 500 ml) + 15 g kopi (pack 150 g) + es (tanpa pack)
    -> MOQ 10 porsi = tepat 1 pack susu 500 ml + 1 pack kopi 150 g."""
    per_unit = {"SUSU": D("50"), "KOPI": D("15"), "ES-BATU": D("100")}
    packs = {"SUSU": D("500"), "KOPI": D("150")}
    out = suggest_moq(per_unit, packs)
    assert out == MoqSuggestion(10, ("KOPI", "SUSU"), False)
    assert per_unit["SUSU"] * out.moq == packs["SUSU"] and per_unit["KOPI"] * out.moq == packs["KOPI"]


# ---------------------------------------------------------------- repack_advice (vektor kontrak)
def test_vector_bulk_25kg_repack():
    out = repack_advice(D("25"), "kg", None, None, None)
    assert (out.advice, out.reason, out.suggested_pouch_qty) == ("repack", "bulk_pack", None)


def test_vector_1000ml_400_per_day_72h_whole():
    out = repack_advice(D("1000"), "ml", 72, D("400"), None)
    assert (out.advice, out.reason, out.suggested_pouch_qty) == ("whole", "consumed_within_shelf_life", None)


def test_vector_1000ml_200_per_day_48h_repack_pouch_250():
    out = repack_advice(D("1000"), "ML", 48, D("200"), None)
    assert (out.advice, out.reason, out.suggested_pouch_qty) == ("repack", "exceeds_opened_shelf_life", D("250"))


def test_vector_1kg_0_1_per_day_24h_pouch_in_kg():
    out = repack_advice(D("1"), "Kg", 24, D("0.1"), None)
    assert (out.advice, out.reason) == ("repack", "exceeds_opened_shelf_life")
    assert out.suggested_pouch_qty == D("0.1")


def test_vector_override_whole_on_bulk():
    out = repack_advice(D("25"), "kg", None, None, "whole")
    assert (out.advice, out.reason) == ("whole", "override")
    assert repack_advice(D("1"), "pcs", None, None, "repack").advice == "repack"


def test_missing_data_unknown():
    assert repack_advice(D("1000"), "ml", None, D("10"), None).reason == "missing_data"
    assert repack_advice(D("1000"), "ml", 24, None, None).advice == "unknown"
    assert repack_advice(D("1000"), "ml", 24, D("0"), None).advice == "unknown"


def test_bulk_with_data_has_pouch_and_liter_alias():
    out = repack_advice(D("5"), "liter", 48, D("0.3"), None)  # 5 L = 5000 ml >= ambang
    assert (out.reason, out.suggested_pouch_qty) == ("bulk_pack", D("0.5"))  # 600 ml -> 500 ml -> 0.5 L
    assert repack_advice(D("4.999"), "l", None, None, None).advice == "unknown"  # di bawah ambang


def test_pouch_too_small_and_other_uom():
    out = repack_advice(D("1000"), "g", 24, D("5"), None)  # 5 g/hari < pouch terkecil 10 g
    assert out.advice == "repack" and out.suggested_pouch_qty is None
    assert out.reasons == ("exceeds_opened_shelf_life", "pouch_too_small")
    pcs = repack_advice(D("100"), "pcs", 72, D("3.5"), None)  # 10,5 -> floor 10 pcs
    assert pcs.suggested_pouch_qty == D("10")
    tiny = repack_advice(D("100"), "pcs", 1, D("3"), None)  # 0,125 < 1
    assert tiny.suggested_pouch_qty is None and "pouch_too_small" in tiny.reasons


def test_as_dict_shape():
    out = repack_advice(D("1000"), "ml", 48, D("200"), None).as_dict()
    assert out == {
        "advice": "repack",
        "reason": "exceeds_opened_shelf_life",
        "reasons": ["exceeds_opened_shelf_life"],
        "suggested_pouch_qty": D("250"),
    }


# ---------------------------------------------------------------- paket per permintaan
@pytest.mark.parametrize(
    ("qty", "moq", "expected"),
    [
        (D("20"), 10, (D("2.0000"), False)),
        (D("25"), 10, (D("2.5000"), True)),
        (D("7"), None, (None, False)),
        (D("10"), 10, (D("1.0000"), False)),
    ],
)
def test_packages(qty, moq, expected):
    assert packages(qty, moq) == expected


def test_round_up_to_moq():
    assert round_up_to_moq(D("12"), 10) == D("20")
    assert round_up_to_moq(D("10"), 10) == D("10")
    assert round_up_to_moq(D("0.5"), 6) == D("6")
    assert round_up_to_moq(D("7.25"), None) == D("7.25")
