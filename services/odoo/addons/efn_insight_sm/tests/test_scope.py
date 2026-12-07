"""Cakupan persona supermarket (docs/04 §28.13.3 butir 2) + konsistensi token eit2 dari cakupan nyata.

G64 (docs/04 §28.17.3 c butir 0): hook `admin=True` (semua PT SM aktif, wids 0 + semua warehouse, kelima persona).
"""

from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.efn_audit.models.base import is_critical_grant
from odoo.addons.efn_insight.controllers.main import _admin_scope, _insight_scope, merge_scope, merge_scope_v3
from odoo.addons.efn_insight.lib import insight_token as it

from .common import setup_sm_fixture


@tagged("efn", "post_install", "-at_install")
class TestInsightSmScope(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        setup_sm_fixture(cls)

    def _scope(self, user):
        return user.with_user(user)._efn_insight_sm_scope()

    def _token_payload(self, user):
        """Payload eit2 lengkap seperti controller (ESB + SM) — wajib lolos aturan konsistensi."""
        scope = merge_scope(_insight_scope(self.env, user), self._scope(user))
        return it.build_payload_v2(sub=user.id, name=user.name, iat=1795000000, jti="a" * 32, **scope)

    def test_org_personas_all_warehouses_plus_zero(self):
        for persona in ("exec", "category", "dc", "marketing"):
            with self.subTest(persona=persona):
                user = self.make_user(f"efn_sm_scope_{persona}", [persona])
                scope = self._scope(user)
                self.assertEqual(scope["personas"], [persona])
                self.assertEqual(scope["codes"], ["SMD"])
                self.assertEqual(scope["cids"], [self.smd.id])
                self.assertEqual(scope["wids"], [0, *self.smd_wh_ids])
                self.assertIn(self.dc.id, scope["wids"])
                self.assertNotIn(self.pb_wh.id, scope["wids"])
                self.assertEqual(scope["cats"], [])
                self.assertFalse(scope["no_outlet"])
                payload = self._token_payload(user)
                self.assertEqual(payload["roles"], sorted([persona, "user"]))

    def test_store_only_own_outlet_without_zero(self):
        user = self.make_user("efn_sm_scope_store", ["store"])
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet1.id, self.pb_wh.id])]
        scope = self._scope(user)
        self.assertEqual(scope["personas"], ["store"])
        self.assertEqual(scope["wids"], [self.outlet1.id], "gudang PT lain (PB) tidak ikut; tanpa 0")
        payload = self._token_payload(user)
        self.assertEqual(payload["roles"], ["store", "user"])
        self.assertEqual(payload["codes"], ["SMD"])

    def test_store_without_outlet_is_no_outlet(self):
        user = self.make_user("efn_sm_scope_store_none", ["store"])
        scope = self._scope(user)
        self.assertEqual(scope["personas"], [])
        self.assertEqual(scope["wids"], [])
        self.assertTrue(scope["no_outlet"])
        # Outlet di PT lain saja juga tidak sah.
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.pb_wh.id])]
        self.assertTrue(self._scope(user)["no_outlet"])
        # Outlet diarsipkan tidak ikut.
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet2.id])]
        self.outlet2.active = False
        self.assertTrue(self._scope(user)["no_outlet"])

    def test_store_plus_exec(self):
        # Vektor A kontrak: exec + store -> wids = {0} ∪ semua warehouse.
        user = self.make_user("efn_sm_scope_exec_store", ["exec", "store"], companies=self.smd | self.pb)
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet1.id])]
        payload = self._token_payload(user)
        self.assertEqual(payload["roles"], ["exec", "store", "user"])
        self.assertEqual(payload["codes"], ["PB", "SMD"])
        self.assertEqual(payload["cids"], sorted([self.smd.id, self.pb.id]))
        self.assertEqual(payload["wids"], [0, *self.smd_wh_ids])

    def test_store_dropped_with_marketing_or_dc(self):
        # SEC-G47-01: store + marketing/dc tidak boleh membuka view store untuk semua outlet.
        for persona in ("marketing", "dc", "category"):  # SEC-G51-01: category juga
            with self.subTest(persona=persona):
                user = self.make_user(f"efn_sm_scope_{persona}_store", [persona, "store"])
                user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet1.id])]
                scope = self._scope(user)
                self.assertEqual(scope["personas"], [persona])
                self.assertEqual(self._token_payload(user)["roles"], [persona, "user"])

    def test_hook_uses_g_prime_from_controller(self):
        # G52 (docs/04 §28.15.4 butir 1): controller mengirim G'; hook memakai itu, bukan grup user.
        user = self.make_user("efn_sm_scope_gprime", ["marketing", "store"])
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet1.id])]
        g_prime, suppressed = it.suppress_store(user._efn_insight_personas())
        self.assertEqual((set(g_prime), suppressed), ({"marketing"}, True))
        scope = user.with_user(user)._efn_insight_sm_scope(personas=g_prime)
        self.assertEqual(scope["personas"], ["marketing"])
        self.assertEqual(user.with_user(user)._efn_insight_sm_scope(personas=frozenset())["personas"], [])

    def test_category_cats(self):
        user = self.make_user("efn_sm_scope_cat", ["category"])
        user.sudo().efn_insight_categ_ids = [Command.set([self.categ_b.id, self.categ_a.id])]
        scope = self._scope(user)
        self.assertEqual(scope["cats"], sorted([self.categ_a.id, self.categ_b.id]))
        self.assertEqual(self._token_payload(user)["cats"], scope["cats"])
        # Kategori dihapus -> hilang dari cats (relasi ondelete cascade).
        self.categ_b.unlink()
        self.assertEqual(self._scope(user)["cats"], [self.categ_a.id])

    def test_cats_only_for_category_persona(self):
        user = self.make_user("efn_sm_scope_exec_cats", ["exec"])
        user.sudo().efn_insight_categ_ids = [Command.set([self.categ_a.id])]
        self.assertEqual(self._scope(user)["cats"], [])

    def test_no_sm_company_no_persona(self):
        user = self.make_user("efn_sm_scope_pb_only", ["exec", "store"], companies=self.pb)
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet1.id])]
        scope = self._scope(user)
        self.assertEqual(scope["personas"], [])
        self.assertEqual((scope["codes"], scope["cids"], scope["wids"]), ([], [], []))
        payload = self._token_payload(user)
        self.assertEqual(payload["roles"], ["user"])
        self.assertEqual(payload["codes"], ["PB"])

    def test_archived_sm_company_excluded(self):
        user = self.make_user("efn_sm_scope_arch", ["exec"], companies=self.pb | self.smd)
        self.smd.active = False
        self.assertEqual(self._scope(user)["personas"], [])

    def test_sm_company_in_company_ids_not_switcher(self):
        # Company aktif di pemilih = PB; SMD hanya di company_ids -> tetap masuk (pola §26.2 / Q-INS2).
        user = self.make_user("efn_sm_scope_switch", ["dc"], companies=self.pb | self.smd)
        self.assertEqual(user.company_id, self.pb)
        self.assertEqual(self._scope(user)["cids"], [self.smd.id])

    def test_all_brands_does_not_grant_smc(self):
        all_brands = ["efn_insight.group_insight_all_brands"]
        user = self.make_user("efn_sm_scope_allb", [], companies=self.gl, extra=all_brands)
        self.assertEqual(self._scope(user)["personas"], [])
        user2 = self.make_user(
            "efn_sm_scope_allb_exec", ["exec"], companies=self.smd, extra=["efn_insight.group_insight_all_brands"]
        )
        payload = self._token_payload(user2)
        self.assertEqual(payload["roles"], ["all_brands", "exec"])
        self.assertIn("SMD", payload["codes"])
        self.assertIn(self.smd.id, payload["cids"])

    def test_without_persona_empty(self):
        user = self.make_user("efn_sm_scope_plain", [], extra=["efn_insight.group_insight_user"])
        scope = self._scope(user)
        self.assertEqual(scope["personas"], [])
        self.assertFalse(scope["no_outlet"])

    # ------------------------------------------------------------------ G64 admin (docs/04 §28.17.3 c butir 0)
    def _admin_scope(self, user):
        return user.with_user(user)._efn_insight_sm_scope(personas=None, admin=True)

    def test_admin_hook_all_sm_companies_without_company_ids(self):
        # User admin tanpa persona dan TANPA SMD di company_ids -> tetap semua PT SM + wids 0 + semua warehouse (DC).
        user = self.make_user("efn_sm_scope_admin", [], companies=self.pb, extra=["efn_insight.group_insight_admin"])
        self.assertNotIn(self.smd, user.company_ids)
        scope = self._admin_scope(user)
        self.assertEqual(scope["personas"], sorted(it.PERSONAS))
        self.assertEqual(scope["codes"], ["SMD"])
        self.assertEqual(scope["cids"], [self.smd.id])
        self.assertEqual(scope["wids"], [0, *self.smd_wh_ids])
        self.assertIn(self.dc.id, scope["wids"])
        self.assertNotIn(self.pb_wh.id, scope["wids"])
        self.assertEqual(scope["cats"], [])
        self.assertFalse(scope["no_outlet"])
        # Hook tanpa admin untuk user yang sama = kosong (tanpa persona, tanpa PT SM di company_ids).
        self.assertEqual(self._scope(user)["personas"], [])

    def test_admin_hook_ignores_personas_outlets_and_categories(self):
        user = self.make_user("efn_sm_scope_admin_store", ["store", "category"], companies=self.smd)
        user.sudo().efn_outlet_warehouse_ids = [Command.set([self.outlet1.id])]
        user.sudo().efn_insight_categ_ids = [Command.set([self.categ_a.id])]
        scope = user.with_user(user)._efn_insight_sm_scope(personas=frozenset({"category"}), admin=True)
        self.assertEqual(scope["personas"], sorted(it.PERSONAS))
        self.assertEqual(scope["wids"], [0, *self.smd_wh_ids])
        self.assertEqual(scope["cats"], [], "admin: cats = [] (T9a)")

    def test_admin_hook_archived_company_and_warehouse_excluded(self):
        user = self.make_user("efn_sm_scope_admin_arch", [], companies=self.pb)
        self.outlet2.active = False
        self.assertNotIn(self.outlet2.id, self._admin_scope(user)["wids"])
        self.smd.active = False
        scope = self._admin_scope(user)
        self.assertEqual((scope["personas"], scope["codes"], scope["cids"], scope["wids"]), ([], [], [], []))

    def test_admin_scope_builds_valid_h_shape_token(self):
        # Controller (docs/04 §28.17.3 c): bagian ESB admin + hook admin -> payload lolos T1-T9 (bentuk H).
        user = self.make_user("efn_sm_scope_admin_h", [], companies=self.pb, extra=["efn_insight.group_insight_admin"])
        esb, sm = _admin_scope(self.env, user, fnb=True, sm_enabled=True)
        payload = it.build_payload_v3(
            sub=user.id, name=user.name, iat=1795000000, jti="a" * 32, **merge_scope_v3(esb, sm)
        )
        self.assertEqual(payload["roles"], ["admin", "category", "dc", "exec", "marketing", "store"])
        self.assertEqual(payload["codes"], sorted(it.ESB_CODES | {"SMD"}))
        self.assertEqual(payload["cids"], sorted([self.pb.id, self.smd.id]))
        self.assertEqual(payload["wids"], [0, *self.smd_wh_ids])
        # SM mati -> tanpa hook; F&B mati -> roles admin saja (bentuk J).
        esb, sm = _admin_scope(self.env, user, fnb=False, sm_enabled=False)
        payload = it.build_payload_v3(
            sub=user.id, name=user.name, iat=1795000000, jti="a" * 32, **merge_scope_v3(esb, sm)
        )
        self.assertEqual((payload["roles"], payload["codes"], payload["wids"]), (["admin"], sorted(it.ESB_CODES), []))

    def test_admin_group_is_critical_grant(self):
        # docs/04 §28.17.3 a/g: pemberian grup admin = critical grant efn_audit (mekanisme access_extra).
        self.assertTrue(is_critical_grant(self.env, self.env.ref("efn_insight.group_insight_admin").ids))
        self.assertFalse(is_critical_grant(self.env, self.env.ref("efn_insight.group_insight_user").ids))

    def test_kpi_admin_is_not_persona(self):
        user = self.make_user("efn_sm_scope_kpi", ["kpi_admin"])
        self.assertFalse(user.has_group("efn_insight.group_insight_user"))
        self.assertEqual(self._scope(user)["personas"], [])
