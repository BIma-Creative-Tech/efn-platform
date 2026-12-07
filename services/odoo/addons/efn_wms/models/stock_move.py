"""W-06 (fit-gap G64 §5): tanggal kirim + cut-off di ``stock.move`` (ADR-052 Proposed).

Sumber nilai = usulan ``efn_replenishment`` yang disetujui:
1. Saat ``_efn_create_supply_document`` berjalan, konteks ``efn_wms_delivery_date`` / ``efn_wms_cutoff_at`` diisi
   (lihat ``efn_replenishment_proposal.py``) sehingga move yang dibuat procurement CE langsung membawa nilainya SEBELUM
   ``_action_assign`` -> ``_auto_wave`` CE berjalan (wave dikelompokkan dengan tanggal yang benar).
2. Hook ``_efn_supply_moves_created`` menulis ulang nilai pada move keluar DC (otoritatif, idempoten).

Move dengan tanggal kirim berbeda tidak di-merge CE (``_prepare_merge_moves_distinct_fields``).

SEC-G64-06: kedua field hanya boleh diisi jalur server. Penanda ``SUPPLY_FLAG`` di ``cr.cache`` (tidak bisa dikirim
lewat RPC, beda dengan context) dipasang hanya oleh ``efn_replenishment_proposal``. Aturan:
- konteks ``efn_wms_*`` hanya dibaca bila penanda terpasang (context RPC milik user diabaikan);
- ``write`` yang mengubah nilai: hanya penanda atau ``sudo`` (cron/internal), selain itu ``efn_wms:readonly_field``;
- ``create`` dengan nilai eksplisit oleh user biasa: hanya pasangan (tanggal kirim, cut-off) yang SUDAH ada di move
  company yang sama. Ini jalur salinan CE (backorder/split ``_split`` -> ``copy_data``, retur, duplikat) yang membuat
  move sebagai user. Pasangan lama tidak bisa merilis wave lain lebih awal karena wave tidak mencampur tanggal kirim.
"""

from contextlib import contextmanager

from odoo import _, api, fields, models
from odoo.exceptions import UserError

CTX_DELIVERY_DATE = "efn_wms_delivery_date"
CTX_CUTOFF_AT = "efn_wms_cutoff_at"
SUPPLY_FLAG = "efn_wms.supply_dates"
DATE_FIELDS = ("efn_delivery_date", "efn_cutoff_at")


@contextmanager
def supply_dates_allowed(cr):
    """Pasang penanda server ``SUPPLY_FLAG`` di ``cr.cache`` selama blok (bersarang aman)."""
    previous = cr.cache.get(SUPPLY_FLAG)
    cr.cache[SUPPLY_FLAG] = True
    try:
        yield
    finally:
        if previous:
            cr.cache[SUPPLY_FLAG] = previous
        else:
            cr.cache.pop(SUPPLY_FLAG, None)


def _readonly_error():
    return UserError(_("efn_wms:readonly_field — Tanggal kirim dan cut-off hanya diisi dari usulan replenishment."))


class StockMove(models.Model):
    _inherit = "stock.move"

    efn_delivery_date = fields.Date(
        string="Tanggal kirim (EFN)",
        index=True,
        readonly=True,
        help="Tanggal kirim DC -> outlet dari usulan replenishment. Wave tidak mencampur tanggal kirim berbeda.",
    )
    efn_cutoff_at = fields.Datetime(
        string="Cut-off (EFN)",
        index=True,
        readonly=True,
        help="Cut-off jadwal kirim. Wave draft dirilis otomatis (cron) saat cut-off paling awal tercapai.",
    )

    @api.model
    def _efn_supply_trusted(self):
        return bool(self.env.cr.cache.get(SUPPLY_FLAG))

    @api.model
    def _efn_normalize_dates(self, vals):
        """Nilai field tanggal di ``vals`` dalam bentuk cache (``date``/``datetime`` tanpa mikrodetik atau False)."""
        out = {}
        if "efn_delivery_date" in vals:
            out["efn_delivery_date"] = fields.Date.to_date(vals["efn_delivery_date"]) or False
        if "efn_cutoff_at" in vals:
            cutoff = fields.Datetime.to_datetime(vals["efn_cutoff_at"])
            out["efn_cutoff_at"] = cutoff.replace(microsecond=0) if cutoff else False
        return out

    @api.model_create_multi
    def create(self, vals_list):
        trusted = self._efn_supply_trusted()
        delivery = self.env.context.get(CTX_DELIVERY_DATE) if trusted else False
        for vals in vals_list:
            if delivery and not vals.get("efn_delivery_date"):
                vals["efn_delivery_date"] = delivery
                vals["efn_cutoff_at"] = self.env.context.get(CTX_CUTOFF_AT) or False
            elif not trusted and not self.env.su:
                self._efn_check_copied_dates(vals)
        return super().create(vals_list)

    @api.model
    def _efn_check_copied_dates(self, vals):
        dates = self._efn_normalize_dates(vals)
        if not any(dates.values()):
            return
        company_id = vals.get("company_id") or self.env.company.id
        domain = [
            ("company_id", "=", company_id),
            ("efn_delivery_date", "=", dates.get("efn_delivery_date", False)),
            ("efn_cutoff_at", "=", dates.get("efn_cutoff_at", False)),
        ]
        if not self.sudo().search_count(domain, limit=1):
            raise _readonly_error()

    def write(self, vals):
        if any(name in vals for name in DATE_FIELDS) and not (self.env.su or self._efn_supply_trusted()):
            dates = self._efn_normalize_dates(vals)
            if any(move[name] != value for move in self for name, value in dates.items()):
                raise _readonly_error()
        return super().write(vals)

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        # CE 19 stock.move (diverifikasi di source 19.0): daftar field yang wajib sama agar dua move di-merge.
        return super()._prepare_merge_moves_distinct_fields() + ["efn_delivery_date"]
