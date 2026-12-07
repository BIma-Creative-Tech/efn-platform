"""W-06: rilis wave draft saat cut-off (fit-gap G64 §5, ADR-052 Proposed; Q-SM51 default: otomatis tepat di cut-off).

Rilis = ``stock.picking.batch.action_confirm`` CE (draft -> in_progress). Setelah rilis, ``_auto_wave`` CE tidak lagi
mencocokkan wave itu (hanya wave ``draft`` bila ``batch_auto_confirm=False``), sehingga baris yang dipesan sesudahnya
masuk wave draft baru. Wave tanpa cut-off (transfer manual) tidak disentuh.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import scan_common as sc

_logger = logging.getLogger(__name__)


class StockPickingBatch(models.Model):
    _inherit = "stock.picking.batch"

    efn_delivery_date = fields.Date(string="Tanggal kirim (EFN)", compute="_compute_efn_delivery")
    efn_cutoff_at = fields.Datetime(string="Cut-off (EFN)", compute="_compute_efn_delivery")

    @api.depends("picking_ids.move_ids.efn_delivery_date", "picking_ids.move_ids.efn_cutoff_at")
    def _compute_efn_delivery(self):
        for batch in self:
            moves = batch.picking_ids.move_ids
            dates = [d for d in moves.mapped("efn_delivery_date") if d]
            cutoffs = [c for c in moves.mapped("efn_cutoff_at") if c]
            batch.efn_delivery_date = min(dates) if dates else False
            batch.efn_cutoff_at = min(cutoffs) if cutoffs else False

    def _efn_pick_lines(self):
        """Baris wave dalam urutan jalan picker (W-07), untuk layar scan dan laporan."""
        self.ensure_one()
        return self.move_line_ids._efn_sorted_for_pick()

    @api.model
    def _cron_efn_release_waves(self, now=None):
        """Wave draft yang cut-off paling awal barisnya <= ``now`` -> ``action_confirm`` CE. Mengembalikan wave yang
        dirilis. Satu wave gagal tidak menghentikan yang lain."""
        now = now or fields.Datetime.now()
        waves = self.sudo().search(
            [
                ("is_wave", "=", True),
                ("state", "=", "draft"),
                ("picking_ids.move_ids.efn_cutoff_at", "<=", now),
            ],
            order="id",
        )
        released = self.browse()
        for wave in waves:
            try:
                with self.env.cr.savepoint():
                    wave.with_company(wave.company_id).action_confirm()
            except (UserError, ValidationError) as err:
                _logger.warning("EFN WMS: wave %s gagal dirilis saat cut-off: %s", wave.name, err)
                continue
            released |= wave
        return released

    # ------------------------------------------------------------------ scan: helper (W-09, spesifikasi §4.4/§4.5)
    @api.model
    def _efn_scan_open_waves(self):
        return self.search(
            [("company_id", "=", self.env.company.id), ("is_wave", "=", True), ("state", "=", "in_progress")],
            order="scheduled_date, id",
        )

    @api.model
    def _efn_scan_wave(self, batch_id, claimed=True):
        batch = self.search(
            [("id", "=", sc.to_int(batch_id)), ("company_id", "=", self.env.company.id), ("is_wave", "=", True)],
            limit=1,
        )
        if not batch:
            raise sc.fail("not_found", _("Wave tidak ditemukan. Muat ulang daftar."))
        if batch.state != "in_progress":
            raise sc.fail("already_done", _("Wave ini sudah selesai atau belum dirilis. Muat ulang daftar."))
        if claimed and batch.user_id != self.env.user:
            raise sc.fail("not_claimed", _("Ambil wave ini dulu sebelum memindai."))
        return batch

    def _efn_scan_active_lines(self):
        return self.move_line_ids.filtered(lambda ml: ml.state not in ("done", "cancel"))

    @api.model
    def _efn_scan_pending(self, lines):
        return lines.filtered(lambda ml: not ml.picked and ml.quantity > 0)

    @api.model
    def _efn_scan_unstaged_lines(self, waves):
        return waves.move_line_ids.filtered(
            lambda ml: ml.state not in ("done", "cancel") and ml.picked and ml.quantity > 0 and not ml.efn_staged
        )

    def _efn_scan_steps(self):
        """``[(step_id, lines)]`` urut jalan picker (W-07); satu langkah = (lokasi, produk, lot) lintas outlet."""
        self.ensure_one()
        groups = {}
        for line in self._efn_scan_active_lines()._efn_sorted_for_pick():
            if not line.picked and line.quantity <= 0:
                continue
            key = f"{line.location_id.id}-{line.product_id.id}-{line.lot_id.id or 0}"
            groups[key] = groups.get(key, self.env["stock.move.line"]) | line
        return list(groups.items())

    def _efn_scan_step_lines(self, step_id):
        """Baris belum diambil untuk ``step_id``; langkah sudah dikerjakan/hilang -> ``efn_wms:step_gone``."""
        if not isinstance(step_id, str) or len(step_id) > 64:
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        for key, lines in self._efn_scan_steps():
            if key == step_id:
                pending = self._efn_scan_pending(lines)
                if pending:
                    return pending
        raise sc.fail("step_gone", _("Langkah ini sudah dikerjakan. Layar dimuat ulang."))

    @api.model
    def _efn_scan_outlet(self, line):
        outlet = line.move_id._efn_target_warehouse()
        return {"id": outlet.id, "code": outlet.code, "name": outlet.name} if outlet else False

    def _efn_scan_wave_ref(self):
        self.ensure_one()
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or False,
            "user": sc.ref(self.user_id),
            "write_date": sc.dt_string(self.write_date),
        }

    def _efn_scan_pick_summary(self):
        self.ensure_one()
        lines = self._efn_scan_active_lines()
        moves = lines.move_id
        return {
            "target_qty": sum(moves.mapped("product_uom_qty")),
            "picked_qty": sum(lines.filtered("picked").mapped("quantity")),
            "short_lines": len(moves.filtered(lambda m: m.product_uom.compare(m.quantity, m.product_uom_qty) < 0)),
            "steps": len(self._efn_scan_steps()),
        }

    @api.model
    def _efn_scan_lot(self, product, lot_id, lot_name):
        domain = [("product_id", "=", product.id), ("company_id", "in", [self.env.company.id, False])]
        if lot_id:
            return self.env["stock.lot"].search(domain + [("id", "=", sc.to_int(lot_id))], limit=1)
        name = sc.to_text(lot_name, 64)
        return self.env["stock.lot"].search(domain + [("name", "=", name)], limit=1) if name else self.env["stock.lot"]

    @api.model
    def _efn_scan_lot_swappable(self, lot, location, product, qty):
        """Lot pengganti di bin yang sama: belum lewat ``removal_date`` dan stok bebas cukup (W-14 penuh menyusul)."""
        removal = lot.removal_date if "removal_date" in lot._fields else False
        if removal and removal <= fields.Datetime.now():
            return False
        available = self.env["stock.quant"]._get_available_quantity(product, location, lot_id=lot, strict=True)
        return product.uom_id.compare(available, qty) >= 0

    # ------------------------------------------------------------------ scan: RPC wave pick
    @api.model
    def efn_scan_pick_waves(self, zone=None):
        """Wave ``in_progress`` company aktif (milik saya lebih dulu); wave orang lain tampil dengan pemegangnya."""
        sc.check_group(self.env)
        user = self.env.user
        term = sc.to_text(zone, 64).lower()
        result = []
        for wave in self._efn_scan_open_waves():
            label = wave.description or wave.name
            if term and term not in label.lower():
                continue
            pending = self._efn_scan_pending(wave._efn_scan_active_lines())
            result.append(
                dict(
                    wave._efn_scan_wave_ref(),
                    zone=label,
                    delivery_date=fields.Date.to_string(wave.efn_delivery_date) if wave.efn_delivery_date else False,
                    cutoff_at=sc.dt_string(wave.efn_cutoff_at),
                    line_count=len(pending),
                    qty=sum(pending.mapped("quantity")),
                    mine=wave.user_id == user,
                )
            )
        result.sort(key=lambda w: (not w["mine"], w["delivery_date"] or "9999-12-31", w["id"]))
        return {"waves": result, "server_time": sc.server_time()}

    @api.model
    def efn_scan_pick_claim(self, batch_id):
        """Tetapkan ``user_id`` wave = saya; wave yang dipegang orang lain -> ``efn_wms:taken``."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id, claimed=False)
        if batch.user_id and batch.user_id != self.env.user:
            raise sc.fail("taken", _("Dokumen ini dipegang %s. Muat ulang daftar.", batch.user_id.name))
        if not batch.user_id:
            batch.user_id = self.env.user
        return {
            "wave": batch._efn_scan_wave_ref(),
            "claimed_by": sc.ref(batch.user_id),
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_pick_next(self, batch_id):
        """Langkah berikutnya menurut ``efn_pick_sequence`` (lalu nama lokasi) atau ``{done: True, summary}``."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id)
        steps = batch._efn_scan_steps()
        pending = [(key, self._efn_scan_pending(lines)) for key, lines in steps]
        pending = [(key, lines) for key, lines in pending if lines]
        if not pending:
            return {"done": True, "summary": batch._efn_scan_pick_summary(), "server_time": sc.server_time()}
        step_id, lines = pending[0]
        first = lines[0]
        return {
            "done": False,
            "step": {
                "step_id": step_id,
                "location": sc.location_ref(first.location_id),
                "product": sc.product_ref(first.product_id),
                "lot": sc.lot_ref(first.lot_id),
                "expiration_date": sc.lot_date(first.lot_id),
                "qty_target": sum(lines.mapped("quantity")),
                "uom": first.product_uom_id.name,
                "per_outlet": [
                    {
                        "move_line_id": line.id,
                        "outlet": self._efn_scan_outlet(line),
                        "picking": line.picking_id.name,
                        "quantity": line.quantity,
                    }
                    for line in lines.sorted("id")
                ],
                "index": len(steps) - len(pending) + 1,
                "total": len(steps),
                "version": sc.records_version(lines),
            },
            "wave": batch._efn_scan_wave_ref(),
            "config": sc.wms_config(self.env),
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_pick_confirm(
        self,
        batch_id,
        step_id,
        location_id,
        product_id,
        quantity,
        lot_id=None,
        lot_name=None,
        short_reason_code=None,
        note=None,
        lot_override=False,
        version=None,
    ):
        """Konfirmasi ambil satu langkah. Qty dibagi ke baris per outlet berurutan; qty < target = short pick (alasan
        wajib, dicatat di chatter wave; sisa mengikuti ``backorder`` CE + kebijakan Q-SM53 saat wave divalidasi).

        Hasil ``{ok: True, backorder}`` atau keputusan ``{ok: False, code}``: ``short_reason_required`` (+``reasons``),
        ``lot_change_confirm`` (+``alternative_lot``, hanya bila kebijakan mengizinkan), ``assortment``."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id)
        lines = batch._efn_scan_step_lines(step_id)
        sc.check_version(lines, version)
        first = lines[0]
        if sc.to_int(location_id) != first.location_id.id:
            raise sc.fail("wrong_location", _("Salah lokasi. Scan lokasi yang diminta."))
        if sc.to_int(product_id) != first.product_id.id:
            raise sc.fail("wrong_product", _("Produk salah. Scan produk yang diminta."))
        product = first.product_id
        uom = first.product_uom_id
        qty = sc.to_qty(quantity, allow_zero=True)
        target = sum(lines.mapped("quantity"))
        if uom.compare(qty, target) > 0:
            raise sc.fail("over_quantity", _("Jumlah melebihi sisa (%s). Kurangi jumlahnya.", target))
        config = sc.wms_config(self.env)
        new_lot = None
        if product.tracking != "none":
            scanned = self._efn_scan_lot(product, lot_id, lot_name)
            if not scanned:
                raise sc.fail("lot_required", _("Scan lot pada kemasan."))
            if scanned != first.lot_id:
                if not config["lot_change_allowed"]:
                    raise sc.fail(
                        "lot_not_fefo", _("Lot ini bukan yang paling cepat kedaluwarsa. Ambil lot yang diminta.")
                    )
                if not self._efn_scan_lot_swappable(scanned, first.location_id, product, target):
                    raise sc.fail("lot_rejected", _("Lot ini tidak boleh dikirim. Pilih lot lain atau laporkan."))
                if not lot_override:
                    return {
                        "ok": False,
                        "code": "lot_change_confirm",
                        "alternative_lot": sc.lot_ref(scanned),
                        "expected_lot": sc.lot_ref(first.lot_id),
                        "server_time": sc.server_time(),
                    }
                new_lot = scanned
        rejection = sc.assortment_rejection(self.env, lines.move_id)
        if rejection:
            return rejection
        short = uom.compare(qty, target) < 0
        reason = None
        if short:
            if not short_reason_code:
                return {
                    "ok": False,
                    "code": "short_reason_required",
                    "reasons": sc.reasons_for(self.env, "short_pick"),
                    "server_time": sc.server_time(),
                }
            reason, note = sc.get_reason(self.env, "short_pick", short_reason_code, note)
        if new_lot:
            lines.write({"lot_id": new_lot.id})
        remaining = qty
        for line in lines.sorted("id"):
            take = min(line.quantity, remaining)
            vals = {"picked": True}
            if uom.compare(take, line.quantity) < 0:
                vals["quantity"] = take
            line.write(vals)
            remaining -= take
        outcome = "none"
        if short:
            outcome = sc.backorder_outcome(lines.picking_id, config)
            batch.message_post(
                body=_(
                    "Short pick %(product)s di %(location)s: %(picked)s dari %(target)s. Alasan: %(reason)s %(note)s",
                    product=product.display_name,
                    location=first.location_id.display_name,
                    picked=qty,
                    target=target,
                    reason=reason.name,
                    note=note,
                )
            )
        return {
            "ok": True,
            "backorder": outcome,
            "short_qty": target - qty if short else 0.0,
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_pick_skip(self, batch_id, step_id, reason_code, note=None):
        """Lewati langkah (alasan wajib): baris dipindah ke akhir rute, dicatat di chatter wave."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id)
        lines = batch._efn_scan_step_lines(step_id)
        reason, note = sc.get_reason(self.env, "skip", reason_code, note)
        seq = max(batch.move_line_ids.mapped("efn_pick_skip_seq") or [0]) + 1
        lines.write({"efn_pick_skip_seq": seq})
        batch.message_post(
            body=_(
                "Langkah dilewati: %(product)s di %(location)s. Alasan: %(reason)s %(note)s",
                product=lines[0].product_id.display_name,
                location=lines[0].location_id.display_name,
                reason=reason.name,
                note=note,
            )
        )
        return {"ok": True, "server_time": sc.server_time()}

    # ------------------------------------------------------------------ scan: RPC staging (W-08)
    @api.model
    def efn_scan_stage_list(self, batch_id):
        """Baris sudah diambil, belum di lane, per outlet + lane tujuan (``location_dest_id`` baris, W-04)."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id, claimed=False)
        groups = {}
        lines = self._efn_scan_unstaged_lines(batch).sorted(lambda ml: (ml.location_dest_id.complete_name or "", ml.id))
        for line in lines:
            outlet = self._efn_scan_outlet(line)
            key = ((outlet or {}).get("id") or 0, line.location_dest_id.id)
            entry = groups.setdefault(
                key, {"outlet": outlet, "lane": sc.location_ref(line.location_dest_id), "lines": []}
            )
            entry["lines"].append(
                {
                    "move_line_id": line.id,
                    "product": sc.product_ref(line.product_id),
                    "lot": sc.lot_ref(line.lot_id),
                    "quantity": line.quantity,
                    "uom": line.product_uom_id.name,
                }
            )
        return {
            "wave": batch._efn_scan_wave_ref(),
            "outlets": list(groups.values()),
            "pending_pick": len(self._efn_scan_pending(batch._efn_scan_active_lines())),
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_stage_confirm(self, batch_id, move_line_ids, lane_id):
        """Scan lane = konfirmasi: lane harus sama dengan (atau di bawah) tujuan baris; salah -> ``wrong_lane``."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id, claimed=False)
        if not isinstance(move_line_ids, list) or not move_line_ids or len(move_line_ids) > sc.MAX_LINES:
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        ids = {sc.to_int(value) for value in move_line_ids}
        lines = self._efn_scan_unstaged_lines(batch).filtered(lambda ml: ml.id in ids)
        if len(lines) != len(ids):
            raise sc.fail("step_gone", _("Baris ini sudah di lane. Layar dimuat ulang."))
        expected = lines.location_dest_id
        if len(expected) != 1:
            raise sc.fail("bad_input", _("Masukan tidak valid."))
        lane = self.env["stock.location"].search(
            [("id", "=", sc.to_int(lane_id)), ("company_id", "=", self.env.company.id), ("usage", "=", "internal")],
            limit=1,
        )
        if not lane or not sc.is_child_of(lane, expected):
            raise sc.fail("wrong_lane", _("Lane salah. Barang ini untuk %s.", expected.display_name))
        vals = {"efn_staged": True}
        if lane != expected:
            vals["location_dest_id"] = lane.id
        lines.write(vals)
        return {
            "ok": True,
            "remaining": len(self._efn_scan_unstaged_lines(batch)),
            "server_time": sc.server_time(),
        }

    @api.model
    def efn_scan_stage_close(self, batch_id):
        """Validasi wave (``action_done`` CE) bila semua langkah diambil dan semua baris sudah di lane. Sisa short
        mengikuti tipe operasi CE (``create_backorder``) + kebijakan Q-SM53 (``efn_wms.backorder_default``)."""
        sc.check_group(self.env)
        batch = self._efn_scan_wave(batch_id, claimed=False)
        if self._efn_scan_pending(batch._efn_scan_active_lines()):
            raise sc.fail("not_complete", _("Masih ada langkah pick yang belum selesai."))
        if self._efn_scan_unstaged_lines(batch):
            raise sc.fail("not_staged", _("Masih ada barang yang belum ditaruh di lane."))
        config = sc.wms_config(self.env)
        pickings = batch.picking_ids
        moves = batch.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        short = any(m.product_uom.compare(m.quantity, m.product_uom_qty) < 0 for m in moves)
        ctx = {"skip_backorder": True}
        if config["backorder_default"] == "cancel":
            ctx["picking_ids_not_to_backorder"] = pickings.ids
        try:
            result = batch.with_context(**ctx).action_done()
        except UserError as err:
            message = str(err.args[0] if err.args else "")
            if message.startswith("efn_wms:"):
                raise
            raise sc.fail("validate_blocked", message[:500]) from err
        if isinstance(result, dict) and result.get("res_model") == "expiry.picking.confirmation":
            raise sc.fail("expired_lot", _("Ada lot kedaluwarsa di wave ini. Laporkan ke supervisor."))
        if batch.state != "done":
            raise sc.fail("validate_blocked", _("Wave belum bisa ditutup. Laporkan ke supervisor."))
        created = self.env["stock.picking"].search_count([("backorder_id", "in", pickings.ids)])
        return {
            "done": True,
            "backorder": "created" if created else ("cancelled" if short else "none"),
            "server_time": sc.server_time(),
        }
