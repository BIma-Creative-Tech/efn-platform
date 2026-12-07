"""W-07 urutan pick per lokasi + W-10 resolver scan (fit-gap G64 §2/§6, ADR-052 Proposed).

``efn_pick_sequence``: default diturunkan dari konvensi nama bin ``ZONA-LORONG-BAY[-LEVEL]`` (mis. ``DRY-A-01-02``):
lorong (huruf A=1..Z=26, AA=27.., atau angka) x 1.000.000 + bay x 1.000 + level. Nama di luar konvensi -> 0 (= ikut
``complete_name``). Bisa diubah manual; dihitung ulang bila nama lokasi berubah.

``efn_scan_resolve(barcode)``: RPC untuk aplikasi scan ``efn_wms_scan`` (G64 §6). Hanya grup WMS Operator. Semua
pencarian memakai hak user pemanggil (ACL + record rule CE, tanpa sudo) DAN dibatasi ke ``env.company``; barcode milik
PT lain atau tidak dikenal -> hasil netral ``{"type": "unknown"}`` (tidak membocorkan keberadaan data PT lain).
"""

import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from . import scan_common as sc

GROUP_OPERATOR = "efn_wms.group_wms_operator"
MAX_BARCODE_LEN = 128
INT32_MAX = 2**31 - 1
PICK_NAME_RE = re.compile(r"^[A-Za-z0-9]+-([A-Za-z]{1,3}|\d{1,4})-(\d{1,3})(?:-(\d{1,3}))?$")


def pick_sequence_from_name(name):
    """Urutan pick dari nama bin ``ZONA-LORONG-BAY[-LEVEL]``; 0 bila nama di luar konvensi atau melebihi int32."""
    match = PICK_NAME_RE.match((name or "").strip())
    if not match:
        return 0
    aisle_raw, bay, level = match.group(1), int(match.group(2)), int(match.group(3) or 0)
    if aisle_raw.isdigit():
        aisle = int(aisle_raw)
    else:
        aisle = 0
        for char in aisle_raw.upper():
            aisle = aisle * 26 + (ord(char) - ord("A") + 1)
    sequence = aisle * 1_000_000 + bay * 1_000 + level
    return sequence if 0 < sequence <= INT32_MAX else 0


def _unknown():
    return {
        "type": "unknown",
        "location": False,
        "package": False,
        "product": False,
        "lot": False,
        "lot_name": False,
        "quantity": False,
        "expiration_date": False,
    }


class StockLocation(models.Model):
    _inherit = "stock.location"

    efn_pick_sequence = fields.Integer(
        string="Urutan pick (EFN)",
        compute="_compute_efn_pick_sequence",
        store=True,
        readonly=False,
        index=True,
        help="Urutan jalan picker di dalam zona (G64 W-07). Default dari nama ZONA-LORONG-BAY-LEVEL; 0 = ikut nama "
        "lengkap lokasi.",
    )

    @api.depends("name")
    def _compute_efn_pick_sequence(self):
        for location in self:
            location.efn_pick_sequence = pick_sequence_from_name(location.name)

    # ------------------------------------------------------------------ scan: home + alasan
    @api.model
    def efn_scan_home(self):
        """Daftar tugas Home (spesifikasi §4.1): penghitung per tugas, hak, kebijakan, PT/gudang aktif."""
        sc.check_group(self.env)
        env = self.env
        company = env.company
        user = env.user
        Batch = env["stock.picking.batch"]
        waves = Batch._efn_scan_open_waves()
        mine = waves.filtered(lambda w: w.user_id == user)
        tasks = [
            {"task": "receive", "count": env["stock.picking"]._efn_scan_receipt_count(), "hint": ""},
            {"task": "putaway", "count": len(env["stock.move.line"]._efn_scan_putaway_lines()), "hint": ""},
            {
                "task": "pick",
                "count": len(waves.filtered(lambda w: not w.user_id or w.user_id == user)),
                "hint": str(len(mine)) if mine else "",
            },
            {"task": "stage", "count": len(Batch._efn_scan_unstaged_lines(waves)), "hint": ""},
            {"task": "count", "count": len(env["stock.quant"]._efn_scan_due_bins()), "hint": ""},
        ]
        warehouses = env["stock.warehouse"].search([("company_id", "=", company.id)], order="sequence, id")
        return {
            "user": {"id": user.id, "name": user.name},
            "company": {"id": company.id, "name": company.name},
            "warehouses": [{"id": w.id, "code": w.code, "name": w.name} for w in warehouses],
            "tasks": tasks,
            "rights": {
                "can_receive": True,
                "can_putaway": True,
                "can_pick": True,
                "can_stage": True,
                "can_count": True,
                "is_supervisor": user.has_group(sc.GROUP_SUPERVISOR),
                "can_apply_count": user.has_group(sc.GROUP_STOCK_MANAGER),
            },
            "config": sc.wms_config(env),
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_override_reasons(self, kind):
        """Alasan ``{code, label, needs_note}`` untuk ``kind`` (putaway/short_pick/skip/count/receive_over)."""
        sc.check_group(self.env)
        if kind not in dict(sc.REASON_KINDS):
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        return sc.reasons_for(self.env, kind)

    # ------------------------------------------------------------------ scan: resolver
    @api.model
    def efn_scan_resolve(self, barcode):
        """Barcode lokasi / paket / produk / GS1 (01)(10)(17)(30|37|310x)(414)(00) / nama lot unik -> dict.

        Kunci: ``type`` (location|package|product|gs1|lot|unknown), ``location``/``package``/``product``/``lot``
        (``{"id", "name"}`` atau False; produk + ``tracking``), ``lot_name``, ``quantity``, ``expiration_date`` (ISO).
        """
        if not self.env.user.has_group(GROUP_OPERATOR):
            raise AccessError(_("efn_wms:operator_only — hanya WMS Operator yang bisa memakai resolver scan."))
        if not isinstance(barcode, str):
            return _unknown()
        code = barcode.strip()
        if not code or len(code) > MAX_BARCODE_LEN:
            return _unknown()
        company = self.env.company
        result = _unknown()

        location = self._efn_scan_location(code, company)
        if location:
            return dict(result, type="location", location=self._efn_scan_ref(location))
        package = self._efn_scan_package(code, company)
        if package:
            return dict(result, type="package", package=self._efn_scan_ref(package))
        product = self._efn_scan_product([code], company)
        if product:
            return dict(result, type="product", product=self._efn_scan_product_ref(product))
        parsed = self._efn_scan_gs1(code, company)
        if parsed:
            return parsed
        lots = self.env["stock.lot"].search([("name", "=", code), ("company_id", "in", [company.id, False])], limit=2)
        if len(lots) == 1:
            return dict(
                result,
                type="lot",
                lot=self._efn_scan_ref(lots),
                lot_name=lots.name,
                product=self._efn_scan_product_ref(lots.product_id),
                expiration_date=self._efn_scan_date(lots),
            )
        return result

    @api.model
    def _efn_scan_ref(self, record):
        return {"id": record.id, "name": record.display_name}

    @api.model
    def _efn_scan_product_ref(self, product):
        return {"id": product.id, "name": product.display_name, "tracking": product.tracking}

    @api.model
    def _efn_scan_date(self, lot):
        expiry = lot.expiration_date if "expiration_date" in lot._fields else False
        return fields.Date.to_string(fields.Datetime.context_timestamp(lot, expiry).date()) if expiry else False

    @api.model
    def _efn_scan_location(self, code, company):
        return self.search([("barcode", "=", code), ("company_id", "=", company.id)], limit=1)

    @api.model
    def _efn_scan_package(self, code, company):
        model = "stock.package" if "stock.package" in self.env else "stock.quant.package"
        return self.env[model].search([("name", "=", code), ("company_id", "in", [company.id, False])], limit=1)

    @api.model
    def _efn_scan_product(self, codes, company):
        # skip_preprocess_gs1: pencarian barcode persis (barcodes_gs1_nomenclature menulis ulang domain barcode bila
        # nomenklatur company GS1); GTIN-14 berawalan 0 juga dicocokkan ke EAN-13.
        candidates = set()
        for code in codes:
            candidates.add(code)
            if len(code) == 14 and code.startswith("0"):
                candidates.add(code[1:])
        return (
            self.env["product.product"]
            .with_context(skip_preprocess_gs1=True)
            .search([("barcode", "in", sorted(candidates)), ("company_id", "in", [company.id, False])], limit=1)
        )

    @api.model
    def _efn_scan_gs1(self, code, company):
        """Hasil ``gs1`` bila nomenklatur company GS1 dan barcode terurai penuh; selain itu None."""
        nomenclature = company.nomenclature_id
        if not nomenclature or not nomenclature.is_gs1_nomenclature:
            return None
        try:
            parts = nomenclature.parse_barcode(code)
        except (UserError, ValidationError, ValueError):
            return None
        if not isinstance(parts, list) or not parts:
            return None
        result = dict(_unknown(), type="gs1")
        for part in parts:
            kind, value = part.get("type"), part.get("value")
            if value in (None, False, ""):
                continue
            if kind == "product":
                product = self._efn_scan_product([str(value)], company)
                if product:
                    result["product"] = self._efn_scan_product_ref(product)
            elif kind == "lot":
                result["lot_name"] = str(value)
            elif kind == "expiration_date":
                result["expiration_date"] = fields.Date.to_string(value)
            elif kind == "quantity":
                result["quantity"] = float(value)
            elif kind in ("location", "location_dest") and not result["location"]:
                location = self._efn_scan_location(str(value), company)
                if location:
                    result["location"] = self._efn_scan_ref(location)
            elif kind == "package":
                package = self._efn_scan_package(str(value), company)
                if package:
                    result["package"] = self._efn_scan_ref(package)
        if result["lot_name"] and result["product"]:
            lot = self.env["stock.lot"].search(
                [
                    ("name", "=", result["lot_name"]),
                    ("product_id", "=", result["product"]["id"]),
                    ("company_id", "in", [company.id, False]),
                ],
                limit=1,
            )
            if lot:
                result["lot"] = self._efn_scan_ref(lot)
                if not result["expiration_date"]:
                    result["expiration_date"] = self._efn_scan_date(lot)
        if not any(result[key] for key in ("product", "lot_name", "location", "package")):
            return None
        return result
