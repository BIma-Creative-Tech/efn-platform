"""W-06: usulan replenishment -> tanggal kirim + cut-off pada move DC (fit-gap G64 §5, ADR-052 Proposed)."""

import logging

from odoo import fields, models

from .stock_move import CTX_CUTOFF_AT, CTX_DELIVERY_DATE, supply_dates_allowed

_logger = logging.getLogger(__name__)


class EfnReplenishmentProposal(models.Model):
    _inherit = "efn.replenishment.proposal"

    def _efn_create_supply_document(self):
        """Konteks tanggal kirim/cut-off (string, aman diserialisasi) selama procurement CE berjalan. Konteks hanya
        dibaca ``stock.move.create`` di bawah penanda server (SEC-G64-06)."""
        self.ensure_one()
        ctx = {
            CTX_DELIVERY_DATE: fields.Date.to_string(self.delivery_date),
            CTX_CUTOFF_AT: fields.Datetime.to_string(self.cutoff_at),
        }
        with supply_dates_allowed(self.env.cr):
            return super(EfnReplenishmentProposal, self.with_context(**ctx))._efn_create_supply_document()

    def _efn_supply_moves_created(self, moves):
        moves = super()._efn_supply_moves_created(moves)
        todo = moves.filtered(lambda m: m.efn_delivery_date != self.delivery_date or m.efn_cutoff_at != self.cutoff_at)
        if todo:
            early = todo.move_line_ids.batch_id.filtered(lambda b: b.is_wave)
            if early:
                # Konteks hilang di jalur procurement: wave sudah terbentuk tanpa tanggal kirim. Tidak dipecah ulang
                # otomatis (supervisor memeriksa); dicatat agar terlihat.
                _logger.warning(
                    "EFN WMS: %s move usulan %s masuk wave %s sebelum tanggal kirim terisi",
                    len(todo),
                    self.id,
                    ",".join(early.mapped("name")),
                )
            with supply_dates_allowed(self.env.cr):
                todo.write({"efn_delivery_date": self.delivery_date, "efn_cutoff_at": self.cutoff_at})
        return moves
