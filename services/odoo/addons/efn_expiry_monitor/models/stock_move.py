"""W-14 (fit-gap G64, G45 S-10 sisi DC): reservasi DC -> outlet melewati lot di bawah sisa umur minimum outlet.

Berlaku (flag ``efn_expiry_monitor.enabled``) saat ``stock.move._update_reserved_quantity`` untuk move yang:
- sumber = gudang ``efn_is_dc``;
- tujuan (``location_dest_id``, ``location_final_id``, atau move tujuan berantai sampai 3 langkah) = gudang non-DC di
  PT yang sama (pick DC Stock -> Output pada rute resupply ikut, karena tujuan akhirnya outlet);
- produk ``use_expiration_date`` dan kategori (dengan pewarisan) punya ``efn_min_receipt_days`` > 0.

Ambang = tengah malam lokal (TZ konteks/user) pada (maks(hari ini, tanggal move) + minimum), sama dengan aturan cek
penerimaan outlet (``stock.picking._efn_short_life_violations``: sisa hari >= minimum). Quant ber-lot dengan
``expiration_date`` < ambang tidak ikut ``_gather`` reservasi; lot tanpa ``expiration_date`` tetap boleh.

Titik override CE 19 (diverifikasi di source 19.0): ``stock.move._update_reserved_quantity(need, location_id, ...)``
(dipanggil ``_action_assign`` cabang non-strict) dan ``stock.quant._get_gather_domain(...)`` (dipanggil ``_gather``).
Pola sama dengan konteks ``with_expiration`` milik ``product_expiry``. Jalur strict MTO (``quants_cache``) tidak
melewati filter ini; pick DC adalah MTS dari Stock. Pilihan lot manual oleh picker tidak dibatasi — cek penerimaan
outlet tetap menjadi gerbang akhir.
"""

from datetime import datetime, time, timedelta

import pytz

from odoo import fields, models
from odoo.fields import Domain

from .common import is_enabled

CTX_MIN_EXPIRATION = "efn_min_expiration_date"
MAX_CHAIN_DEPTH = 3


class StockMove(models.Model):
    _inherit = "stock.move"

    def _efn_dc_outlet_target(self):
        """Gudang outlet (non-DC, PT sama) tujuan move bersumber gudang DC; selain itu recordset kosong."""
        self.ensure_one()
        Warehouse = self.env["stock.warehouse"]
        move = self.sudo()
        source = move.location_id.warehouse_id
        if not source or not source.efn_is_dc:
            return Warehouse
        locations = [move.location_dest_id]
        if "location_final_id" in move._fields:
            locations.append(move.location_final_id)
        chain = move.move_dest_ids
        for _depth in range(MAX_CHAIN_DEPTH):
            if not chain:
                break
            locations.extend(chain.location_dest_id)
            chain = chain.move_dest_ids
        for location in locations:
            wh = location.warehouse_id
            if wh and not wh.efn_is_dc and wh.company_id == source.company_id:
                return wh
        return Warehouse

    def _efn_min_expiration_threshold(self):
        """Ambang ``expiration_date`` (UTC naif) untuk reservasi move DC -> outlet, atau ``None`` bila tidak berlaku."""
        self.ensure_one()
        product = self.product_id
        if not product or "use_expiration_date" not in product._fields or not product.use_expiration_date:
            return None
        categ = product.categ_id.sudo()
        minimum = categ._efn_effective_days("efn_min_receipt_days") if categ else 0
        if minimum <= 0 or not self._efn_dc_outlet_target():
            return None
        base = fields.Date.context_today(self)
        if self.date:
            base = max(base, fields.Datetime.context_timestamp(self, self.date).date())
        try:
            zone = pytz.timezone(self.env.context.get("tz") or self.env.user.tz or "UTC")
        except pytz.UnknownTimeZoneError:
            zone = pytz.utc
        local = zone.localize(datetime.combine(base + timedelta(days=minimum), time.min))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def _update_reserved_quantity(self, need, location_id, *args, **kwargs):
        threshold = None
        if len(self) == 1 and is_enabled(self.env):
            threshold = self._efn_min_expiration_threshold()
        if threshold:
            move = self.with_context(**{CTX_MIN_EXPIRATION: threshold})
            return super(StockMove, move)._update_reserved_quantity(need, location_id, *args, **kwargs)
        return super()._update_reserved_quantity(need, location_id, *args, **kwargs)


class StockQuant(models.Model):
    _inherit = "stock.quant"

    def _get_gather_domain(self, product_id, location_id, lot_id=None, package_id=None, owner_id=None, strict=False):
        domain = super()._get_gather_domain(
            product_id, location_id, lot_id=lot_id, package_id=package_id, owner_id=owner_id, strict=strict
        )
        threshold = self.env.context.get(CTX_MIN_EXPIRATION)
        if threshold:
            domain = Domain.AND(
                [
                    domain,
                    Domain("lot_id", "=", False)
                    | Domain("lot_id.expiration_date", "=", False)
                    | Domain("lot_id.expiration_date", ">=", threshold),
                ]
            )
        return domain
