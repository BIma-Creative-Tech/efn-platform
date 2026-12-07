"""W-09 layar Receive aplikasi scan (fit-gap G64 §6, docs/design/efn-wms-scan.md §4.2/§6, ADR-052 Proposed).

Memakai logika CE: baris ``stock.move.line`` (``lot_id``/``lot_name``, ``expiration_date``, ``quantity``,
``picked``), ``button_validate`` dengan ``skip_backorder`` + ``picking_ids_not_to_backorder`` (backorder diputuskan
di sini, bukan wizard), ``skip_expired`` setelah operator menerima peringatan ED (wizard
``expiry.picking.confirmation`` product_expiry diadaptasi menjadi ``pending_choice``). Semua dengan hak user, tanpa
sudo, dibatasi ``env.company``. Lihat ``scan_common`` untuk aturan galat.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import scan_common as sc

MAX_LOT_LEN = 64


class StockPicking(models.Model):
    _inherit = "stock.picking"

    # ------------------------------------------------------------------ helper
    @api.model
    def _efn_scan_receipt_domain(self):
        return [
            ("company_id", "=", self.env.company.id),
            ("picking_type_id.code", "=", "incoming"),
            ("state", "=", "assigned"),
        ]

    @api.model
    def _efn_scan_receipt_count(self):
        return self.search_count(self._efn_scan_receipt_domain())

    @api.model
    def _efn_scan_receipt(self, picking_id):
        picking = self.search(
            [
                ("id", "=", sc.to_int(picking_id)),
                ("company_id", "=", self.env.company.id),
                ("picking_type_id.code", "=", "incoming"),
            ],
            limit=1,
        )
        if not picking:
            raise sc.fail("not_found", _("Dokumen tidak ditemukan. Muat ulang daftar."))
        if picking.state != "assigned":
            raise sc.fail("already_done", _("Dokumen ini sudah selesai atau belum siap. Muat ulang daftar."))
        return picking

    def _efn_scan_receipt_payload(self):
        self.ensure_one()
        lines = []
        for move in self.move_ids.filtered(lambda m: m.state not in ("cancel", "done")):
            picked = move.move_line_ids.filtered("picked")
            lines.append(
                {
                    "move_id": move.id,
                    "product": sc.product_ref(move.product_id),
                    "uom": move.product_uom.name,
                    "demand": move.product_uom_qty,
                    "done": sum(ml.product_uom_id._compute_quantity(ml.quantity, move.product_uom) for ml in picked),
                    "lots": [
                        {
                            "lot_name": ml.lot_id.name or ml.lot_name or False,
                            "quantity": ml.quantity,
                            "expiration_date": sc.lot_date(ml.lot_id)
                            or (fields.Date.to_string(ml.expiration_date.date()) if ml.expiration_date else False),
                        }
                        for ml in picked
                    ],
                }
            )
        return {
            "picking": {
                "id": self.id,
                "name": self.name,
                "partner": self.partner_id.display_name or False,
                "origin": self.origin or False,
                "state": self.state,
                "write_date": sc.dt_string(self.write_date),
            },
            "lines": lines,
            "config": sc.wms_config(self.env),
            "server_time": sc.server_time(),
        }

    # ------------------------------------------------------------------ RPC
    @api.model
    def efn_scan_receive_list(self, limit=50, offset=0, search=None):
        """Picking ``incoming`` siap terima (company aktif)."""
        sc.check_group(self.env)
        limit = min(max(int(limit or 50), 1), 200) if isinstance(limit, int) else 50
        offset = max(int(offset or 0), 0) if isinstance(offset, int) else 0
        domain = self._efn_scan_receipt_domain()
        term = sc.to_text(search, 64)
        if term:
            domain += [
                "|",
                "|",
                ("name", "ilike", term),
                ("origin", "ilike", term),
                ("partner_id.name", "ilike", term),
            ]
        pickings = self.search(domain, limit=limit, offset=offset, order="scheduled_date, id")
        return {
            "pickings": [
                {
                    "id": p.id,
                    "name": p.name,
                    "partner": p.partner_id.display_name or False,
                    "origin": p.origin or False,
                    "scheduled_date": sc.dt_string(p.scheduled_date),
                    "line_count": len(p.move_ids.filtered(lambda m: m.state != "cancel")),
                    "state": p.state,
                    "write_date": sc.dt_string(p.write_date),
                }
                for p in pickings
            ],
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_receive_open(self, picking_id=None, barcode=None):
        """Buka dokumen per id atau barcode dokumen (nama picking / referensi PO di ``origin``)."""
        sc.check_group(self.env)
        if picking_id:
            return self._efn_scan_receipt(picking_id)._efn_scan_receipt_payload()
        code = sc.to_text(barcode, 128)
        if not code:
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        picking = self.search(self._efn_scan_receipt_domain() + [("name", "=", code)], limit=1) or self.search(
            self._efn_scan_receipt_domain() + [("origin", "=", code)], limit=1, order="scheduled_date, id"
        )
        if not picking:
            raise sc.fail("unknown", _("Barcode tidak dikenal. Pindai ulang atau ketik kodenya."))
        return picking._efn_scan_receipt_payload()

    @api.model
    def efn_scan_receive_set(
        self,
        picking_id,
        product_id,
        quantity,
        move_id=None,
        lot_name=None,
        expiration_date=None,
        mode="set",
    ):
        """Tulis qty diterima untuk produk (+lot/ED) di dokumen. ``mode`` = ``set`` (ganti) atau ``add`` (tambah).

        Mengembalikan payload dokumen + ``warnings`` (``over``), atau hasil penolakan assortment ``{ok: False, code:
        "assortment", ...}`` tanpa menulis."""
        sc.check_group(self.env)
        picking = self._efn_scan_receipt(picking_id)
        product_id = sc.to_int(product_id)
        if mode not in ("set", "add"):
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        qty = sc.to_qty(quantity, allow_zero=(mode == "set"))
        moves = picking.move_ids.filtered(lambda m: m.state not in ("cancel", "done") and m.product_id.id == product_id)
        if move_id:
            moves = moves.filtered(lambda m: m.id == sc.to_int(move_id))
        move = moves[:1]
        if not move:
            raise sc.fail("product_not_in_document", _("Produk tidak ada di dokumen ini."))
        rejection = sc.assortment_rejection(self.env, move)
        if rejection:
            return rejection
        product = move.product_id
        lot, lot_name, expiry = self._efn_scan_receive_lot(product, lot_name, expiration_date, move)
        if lot_name and not lot and not picking.picking_type_id.use_create_lots:
            raise sc.fail("lot_unknown", _("Lot tidak dikenal untuk produk ini. Laporkan ke supervisor."))

        picked = move.move_line_ids.filtered("picked")
        if product.tracking == "none":
            line = picked[:1]
        else:
            line = picked.filtered(
                lambda ml: (lot and ml.lot_id == lot) or (not ml.lot_id and ml.lot_name == lot_name)
            )[:1]
        new_qty = qty if mode == "set" else (line.quantity if line else 0.0) + qty
        if product.tracking == "serial" and new_qty > 1:
            raise sc.fail("serial_qty", _("Produk ber-nomor seri: satu nomor seri per unit."))

        done_other = sum(ml.quantity for ml in picked - line)
        tolerance = sc.wms_config(self.env)["over_receipt_tolerance_pct"]
        max_allowed = move.product_uom_qty * (1 + tolerance / 100.0)
        if move.product_uom.compare(done_other + new_qty, max_allowed) > 0:
            remaining = max(max_allowed - done_other, 0.0)
            raise sc.fail("over_receipt", _("Jumlah melebihi sisa (%s). Kurangi jumlahnya.", remaining))

        if move.product_uom.compare(new_qty, 0.0) <= 0:
            if line:
                line.unlink()
        else:
            vals = {"quantity": new_qty, "picked": True}
            if product.tracking != "none":
                vals.update({"lot_id": lot.id} if lot else {"lot_id": False, "lot_name": lot_name})
                if not lot and expiry:
                    vals["expiration_date"] = expiry
            if line:
                line.write(vals)
            else:
                blank = move.move_line_ids.filtered(lambda ml: not ml.picked and not ml.lot_id and not ml.lot_name)[:1]
                if blank:
                    blank.write(vals)
                else:
                    self.env["stock.move.line"].create(
                        dict(
                            vals,
                            move_id=move.id,
                            picking_id=picking.id,
                            company_id=picking.company_id.id,
                            product_id=product.id,
                            product_uom_id=move.product_uom.id,
                            location_id=move.location_id.id,
                            location_dest_id=move.location_dest_id._get_putaway_strategy(product, quantity=new_qty).id,
                        )
                    )
        warnings = []
        if move.product_uom.compare(done_other + new_qty, move.product_uom_qty) > 0:
            warnings.append("over")
        return dict(picking._efn_scan_receipt_payload(), ok=True, warnings=warnings)

    @api.model
    def _efn_scan_receive_lot(self, product, lot_name, expiration_date, move):
        """(lot ada atau kosong, nama lot, ED datetime) untuk produk ber-tracking; wajib lot (+ED bila ber-ED).

        Lot baru yang sudah dipindai di dokumen ini (baris picked ber-``lot_name`` + ED) memakai ED baris itu, sehingga
        scan berikutnya (hitung dengan scan / koreksi qty) tidak perlu mengisi ED lagi."""
        if product.tracking == "none":
            return self.env["stock.lot"], False, False
        name = sc.to_text(lot_name, MAX_LOT_LEN)
        if not name:
            raise sc.fail("lot_required", _("Scan lot/ED pada kemasan atau isi lot."))
        lot = self.env["stock.lot"].search(
            [
                ("name", "=", name),
                ("product_id", "=", product.id),
                ("company_id", "in", [self.env.company.id, False]),
            ],
            limit=1,
        )
        expiry = False
        if expiration_date:
            try:
                expiry = fields.Datetime.to_datetime(fields.Date.to_date(sc.to_text(expiration_date, 10)))
            except (TypeError, ValueError) as err:
                raise sc.fail("bad_date", _("Tanggal kedaluwarsa tidak valid.")) from err
        if not lot and not expiry:
            scanned = move.move_line_ids.filtered(
                lambda ml: ml.picked and not ml.lot_id and ml.lot_name == name and ml.expiration_date
            )[:1]
            expiry = scanned.expiration_date or False
        if product.use_expiration_date and not lot and not expiry:
            raise sc.fail("expiry_required", _("Isi tanggal kedaluwarsa (ED) untuk lot baru."))
        return lot, name, expiry

    @api.model
    def efn_scan_receive_validate(self, picking_id, backorder=None, accept_expired=False):
        """Selesaikan penerimaan. ``backorder`` = ``create``/``none`` (hanya dipakai bila tipe operasi ``ask``);
        ``accept_expired`` = operator menerima peringatan ED. Hasil ``{done, backorder}`` atau ``{done: False,
        pending_choice: {kind, options, default}}``."""
        sc.check_group(self.env)
        picking = self._efn_scan_receipt(picking_id)
        if backorder not in (None, False, "create", "none"):
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        if not picking.move_line_ids.filtered(lambda ml: ml.picked and ml.quantity > 0):
            raise sc.fail("nothing_done", _("Belum ada barang yang diterima. Scan produk dulu."))
        # Qty yang tidak dipindai = tidak diterima (CE menandai picked otomatis bila tidak ada yang picked).
        picking.move_line_ids.filtered(lambda ml: not ml.picked).unlink()
        moves = picking.move_ids.filtered(lambda m: m.state not in ("cancel", "done"))
        short = any(m.product_uom.compare(m.quantity, m.product_uom_qty) < 0 for m in moves)
        policy = picking.picking_type_id.create_backorder
        config = sc.wms_config(self.env)
        if short and policy == "ask" and backorder not in ("create", "none"):
            return {
                "done": False,
                "pending_choice": {
                    "kind": "backorder",
                    "options": ["create", "none"],
                    "default": "create" if config["backorder_default"] == "backorder" else "none",
                },
                "server_time": sc.server_time(),
            }
        ctx = {"skip_backorder": True}
        if short and policy == "ask" and backorder == "none":
            ctx["picking_ids_not_to_backorder"] = picking.ids
        if accept_expired:
            ctx["skip_expired"] = True
        try:
            result = picking.with_context(**ctx).button_validate()
        except UserError as err:
            message = str(err.args[0] if err.args else "")
            if message.startswith("efn_wms:"):
                raise
            raise sc.fail("validate_blocked", message[:500]) from err
        if isinstance(result, dict) and result.get("res_model") == "expiry.picking.confirmation":
            return {
                "done": False,
                "pending_choice": {"kind": "expiry", "options": ["accept", "cancel"], "default": "cancel"},
                "server_time": sc.server_time(),
            }
        if picking.state != "done":
            raise sc.fail("validate_blocked", _("Penerimaan belum bisa diselesaikan. Laporkan ke supervisor."))
        backorder_picking = self.search([("backorder_id", "=", picking.id)], limit=1)
        return {
            "done": True,
            "backorder": {"id": backorder_picking.id, "name": backorder_picking.name} if backorder_picking else False,
            "server_time": sc.server_time(),
        }
