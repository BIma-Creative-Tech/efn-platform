"""Tour UI efn_wms_scan (G64 §9, tag ``efn_tour``, Chrome headless): ambil satu baris wave end-to-end.

Data dibuat di test (tanpa demo): PT + gudang sendiri, bin ber-barcode, produk ber-EAN, transfer internal Stock -> lane
dalam wave ``TOUR-WMS`` yang sudah dirilis (in_progress). Nilai barcode harus sama dengan
static/tests/tours/efn_wms_scan_tour.js.
"""

from odoo.tests import HttpCase, new_test_user, tagged

BIN = "WMS-TOUR-BIN1"
WRONG_BIN = "WMS-TOUR-BIN2"
PRODUCT = "4006381333962"


@tagged("post_install", "-at_install", "efn_tour")
class TestEfnWmsScanTour(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env["res.company"].create({"name": "PT Tour WMS Scan"})
        company_id = cls.company.id
        warehouse = env["stock.warehouse"].create({"name": "DC tour scan", "code": "WTS1", "company_id": company_id})
        Location = env["stock.location"]

        def location(name, parent, barcode=False):
            return Location.create(
                {"name": name, "barcode": barcode, "location_id": parent.id, "company_id": company_id}
            )

        zone = location("DRYT", warehouse.lot_stock_id)
        cls.bin = location("DRYT-A-01-01", zone, BIN)
        location("DRYT-A-01-02", zone, WRONG_BIN)
        lane = location("STG-WTS9", warehouse.view_location_id, "WMS-TOUR-LANE")
        product = env["product.product"].create(
            {"name": "Produk Tour WMS", "is_storable": True, "barcode": PRODUCT, "company_id": cls.company.id}
        )
        env["stock.quant"]._update_available_quantity(product, cls.bin, 10)
        cls.picking = (
            env["stock.picking"]
            .with_company(cls.company)
            .create(
                {
                    "picking_type_id": warehouse.int_type_id.id,
                    "location_id": warehouse.lot_stock_id.id,
                    "location_dest_id": lane.id,
                    "company_id": cls.company.id,
                    "move_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_qty": 2,
                                "location_id": warehouse.lot_stock_id.id,
                                "location_dest_id": lane.id,
                                "company_id": cls.company.id,
                            },
                        )
                    ],
                }
            )
        )
        cls.picking.action_confirm()
        cls.picking.action_assign()
        cls.wave = (
            env["stock.picking.batch"]
            .with_company(cls.company)
            .create(
                {
                    "is_wave": True,
                    "description": "TOUR-WMS",
                    "company_id": cls.company.id,
                    "picking_ids": [(6, 0, cls.picking.ids)],
                }
            )
        )
        cls.wave.action_confirm()
        cls.operator = new_test_user(
            env,
            login="efn_wms_tour_op",
            password="efn_wms_tour_op_pw",
            groups="efn_wms.group_wms_operator",
            company_id=cls.company.id,
            company_ids=[(6, 0, cls.company.ids)],
        )

    def test_pick_one_wave_line(self):
        self.assertEqual(self.picking.state, "assigned")
        self.assertEqual(self.wave.state, "in_progress")
        self.start_tour(
            "/odoo/action-efn_wms_scan.action_efn_wms_scan",
            "EfnWmsScanPickTour",
            login="efn_wms_tour_op",
        )
        line = self.picking.move_line_ids
        self.assertEqual((line.picked, line.quantity), (True, 2.0))
        self.assertEqual(self.wave.user_id, self.operator)
