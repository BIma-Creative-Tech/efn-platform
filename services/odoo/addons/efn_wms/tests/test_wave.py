"""W-06 wave per tanggal kirim + cron rilis cut-off, W-07 urutan pick (fit-gap G64 §5/§9)."""

from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.efn_wms.models.stock_location import pick_sequence_from_name


@tagged("post_install", "-at_install", "efn")
class TestEfnWmsWave(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env["res.company"].create({"name": "PT Uji WMS"})
        cls.dc = env["stock.warehouse"].create({"name": "DC WMS uji", "code": "WDC1", "company_id": cls.company.id})
        Location = env["stock.location"]
        cls.zone = Location.create(
            {"name": "DRYT", "location_id": cls.dc.lot_stock_id.id, "company_id": cls.company.id}
        )
        cls.bin_a = Location.create({"name": "DRYT-A-01-01", "location_id": cls.zone.id, "company_id": cls.company.id})
        cls.staging = Location.create(
            {"name": "STG-T1", "location_id": cls.dc.view_location_id.id, "company_id": cls.company.id}
        )
        cls.pick_type = cls.dc.int_type_id
        # Konfigurasi wave G64 §4 (W-05): wave per zona, tanpa batch_group_by_*, wave draft tidak otomatis dikonfirmasi.
        cls.pick_type.write(
            {
                "auto_batch": True,
                "wave_group_by_location": True,
                "wave_location_ids": [(6, 0, cls.zone.ids)],
                "batch_auto_confirm": False,
                "reservation_method": "manual",
            }
        )
        cls.product = env["product.product"].create({"name": "Gula WMS (uji)", "is_storable": True})
        env["stock.quant"]._update_available_quantity(cls.product, cls.bin_a, 1000)
        cls.today = fields.Date.today()
        cls.d1 = cls.today + timedelta(days=1)
        cls.d2 = cls.today + timedelta(days=2)

    def picking(self, delivery, cutoff=None, products=None, qty=1.0):
        products = products if products is not None else [self.product]
        return (
            self.env["stock.picking"]
            .with_company(self.company)
            .create(
                {
                    "picking_type_id": self.pick_type.id,
                    "location_id": self.dc.lot_stock_id.id,
                    "location_dest_id": self.staging.id,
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
                                "location_dest_id": self.staging.id,
                                "efn_delivery_date": delivery or False,
                                "efn_cutoff_at": cutoff or False,
                            },
                        )
                        for product in products
                    ],
                }
            )
        )

    def ready(self, picking):
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.state, "assigned")
        return picking

    def assert_single_date(self, wave):
        dates = set(wave.picking_ids.move_ids.mapped("efn_delivery_date"))
        self.assertEqual(len(dates), 1, f"wave {wave.name} mencampur tanggal kirim: {dates}")

    # ------------------------------------------------------------------ W-06
    def test_waves_never_mix_delivery_dates_existing_wave_path(self):
        """Pesanan dipesan satu per satu: tanggal sama -> wave draft yang sama; tanggal beda -> wave baru."""
        p1 = self.ready(self.picking(self.d1))
        w1 = p1.batch_id
        self.assertTrue(w1.is_wave)
        self.assertEqual(w1.state, "draft")
        p2 = self.ready(self.picking(self.d1))
        self.assertEqual(p2.batch_id, w1, "tanggal kirim sama, zona sama -> satu wave")
        p3 = self.ready(self.picking(self.d2))
        w2 = p3.batch_id
        self.assertTrue(w2.is_wave)
        self.assertNotEqual(w2, w1, "tanggal kirim beda -> wave terpisah")
        for wave in (w1, w2):
            self.assert_single_date(wave)
        self.assertEqual((w1.efn_delivery_date, w2.efn_delivery_date), (self.d1, self.d2))
        self.assertIn(self.d2.isoformat(), w2.description or "")

    def test_waves_never_mix_delivery_dates_new_wave_path(self):
        """Pesanan dipesan bersamaan (satu _auto_wave): dua tanggal kirim -> dua wave baru."""
        p1, p2, p3 = self.picking(self.d1), self.picking(self.d1), self.picking(self.d2)
        pickings = p1 | p2 | p3
        pickings.action_confirm()
        pickings.action_assign()
        self.assertEqual(p1.batch_id, p2.batch_id)
        self.assertTrue(p3.batch_id)
        self.assertNotEqual(p1.batch_id, p3.batch_id)
        for wave in (p1.batch_id, p3.batch_id):
            self.assert_single_date(wave)

    def test_moves_with_different_delivery_dates_not_merged(self):
        picking = self.picking(self.d1, products=[self.product, self.product])
        picking.move_ids[1].efn_delivery_date = self.d2
        picking.action_confirm()
        self.assertEqual(len(picking.move_ids), 2, "move beda tanggal kirim tidak di-merge CE")

    def test_dates_not_settable_by_stock_user(self):
        """SEC-G64-06: Inventory User tidak bisa menulis/menyuntik tanggal kirim atau cut-off (write, context RPC,
        nilai create baru); salinan CE (copy/backorder) yang membawa pasangan yang sudah ada tetap boleh."""
        cutoff = fields.Datetime.now().replace(microsecond=0) + timedelta(hours=1)
        move = self.picking(self.d1, cutoff=cutoff).move_ids
        user = new_test_user(
            self.env, login="efn_wms_dates_stock_user", groups="stock.group_stock_user", company_id=self.company.id
        )
        as_user = move.with_user(user)
        with self.assertRaisesRegex(UserError, "efn_wms:readonly_field"):
            as_user.write({"efn_cutoff_at": "2020-01-01 00:00:00"})
        with self.assertRaisesRegex(UserError, "efn_wms:readonly_field"):
            as_user.write({"efn_delivery_date": self.d2})
        self.assertEqual((move.efn_delivery_date, move.efn_cutoff_at), (self.d1, cutoff))
        as_user.write({"efn_delivery_date": self.d1, "product_uom_qty": 2.0})  # nilai sama: tidak ditolak

        Move = self.env["stock.move"].with_user(user).with_company(self.company)
        base = {
            "product_id": self.product.id,
            "company_id": self.company.id,
            "product_uom_qty": 1.0,
            "location_id": self.dc.lot_stock_id.id,
            "location_dest_id": self.staging.id,
        }
        injected = Move.with_context(
            efn_wms_delivery_date=fields.Date.to_string(self.d2), efn_wms_cutoff_at="2020-01-01 00:00:00"
        ).create(dict(base))
        self.assertEqual((injected.efn_delivery_date, injected.efn_cutoff_at), (False, False), "context RPC diabaikan")
        with self.assertRaisesRegex(UserError, "efn_wms:readonly_field"):
            Move.create(dict(base, efn_delivery_date=self.d2, efn_cutoff_at="2020-01-01 00:00:00"))

        copied = as_user.copy()
        self.assertEqual((copied.efn_delivery_date, copied.efn_cutoff_at), (self.d1, cutoff))

        move.sudo().write({"efn_cutoff_at": cutoff + timedelta(hours=1)})  # jalur internal/cron (sudo)
        self.assertEqual(move.efn_cutoff_at, cutoff + timedelta(hours=1))

    def test_cron_releases_at_cutoff_and_later_lines_start_new_wave(self):
        now = fields.Datetime.now().replace(microsecond=0)
        Batch = self.env["stock.picking.batch"]
        early = self.ready(self.picking(self.d1, cutoff=now + timedelta(hours=1)))
        late = self.ready(self.picking(self.d2, cutoff=now + timedelta(hours=3)))
        manual = self.ready(self.picking(False))
        w1, w2, w_manual = early.batch_id, late.batch_id, manual.batch_id
        self.assertEqual(len(w1 | w2 | w_manual), 3)

        self.assertFalse(Batch._cron_efn_release_waves(now=now), "sebelum cut-off tidak ada yang dirilis")
        self.assertEqual((w1.state, w2.state), ("draft", "draft"))

        released = Batch._cron_efn_release_waves(now=now + timedelta(hours=2))
        self.assertIn(w1, released)
        self.assertEqual(w1.state, "in_progress")
        self.assertEqual(w2.state, "draft")

        # Baris tanggal kirim yang sama setelah rilis -> wave draft BARU (CE hanya mencocokkan wave draft).
        after = self.ready(self.picking(self.d1, cutoff=now + timedelta(hours=1)))
        self.assertTrue(after.batch_id.is_wave)
        self.assertNotEqual(after.batch_id, w1)
        self.assertEqual(after.batch_id.state, "draft")

        Batch._cron_efn_release_waves(now=now + timedelta(days=10))
        self.assertEqual((w2.state, after.batch_id.state), ("in_progress", "in_progress"))
        self.assertEqual(w_manual.state, "draft", "wave tanpa cut-off tetap dirilis manual")

    def test_cron_release_boundary_with_makassar_schedule(self):
        """SMD05 (Asia/Makassar, UTC+8): cut-off 10:00 lokal = 02:00 UTC. Cron membandingkan UTC dengan UTC, jadi wave
        tidak dirilis satu detik sebelum cut-off dan dirilis tepat di cut-off (batas inklusif)."""
        schedule = self.env["efn.delivery.schedule"].new(
            {"tz": "Asia/Makassar", "cutoff_time": 10.0, "lead_days": 1, "weekdays": 127}
        )
        cutoff = schedule._efn_cutoff_at(self.d1)
        self.assertEqual((cutoff.date(), cutoff.hour, cutoff.minute), (self.today, 2, 0), "10:00 WITA = 02:00 UTC")
        jakarta = self.env["efn.delivery.schedule"].new(
            {"tz": "Asia/Jakarta", "cutoff_time": 10.0, "lead_days": 1, "weekdays": 127}
        )
        self.assertEqual(jakarta._efn_cutoff_at(self.d1) - cutoff, timedelta(hours=1), "WIB cut-off 1 jam lebih lambat")
        wave = self.ready(self.picking(self.d1, cutoff=cutoff)).batch_id
        Batch = self.env["stock.picking.batch"]
        self.assertNotIn(wave, Batch._cron_efn_release_waves(now=cutoff - timedelta(seconds=1)))
        self.assertEqual(wave.state, "draft")
        self.assertIn(wave, Batch._cron_efn_release_waves(now=cutoff))
        self.assertEqual(wave.state, "in_progress")

    def test_other_company_operator_does_not_see_wave(self):
        wave = self.ready(self.picking(self.d1)).batch_id
        other = self.env["res.company"].create({"name": "PT Uji WMS lain"})
        operator = new_test_user(
            self.env, login="efn_wms_op_other_uji", groups="efn_wms.group_wms_operator", company_id=other.id
        )
        self.assertFalse(self.env["stock.picking.batch"].with_user(operator).search([("id", "=", wave.id)]))
        own = new_test_user(
            self.env, login="efn_wms_op_own_uji", groups="efn_wms.group_wms_operator", company_id=self.company.id
        )
        self.assertEqual(self.env["stock.picking.batch"].with_user(own).search([("id", "=", wave.id)]), wave)

    # ------------------------------------------------------------------ W-07
    def test_pick_sequence_from_name(self):
        self.assertEqual(pick_sequence_from_name("DRY-A-01-02"), 1_001_002)
        self.assertEqual(pick_sequence_from_name("FRS-A-08"), 1_008_000)
        self.assertEqual(pick_sequence_from_name("DRY-AB-01-01"), 28_001_001)
        self.assertEqual(pick_sequence_from_name("DRY-12-03-04"), 12_003_004)
        for name in ("Stock", "DRY", "STG-SMD01", "", None, "DRY-ZZZ-999-999"):
            self.assertEqual(pick_sequence_from_name(name), 0, name)
        self.assertEqual(self.bin_a.efn_pick_sequence, 1_001_001)
        self.assertEqual(self.zone.efn_pick_sequence, 0)
        self.bin_a.efn_pick_sequence = 7
        self.assertEqual(self.bin_a.efn_pick_sequence, 7, "nilai manual dipertahankan")
        self.bin_a.name = "DRYT-B-02-03"
        self.assertEqual(self.bin_a.efn_pick_sequence, 2_002_003, "ganti nama -> dihitung ulang")

    def test_pick_order_follows_sequence(self):
        Location = self.env["stock.location"]
        Product = self.env["product.product"]
        names = ["DRYT-B-01-01", "DRYT-A-02-01", "ZZ-LOOSE", "DRYT-A-01-03"]
        bins, products = {}, Product
        for name in names:
            location = Location.create({"name": name, "location_id": self.zone.id, "company_id": self.company.id})
            product = Product.create({"name": f"Produk {name} (uji)", "is_storable": True})
            self.env["stock.quant"]._update_available_quantity(product, location, 10)
            bins[name] = location
            products |= product
        wave = self.ready(self.picking(self.d1, products=products)).batch_id
        self.assertTrue(wave.is_wave)
        order = [line.location_id.name for line in wave._efn_pick_lines()]
        self.assertEqual(order, ["DRYT-A-01-03", "DRYT-A-02-01", "DRYT-B-01-01", "ZZ-LOOSE"])
        bins["ZZ-LOOSE"].efn_pick_sequence = 1
        order = [line.location_id.name for line in wave._efn_pick_lines()]
        self.assertEqual(order[0], "ZZ-LOOSE", "urutan manual menang")
