"""W-10 resolver scan ``stock.location.efn_scan_resolve`` (fit-gap G64 §6/§9).

GS1, EAN-13, lokasi, lot, netral, company.
"""

from datetime import datetime

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

# EAN-13 valid (digit cek 1); GTIN-14 = "0" + EAN-13.
EAN13 = "4006381333931"
GS1_FULL = "01" + "0" + EAN13 + "17" + "271231" + "10" + "LOTW1"


@tagged("post_install", "-at_install", "efn")
class TestEfnWmsScanResolve(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company_a = env["res.company"].create({"name": "PT Uji Scan A"})
        cls.company_b = env["res.company"].create({"name": "PT Uji Scan B"})
        cls.company_a.nomenclature_id = env.ref("barcodes_gs1_nomenclature.default_gs1_nomenclature")
        Warehouse = env["stock.warehouse"]
        cls.wh_a = Warehouse.create({"name": "Gudang scan A", "code": "WSA1", "company_id": cls.company_a.id})
        cls.wh_b = Warehouse.create({"name": "Gudang scan B", "code": "WSB1", "company_id": cls.company_b.id})
        Location = env["stock.location"]
        cls.loc_a = Location.create(
            {
                "name": "DRY-A-01-01",
                "barcode": "WMS-A-BIN1",
                "location_id": cls.wh_a.lot_stock_id.id,
                "company_id": cls.company_a.id,
            }
        )
        cls.loc_b = Location.create(
            {
                "name": "DRY-A-01-01",
                "barcode": "WMS-B-BIN1",
                "location_id": cls.wh_b.lot_stock_id.id,
                "company_id": cls.company_b.id,
            }
        )
        Product = env["product.product"]
        cls.product_a = Product.create(
            {
                "name": "Susu scan A (uji)",
                "is_storable": True,
                "tracking": "lot",
                "use_expiration_date": True,
                "barcode": EAN13,
                "company_id": cls.company_a.id,
            }
        )
        cls.product_b = Product.create(
            {
                "name": "Susu scan B (uji)",
                "is_storable": True,
                "barcode": "2900000000017",
                "company_id": cls.company_b.id,
            }
        )
        cls.lot_a = env["stock.lot"].create(
            {
                "name": "LOTW1",
                "product_id": cls.product_a.id,
                "company_id": cls.company_a.id,
                "expiration_date": datetime(2027, 12, 31, 5, 0),
            }
        )
        cls.operator = new_test_user(
            env, login="efn_wms_scan_op_uji", groups="efn_wms.group_wms_operator", company_id=cls.company_a.id
        )
        cls.operator_ab = new_test_user(
            env,
            login="efn_wms_scan_op_ab_uji",
            groups="efn_wms.group_wms_operator",
            company_id=cls.company_a.id,
            company_ids=[(6, 0, (cls.company_a | cls.company_b).ids)],
        )
        cls.stock_user = new_test_user(
            env, login="efn_wms_scan_plain_uji", groups="stock.group_stock_user", company_id=cls.company_a.id
        )

    def resolve(self, code, user=None, company=None):
        Location = self.env["stock.location"].with_user(user or self.operator)
        if company:
            Location = Location.with_company(company)
        return Location.efn_scan_resolve(code)

    def test_location_barcode(self):
        result = self.resolve("WMS-A-BIN1")
        self.assertEqual(result["type"], "location")
        self.assertEqual(result["location"]["id"], self.loc_a.id)

    def test_ean13_product(self):
        result = self.resolve(EAN13)
        self.assertEqual(result["type"], "product")
        self.assertEqual(result["product"]["id"], self.product_a.id)
        self.assertEqual(result["product"]["tracking"], "lot")

    def test_gs1_gtin_lot_expiry(self):
        result = self.resolve(GS1_FULL)
        self.assertEqual(result["type"], "gs1")
        self.assertEqual(result["product"]["id"], self.product_a.id)
        self.assertEqual(result["lot_name"], "LOTW1")
        self.assertEqual(result["lot"]["id"], self.lot_a.id)
        self.assertEqual(result["expiration_date"], "2027-12-31")

    def test_lot_name_alone(self):
        result = self.resolve("LOTW1")
        self.assertEqual(result["type"], "lot")
        self.assertEqual((result["lot"]["id"], result["product"]["id"]), (self.lot_a.id, self.product_a.id))

    def test_unknown_is_neutral(self):
        for code in ("TIDAK-ADA-123", "", "   ", "X" * 500):
            with self.subTest(code=code[:20]):
                result = self.resolve(code)
                self.assertEqual(result["type"], "unknown")
                self.assertFalse(any(result[key] for key in result if key != "type"))
        self.assertEqual(self.env["stock.location"].with_user(self.operator).efn_scan_resolve(None)["type"], "unknown")

    def test_company_scope(self):
        # Barcode milik PT B -> netral bagi operator PT A (tidak membocorkan keberadaannya).
        for code in ("WMS-B-BIN1", "2900000000017"):
            with self.subTest(code=code):
                self.assertEqual(self.resolve(code)["type"], "unknown")
        # Operator dua PT: dibatasi company aktif.
        self.assertEqual(self.resolve("WMS-B-BIN1", user=self.operator_ab)["type"], "unknown")
        result = self.resolve("WMS-B-BIN1", user=self.operator_ab, company=self.company_b)
        self.assertEqual((result["type"], result["location"]["id"]), ("location", self.loc_b.id))
        self.assertEqual(self.resolve("WMS-A-BIN1", user=self.operator_ab, company=self.company_b)["type"], "unknown")

    def test_requires_operator_group(self):
        with self.assertRaises(AccessError):
            self.resolve("WMS-A-BIN1", user=self.stock_user)
