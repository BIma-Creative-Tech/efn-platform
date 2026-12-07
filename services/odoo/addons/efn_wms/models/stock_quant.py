"""W-11 Cycle Count aplikasi scan (fit-gap G64 §6, docs/design/efn-wms-scan.md §4.6, ADR-052 Proposed).

Operator (blind count, Q-SM57) menulis ``inventory_quantity`` lewat ``create`` mode inventaris CE
(``inventory_mode=True``: quant dicari/dibuat CE, ``inventory_quantity_set`` + ``user_id`` + ``inventory_date``
terisi) dan **tidak pernah** apply. Quant lain di bin yang tidak terhitung = 0 (hitung penuh bin). Apply hanya
``stock.group_stock_manager`` (SoD) lewat ``efn_scan_count_apply`` -> ``action_apply_inventory`` CE; penyetuju tidak
boleh sama dengan pengirim hitungan (``user_id``), kode ``efn_wms:sod_self_apply`` (SEC-G64-02).

Catatan: CE 19 ``action_apply_inventory`` sendiri tidak memeriksa grup manager; cek ada di RPC ini. Operator yang
juga punya menu Physical Inventory CE tetap dibatasi oleh hak CE (di luar aplikasi scan).
"""

from datetime import timedelta

from odoo import _, api, fields, models

from . import scan_common as sc


class StockQuant(models.Model):
    _inherit = "stock.quant"

    @api.model
    def _efn_scan_due_date(self, location):
        """Tanggal jatuh tempo hitung. CE 19 ``_compute_next_inventory_date`` menggeser tanggal yang sudah lewat ke
        BESOK saat dihitung ulang, jadi keterlambatan dihitung dari ``last_inventory_date`` + frekuensi."""
        if location.last_inventory_date:
            return location.last_inventory_date + timedelta(days=location.cyclic_inventory_frequency)
        return location.next_inventory_date

    @api.model
    def _efn_scan_due_bins(self, zone=None, limit=200):
        """Bin daun (tanpa anak) internal company aktif dengan frekuensi hitung > 0 dan jatuh tempo <= hari ini."""
        today = fields.Date.context_today(self)
        domain = [
            ("company_id", "=", self.env.company.id),
            ("usage", "=", "internal"),
            ("cyclic_inventory_frequency", ">", 0),
            ("child_ids", "=", False),
        ]
        term = sc.to_text(zone, 64)
        if term:
            domain.append(("complete_name", "ilike", term))
        locations = (
            self.env["stock.location"]
            .search(domain)
            .filtered(lambda loc: (self._efn_scan_due_date(loc) or today) <= today)
        )
        ordered = locations.sorted(lambda loc: (not loc.efn_pick_sequence, loc.efn_pick_sequence, loc.complete_name))
        return ordered[:limit]

    @api.model
    def _efn_scan_count_location(self, location_id):
        location = self.env["stock.location"].search(
            [("id", "=", sc.to_int(location_id)), ("company_id", "=", self.env.company.id), ("usage", "=", "internal")],
            limit=1,
        )
        if not location:
            raise sc.fail("not_found", _("Lokasi ini bukan milik gudang Anda."))
        return location

    @api.model
    def efn_scan_count_list(self, zone=None):
        """Bin jatuh tempo (tanpa qty sistem bila blind count)."""
        sc.check_group(self.env)
        config = sc.wms_config(self.env)
        today = fields.Date.context_today(self)
        roots = self.env["stock.move.line"]._efn_scan_stock_roots()
        bins = []
        for location in self._efn_scan_due_bins(zone):
            quants = self.search([("location_id", "=", location.id)])
            item = {
                "location": sc.location_ref(location),
                "zone": self.env["stock.move.line"]._efn_scan_zone_name(location, roots),
                "due_days": (today - (self._efn_scan_due_date(location) or today)).days,
                "submitted": bool(quants.filtered("inventory_quantity_set")),
            }
            if not config["blind_count"]:
                item["system"] = [
                    {"product": sc.product_ref(q.product_id), "lot": sc.lot_ref(q.lot_id), "quantity": q.quantity}
                    for q in quants
                    if q.quantity
                ]
            bins.append(item)
        return {"bins": bins, "config": config, "server_time": sc.server_time()}

    @api.model
    def efn_scan_count_submit(self, location_id, lines=None, empty=False):
        """Kirim hitungan bin: ``lines`` = ``[{product_id, lot_id | lot_name, qty}]``; ``empty`` = bin kosong.

        Menulis ``inventory_quantity`` (mode inventaris CE) TANPA apply; produk di bin yang tidak dihitung = 0.
        Hasil ``{ok, recount_needed}`` tanpa angka sistem (blind)."""
        sc.check_group(self.env)
        location = self._efn_scan_count_location(location_id)
        lines = lines or []
        if not isinstance(lines, list) or len(lines) > sc.MAX_LINES:
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        if empty and lines:
            raise sc.fail("bad_input", _("Bin kosong tidak boleh berisi hitungan."))
        if not empty and not lines:
            raise sc.fail("bad_qty", _("Isi jumlah lebih dari 0."))
        company = self.env.company
        counted = {}
        for raw in lines:
            if not isinstance(raw, dict):
                raise sc.fail("bad_input", _("Masukan tidak valid."))
            product = self.env["product.product"].search(
                [("id", "=", sc.to_int(raw.get("product_id"))), ("company_id", "in", [company.id, False])], limit=1
            )
            if not product or not product.is_storable:
                raise sc.fail("unknown", _("Barcode tidak dikenal. Pindai ulang atau ketik kodenya."))
            qty = sc.to_qty(raw.get("qty"), allow_zero=True)
            lot = self.env["stock.lot"]
            if product.tracking != "none":
                lot = self.env["stock.picking.batch"]._efn_scan_lot(product, raw.get("lot_id"), raw.get("lot_name"))
                if not lot:
                    raise sc.fail("lot_required", _("Scan lot pada kemasan."))
            key = (product.id, lot.id)
            counted[key] = counted.get(key, 0.0) + qty

        Quant = self.with_context(inventory_mode=True)
        touched = self.browse()
        for (product_id, lot_id), qty in counted.items():
            touched |= Quant.create(
                {
                    "product_id": product_id,
                    "location_id": location.id,
                    "lot_id": lot_id or False,
                    "inventory_quantity": qty,
                }
            )
        others = Quant.search([("location_id", "=", location.id)]).filtered(
            lambda q: (q.product_id.id, q.lot_id.id) not in counted and (q.quantity or q.inventory_quantity_set)
        )
        if others:
            others.write({"inventory_quantity": 0.0})
            touched |= others
        # Nilai hitung sama dengan nilai lama (mis. 0) tidak memicu compute inventory_quantity_set: set eksplisit.
        touched.with_context(inventory_mode=True).write({"inventory_quantity_set": True, "user_id": self.env.user.id})
        return {"ok": True, "recount_needed": False, "server_time": sc.server_time()}

    @api.model
    def efn_scan_count_review(self, location_id):
        """Supervisor (``stock.group_stock_manager``): selisih sistem vs hitung di bin."""
        sc.check_group(self.env, sc.GROUP_STOCK_MANAGER)
        location = self._efn_scan_count_location(location_id)
        quants = self.search([("location_id", "=", location.id), ("inventory_quantity_set", "=", True)])
        return {
            "location": sc.location_ref(location),
            "lines": [
                {
                    "quant_id": q.id,
                    "product": sc.product_ref(q.product_id),
                    "lot": sc.lot_ref(q.lot_id),
                    "system_qty": q.quantity,
                    "counted_qty": q.inventory_quantity,
                    "diff": q.inventory_diff_quantity,
                    "counted_by": sc.ref(q.user_id),
                }
                for q in quants
            ],
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_count_apply(self, location_id):
        """Supervisor: terapkan hitungan bin (``action_apply_inventory`` CE). Konflik (quant usang) -> galat."""
        sc.check_group(self.env, sc.GROUP_STOCK_MANAGER)
        location = self._efn_scan_count_location(location_id)
        quants = self.search([("location_id", "=", location.id), ("inventory_quantity_set", "=", True)])
        if not quants:
            raise sc.fail("nothing_done", _("Belum ada hitungan untuk bin ini."))
        # SEC-G64-02: penghitung != penyetuju. ``user_id`` CE = pengirim hitungan (diisi efn_scan_count_submit).
        if quants.filtered(lambda q: q.user_id == self.env.user):
            raise sc.fail("sod_self_apply", _("Hitungan ini Anda kirim sendiri. Minta supervisor lain menerapkannya."))
        result = quants.action_apply_inventory()
        if isinstance(result, dict):
            raise sc.fail("conflict", _("Data berubah sejak dihitung. Hitung ulang bin ini."))
        return {"ok": True, "applied": len(quants), "server_time": sc.server_time()}
