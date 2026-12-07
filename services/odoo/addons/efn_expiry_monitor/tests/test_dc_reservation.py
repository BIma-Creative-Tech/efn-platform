"""W-14 (fit-gap G64, G45 S-10 sisi DC): reservasi DC -> outlet tidak memesan lot di bawah sisa umur minimum outlet."""

from datetime import timedelta

from odoo.tests import tagged

from .common import EfnExpiryCommon


@tagged("post_install", "-at_install", "efn")
class TestEfnExpiryDcReservation(EfnExpiryCommon):
    def dc_picking(self, dest, qty, product=None, assign=True):
        product = product or self.product
        picking = (
            self.env["stock.picking"]
            .with_company(self.company)
            .create(
                {
                    "picking_type_id": self.dc.int_type_id.id,
                    "location_id": self.dc.lot_stock_id.id,
                    "location_dest_id": dest.id,
                    "company_id": self.company.id,
                    "move_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "company_id": self.company.id,
                                "product_uom_qty": qty,
                                "location_id": self.dc.lot_stock_id.id,
                                "location_dest_id": dest.id,
                            },
                        )
                    ],
                }
            )
        )
        picking.action_confirm()
        if assign:
            picking.action_assign()
        return picking

    def exact_lot(self, name, expiration):
        """Lot dengan ``expiration_date`` persis (UTC naif), bukan relatif terhadap 'sekarang'."""
        return self.env["stock.lot"].create(
            {
                "name": name,
                "product_id": self.product.id,
                "company_id": self.company.id,
                "expiration_date": expiration,
                "removal_date": expiration,
            }
        )

    def test_w14_lot_exactly_at_threshold_is_reservable_one_second_before_is_not(self):
        """Batas inklusif (sama dengan cek penerimaan outlet: sisa hari >= minimum): lot yang kedaluwarsa tepat di
        ambang (tengah malam lokal hari ke-minimum) boleh dipesan; satu detik sebelumnya dilewati."""
        picking = self.dc_picking(self.outlet_a.lot_stock_id, 2, assign=False)
        threshold = picking.move_ids._efn_min_expiration_threshold()
        self.assertTrue(threshold, "kategori punya minimum 5 hari dan tujuan outlet -> ada ambang")
        just_short = self.exact_lot("W14-EDGE-BEFORE", threshold - timedelta(seconds=1))
        self.put(just_short, self.dc, 5)
        picking.action_assign()
        self.assertFalse(picking.move_line_ids, "satu detik sebelum ambang -> tidak boleh dipesan")
        at_edge = self.exact_lot("W14-EDGE-AT", threshold)
        self.put(at_edge, self.dc, 5)
        picking.action_assign()
        self.assertEqual(picking.move_line_ids.lot_id, at_edge, "tepat di ambang -> boleh (batas inklusif)")

    def test_w14_threshold_follows_user_timezone(self):
        """Ambang = tengah malam LOKAL: Asia/Makassar (UTC+8, SMD05) = 16:00 UTC hari sebelumnya, Jakarta 17:00 UTC."""
        picking = self.dc_picking(self.outlet_a.lot_stock_id, 1, assign=False)
        move = picking.move_ids
        makassar = move.with_context(tz="Asia/Makassar")._efn_min_expiration_threshold()
        jakarta = move.with_context(tz="Asia/Jakarta")._efn_min_expiration_threshold()
        # Jam saja (bukan selisih): tanggal lokal "hari ini" berbeda 1 jam per hari antara dua zona.
        self.assertEqual((makassar.hour, makassar.minute), (16, 0))
        self.assertEqual((jakarta.hour, jakarta.minute), (17, 0))

    def test_w14_short_lot_skipped_for_outlet(self):
        # Lot pendek dibuat lebih dulu: FIFO maupun FEFO akan memilihnya tanpa filter W-14.
        short = self.make_lot("W14-SHORT", 3)  # minimum 5 hari (diwarisi kategori induk)
        self.put(short, self.dc, 5)
        long_lot = self.make_lot("W14-LONG", 30)
        self.put(long_lot, self.dc, 5)
        picking = self.dc_picking(self.outlet_a.lot_stock_id, 4)
        self.assertEqual(picking.move_line_ids.lot_id, long_lot)
        self.assertAlmostEqual(sum(picking.move_line_ids.mapped("quantity")), 4)

    def test_w14_only_short_lot_not_reserved_then_flag_off(self):
        short = self.make_lot("W14-ONLY-SHORT", 3)
        self.put(short, self.dc, 5)
        picking = self.dc_picking(self.outlet_a.lot_stock_id, 2)
        self.assertFalse(picking.move_line_ids, "lot di bawah sisa umur minimum outlet tidak boleh dipesan")
        self.assertNotEqual(picking.move_ids.state, "assigned")
        self.env["ir.config_parameter"].sudo().set_param("efn_expiry_monitor.enabled", "false")
        picking.action_assign()
        self.assertEqual(picking.move_line_ids.lot_id, short, "flag mati -> perilaku CE")

    def test_w14_not_applied_inside_dc_or_without_threshold(self):
        short = self.make_lot("W14-DC-INTERNAL", 3)
        self.put(short, self.dc, 5)
        bin_location = self.env["stock.location"].create(
            {"name": "W14 bin DC", "location_id": self.dc.lot_stock_id.id, "company_id": self.company.id}
        )
        internal = self.dc_picking(bin_location, 2)
        self.assertEqual(internal.move_line_ids.lot_id, short, "perpindahan di dalam DC tidak difilter")
        plain = self.make_lot("W14-PLAIN", 1, product=self.product_plain)
        self.put(plain, self.dc, 5)
        to_outlet = self.dc_picking(self.outlet_a.lot_stock_id, 2, product=self.product_plain)
        self.assertEqual(to_outlet.move_line_ids.lot_id, plain, "kategori tanpa minimum -> tidak difilter")
