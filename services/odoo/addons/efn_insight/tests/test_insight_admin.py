"""G64 Insight Admin (docs/04 §28.17.3, ADR-052 §3.3 Proposed): HttpCase `GET /efn/insight/open`.

- Flag `INSIGHT_ADMIN_ENABLED` mati (nilai apa pun selain "true" persis) -> grup admin diabaikan, user jatuh ke cakupan
  grup lain (fail closed); `admin` tidak pernah terbit.
- Flag hidup + v3 -> kombinasi S/F menghasilkan bentuk H/I/J; user admin TANPA SMD di company_ids tetap mendapat SMD,
  wids berisi 0 dan DC (bila efn_insight_sm terpasang).
- Versi 1/2 -> tanpa `admin`. wids > 200 -> `scope_too_large`. Audit memuat `roles=admin`.
- User non-admin tidak berubah walau flag hidup.

Kunci uji sintetis (bukan secret) di file sementara; login uji sintetis (tanpa username nyata).
"""

import os
import re
import tempfile
import time
from unittest.mock import patch

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.efn_insight.lib import insight_token as it

TOKEN_RE = re.compile(r'value="(eit[123]\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{43})"')
TEST_KEY = "fedcba9876543210" * 4  # sintetis, 64 hex  # gitleaks:allow (kunci uji palsu)
URL = "https://insight.test"
ESB6 = ["BCF", "BCR", "CUP", "IMD", "OK", "PB", "WTZ"]  # G70: + OK
H_ROLES = ["admin", "category", "dc", "exec", "marketing", "store"]
I_ROLES = ["admin", "exec", "marketing", "store"]
GROUP_ADMIN = "efn_insight.group_insight_admin"


@tagged("efn", "post_install", "-at_install")
class TestInsightAdmin(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.key_file = os.path.join(tmp.name, "insight_sso_key")
        with open(cls.key_file, "w", encoding="ascii") as handle:
            handle.write(TEST_KEY + "\n")

        Company = cls.env["res.company"]
        # Kode company unik per DB: kosongkan dulu (rollback akhir test). active_test=False: arsip juga memegang kode.
        Company.with_context(active_test=False).search([("efn_brand_code", "!=", False)]).write(
            {"efn_brand_code": False}
        )
        Company.flush_model(["efn_brand_code"])
        cls.esb = Company.browse()
        for code in ESB6:
            cls.esb |= Company.create({"name": f"PT Uji Admin {code}", "efn_brand_code": code})
        cls.pb = cls.esb.filtered(lambda c: c.efn_brand_code == "PB")
        cls.gl = Company.create({"name": "PT Uji Admin GL", "efn_brand_code": "GL"})
        cls.sm_installed = "efn_insight_categ_ids" in cls.env["res.users"]._fields

        base = "base.group_user"
        # Admin murni: hanya PB di company_ids (bukan SMD, bukan PT ESB lain).
        cls.admin = new_test_user(
            cls.env,
            login="efn_g64_admin",
            name="Admin Uji",
            groups=f"{base},{GROUP_ADMIN}",
            company_id=cls.pb.id,
            company_ids=[Command.set(cls.pb.ids)],
        )
        # Admin + persona exec: flag mati -> perilaku exec biasa.
        cls.admin_exec = new_test_user(
            cls.env,
            login="efn_g64_admin_exec",
            groups=f"{base},{GROUP_ADMIN},efn_insight.group_insight_exec",
            company_id=cls.pb.id,
            company_ids=[Command.set(cls.pb.ids)],
        )
        # Admin + kepala toko tanpa cabang: flag mati -> no_branch (L-241); flag hidup -> admin menggantikan.
        cls.admin_store = new_test_user(
            cls.env,
            login="efn_g64_admin_store",
            groups=f"{base},{GROUP_ADMIN},efn_insight.group_insight_store",
            company_id=cls.pb.id,
            company_ids=[Command.set(cls.pb.ids)],
        )
        cls.plain = new_test_user(
            cls.env,
            login="efn_g64_plain",
            groups=f"{base},efn_insight.group_insight_user",
            company_id=cls.pb.id,
            company_ids=[Command.set(cls.pb.ids)],
        )
        cls.all_brands = new_test_user(
            cls.env,
            login="efn_g64_allb",
            groups=f"{base},efn_insight.group_insight_all_brands",
            company_id=cls.gl.id,
            company_ids=[Command.set(cls.gl.ids)],
        )

    # ------------------------------------------------------------------ helper
    def _env(self, **overrides):
        values = {
            "INSIGHT_ENABLED": "true",
            "EFN_INSIGHT_URL": URL,
            "EFN_INSIGHT_SSO_KEY_FILE": self.key_file,
            "APP_ENV": "production",
            "EFN_ALLOW_PLAINTEXT": "false",
            "EFN_INSIGHT_TOKEN_VERSION": "3",
            "INSIGHT_SM_ENABLED": "false",
            "INSIGHT_FNB_PERSONA_ENABLED": "false",
            "INSIGHT_ADMIN_ENABLED": "true",
        }
        values.update(overrides)
        return patch.dict(os.environ, values)

    def _open(self, login, unset=(), **env):
        self.authenticate(login, login)
        with self._env(**env):
            for name in unset:
                os.environ.pop(name, None)
            return self.url_open("/efn/insight/open", allow_redirects=False)

    def _payload(self, response):
        self.assertEqual(response.status_code, 200)
        match = TOKEN_RE.search(response.text)
        self.assertTrue(match, "halaman form harus berisi token")
        token = match.group(1)
        now = int(time.time())
        if token.startswith("eit3."):
            return it.verify_token_v3(token, TEST_KEY, now=now)
        if token.startswith("eit2."):
            return it.verify_token_v2(token, TEST_KEY, now=now)
        return it.verify_token(token, TEST_KEY, now=now)

    def _assert_info(self, response, state):
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'data-efn-insight-state="{state}"', response.text)
        self.assertIsNone(TOKEN_RE.search(response.text))

    def _last_audit(self):
        return self.env["ir.logging"].sudo().search([("name", "=", "efn_insight")], order="id desc", limit=1)

    def _make_smd(self):
        """PT SMD + DC + outlet (+ gudang bawaan stock). Hanya bila efn_insight_sm (dan stock) terpasang."""
        if not self.sm_installed:
            self.skipTest("efn_insight_sm tidak terpasang: cakupan SM admin diuji di efn_insight_sm/tests")
        smd = self.env["res.company"].create({"name": "PT Uji Admin SMD", "efn_brand_code": "SMD"})
        Warehouse = self.env["stock.warehouse"]
        dc = Warehouse.create({"name": "DC uji admin", "code": "ADC1", "company_id": smd.id})
        Warehouse.create({"name": "Outlet uji admin", "code": "AOT1", "company_id": smd.id})
        wh_ids = sorted(Warehouse.search([("company_id", "=", smd.id)]).ids)
        return smd, dc, wh_ids

    # ------------------------------------------------------------------ grup (§28.17.3 a)
    def test_group_definition(self):
        group = self.env.ref(GROUP_ADMIN)
        privilege = self.env.ref("efn_insight.res_groups_privilege_insight_admin")
        self.assertEqual(group.name, "Insight Admin — akses penuh")
        self.assertEqual(group.privilege_id, privilege)
        self.assertEqual(privilege.group_ids, group, "satu grup per privilege (widget Odoo 19)")
        self.assertEqual(privilege.sequence, 80)
        self.assertEqual(privilege.category_id, self.env.ref("efn_insight.module_category_efn_insight"))
        # Hanya meng-imply group_insight_user: bukan all_brands, persona, atau kpi_admin.
        self.assertEqual(group.implied_ids, self.env.ref("efn_insight.group_insight_user"))
        self.assertIn("INSIGHT_ADMIN_ENABLED=true", group.comment)
        self.assertFalse(self.admin.has_group("efn_insight.group_insight_all_brands"))
        self.assertEqual(self.admin._efn_insight_personas(), set())

    # ------------------------------------------------------------------ flag mati -> fail closed
    def test_flag_off_admin_ignored(self):
        for value in (None, "false", "0", "1", "yes", "on", "True", "TRUE", " true", ""):
            with self.subTest(value=value):
                unset = ("INSIGHT_ADMIN_ENABLED",) if value is None else ()
                env = {} if value is None else {"INSIGHT_ADMIN_ENABLED": value}
                payload = self._payload(
                    self._open(
                        "efn_g64_admin",
                        unset=unset,
                        INSIGHT_SM_ENABLED="true",
                        INSIGHT_FNB_PERSONA_ENABLED="true",
                        **env,
                    )
                )
                self.assertEqual(payload["v"], 3)
                self.assertEqual(payload["roles"], ["user"])
                self.assertEqual((payload["codes"], payload["cids"]), (["PB"], self.pb.ids))
                self.assertEqual((payload["wids"], payload["brs"]), ([], []))

    def test_flag_off_falls_back_to_other_groups(self):
        payload = self._payload(
            self._open("efn_g64_admin_exec", INSIGHT_ADMIN_ENABLED="false", INSIGHT_FNB_PERSONA_ENABLED="true")
        )
        self.assertEqual(payload["roles"], ["exec", "user"])
        self.assertEqual(payload["codes"], ["PB"])
        # Kepala toko F&B tanpa cabang: tetap kehilangan PT penuh (L-241) bila flag mati.
        response = self._open("efn_g64_admin_store", INSIGHT_ADMIN_ENABLED="false", INSIGHT_FNB_PERSONA_ENABLED="true")
        self._assert_info(response, "no_branch")

    # ------------------------------------------------------------------ flag hidup (§28.17.3 c)
    def test_flag_on_shape_j(self):
        before = self.env["ir.logging"].sudo().search_count([("name", "=", "efn_insight")])
        payload = self._payload(self._open("efn_g64_admin"))
        self.assertEqual(payload["roles"], ["admin"])
        self.assertEqual(payload["codes"], ESB6)
        self.assertEqual(payload["cids"], sorted(self.esb.ids), "semua PT ESB aktif, bukan company_ids")
        self.assertNotIn(self.gl.id, payload["cids"])
        self.assertEqual((payload["wids"], payload["cats"], payload["brs"]), ([], [], []))
        self.assertEqual(payload["name"], "Admin Uji")
        # Audit: satu baris, format lama, roles=admin, tanpa nama/login.
        self.assertEqual(self.env["ir.logging"].sudo().search_count([("name", "=", "efn_insight")]), before + 1)
        line = self._last_audit().message
        self.assertIn(f"insight_open uid={self.admin.id} v=3 codes={','.join(ESB6)} ", line)
        self.assertIn(" roles=admin wids_n=0 cats_n=0 brs_n=0 ", line)
        self.assertNotIn("Admin Uji", line)
        self.assertNotIn("efn_g64_admin", line)

    def test_flag_on_shape_i(self):
        payload = self._payload(self._open("efn_g64_admin", INSIGHT_FNB_PERSONA_ENABLED="true"))
        self.assertEqual(payload["roles"], I_ROLES)
        self.assertEqual(payload["codes"], ESB6)
        self.assertEqual((payload["wids"], payload["brs"]), ([], []))

    def test_flag_on_shape_h_without_smd_in_company_ids(self):
        smd, dc, wh_ids = self._make_smd()
        self.assertNotIn(smd, self.admin.company_ids)
        payload = self._payload(
            self._open("efn_g64_admin", INSIGHT_SM_ENABLED="true", INSIGHT_FNB_PERSONA_ENABLED="true")
        )
        self.assertEqual(payload["roles"], H_ROLES)
        self.assertEqual(payload["codes"], sorted([*ESB6, "SMD"]))
        self.assertEqual(payload["cids"], sorted([*self.esb.ids, smd.id]))
        self.assertEqual(payload["wids"], [0, *wh_ids])
        self.assertIn(dc.id, payload["wids"])
        self.assertEqual((payload["cats"], payload["brs"]), ([], []))
        line = self._last_audit().message
        self.assertIn(" roles=admin,category,dc,exec,marketing,store ", line)
        self.assertIn(f" wids_n={len(payload['wids'])} cats_n=0 brs_n=0 ", line)
        # SM hidup, F&B mati: persona = kelima persona (dari bagian SM).
        payload = self._payload(self._open("efn_g64_admin", INSIGHT_SM_ENABLED="true"))
        self.assertEqual(payload["roles"], H_ROLES)

    def test_flag_on_sm_without_sm_company(self):
        # INSIGHT_SM_ENABLED hidup tetapi tidak ada PT SM aktif -> bentuk I/J (tanpa SMD, tanpa wids).
        payload = self._payload(self._open("efn_g64_admin", INSIGHT_SM_ENABLED="true"))
        self.assertEqual((payload["roles"], payload["codes"], payload["wids"]), (["admin"], ESB6, []))

    def test_admin_replaces_persona_and_branch_rules(self):
        payload = self._payload(self._open("efn_g64_admin_store", INSIGHT_FNB_PERSONA_ENABLED="true"))
        self.assertEqual(payload["roles"], I_ROLES)
        self.assertEqual(payload["brs"], [])
        payload = self._payload(self._open("efn_g64_admin_exec"))
        self.assertEqual(payload["roles"], ["admin"], "persona exec user diabaikan; F&B mati -> tanpa persona")

    def test_rollback_versions_never_issue_admin(self):
        for version, prefix_v in (("1", 1), ("2", 2)):
            with self.subTest(version=version):
                payload = self._payload(
                    self._open(
                        "efn_g64_admin",
                        EFN_INSIGHT_TOKEN_VERSION=version,
                        INSIGHT_SM_ENABLED="true",
                        INSIGHT_FNB_PERSONA_ENABLED="true",
                    )
                )
                self.assertEqual(payload["v"], prefix_v)
                self.assertEqual(payload["roles"], ["user"])
                self.assertEqual(payload["codes"], ["PB"])

    def test_non_admin_unchanged_with_flag_on(self):
        payload = self._payload(self._open("efn_g64_plain", INSIGHT_FNB_PERSONA_ENABLED="true"))
        self.assertEqual((payload["roles"], payload["codes"]), (["user"], ["PB"]))
        payload = self._payload(self._open("efn_g64_allb", INSIGHT_FNB_PERSONA_ENABLED="true"))
        self.assertEqual((payload["roles"], payload["codes"]), (["all_brands"], ESB6))
        self.assertEqual(payload["cids"], sorted(self.esb.ids))

    def test_scope_too_large_never_truncated(self):
        calls = []

        def fake_scope(user, personas=None, admin=False):
            calls.append(admin)
            return {
                "personas": sorted(it.PERSONAS),
                "codes": ["SMD"],
                "cids": [self.gl.id],
                "wids": list(range(0, 201)),
                "cats": [],
                "no_outlet": False,
            }

        with patch.object(self.registry["res.users"], "_efn_insight_sm_scope", fake_scope):
            response = self._open("efn_g64_admin", INSIGHT_SM_ENABLED="true")
        self._assert_info(response, "scope_too_large")
        self.assertEqual(calls, [True], "hook dipanggil sekali dengan admin=True")
