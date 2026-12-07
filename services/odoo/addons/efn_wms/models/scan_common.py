"""Helper bersama RPC layar ``efn_wms_scan`` (fit-gap G64 §6/W-09, spesifikasi UX docs/design/efn-wms-scan.md §6,
ADR-052 Proposed).

Aturan semua RPC ``efn_scan_*``:
- grup ``efn_wms.group_wms_operator`` (apply hitung stok: ``stock.group_stock_manager``), dicek lebih dulu;
- semua baca/tulis dengan hak user pemanggil (ACL + record rule CE), TANPA sudo untuk data bisnis; satu-satunya sudo
  adalah membaca ``ir.config_parameter`` (kebijakan, bukan data bisnis);
- dibatasi ke ``env.company``; id milik PT lain / tidak ada -> ``efn_wms:not_found`` netral;
- galat = ``UserError`` (``AccessError`` untuk hak) berawalan ``efn_wms:<kode> — `` agar klien memilih pesan §3;
  pesan tidak memuat detail internal (traceback, SQL, path).
"""

import math

from odoo import _, fields
from odoo.exceptions import AccessError, UserError

GROUP_OPERATOR = "efn_wms.group_wms_operator"
GROUP_SUPERVISOR = "efn_wms.group_wms_supervisor"
GROUP_STOCK_MANAGER = "stock.group_stock_manager"
INT32_MAX = 2**31 - 1
MAX_TEXT = 256
MAX_LINES = 500

# Kebijakan (ir.config_parameter, data noupdate di data/efn_wms_scan_data.xml). Default dipakai bila parameter hilang.
PARAM_BACKORDER = "efn_wms.backorder_default"  # Q-SM53: backorder | cancel
PARAM_LOT_CHANGE = "efn_wms.lot_change_allowed"  # W-14: ganti lot FEFO di bin yang sama
PARAM_OVER_RECEIPT = "efn_wms.over_receipt_tolerance_pct"  # toleransi terima lebih (%)
PARAM_BLIND_COUNT = "efn_wms.blind_count"  # Q-SM57
CONFIG_DEFAULTS = {
    PARAM_BACKORDER: "backorder",
    PARAM_LOT_CHANGE: "false",
    PARAM_OVER_RECEIPT: "0",
    PARAM_BLIND_COUNT: "true",
}

REASON_KINDS = [
    ("putaway", "Override bin putaway"),
    ("short_pick", "Kekurangan pick"),
    ("skip", "Lewati langkah pick"),
    ("count", "Hitung stok"),
    ("receive_over", "Terima kelebihan"),
]


def fail(code, message):
    """``UserError`` berkode untuk klien scan."""
    return UserError(f"efn_wms:{code} — {message}")


def check_group(env, group=GROUP_OPERATOR):
    if not env.user.has_group(group):
        raise AccessError(_("efn_wms:forbidden — Anda tidak punya hak untuk langkah ini. Hubungi supervisor."))


def to_int(value):
    """Id positif dari klien; selain itu ``efn_wms:bad_input``."""
    if isinstance(value, bool):
        raise fail("bad_input", _("Masukan tidak valid."))
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int) or not 0 < value <= INT32_MAX:
        raise fail("bad_input", _("Masukan tidak valid."))
    return value


def to_qty(value, allow_zero=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise fail("bad_qty", _("Isi jumlah lebih dari 0."))
    value = float(value)
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero) or value > 1e9:
        raise fail("bad_qty", _("Isi jumlah lebih dari 0."))
    return value


def to_text(value, limit=MAX_TEXT):
    if value in (None, False):
        return ""
    if not isinstance(value, str):
        raise fail("bad_input", _("Masukan tidak valid."))
    return value.strip()[:limit]


def server_time():
    return fields.Datetime.to_string(fields.Datetime.now())


def dt_string(value):
    return fields.Datetime.to_string(value) if value else False


def wms_config(env):
    icp = env["ir.config_parameter"].sudo()

    def get(key):
        return (icp.get_param(key) or CONFIG_DEFAULTS[key]).strip().lower()

    backorder = get(PARAM_BACKORDER)
    try:
        tolerance = float(get(PARAM_OVER_RECEIPT))
    except ValueError:
        tolerance = 0.0
    if not math.isfinite(tolerance) or tolerance < 0:
        tolerance = 0.0
    return {
        "backorder_default": backorder if backorder in ("backorder", "cancel") else "backorder",
        "lot_change_allowed": get(PARAM_LOT_CHANGE) == "true",
        "over_receipt_tolerance_pct": min(tolerance, 100.0),
        # Fail closed: hanya "false"/"0" yang mematikan blind count.
        "blind_count": get(PARAM_BLIND_COUNT) not in ("false", "0"),
    }


def ref(record):
    return {"id": record.id, "name": record.display_name} if record else False


def location_ref(location):
    if not location:
        return False
    return {
        "id": location.id,
        "name": location.display_name,
        "short_name": location.name,
        "barcode": location.barcode or False,
        "seq": location.efn_pick_sequence,
    }


def product_ref(product):
    if not product:
        return False
    return {
        "id": product.id,
        "name": product.display_name,
        "barcode": product.barcode or False,
        "tracking": product.tracking,
        "use_expiration_date": bool(product.use_expiration_date),
        "uom": product.uom_id.name,
    }


def lot_date(lot):
    expiry = lot.expiration_date if lot and "expiration_date" in lot._fields else False
    return fields.Date.to_string(fields.Datetime.context_timestamp(lot, expiry).date()) if expiry else False


def lot_ref(lot):
    if not lot:
        return False
    return {"id": lot.id, "name": lot.name, "expiration_date": lot_date(lot)}


def check_version(records, version):
    """Deteksi konflik: ``version`` = ``write_date`` maks yang dikirim server saat layar dibuka (None = lewati)."""
    if version in (None, False, ""):
        return
    current = records_version(records)
    if current and current != version:
        raise fail("conflict", _("Data berubah sejak layar dibuka. Muat ulang lalu ulangi langkah terakhir."))


def records_version(records):
    dates = [d for d in records.mapped("write_date") if d]
    return fields.Datetime.to_string(max(dates)) if dates else False


def reasons_for(env, kind):
    reasons = env["efn.wms.reason"].search(
        [("kind", "=", kind), ("company_id", "in", [env.company.id, False])], order="sequence, id"
    )
    return [{"code": r.code, "label": r.name, "needs_note": r.needs_note} for r in reasons]


def get_reason(env, kind, code, note):
    """Alasan sah untuk ``kind`` (data, bukan hardcode klien); catatan wajib bila ``needs_note``."""
    code = to_text(code, 64)
    reason = env["efn.wms.reason"].search(
        [("kind", "=", kind), ("code", "=", code), ("company_id", "in", [env.company.id, False])], limit=1
    )
    if not code or not reason:
        raise fail("bad_reason", _("Pilih alasan dari daftar."))
    note = to_text(note)
    if reason.needs_note and not note:
        raise fail("note_required", _("Alasan ini butuh catatan."))
    return reason, note


def assortment_rejection(env, moves):
    """Penolakan assortment (efn_assortment, keputusan tunggal ``_efn_assortment_allowed``) sebagai hasil netral
    untuk panel §3.1, atau None. Tidak ada override di layar operator."""
    if not moves or not env["stock.warehouse"]._efn_assortment_enforced():
        return None
    violations = moves._efn_assortment_violations()
    if not violations:
        return None
    move, outlet, reason = violations[0]
    base, _sep, capability_code = reason.partition(":")
    label = False
    if base == "missing_capability":
        capability = env["efn.assortment.capability"].search([("code", "=", capability_code)], limit=1)
        label = capability.name or capability_code
    return {
        "ok": False,
        "code": "assortment",
        "reason": base,
        "capability": capability_code or False,
        "label": label,
        "outlet": {"id": outlet.id, "code": outlet.code, "name": outlet.name},
        "product": product_ref(move.product_id),
        "server_time": server_time(),
    }


def backorder_outcome(pickings, config):
    """Perilaku sisa (short) menurut tipe operasi CE + kebijakan Q-SM53: ``created`` / ``cancelled``."""
    policy = pickings[:1].picking_type_id.create_backorder or "ask"
    if policy == "always":
        return "created"
    if policy == "never":
        return "cancelled"
    return "created" if config["backorder_default"] == "backorder" else "cancelled"


def is_child_of(location, parent):
    return bool(location and parent and (location.parent_path or "").startswith(parent.parent_path or "\0"))
