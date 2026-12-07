"""W-06: usulan efn_replenishment -> tanggal kirim + cut-off pada move keluar DC (hook + konteks procurement)."""

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.efn_wms.models.efn_replenishment_proposal import EfnReplenishmentProposal


@tagged("post_install", "-at_install", "efn")
class TestEfnWmsSupplyHook(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env["res.company"].create({"name": "PT Uji WMS Pasok"})
        Warehouse = env["stock.warehouse"]
        cls.dc = Warehouse.create(
            {"name": "DC pasok uji", "code": "WPD1", "company_id": cls.company.id, "efn_is_dc": True}
        )
        cls.outlet = Warehouse.create(
            {
                "name": "Outlet pasok uji",
                "code": "WPO1",
                "company_id": cls.company.id,
                "resupply_wh_ids": [(6, 0, cls.dc.ids)],
            }
        )
        cls.product = env["product.product"].create({"name": "Beras WMS (uji)", "is_storable": True})
        cls.schedule = env["efn.delivery.schedule"].create(
            {
                "company_id": cls.company.id,
                "warehouse_id": cls.outlet.id,
                "supply_warehouse_id": cls.dc.id,
                "weekdays": 127,
            }
        )

    def proposal(self, delivery):
        proposal = (
            self.env["efn.replenishment.proposal"]
            .sudo()
            .create(
                {
                    "company_id": self.company.id,
                    "warehouse_id": self.outlet.id,
                    "supply_warehouse_id": self.dc.id,
                    "schedule_id": self.schedule.id,
                    "delivery_date": delivery,
                    "cutoff_at": fields.Datetime.now() + timedelta(hours=4),
                    "state": "proposed",
                }
            )
        )
        self.env["efn.replenishment.proposal.line"].sudo().create(
            {"proposal_id": proposal.id, "product_id": self.product.id, "qty_proposed": 5, "qty_approved": 5}
        )
        return proposal

    def dc_moves(self):
        return self.env["stock.move"].search(
            [("product_id", "=", self.product.id), ("location_id.warehouse_id", "=", self.dc.id)]
        )

    def test_supply_moves_get_delivery_date_and_cutoff(self):
        delivery = fields.Date.today() + timedelta(days=1)
        proposal = self.proposal(delivery)
        proposal.with_company(self.company)._efn_create_supply_document()
        moves = self.dc_moves()
        self.assertTrue(moves, "procurement CE membuat move keluar DC")
        for move in moves:
            self.assertEqual((move.efn_delivery_date, move.efn_cutoff_at), (delivery, proposal.cutoff_at))

    def test_values_present_at_move_creation(self):
        """Tanpa hook penulis: nilai sudah ada dari konteks saat move dibuat (sebelum _auto_wave CE)."""
        delivery = fields.Date.today() + timedelta(days=2)
        proposal = self.proposal(delivery)
        with patch.object(EfnReplenishmentProposal, "_efn_supply_moves_created", lambda self, moves: moves):
            proposal.with_company(self.company)._efn_create_supply_document()
        moves = self.dc_moves()
        self.assertTrue(moves)
        self.assertEqual(set(moves.mapped("efn_delivery_date")), {delivery})
