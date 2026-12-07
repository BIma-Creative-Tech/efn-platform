"""Alasan operator aplikasi scan (override bin putaway, short pick, lewati langkah) sebagai DATA, bukan hardcode klien
(docs/design/efn-wms-scan.md §6 ``efn_scan_override_reasons``; daftar disesuaikan setelah referensi Levi's, Q-SM58).

``company_id`` kosong = berlaku untuk semua PT (data bawaan); record rule: bersama atau PT sendiri.
"""

from odoo import fields, models

from .scan_common import REASON_KINDS


class EfnWmsReason(models.Model):
    _name = "efn.wms.reason"
    _description = "EFN WMS alasan operator (putaway, short pick, lewati)"
    _order = "kind, sequence, id"
    _check_company_auto = True

    name = fields.Char(string="Label", required=True, translate=True)
    code = fields.Char(required=True, index=True, help="Kode stabil yang dikirim aplikasi scan, mis. not_found.")
    kind = fields.Selection(REASON_KINDS, required=True, index=True)
    needs_note = fields.Boolean(string="Catatan wajib")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", index=True, help="Kosong = berlaku untuk semua PT.")
