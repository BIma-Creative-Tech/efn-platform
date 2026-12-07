"""G70 (keputusan pemilik proyek 4 Des 2026, K-G70-1): company PT Oriental Kopi (OK), pola IMD/CUP (G43).

Data PT placeholder (Q-OK1): nama "(placeholder)", tanpa NPWP/alamat. Barang kemasan/merchandise = PPN template
(tax_ST4) di produk; fiscal position F&B tidak memetakannya (tanpa SC). Migrasi 19.0.1.10.0 untuk DB lama diuji
idempoten dan hanya menyentuh OK.
"""

import importlib.util
import os

from odoo.tests import TransactionCase, tagged

MIGRATION = os.path.join(os.path.dirname(__file__), "..", "migrations", "19.0.1.10.0", "post-migrate.py")


def _load_migration():
    spec = importlib.util.spec_from_file_location("efn_setup_company_g70_post_migrate", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("post_install", "-at_install", "efn")
class TestG70Company(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("efn_setup_company.company_ok")
        cls.admin = cls.env.ref("base.user_admin")

    def test_company_exists_as_placeholder_root_fnb(self):
        company = self.company
        self.assertEqual(company.name, "PT Oriental Kopi (placeholder)")
        self.assertEqual((company.efn_brand_code, company.efn_business_type), ("OK", "fnb"))
        self.assertFalse(company.parent_id)
        self.assertEqual(company.currency_id, self.env.ref("base.IDR"))
        self.assertEqual(company.country_id, self.env.ref("base.id"))
        self.assertEqual(company.chart_template, "id")
        self.assertFalse(company.vat_check_vies)
        # Q-OK1: tanpa NPWP / alamat nyata di repo.
        self.assertFalse(company.vat)
        self.assertFalse(company.street)
        self.assertFalse(company.efn_is_merchant_of_record)
        self.assertEqual(company.tax_calculation_rounding_method, "round_globally")
        self.assertEqual(company.account_price_include, "tax_excluded")
        self.assertIn(company, self.admin.company_ids)

    def test_code_unique_per_database(self):
        Company = self.env["res.company"].sudo().with_context(active_test=False)
        self.assertEqual(Company.search_count([("efn_brand_code", "=", "OK")]), 1)

    def test_pb1_default_is_company_sale_tax(self):
        pb1 = self.env.ref("efn_setup_company.tax_pb1_10_ok")
        group = self.env.ref("efn_setup_company.tax_group_pb1_ok")
        self.assertEqual(self.company.account_sale_tax_id, pb1)
        self.assertEqual((pb1.company_id, group.company_id, pb1.tax_group_id), (self.company, self.company, group))
        self.assertEqual((pb1.amount_type, pb1.amount, pb1.type_tax_use), ("percent", 10.0, "sale"))
        self.assertEqual(pb1.invoice_label, "PB1")
        self.assertIn("PLACEHOLDER", pb1.name)

    def test_retail_ppn_not_mapped_by_fnb_fiscal_positions(self):
        # Barang kemasan/merchandise memakai PPN template (tax_ST4, label "PPN 11%"); FP dine-in/non-dine-in hanya
        # memetakan PB1 default, jadi PPN tetap dan tidak ada SC (konfirmasi pemilik proyek: kemasan & tas = PPN).
        ppn = self.env.ref(f"account.{self.company.id}_tax_ST4")
        sc = self.env.ref("efn_setup_company.tax_service_charge_5_ok")
        self.assertEqual(ppn.company_id, self.company)
        self.assertEqual(ppn.invoice_label, "PPN 11%")
        for xmlid in ("fiscal_position_ok_dine_in", "fiscal_position_ok_non_dine_in"):
            fp = self.env.ref(f"efn_setup_company.{xmlid}")
            with self.subTest(fp=xmlid):
                mapped = fp.map_tax(ppn)
                self.assertEqual(mapped, ppn)
                self.assertNotIn(sc, mapped)

    def test_migration_noop_without_version(self):
        self.company.tax_calculation_rounding_method = "round_per_line"
        self.env.flush_all()
        _load_migration().migrate(self.env.cr, None)
        self.env.invalidate_all()
        self.assertEqual(self.company.tax_calculation_rounding_method, "round_per_line")

    def test_migration_idempotent_and_scoped(self):
        migration = _load_migration()
        ok = self.company
        imd = self.env.ref("efn_setup_company.company_imd")
        # Kondisi DB lama setelah upgrade: blok noupdate tidak jalan untuk company baru.
        ok.tax_calculation_rounding_method = "round_per_line"
        self.env.ref(f"account.{ok.id}_tax_ST4").invoice_label = "12%"
        self.env.ref(f"account.{ok.id}_l10n_id_tax_group_non_luxury_goods").name = "Non-luxury Good Taxes"
        self.admin.company_ids = [(3, ok.id)]
        # Company lain TIDAK boleh disentuh migrasi.
        imd.tax_calculation_rounding_method = "round_per_line"
        self.env.ref(f"account.{imd.id}_tax_ST4").invoice_label = "label admin IMD"
        self.env.flush_all()

        for run in (1, 2):
            with self.subTest(run=run):
                migration.migrate(self.env.cr, "19.0.1.9.0")
                self.env.invalidate_all()
                self.assertEqual(ok.tax_calculation_rounding_method, "round_globally")
                self.assertEqual(self.env.ref(f"account.{ok.id}_tax_ST4").invoice_label, "PPN 11%")
                self.assertEqual(self.env.ref(f"account.{ok.id}_tax_ST2").invoice_label, "Bebas PPN")
                self.assertEqual(self.env.ref(f"account.{ok.id}_l10n_id_tax_group_non_luxury_goods").name, "PPN 11%")
                self.assertIn(ok, self.admin.company_ids)
                # PB1 default dan data PT placeholder tidak diubah migrasi.
                self.assertEqual(ok.account_sale_tax_id.invoice_label, "PB1")
                self.assertFalse(ok.vat)
                self.assertEqual(imd.tax_calculation_rounding_method, "round_per_line")
                self.assertEqual(self.env.ref(f"account.{imd.id}_tax_ST4").invoice_label, "label admin IMD")
        self.assertEqual(len(self.admin.company_ids.filtered(lambda c: c == ok)), 1)

    def test_migration_helper_returns_only_g70_company(self):
        self.assertEqual(_load_migration().apply_g70_company_defaults(self.env), self.company)
