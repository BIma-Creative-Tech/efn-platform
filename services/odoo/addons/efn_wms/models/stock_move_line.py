"""W-06 key wave tanggal kirim + W-07 urutan pick (fit-gap G64 §5, ADR-052 Proposed).

OVERRIDE CE YANG RAPUH (risiko R-T usulan G64 §10): ``stock_picking_batch`` 19.0 ``stock.move.line``
``_auto_wave_lines_into_existing_waves`` memanggil ``line._is_potential_existing_wave_extra(wave)`` dan
``_auto_wave_lines_into_new_waves`` memanggil ``line._is_new_potential_line_extra(potential_line)``. Keduanya hook
ekstensi kosong (``return True``) yang diverifikasi di source branch 19.0 (23 Nov 2026). Bila upgrade minor mengganti
nama/alur, test ``efn_wms/tests/test_wave.py`` gagal (wave mencampur tanggal) — fase 1 manual tetap tersedia.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import scan_common as sc

_logger = logging.getLogger(__name__)


class StockMoveLine(models.Model):
    _inherit = "stock.move.line"

    efn_pick_skip_seq = fields.Integer(
        string="Urutan lewati (EFN)",
        copy=False,
        help="Langkah pick yang dilewati operator dipindah ke akhir rute (aplikasi scan, G64 §6). 0 = belum dilewati.",
    )
    efn_staged = fields.Boolean(
        string="Sudah di lane (EFN)",
        copy=False,
        help="Baris hasil pick sudah dipindai ke lane staging outlet (aplikasi scan, W-08).",
    )

    def _is_potential_existing_wave_extra(self, wave):
        if not super()._is_potential_existing_wave_extra(wave):
            return False
        dates = set(wave.move_line_ids.move_id.mapped("efn_delivery_date"))
        return not dates or dates == {self.move_id.efn_delivery_date}

    def _is_new_potential_line_extra(self, potential_line):
        if not super()._is_new_potential_line_extra(potential_line):
            return False
        return self.move_id.efn_delivery_date == potential_line.move_id.efn_delivery_date

    def _get_auto_wave_description(self, nearest_parent_location=False):
        description = super()._get_auto_wave_description(nearest_parent_location)
        delivery = self.move_id.efn_delivery_date
        if not delivery:
            return description
        tag = _("Kirim %s", delivery.isoformat())
        return f"{description}, {tag}" if description else tag

    def _efn_sorted_for_pick(self):
        """Urutan jalan picker: lokasi ber-``efn_pick_sequence`` (> 0) lebih dulu menurut nilainya, lalu nama lengkap
        lokasi; dalam satu lokasi per produk dan lot. Langkah yang dilewati (``efn_pick_skip_seq``) di akhir."""
        return self.sorted(
            key=lambda ml: (
                ml.efn_pick_skip_seq,
                not ml.location_id.efn_pick_sequence,
                ml.location_id.efn_pick_sequence,
                ml.location_id.complete_name or "",
                ml.product_id.id,
                ml.lot_id.name or "",
                ml.id,
            )
        )

    # ------------------------------------------------------------------ putaway (W-09, spesifikasi §4.3)
    @api.model
    def _efn_scan_stock_roots(self):
        """``lot_stock_id`` gudang company aktif (hak user)."""
        return self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)]).lot_stock_id

    def _efn_scan_is_putaway_line(self, roots):
        """Baris transfer internal dari luar Stock (Input/QC) ke dalam Stock gudang company aktif."""
        self.ensure_one()
        return bool(
            self.picking_id.picking_type_id.code == "internal"
            and self.location_id.usage == "internal"
            and not any(sc.is_child_of(self.location_id, root) for root in roots)
            and any(sc.is_child_of(self.location_dest_id, root) for root in roots)
        )

    @api.model
    def _efn_scan_putaway_lines(self, picking_id=None):
        roots = self._efn_scan_stock_roots()
        if not roots:
            return self.browse()
        domain = [
            ("company_id", "=", self.env.company.id),
            ("picking_id.picking_type_id.code", "=", "internal"),
            ("picking_id.state", "=", "assigned"),
            ("picked", "=", False),
            ("quantity", ">", 0),
            ("location_id.usage", "=", "internal"),
            ("location_dest_id", "child_of", roots.ids),
        ]
        if picking_id:
            domain.append(("picking_id", "=", sc.to_int(picking_id)))
        lines = self.search(domain, order="picking_id, id", limit=1000)
        return lines.filtered(lambda ml: ml._efn_scan_is_putaway_line(roots))

    @api.model
    def _efn_scan_zone_name(self, location, roots):
        """Nama zona = lokasi tepat di bawah Stock yang memuat ``location`` (mis. DRY), atau False."""
        for root in roots:
            if location != root and sc.is_child_of(location, root):
                ids = [int(part) for part in location.parent_path.strip("/").split("/")]
                if root.id in ids and ids.index(root.id) + 1 < len(ids):
                    return self.env["stock.location"].browse(ids[ids.index(root.id) + 1]).name
        return False

    @api.model
    def efn_scan_putaway_list(self, picking_id=None):
        """Baris menunggu simpan (Input -> Stock) + bin saran putaway CE (``location_dest_id``)."""
        sc.check_group(self.env)
        roots = self._efn_scan_stock_roots()
        return {
            "lines": [
                {
                    "move_line_id": ml.id,
                    "picking": {"id": ml.picking_id.id, "name": ml.picking_id.name},
                    "product": sc.product_ref(ml.product_id),
                    "lot": sc.lot_ref(ml.lot_id),
                    "lot_name": ml.lot_id.name or ml.lot_name or False,
                    "package": sc.ref(ml.package_id),
                    "quantity": ml.quantity,
                    "uom": ml.product_uom_id.name,
                    "from_location": sc.location_ref(ml.location_id),
                    "suggested_location": sc.location_ref(ml.location_dest_id),
                    "zone": self._efn_scan_zone_name(ml.location_dest_id, roots),
                    "version": sc.dt_string(ml.write_date),
                }
                for ml in self._efn_scan_putaway_lines(picking_id)
            ],
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_putaway_confirm(
        self, move_line_id, location_id, quantity=None, reason_code=None, note=None, version=None
    ):
        """Simpan baris ke bin. Bin saran -> langsung; bin lain -> divalidasi (di bawah tujuan move + storage category
        ``_check_can_be_used`` CE) lalu ``{ok: False, code: override_required, reasons}`` sampai alasan dikirim.
        Qty < sisa baris = simpan sebagian (sisa direservasi ulang CE). Picking divalidasi otomatis bila semua baris
        sudah disimpan."""
        sc.check_group(self.env)
        company = self.env.company
        roots = self._efn_scan_stock_roots()
        line = self.search([("id", "=", sc.to_int(move_line_id)), ("company_id", "=", company.id)], limit=1)
        if not line or not line._efn_scan_is_putaway_line(roots):
            raise sc.fail("not_found", _("Baris tidak ditemukan. Muat ulang daftar."))
        if line.picked or line.picking_id.state != "assigned":
            raise sc.fail("already_done", _("Baris ini sudah disimpan. Muat ulang daftar."))
        sc.check_version(line, version)
        location = self.env["stock.location"].search(
            [("id", "=", sc.to_int(location_id)), ("company_id", "=", company.id), ("usage", "=", "internal")],
            limit=1,
        )
        uom = line.product_uom_id
        qty = line.quantity if quantity in (None, False) else sc.to_qty(quantity)
        if uom.compare(qty, line.quantity) > 0:
            raise sc.fail("over_quantity", _("Jumlah melebihi sisa (%s). Kurangi jumlahnya.", line.quantity))
        if not location or not sc.is_child_of(location, line.move_id.location_dest_id):
            raise sc.fail("bin_invalid", _("Bin tidak bisa dipakai. Pilih bin lain atau pakai saran."))
        suggested = line.location_dest_id
        reason = None
        if location != suggested:
            product_qty = uom._compute_quantity(qty, line.product_id.uom_id)
            if not location._check_can_be_used(line.product_id, product_qty):
                raise sc.fail("bin_invalid", _("Bin tidak bisa dipakai. Pilih bin lain atau pakai saran."))
            if not reason_code:
                return {
                    "ok": False,
                    "code": "override_required",
                    "suggested_location": sc.location_ref(suggested),
                    "reasons": sc.reasons_for(self.env, "putaway"),
                    "server_time": sc.server_time(),
                }
            reason, note = sc.get_reason(self.env, "putaway", reason_code, note)
        rest = line.quantity - qty if uom.compare(qty, line.quantity) < 0 else 0.0
        line.write({"quantity": qty, "location_dest_id": location.id})
        remainder = self.browse()
        if rest:
            # Simpan sebagian: sisa menjadi baris baru belum disimpan (lokasi/lot/paket sama, bin saran semula);
            # create CE mereservasi ulang qty yang baru dilepas oleh write di atas.
            remainder = self.create(
                {
                    "move_id": line.move_id.id,
                    "picking_id": line.picking_id.id,
                    "company_id": line.company_id.id,
                    "product_id": line.product_id.id,
                    "product_uom_id": uom.id,
                    "location_id": line.location_id.id,
                    "location_dest_id": suggested.id,
                    "lot_id": line.lot_id.id,
                    "package_id": line.package_id.id,
                    "owner_id": line.owner_id.id,
                    "quantity": rest,
                }
            )
        line.picked = True
        # CE 19 bisa menandai baris baru picked mengikuti move (move.picked = ada baris picked): set eksplisit.
        remainder.picked = False
        picking = line.picking_id
        if reason:
            picking.message_post(
                body=_(
                    "Putaway %(product)s ke %(bin)s (saran %(suggested)s). Alasan: %(reason)s %(note)s",
                    product=line.product_id.display_name,
                    bin=location.display_name,
                    suggested=suggested.display_name,
                    reason=reason.name,
                    note=note,
                )
            )
        done = False
        # Simpan sebagian tidak pernah memvalidasi picking (sisa tetap terbuka di daftar putaway).
        if not rest and not picking.move_line_ids.filtered(lambda ml: not ml.picked):
            try:
                with self.env.cr.savepoint():
                    picking.with_context(skip_backorder=True).button_validate()
            except UserError as err:
                # Tetap tersimpan sebagai picked; supervisor memvalidasi dari Odoo.
                _logger.info("EFN WMS: validasi otomatis putaway %s ditunda: %s", picking.name, err)
            done = picking.state == "done"
        return {"ok": True, "picking_done": done, "server_time": sc.server_time()}
