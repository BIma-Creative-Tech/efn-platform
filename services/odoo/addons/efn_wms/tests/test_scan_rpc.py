"""W-09 RPC layar aplikasi scan ``efn_scan_*`` (fit-gap G64 §6/§9, docs/design/efn-wms-scan.md §6).

Happy path + isolasi company + cek grup + short pick backorder + override putaway beralasan + hitung tanpa apply +
penolakan assortment.
"""

from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

EAN_PLAIN = "4006381333948"
EAN_LOT = "4006381333955"


@tagged("post_install", "-at_install", "efn")
class TestEfnWmsScanRpc(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env["res.company"].create({"name": "PT Uji Scan RPC"})
        cls.company_b = env["res.company"].create({"name": "PT Uji Scan RPC B"})
        Warehouse = env["stock.warehouse"]
        cls.wh = Warehouse.create({"name": "DC scan rpc", "code": "WSR1", "company_id": cls.company.id})
        cls.wh_b = Warehouse.create({"name": "DC scan rpc B", "code": "WSR2", "company_id": cls.company_b.id})
        cls.outlet = Warehouse.create({"name": "Outlet scan rpc", "code": "WSR3", "company_id": cls.company.id})
        Location = env["stock.location"]
        cls.stock = cls.wh.lot_stock_id
        cls.zone = Location.create({"name": "DRYR", "location_id": cls.stock.id, "company_id": cls.company.id})

        def bin_(name, parent, company=None):
            return Location.create(
                {
                    "name": name,
                    "barcode": f"WSR-{name}",
                    "location_id": parent.id,
                    "company_id": (company or cls.company).id,
                }
            )

        cls.bin1 = bin_("DRYR-A-01-01", cls.zone)
        cls.bin2 = bin_("DRYR-A-01-02", cls.zone)
        cls.bin_b = bin_("DRYR-A-01-01", cls.wh_b.lot_stock_id, cls.company_b)
        cls.rcv = bin_("RCVR", cls.wh.view_location_id)
        cls.lane = bin_("STG-WSR3", cls.wh.view_location_id)
        cls.lane_other = bin_("STG-WSR9", cls.wh.view_location_id)
        Product = env["product.product"]
        cls.product = Product.create(
            {"name": "Teh scan (uji)", "is_storable": True, "barcode": EAN_PLAIN, "company_id": cls.company.id}
        )
        cls.product_lot = Product.create(
            {
                "name": "Yogurt scan (uji)",
                "is_storable": True,
                "tracking": "lot",
                "use_expiration_date": True,
                "barcode": EAN_LOT,
                "company_id": cls.company.id,
            }
        )
        cls.op = new_test_user(
            env, login="efn_wms_rpc_op", groups="efn_wms.group_wms_operator", company_id=cls.company.id
        )
        cls.op2 = new_test_user(
            env, login="efn_wms_rpc_op2", groups="efn_wms.group_wms_operator", company_id=cls.company.id
        )
        cls.op_b = new_test_user(
            env, login="efn_wms_rpc_op_b", groups="efn_wms.group_wms_operator", company_id=cls.company_b.id
        )
        cls.stock_user = new_test_user(
            env, login="efn_wms_rpc_plain", groups="stock.group_stock_user", company_id=cls.company.id
        )
        cls.manager = new_test_user(
            env,
            login="efn_wms_rpc_mgr",
            groups="efn_wms.group_wms_supervisor,stock.group_stock_manager",
            company_id=cls.company.id,
        )

    # ------------------------------------------------------------------ helper
    def call(self, model, method, *args, user=None, **kwargs):
        return getattr(self.env[model].with_user(user or self.op), method)(*args, **kwargs)

    def picking(self, picking_type, source, dest, lines):
        return (
            self.env["stock.picking"]
            .with_company(self.company)
            .create(
                {
                    "picking_type_id": picking_type.id,
                    "location_id": source.id,
                    "location_dest_id": dest.id,
                    "company_id": self.company.id,
                    "move_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_qty": qty,
                                "location_id": source.id,
                                "location_dest_id": dest.id,
                                "company_id": self.company.id,
                            },
                        )
                        for product, qty in lines
                    ],
                }
            )
        )

    def receipt(self, lines):
        picking = self.picking(self.wh.in_type_id, self.env.ref("stock.stock_location_suppliers"), self.stock, lines)
        picking.action_confirm()
        self.assertEqual(picking.state, "assigned")
        return picking

    def wave(self, qty=5.0, stock_qty=10.0, dest=None):
        self.env["stock.quant"]._update_available_quantity(self.product, self.bin1, stock_qty)
        picking = self.picking(self.wh.int_type_id, self.stock, dest or self.lane, [(self.product, qty)])
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.state, "assigned")
        batch = (
            self.env["stock.picking.batch"]
            .with_company(self.company)
            .create(
                {
                    "is_wave": True,
                    "company_id": self.company.id,
                    "picking_type_id": self.wh.int_type_id.id,
                    "picking_ids": [(6, 0, picking.ids)],
                }
            )
        )
        batch.action_confirm()
        self.assertEqual(batch.state, "in_progress")
        return batch, picking

    # ------------------------------------------------------------------ home / hak / company
    def test_home_counts_rights_and_config(self):
        self.receipt([(self.product, 3)])
        home = self.call("stock.location", "efn_scan_home")
        counts = {t["task"]: t["count"] for t in home["tasks"]}
        self.assertEqual(counts["receive"], 1)
        self.assertEqual(home["company"]["id"], self.company.id)
        self.assertFalse(home["rights"]["is_supervisor"])
        self.assertFalse(home["rights"]["can_apply_count"])
        self.assertEqual(
            home["config"],
            {
                "backorder_default": "backorder",
                "lot_change_allowed": False,
                "over_receipt_tolerance_pct": 0.0,
                "blind_count": True,
            },
        )
        self.assertTrue(home["server_time"])
        manager_home = self.call("stock.location", "efn_scan_home", user=self.manager)
        self.assertTrue(manager_home["rights"]["is_supervisor"])
        self.assertTrue(manager_home["rights"]["can_apply_count"])
        reasons = self.call("stock.location", "efn_scan_override_reasons", "short_pick")
        self.assertIn("not_found", [r["code"] for r in reasons])
        self.assertTrue(next(r for r in reasons if r["code"] == "other")["needs_note"])
        with self.assertRaisesRegex(UserError, "efn_wms:bad_input"):
            self.call("stock.location", "efn_scan_override_reasons", "hack")

    def test_operator_group_required(self):
        picking = self.receipt([(self.product, 3)])
        calls = [
            ("stock.location", "efn_scan_home", ()),
            ("stock.location", "efn_scan_override_reasons", ("putaway",)),
            ("stock.picking", "efn_scan_receive_list", ()),
            ("stock.picking", "efn_scan_receive_open", (picking.id,)),
            ("stock.picking", "efn_scan_receive_set", (picking.id, self.product.id, 1)),
            ("stock.picking", "efn_scan_receive_validate", (picking.id,)),
            ("stock.move.line", "efn_scan_putaway_list", ()),
            ("stock.picking.batch", "efn_scan_pick_waves", ()),
            ("stock.picking.batch", "efn_scan_pick_claim", (1,)),
            ("stock.quant", "efn_scan_count_list", ()),
            ("stock.quant", "efn_scan_count_submit", (self.bin1.id, [], True)),
        ]
        for model, method, args in calls:
            with self.subTest(method=method), self.assertRaisesRegex(AccessError, "efn_wms:forbidden"):
                self.call(model, method, *args, user=self.stock_user)
        # Review/apply hitung: hanya Inventory Administrator (operator ditolak).
        for method in ("efn_scan_count_review", "efn_scan_count_apply"):
            with self.subTest(method=method), self.assertRaises(AccessError):
                self.call("stock.quant", method, self.bin1.id)

    def test_company_isolation(self):
        picking = self.receipt([(self.product, 3)])
        batch, _picking = self.wave()
        with self.assertRaisesRegex(UserError, "efn_wms:not_found"):
            self.call("stock.picking", "efn_scan_receive_open", picking.id, user=self.op_b)
        self.assertFalse(self.call("stock.picking", "efn_scan_receive_list", user=self.op_b)["pickings"])
        self.assertFalse(self.call("stock.picking.batch", "efn_scan_pick_waves", user=self.op_b)["waves"])
        with self.assertRaisesRegex(UserError, "efn_wms:not_found"):
            self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id, user=self.op_b)
        with self.assertRaisesRegex(UserError, "efn_wms:not_found"):
            self.call("stock.quant", "efn_scan_count_submit", self.bin1.id, [], True, user=self.op_b)
        # Operator PT A tidak bisa menyimpan ke bin PT B.
        line = self.putaway_picking().move_line_ids
        with self.assertRaisesRegex(UserError, "efn_wms:bin_invalid"):
            self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.bin_b.id)

    # ------------------------------------------------------------------ receive
    def test_receive_lot_partial_with_backorder(self):
        picking = self.receipt([(self.product_lot, 10), (self.product, 2)])
        listed = self.call("stock.picking", "efn_scan_receive_list")["pickings"]
        self.assertEqual([p["id"] for p in listed], picking.ids)
        opened = self.call("stock.picking", "efn_scan_receive_open", barcode=picking.name)
        self.assertEqual(opened["picking"]["id"], picking.id)
        with self.assertRaisesRegex(UserError, "efn_wms:lot_required"):
            self.call("stock.picking", "efn_scan_receive_set", picking.id, self.product_lot.id, 6)
        with self.assertRaisesRegex(UserError, "efn_wms:expiry_required"):
            self.call("stock.picking", "efn_scan_receive_set", picking.id, self.product_lot.id, 6, lot_name="LR-1")
        result = self.call(
            "stock.picking",
            "efn_scan_receive_set",
            picking.id,
            self.product_lot.id,
            5,
            lot_name="LR-1",
            expiration_date="2027-06-30",
        )
        self.assertTrue(result["ok"])
        # Mode tambah (hitung dengan scan): +1; ED lot baru diambil dari baris lot yang sama di dokumen ini.
        result = self.call(
            "stock.picking",
            "efn_scan_receive_set",
            picking.id,
            self.product_lot.id,
            1,
            lot_name="LR-1",
            mode="add",
        )
        line = next(li for li in result["lines"] if li["product"]["id"] == self.product_lot.id)
        self.assertEqual(line["done"], 6)
        with self.assertRaisesRegex(UserError, "efn_wms:over_receipt"):
            self.call("stock.picking", "efn_scan_receive_set", picking.id, self.product_lot.id, 11, lot_name="LR-1")
        other = self.env["product.product"].create({"name": "Bukan di dokumen (uji)", "is_storable": True})
        with self.assertRaisesRegex(UserError, "efn_wms:product_not_in_document"):
            self.call("stock.picking", "efn_scan_receive_set", picking.id, other.id, 1)
        # Produk tanpa lot tidak dipindai -> tidak diterima. Tipe ``ask`` -> pilihan backorder dari server.
        pending = self.call("stock.picking", "efn_scan_receive_validate", picking.id)
        self.assertFalse(pending["done"])
        self.assertEqual(pending["pending_choice"]["kind"], "backorder")
        self.assertEqual(pending["pending_choice"]["default"], "create")
        done = self.call("stock.picking", "efn_scan_receive_validate", picking.id, backorder="create")
        self.assertTrue(done["done"])
        self.assertEqual(picking.state, "done")
        backorder = self.env["stock.picking"].browse(done["backorder"]["id"])
        self.assertEqual(
            sorted((m.product_id.id, m.product_uom_qty) for m in backorder.move_ids),
            sorted([(self.product_lot.id, 4.0), (self.product.id, 2.0)]),
        )
        lot = self.env["stock.lot"].search([("name", "=", "LR-1"), ("product_id", "=", self.product_lot.id)])
        self.assertEqual(lot.expiration_date.date().isoformat(), "2027-06-30")

    def test_receive_without_backorder(self):
        picking = self.receipt([(self.product, 4)])
        self.call("stock.picking", "efn_scan_receive_set", picking.id, self.product.id, 3)
        done = self.call("stock.picking", "efn_scan_receive_validate", picking.id, backorder="none")
        self.assertTrue(done["done"])
        self.assertFalse(done["backorder"])
        with self.assertRaisesRegex(UserError, "efn_wms:already_done"):
            self.call("stock.picking", "efn_scan_receive_set", picking.id, self.product.id, 1)

    # ------------------------------------------------------------------ putaway
    def putaway_picking(self, qty=6.0):
        self.env["stock.quant"]._update_available_quantity(self.product, self.rcv, qty)
        picking = self.picking(self.wh.int_type_id, self.rcv, self.stock, [(self.product, qty)])
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.state, "assigned")
        return picking

    def test_putaway_override_requires_reason(self):
        picking = self.putaway_picking()
        line = picking.move_line_ids
        listed = self.call("stock.move.line", "efn_scan_putaway_list")["lines"]
        self.assertEqual([li["move_line_id"] for li in listed], line.ids)
        self.assertEqual(listed[0]["suggested_location"]["id"], self.stock.id)
        # Bin lain -> butuh alasan (tidak menulis apa pun).
        result = self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.bin2.id)
        self.assertEqual(result["code"], "override_required")
        self.assertIn("other", [r["code"] for r in result["reasons"]])
        self.assertFalse(line.picked)
        with self.assertRaisesRegex(UserError, "efn_wms:note_required"):
            self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.bin2.id, reason_code="other")
        with self.assertRaisesRegex(UserError, "efn_wms:bad_reason"):
            self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.bin2.id, reason_code="nope")
        # Bin di luar tujuan move (lane di bawah view gudang, bukan Stock) -> tidak sah.
        with self.assertRaisesRegex(UserError, "efn_wms:bin_invalid"):
            self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.lane.id, reason_code="closer")
        ok = self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.bin2.id, reason_code="closer")
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["picking_done"])
        self.assertEqual(picking.state, "done")
        self.assertEqual(self.env["stock.quant"]._get_available_quantity(self.product, self.bin2), 6)
        self.assertTrue(any("Lebih dekat" in (body or "") for body in picking.message_ids.mapped("body")))

    def test_putaway_partial_keeps_remainder_open(self):
        picking = self.putaway_picking(qty=6.0)
        line = picking.move_line_ids
        ok = self.call("stock.move.line", "efn_scan_putaway_confirm", line.id, self.stock.id, quantity=2)
        self.assertTrue(ok["ok"])
        self.assertFalse(ok["picking_done"])
        self.assertEqual(line.quantity, 2)
        self.assertTrue(line.picked)
        remaining = sum(li["quantity"] for li in self.call("stock.move.line", "efn_scan_putaway_list")["lines"])
        self.assertEqual(remaining, 4)

    # ------------------------------------------------------------------ wave pick + staging
    def test_wave_pick_short_backorder_and_staging(self):
        batch, picking = self.wave(qty=5.0)
        waves = self.call("stock.picking.batch", "efn_scan_pick_waves")["waves"]
        self.assertIn(batch.id, [w["id"] for w in waves])
        with self.assertRaisesRegex(UserError, "efn_wms:not_claimed"):
            self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)
        self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id)
        self.assertEqual(batch.user_id, self.op)
        with self.assertRaisesRegex(UserError, "efn_wms:taken"):
            self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id, user=self.op2)
        nxt = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)
        step = nxt["step"]
        self.assertEqual(step["location"]["id"], self.bin1.id)
        self.assertEqual((step["qty_target"], step["index"], step["total"]), (5.0, 1, 1))
        self.assertEqual(step["per_outlet"][0]["quantity"], 5.0)
        args = (batch.id, step["step_id"])
        with self.assertRaisesRegex(UserError, "efn_wms:wrong_location"):
            self.call("stock.picking.batch", "efn_scan_pick_confirm", *args, self.bin2.id, self.product.id, 5)
        with self.assertRaisesRegex(UserError, "efn_wms:wrong_product"):
            self.call("stock.picking.batch", "efn_scan_pick_confirm", *args, self.bin1.id, self.product_lot.id, 5)
        with self.assertRaisesRegex(UserError, "efn_wms:over_quantity"):
            self.call("stock.picking.batch", "efn_scan_pick_confirm", *args, self.bin1.id, self.product.id, 6)
        need = self.call("stock.picking.batch", "efn_scan_pick_confirm", *args, self.bin1.id, self.product.id, 3)
        self.assertEqual(need["code"], "short_reason_required")
        self.assertFalse(picking.move_line_ids.picked)
        done = self.call(
            "stock.picking.batch",
            "efn_scan_pick_confirm",
            *args,
            self.bin1.id,
            self.product.id,
            3,
            short_reason_code="not_found",
            version=step["version"],
        )
        self.assertEqual((done["ok"], done["backorder"], done["short_qty"]), (True, "created", 2.0))
        self.assertEqual((picking.move_line_ids.quantity, picking.move_line_ids.picked), (3.0, True))
        self.assertTrue(any("Tidak ketemu" in (body or "") for body in batch.message_ids.mapped("body")))
        finished = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)
        self.assertTrue(finished["done"])
        self.assertEqual(finished["summary"]["short_lines"], 1)

        # Staging: belum di lane -> tutup ditolak; lane salah -> galat; lane benar -> tutup wave.
        with self.assertRaisesRegex(UserError, "efn_wms:not_staged"):
            self.call("stock.picking.batch", "efn_scan_stage_close", batch.id)
        staged = self.call("stock.picking.batch", "efn_scan_stage_list", batch.id)
        group = staged["outlets"][0]
        self.assertEqual(group["lane"]["id"], self.lane.id)
        ml_ids = [li["move_line_id"] for li in group["lines"]]
        with self.assertRaisesRegex(UserError, "efn_wms:wrong_lane"):
            self.call("stock.picking.batch", "efn_scan_stage_confirm", batch.id, ml_ids, self.lane_other.id)
        ok = self.call("stock.picking.batch", "efn_scan_stage_confirm", batch.id, ml_ids, self.lane.id)
        self.assertEqual((ok["ok"], ok["remaining"]), (True, 0))
        closed = self.call("stock.picking.batch", "efn_scan_stage_close", batch.id)
        self.assertEqual((closed["done"], closed["backorder"]), (True, "created"))
        self.assertEqual(picking.state, "done")
        backorder = self.env["stock.picking"].search([("backorder_id", "=", picking.id)])
        self.assertEqual(backorder.move_ids.product_uom_qty, 2.0)

    def test_wave_short_pick_cancel_policy(self):
        self.env["ir.config_parameter"].sudo().set_param("efn_wms.backorder_default", "cancel")
        batch, picking = self.wave(qty=4.0)
        self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id)
        step = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)["step"]
        done = self.call(
            "stock.picking.batch",
            "efn_scan_pick_confirm",
            batch.id,
            step["step_id"],
            self.bin1.id,
            self.product.id,
            1,
            short_reason_code="damaged",
        )
        self.assertEqual(done["backorder"], "cancelled")
        staged = self.call("stock.picking.batch", "efn_scan_stage_list", batch.id)
        self.call(
            "stock.picking.batch",
            "efn_scan_stage_confirm",
            batch.id,
            [li["move_line_id"] for li in staged["outlets"][0]["lines"]],
            self.lane.id,
        )
        closed = self.call("stock.picking.batch", "efn_scan_stage_close", batch.id)
        self.assertEqual(closed["backorder"], "cancelled")
        self.assertFalse(self.env["stock.picking"].search([("backorder_id", "=", picking.id)]))

    def test_wave_skip_moves_step_to_end(self):
        other = self.env["product.product"].create(
            {"name": "Kopi scan (uji)", "is_storable": True, "company_id": self.company.id}
        )
        self.env["stock.quant"]._update_available_quantity(other, self.bin2, 5)
        self.env["stock.quant"]._update_available_quantity(self.product, self.bin1, 5)
        picking = self.picking(self.wh.int_type_id, self.stock, self.lane, [(self.product, 1), (other, 1)])
        picking.action_confirm()
        picking.action_assign()
        batch = (
            self.env["stock.picking.batch"]
            .with_company(self.company)
            .create({"is_wave": True, "company_id": self.company.id, "picking_ids": [(6, 0, picking.ids)]})
        )
        batch.action_confirm()
        self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id)
        first = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)["step"]
        self.assertEqual(first["location"]["id"], self.bin1.id)
        with self.assertRaisesRegex(UserError, "efn_wms:bad_reason"):
            self.call("stock.picking.batch", "efn_scan_pick_skip", batch.id, first["step_id"], "nope")
        self.call("stock.picking.batch", "efn_scan_pick_skip", batch.id, first["step_id"], "blocked")
        second = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)["step"]
        self.assertEqual(second["location"]["id"], self.bin2.id)

    def test_pick_assortment_rejection_without_override(self):
        self.wh.efn_is_dc = True
        batch, picking = self.wave(qty=2.0, dest=self.outlet.lot_stock_id)
        # Assortment outlet berubah setelah transfer dikonfirmasi: produk tidak lagi terdaftar.
        self.outlet.efn_assortment_policy = "closed"
        self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id)
        step = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)["step"]
        self.assertEqual(step["per_outlet"][0]["outlet"]["code"], "WSR3")
        result = self.call(
            "stock.picking.batch", "efn_scan_pick_confirm", batch.id, step["step_id"], self.bin1.id, self.product.id, 2
        )
        self.assertEqual((result["ok"], result["code"], result["reason"]), (False, "assortment", "not_listed"))
        self.assertEqual(result["outlet"]["code"], "WSR3")
        self.assertFalse(picking.move_line_ids.picked, "penolakan tidak menulis apa pun")

    def test_pick_lot_not_fefo_rejected_by_default(self):
        def lot(name, days):
            return self.env["stock.lot"].create(
                {
                    "name": name,
                    "product_id": self.product_lot.id,
                    "company_id": self.company.id,
                    "expiration_date": fields.Datetime.now() + timedelta(days=days),
                }
            )

        lot_fefo, lot_late = lot("LF-1", 20), lot("LF-2", 90)
        Quant = self.env["stock.quant"]
        Quant._update_available_quantity(self.product_lot, self.bin1, 3, lot_id=lot_fefo)
        Quant._update_available_quantity(self.product_lot, self.bin1, 3, lot_id=lot_late)
        picking = self.picking(self.wh.int_type_id, self.stock, self.lane, [(self.product_lot, 2)])
        picking.action_confirm()
        picking.action_assign()
        batch = (
            self.env["stock.picking.batch"]
            .with_company(self.company)
            .create({"is_wave": True, "company_id": self.company.id, "picking_ids": [(6, 0, picking.ids)]})
        )
        batch.action_confirm()
        self.call("stock.picking.batch", "efn_scan_pick_claim", batch.id)
        step = self.call("stock.picking.batch", "efn_scan_pick_next", batch.id)["step"]
        reserved = step["lot"]
        other = lot_late if reserved["id"] == lot_fefo.id else lot_fefo
        args = (batch.id, step["step_id"], self.bin1.id, self.product_lot.id, 2)
        with self.assertRaisesRegex(UserError, "efn_wms:lot_required"):
            self.call("stock.picking.batch", "efn_scan_pick_confirm", *args)
        with self.assertRaisesRegex(UserError, "efn_wms:lot_not_fefo"):
            self.call("stock.picking.batch", "efn_scan_pick_confirm", *args, lot_name=other.name)
        ok = self.call("stock.picking.batch", "efn_scan_pick_confirm", *args, lot_name=reserved["name"])
        self.assertTrue(ok["ok"])

    # ------------------------------------------------------------------ cycle count
    def test_count_submit_does_not_apply(self):
        other = self.env["product.product"].create(
            {"name": "Gula scan (uji)", "is_storable": True, "company_id": self.company.id}
        )
        Quant = self.env["stock.quant"]
        Quant._update_available_quantity(self.product, self.bin1, 10)
        Quant._update_available_quantity(other, self.bin1, 4)
        self.bin1.write(
            {"cyclic_inventory_frequency": 7, "last_inventory_date": fields.Date.today() - timedelta(days=30)}
        )
        listed = self.call("stock.quant", "efn_scan_count_list")
        item = next(b for b in listed["bins"] if b["location"]["id"] == self.bin1.id)
        self.assertGreater(item["due_days"], 0)
        self.assertNotIn("system", item, "blind count: qty sistem tidak dikirim")
        counted = [{"product_id": self.product.id, "qty": 7}]
        result = self.call("stock.quant", "efn_scan_count_submit", self.bin1.id, counted)
        self.assertEqual(result, {"ok": True, "recount_needed": False, "server_time": result["server_time"]})
        quant = Quant.search([("product_id", "=", self.product.id), ("location_id", "=", self.bin1.id)])
        self.assertEqual((quant.quantity, quant.inventory_quantity, quant.inventory_quantity_set), (10, 7, True))
        quant_other = Quant.search([("product_id", "=", other.id), ("location_id", "=", self.bin1.id)])
        self.assertEqual((quant_other.quantity, quant_other.inventory_quantity), (4, 0), "tidak terhitung = 0")
        self.assertTrue(quant_other.inventory_quantity_set)
        with self.assertRaises(AccessError):
            self.call("stock.quant", "efn_scan_count_apply", self.bin1.id)
        self.assertEqual(quant.quantity, 10, "operator tidak pernah apply")
        review = self.call("stock.quant", "efn_scan_count_review", self.bin1.id, user=self.manager)
        diffs = {li["product"]["id"]: li["diff"] for li in review["lines"]}
        self.assertEqual(diffs, {self.product.id: -3, other.id: -4})
        applied = self.call("stock.quant", "efn_scan_count_apply", self.bin1.id, user=self.manager)
        self.assertEqual(applied["applied"], 2)
        self.assertEqual(Quant._get_available_quantity(self.product, self.bin1), 7)
        self.assertEqual(Quant._get_available_quantity(other, self.bin1), 0)

    def test_count_empty_bin_and_lot_required(self):
        Quant = self.env["stock.quant"]
        Quant._update_available_quantity(self.product, self.bin2, 2)
        with self.assertRaisesRegex(UserError, "efn_wms:lot_required"):
            self.call(
                "stock.quant", "efn_scan_count_submit", self.bin2.id, [{"product_id": self.product_lot.id, "qty": 1}]
            )
        counted = [{"product_id": self.product.id, "qty": 1}]
        with self.assertRaisesRegex(UserError, "efn_wms:bad_input"):
            self.call("stock.quant", "efn_scan_count_submit", self.bin2.id, counted, True)
        self.call("stock.quant", "efn_scan_count_submit", self.bin2.id, [], True)
        quant = Quant.search([("product_id", "=", self.product.id), ("location_id", "=", self.bin2.id)])
        self.assertEqual((quant.quantity, quant.inventory_quantity, quant.inventory_quantity_set), (2, 0, True))

    def test_count_apply_refuses_own_count(self):
        """SEC-G64-02: supervisor yang mengirim hitungan tidak boleh menerapkannya; supervisor lain boleh."""
        Quant = self.env["stock.quant"]
        Quant._update_available_quantity(self.product, self.bin2, 5)
        counted = [{"product_id": self.product.id, "qty": 4}]
        self.call("stock.quant", "efn_scan_count_submit", self.bin2.id, counted, user=self.manager)
        quant = Quant.search([("product_id", "=", self.product.id), ("location_id", "=", self.bin2.id)])
        self.assertEqual(quant.user_id, self.manager)
        with self.assertRaisesRegex(UserError, "efn_wms:sod_self_apply"):
            self.call("stock.quant", "efn_scan_count_apply", self.bin2.id, user=self.manager)
        self.assertEqual(quant.quantity, 5, "hitungan sendiri tidak diterapkan")
        manager2 = new_test_user(
            self.env,
            login="efn_wms_rpc_mgr2",
            groups="efn_wms.group_wms_supervisor,stock.group_stock_manager",
            company_id=self.company.id,
        )
        applied = self.call("stock.quant", "efn_scan_count_apply", self.bin2.id, user=manager2)
        self.assertEqual(applied["applied"], 1)
        self.assertEqual(Quant._get_available_quantity(self.product, self.bin2), 4)
