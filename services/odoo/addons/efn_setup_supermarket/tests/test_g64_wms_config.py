"""efn_setup_supermarket 19.0.4.0.0 — konfigurasi WMS G64 (fit-gap docs/fit-gap/G64_SMD_WMS.md §3, §4, §8, §9).

Data (selalu dimuat): 6 storage category (max_weight > 0), 6 zona di bawah SMDDC/Stock, putaway DC per kategori
(rule bin closest_location + fallback zona), wave per zona di picking type Pick DC.
Demo: bin DC ZONA-LORONG-BAY-LEVEL, lane SMDDC/Output/STG-SMD0N + rute resupply -> lane, bin backroom outlet.

Test putaway runtime tidak bergantung demo: bila zona belum punya bin (DB tanpa demo), test membuat bin uji sendiri.
"""

import importlib.util

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path

MODULE = "efn_setup_supermarket"

# kode zona (awal nama + barcode SMDDC-<kode>) -> (xmlid zona, xmlid storage category bin, frekuensi hitung)
ZONES = {
    "DRY": ("location_smd_dc_dry", "storage_category_smd_dc_dry", 30),
    "CHL": ("location_smd_dc_chl", "storage_category_smd_dc_chill", 14),
    "FRZ": ("location_smd_dc_frz", "storage_category_smd_dc_frozen", 30),
    "FRS": ("location_smd_dc_frs", "storage_category_smd_dc_fresh", 7),
    "ALC": ("location_smd_dc_alc", "storage_category_smd_dc_cage", 30),
    "IMP": ("location_smd_dc_imp", "storage_category_smd_dc_cage", 30),
}

# Kategori SMD (suffix xmlid product_category_smd_*) -> (zona DC, sequence rule bin). Root tanpa rule.
CATEGORY_ZONES = {
    "fresh": ("FRS", 10),
    "fresh_vegetable": ("FRS", 5),
    "fresh_fruit": ("FRS", 5),
    "fresh_meat": ("CHL", 5),
    "fresh_fish": ("CHL", 5),
    "fresh_bakery": ("FRS", 5),
    "dairy_chilled": ("CHL", 10),
    "frozen": ("FRZ", 10),
    "dry_grocery": ("DRY", 10),
    "beverage": ("DRY", 10),
    "snack": ("DRY", 10),
    "personal_care": ("DRY", 10),
    "household": ("DRY", 10),
    "alcohol": ("ALC", 10),
    "imported_premium": ("IMP", 10),
}

STORAGE_CATEGORIES = {
    "storage_category_smd_dc_dry": ("same", 500),
    "storage_category_smd_dc_chill": ("same", 300),
    "storage_category_smd_dc_frozen": ("same", 300),
    "storage_category_smd_dc_fresh": ("mixed", 200),
    "storage_category_smd_dc_cage": ("same", 300),
    "storage_category_smd_outlet_bin": ("mixed", 100),
}

OUTLET_CODES = ("smd01", "smd02", "smd03", "smd04", "smd05")


@tagged("post_install", "-at_install", "efn")
class TestG64WmsConfig(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref(f"{MODULE}.company_smd")
        cls.dc = cls.env.ref(f"{MODULE}.warehouse_smd_dc")
        cls.dc_stock = cls.dc.lot_stock_id
        cls.Rule = cls.env["stock.putaway.rule"]

    # --- helper -----------------------------------------------------------------------------------------------
    def _ref(self, name):
        return self.env.ref(f"{MODULE}.{name}")

    def _zone(self, code):
        return self._ref(ZONES[code][0])

    def _storage_category(self, code):
        return self._ref(ZONES[code][1])

    def _product(self, categ_suffix, weight=1.0, name=None):
        return self.env["product.product"].create(
            {
                "name": name or f"Produk uji G64 {categ_suffix}",
                "type": "consu",
                "is_storable": True,
                "weight": weight,
                "categ_id": self._ref(f"product_category_smd_{categ_suffix}").id,
                "company_id": self.company.id,
            }
        )

    def _empty_bins(self, code, minimum=1):
        """Bin kosong di zona (urut complete_name). DB tanpa demo / bin terisi: buat bin uji di akhir urutan."""
        zone, category = self._zone(code), self._storage_category(code)
        bins = self.env["stock.location"].search(
            [("location_id", "child_of", zone.id), ("storage_category_id", "=", category.id)]
        )
        empty = bins.filtered("is_empty")
        for i in range(len(empty), minimum):
            empty |= self.env["stock.location"].create(
                {
                    "name": f"{code}-Z-99-{i + 1:02d}",
                    "location_id": zone.id,
                    "company_id": self.company.id,
                    "storage_category_id": category.id,
                }
            )
        return empty.sorted(lambda loc: (loc.complete_name, loc.id))

    def _demo_loaded(self):
        if not self.env.ref(f"{MODULE}.warehouse_smd01", raise_if_not_found=False):
            self.skipTest("demo efn_setup_supermarket tidak dimuat")

    # --- Data: storage category, zona, putaway -------------------------------------------------------------------
    def test_g64_storage_categories_max_weight_positive(self):
        # Jebakan [V]: max_weight = 0 menolak setiap produk berberat (_check_can_be_used tanpa penjaga > 0).
        for xmlid, (policy, weight) in STORAGE_CATEGORIES.items():
            with self.subTest(category=xmlid):
                category = self._ref(xmlid)
                self.assertGreater(category.max_weight, 0)
                self.assertEqual((category.allow_new_product, category.max_weight), (policy, weight))
                self.assertEqual(category.company_id, self.company)

    def test_g64_dc_zones(self):
        for code, (xmlid, _category, frequency) in ZONES.items():
            with self.subTest(zone=code):
                zone = self._ref(xmlid)
                self.assertEqual(zone.location_id, self.dc_stock, "zona anak Stock DC (ikut reservasi/valuasi)")
                self.assertEqual(zone.usage, "internal")
                self.assertEqual(zone.company_id, self.company)
                self.assertEqual(zone.barcode, f"SMDDC-{code}")
                self.assertTrue(zone.name.startswith(code))
                self.assertFalse(zone.storage_category_id, "zona tanpa storage category = target fallback")
                self.assertEqual(zone.cyclic_inventory_frequency, frequency)

    def test_g64_dc_putaway_rules_bin_and_fallback(self):
        for suffix, (code, seq) in CATEGORY_ZONES.items():
            with self.subTest(category=suffix):
                rules = self.Rule.search(
                    [
                        ("location_in_id", "=", self.dc_stock.id),
                        ("category_id", "=", self._ref(f"product_category_smd_{suffix}").id),
                    ]
                )
                bin_rule = rules.filtered(lambda r: r.sublocation == "closest_location")
                fallback = rules.filtered(lambda r: r.sublocation == "no")
                self.assertEqual((len(bin_rule), len(fallback)), (1, 1))
                self.assertEqual(bin_rule.location_out_id, self._zone(code))
                self.assertEqual(bin_rule.storage_category_id, self._storage_category(code))
                self.assertEqual(bin_rule.sequence, seq)
                self.assertEqual(fallback.location_out_id, self._zone(code))
                self.assertFalse(fallback.storage_category_id)
                self.assertEqual(fallback.sequence, 20)
                self.assertEqual((bin_rule | fallback).company_id, self.company)
        root = self._ref("product_category_smd_root")
        self.assertFalse(
            self.Rule.search([("location_in_id", "=", self.dc_stock.id), ("category_id", "=", root.id)]),
            "root tanpa rule: produk salah kategori tetap di Stock",
        )

    # --- Putaway runtime ------------------------------------------------------------------------------------------
    def test_g64_putaway_each_category_lands_in_zone_bin(self):
        for suffix, (code, _seq) in CATEGORY_ZONES.items():
            with self.subTest(category=suffix):
                self._empty_bins(code)
                product = self._product(suffix)
                location = self.dc_stock._get_putaway_strategy(product, quantity=1)
                self.assertEqual(location.location_id, self._zone(code), "bin di zona yang benar")
                self.assertEqual(location.storage_category_id, self._storage_category(code))

    def test_g64_putaway_root_category_stays_in_stock(self):
        product = self._product("root")
        self.assertEqual(self.dc_stock._get_putaway_strategy(product, quantity=1), self.dc_stock)

    def test_g64_putaway_capacity_full_goes_to_next_bin(self):
        first, second = self._empty_bins("DRY", minimum=2)[:2]
        product = self._product("dry_grocery", weight=1.0)
        self.assertEqual(self.dc_stock._get_putaway_strategy(product, quantity=10), first)
        # 450 kg di bin pertama; +100 kg melewati max_weight 500 -> bin berikutnya.
        self.env["stock.quant"]._update_available_quantity(product, first, 450)
        self.env.invalidate_all()  # forecast_weight bin (compute non-stored) dibaca ulang
        self.assertEqual(self.dc_stock._get_putaway_strategy(product, quantity=100), second)
        # Sisa muat: +40 kg masih masuk bin pertama (bin yang sudah berisi produk itu dicoba lebih dulu).
        self.assertEqual(self.dc_stock._get_putaway_strategy(product, quantity=40), first)

    def test_g64_putaway_same_policy_skips_bin_with_other_product(self):
        first, second = self._empty_bins("CHL", minimum=2)[:2]
        milk = self._product("dairy_chilled", name="Susu uji G64")
        yogurt = self._product("dairy_chilled", name="Yogurt uji G64")
        self.env["stock.quant"]._update_available_quantity(milk, first, 5)
        self.env.invalidate_all()
        self.assertEqual(self.dc_stock._get_putaway_strategy(yogurt, quantity=1), second)

    def test_g64_putaway_falls_back_to_zone_when_no_bin_fits(self):
        self._empty_bins("DRY")
        heavy = self._product("dry_grocery", weight=1000.0)  # > max_weight 500 di setiap bin DRY
        self.assertEqual(self.dc_stock._get_putaway_strategy(heavy, quantity=1), self._zone("DRY"))

    def test_g64_putaway_meat_to_chiller_not_fresh(self):
        # Rule kategori persis (Daging) menang atas induk (Fresh) [V kunci urut _get_putaway_strategy].
        self._empty_bins("CHL")
        meat = self._product("fresh_meat")
        self.assertEqual(self.dc_stock._get_putaway_strategy(meat, quantity=1).location_id, self._zone("CHL"))

    # --- Wave picking type DC (W-05) ------------------------------------------------------------------------------
    def test_g64_dc_pick_type_wave_config(self):
        pick_type = self.dc.pick_type_id
        self.assertTrue(pick_type.auto_batch)
        self.assertTrue(pick_type.wave_group_by_location)
        self.assertFalse(pick_type.wave_group_by_product)
        self.assertFalse(pick_type.wave_group_by_category)
        self.assertEqual(
            pick_type.wave_location_ids, self.env["stock.location"].browse([self._zone(code).id for code in ZONES])
        )
        for key in (
            "batch_group_by_partner",
            "batch_group_by_destination",
            "batch_group_by_src_loc",
            "batch_group_by_dest_loc",
        ):
            with self.subTest(key=key):
                self.assertFalse(pick_type[key], "tanpa batch biasa: hanya wave per zona")
        self.assertFalse(pick_type.batch_auto_confirm, "wave tetap draft sampai rilis cut-off")
        self.assertEqual((pick_type.batch_max_lines, pick_type.batch_max_pickings), (0, 0))
        self.assertTrue(pick_type._is_auto_wave_grouped())

    # --- Demo: bin DC, lane, rute resupply, bin outlet ------------------------------------------------------------
    def test_g64_demo_dc_bins_naming(self):
        self._demo_loaded()
        for code in ZONES:
            with self.subTest(zone=code):
                bins = self.env["stock.location"].search([("location_id", "=", self._zone(code).id)])
                self.assertTrue(bins)
                for location in bins:
                    self.assertTrue(location.name.startswith(f"{code}-A-") or location.name.startswith(f"{code}-B-"))
                    self.assertEqual(location.barcode, f"SMDDC-{location.name}")
                    self.assertEqual(location.storage_category_id, self._storage_category(code))
                    self.assertEqual(location.cyclic_inventory_frequency, ZONES[code][2])
        dry_bins = self.env["stock.location"].search([("location_id", "=", self._zone("DRY").id)])
        self.assertEqual(len(dry_bins), 16, "Dry 2 lorong x 4 bay x 2 level")
        self.assertEqual(dry_bins[:1], self._ref("location_smd_dc_bin_dry_a_01_01"), "urut complete_name = urut jalan")

    def test_g64_demo_staging_lanes_and_resupply_rules(self):
        self._demo_loaded()
        output = self.dc.wh_output_stock_loc_id
        stock_parent_path = self.dc_stock.parent_path
        for code in OUTLET_CODES:
            with self.subTest(outlet=code):
                outlet = self._ref(f"warehouse_{code}")
                lane = self._ref(f"location_smd_dc_stg_{code}")
                self.assertEqual(lane.location_id, output)
                self.assertFalse(lane.parent_path.startswith(stock_parent_path), "lane bukan anak Stock")
                self.assertFalse(lane.storage_category_id)
                route = outlet.resupply_route_ids.filtered(lambda r: r.supplier_wh_id == self.dc)
                pick_rule = route.rule_ids.filtered(lambda r: r.picking_type_id == self.dc.pick_type_id)
                ship_rule = route.rule_ids.filtered(lambda r: r.picking_type_id == self.dc.out_type_id)
                self.assertEqual(len(pick_rule), 1)
                self.assertEqual(len(ship_rule), 1)
                self.assertEqual((pick_rule.location_src_id, pick_rule.location_dest_id), (self.dc_stock, lane))
                self.assertTrue(pick_rule.location_dest_from_rule, "tanpa flag ini tujuan move = Output picking type")
                self.assertEqual(ship_rule.location_src_id, lane)
                self.assertEqual(ship_rule.location_dest_id, self.company.internal_transit_location_id)

    def test_g64_demo_outlet_backroom_bins_and_putaway(self):
        self._demo_loaded()
        bin_category = self._ref("storage_category_smd_outlet_bin")
        for code in OUTLET_CODES:
            for zone_key, prefix in (("dry", "RAK-D-"), ("chiller", "RAK-C-"), ("freezer", "RAK-F-")):
                with self.subTest(outlet=code, zone=zone_key):
                    zone = self.env.ref(f"{MODULE}.location_{code}_{zone_key}", raise_if_not_found=False)
                    if code == "smd05" and zone_key == "freezer":
                        self.assertFalse(zone, "SMD05 tanpa freezer -> tanpa bin RAK-F")
                        continue
                    bins = self.env["stock.location"].search([("location_id", "=", zone.id)])
                    self.assertTrue(bins)
                    self.assertTrue(all(b.name.startswith(prefix) for b in bins))
                    self.assertEqual(bins.storage_category_id, bin_category)
                    rules = self.Rule.search([("location_out_id", "=", zone.id)])
                    bin_rules = rules.filtered(lambda r: r.sublocation == "closest_location")
                    fallback = rules.filtered(lambda r: r.sublocation == "no")
                    self.assertTrue(bin_rules)
                    self.assertEqual(bin_rules.storage_category_id, bin_category)
                    self.assertEqual(set(bin_rules.mapped("sequence")), {10})
                    self.assertEqual(set(fallback.mapped("sequence")), {20})
                    self.assertEqual(bin_rules.category_id, fallback.category_id, "satu fallback per rule bin")
            fresh = self._ref(f"location_{code}_fresh")
            self.assertFalse(self.env["stock.location"].search([("location_id", "=", fresh.id)]), "Fresh tanpa bin")

    def test_g64_demo_dc_pick_lines_wave_per_zone(self):
        """W-05 runtime: reservasi pick DC dari bin DRY -> baris masuk wave draft zona DRY (auto-confirm mati)."""
        self._demo_loaded()
        outlet = self._ref("warehouse_smd01")
        bin_dry = self._empty_bins("DRY")[:1]
        product = self._product("dry_grocery", name="Mi instan uji wave G64")
        self.env["stock.quant"]._update_available_quantity(product, bin_dry, 10)
        route = outlet.resupply_route_ids.filtered(lambda r: r.supplier_wh_id == self.dc)
        orderpoint = (
            self.env["stock.warehouse.orderpoint"]
            .with_company(self.company)
            ._efn_managed_orderpoint(outlet, product, route)
        )
        orderpoint.write({"qty_to_order_manual": 4})
        orderpoint.action_replenish()
        pick = self.env["stock.move"].search([("product_id", "=", product.id), ("location_id", "=", self.dc_stock.id)])
        self.assertEqual(len(pick), 1)
        pick.picking_id.action_assign()
        waves = self.env["stock.picking.batch"].search(
            [("is_wave", "=", True), ("picking_ids.move_ids.product_id", "=", product.id)]
        )
        self.assertEqual(len(waves), 1, "satu wave per zona sumber")
        self.assertEqual(waves.state, "draft")
        self.assertEqual(waves.picking_type_id, self.dc.pick_type_id)
        lines = waves.picking_ids.move_line_ids.filtered(lambda ml: ml.product_id == product)
        self.assertEqual(lines.location_id, bin_dry)
        self.assertEqual(lines.location_dest_id, self._ref("location_smd_dc_stg_smd01"))

    # --- Migrasi 19.0.4.0.0 idempoten ----------------------------------------------------------------------------
    def _load_migration(self):
        path = file_path(f"{MODULE}/migrations/19.0.4.0.0/post-migrate.py")
        spec = importlib.util.spec_from_file_location("efn_setup_supermarket_migrate_19_0_4_0_0", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_g64_migration_idempotent(self):
        migration = self._load_migration()
        domain = [("company_id", "=", self.company.id)]
        rules_before = self.Rule.search_count(domain)
        pick_type = self.dc.pick_type_id
        snapshot = (pick_type.auto_batch, pick_type.wave_location_ids, pick_type.batch_auto_confirm)
        for _run in range(2):
            migration.migrate(self.env.cr, "19.0.3.0.0")
        self.env.invalidate_all()
        self.assertEqual(self.Rule.search_count(domain), rules_before, "tanpa rule putaway duplikat")
        self.assertEqual((pick_type.auto_batch, pick_type.wave_location_ids, pick_type.batch_auto_confirm), snapshot)

    def test_g64_migration_configures_legacy_pick_type(self):
        migration = self._load_migration()
        pick_type = self.dc.pick_type_id
        pick_type.write({"auto_batch": False, "wave_location_ids": [(5, 0, 0)], "batch_auto_confirm": True})
        migration.migrate(self.env.cr, "19.0.3.0.0")
        self.env.invalidate_all()
        self.assertTrue(pick_type.auto_batch)
        self.assertFalse(pick_type.batch_auto_confirm)
        self.assertEqual(len(pick_type.wave_location_ids), len(ZONES))
