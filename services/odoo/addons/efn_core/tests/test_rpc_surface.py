"""SEC-58 (r6, High): permukaan RPC addon ``efn_*``.

Odoo mengekspos SETIAP metode model tanpa awalan ``_`` (dan tanpa ``@api.private``) ke
``/web/dataset/call_kw`` dan ``/json/2`` (``odoo/service/model.py::get_public_method``), hanya
dengan ``browse(ids)`` -- tanpa cek grup, record rule, atau company. Karena itu:

1. **Gerbang statis (AST)**: setiap metode publik di kelas model ``efn_*`` wajib tercantum di
   :data:`RPC_ALLOWLIST` beserta alasan/cek aksesnya (ditinjau seperti ``route-pii-audit`` BFF).
   AbstractModel ``efn.*`` (mis. ``efn.bff.client``, proxy service key BFF) TIDAK boleh punya
   metode publik sama sekali. Menambah metode publik baru = menambah entri allowlist (review).
2. **Gerbang registry**: metode publik BARU (bukan override metode CE) yang dapat dipanggil RPC
   pada model terpasang harus ada di allowlist; ``efn.bff.client`` tidak punya satu pun.
3. **HttpCase**: user internal biasa memanggil klien BFF lewat ``call_kw`` -> ditolak dan tidak ada
   request HTTP ke BFF. ``/json/2`` (modul ``rpc``, ``controllers/json2.py``) memakai
   ``get_public_method`` yang sama, jadi dicakup gerbang registry (HttpCase ``/json/2`` dengan
   bearer key buatan test menggantung pada kunci baris di harness ini -> tidak dipakai). Uji kasir/POS ada di
   ``efn_pos_loyalty_ledger/tests/test_rpc_access.py``.
"""

import ast
import inspect
import json
import pathlib
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.service.model import get_public_method
from odoo.tests import BaseCase, HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

ADDONS_DIR = pathlib.Path(__file__).resolve().parents[2]

# Override metode ORM/CE yang memang publik di Odoo standar (hak akses = ACL + record rule CE).
ORM_OVERRIDES = frozenset({"create", "write", "unlink", "copy", "copy_data", "read", "search", "name_create"})

# (model, metode) -> cek akses eksplisit di server. WAJIB ditinjau security sebelum ditambah.
RPC_ALLOWLIST = {
    # efn_pos_otp_gate / efn_pos_loyalty_ledger: `_efn_check_otp_caller` = grup
    # point_of_sale.group_pos_user + check_access(read) config + company user + sesi terbuka.
    ("pos.config", "efn_otp_request"): "_efn_check_otp_caller",
    ("pos.config", "efn_otp_verify"): "_efn_check_otp_caller",
    ("pos.config", "efn_loyalty_balance"): "_efn_check_otp_caller",
    (
        "pos.config",
        "efn_loyalty_redeem_reserve",
    ): "_efn_check_otp_caller + redeem_enabled + OTP pos_redeem",
    ("pos.config", "efn_loyalty_redeem_release"): "_efn_check_otp_caller",
    (
        "pos.config",
        "efn_loyalty_refund_preview",
    ): "_efn_check_otp_caller + check_access order asal + company",
    # efn_pos_payment_gateway: `_efn_gateway_check_caller` = grup POS user + metode efn_gateway +
    # check_access(read) config + metode milik config + sesi terbuka.
    ("pos.payment.method", "efn_gateway_create"): "_efn_gateway_check_caller",
    (
        "pos.payment.method",
        "efn_gateway_status",
    ): "_efn_intent_for_rpc -> _efn_gateway_check_caller",
    (
        "pos.payment.method",
        "efn_gateway_cancel",
    ): "_efn_intent_for_rpc -> _efn_gateway_check_caller",
    # efn_pos_loyalty_ledger (SEC-60): tombol supervisor = grup POS manager + record rule + company.
    ("efn.pos.loyalty.outbox", "action_efn_hold_approve"): "_efn_check_hold_decider",
    ("efn.pos.loyalty.outbox", "action_efn_hold_cancel"): "_efn_check_hold_decider",
    # L-26 (SEC-128): supervisor menyetujui nilai restore yang ditolak BFF -> kirim ulang `restore_approved`.
    ("efn.pos.loyalty.outbox", "action_efn_restore_approve"): "_efn_check_hold_decider",
    # efn_pos_refund_origin (G18, E-31): `_efn_refund_check_caller` = grup POS user + check_access(read) config +
    # company user + sesi terbuka; order asal dibaca dengan hak user (record rule) + cek company; hanya id metode &
    # nominal alokasi (tanpa data pelanggan).
    (
        "pos.config",
        "efn_refund_origin_allocation",
    ): "_efn_refund_check_caller + check_access order asal + company",
    # efn_pos_refund_origin (G20, E-41, docs/04 §12.4, L-51): retur tanpa struk dengan persetujuan Store Manager.
    # approvers: _efn_refund_check_caller + mode manager_approval; hanya {id, name} user internal aktif grup POS
    # manager dengan company config ∈ company user, PIN diatur, bukan pemanggil (tanpa hash/PII pelanggan).
    (
        "pos.config",
        "efn_return_approval_approvers",
    ): "_efn_refund_check_caller + mode manager_approval",
    # request: _efn_refund_check_caller + mode + validasi input manual + approver sah (grup POS manager, company
    # config, aktif/internal, PIN diatur, != kasir) + touch_row approver + kunci 15 menit setelah 5 PIN salah +
    # verifikasi pbkdf2 server; tulis efn.pos.return.approval via sudo setelah cek (TTL 5 menit, sekali pakai).
    (
        "pos.config",
        "efn_return_approval_request",
    ): "_efn_refund_check_caller + approver sah + lockout + pbkdf2",
    # PIN Store Manager: @check_identity Odoo (kata sandi ulang) + target = diri sendiri / base.group_system;
    # hanya membuka wizard. Wizard: identity check sesi < 10 menit + target diri sendiri / base.group_system +
    # target grup POS manager; hash pbkdf2 ditulis sudo.
    (
        "res.users",
        "efn_action_return_pin_wizard",
    ): "@check_identity + diri sendiri / base.group_system",
    (
        "efn.pos.return.pin.wizard",
        "action_apply",
    ): "identity check sesi + diri sendiri / base.group_system",
    # efn_pos_kds (Gelombang 14, docs/08 §7.3): `_efn_kds_check_device` = grup perangkat KDS
    # (user perangkat stasiun itu) ATAU POS manager + check_access(read) (record rule company +
    # stasiun milik perangkat) + company user; tulis via sudo setelah cek.
    ("efn.kds.station", "efn_kds_load"): "_efn_kds_check_device",
    ("efn.kds.station", "efn_kds_heartbeat"): "_efn_kds_check_device",
    (
        "efn.kds.station",
        "action_open_screen",
    ): "_efn_kds_check_device (URL saja, tanpa token)",
    (
        "efn.kds.station",
        "action_rotate_token",
    ): "grup POS manager + check_access(write)",
    (
        "efn.kds.ticket",
        "efn_kds_bump",
    ): "_efn_kds_check_ticket_access -> _efn_kds_check_device + record rule",
    (
        "efn.kds.ticket.line",
        "efn_kds_line_done",
    ): "_efn_kds_check_ticket_access + check_access(read) baris",
    (
        "pos.config",
        "efn_kds_station_status",
    ): "grup POS user + check_access(read) config + company user",
    # Override metode publik CE point_of_sale (sudah RPC di standar; efn hanya menambah release).
    ("pos.order", "action_pos_order_cancel"): "override CE",
    ("pos.order", "remove_from_ui"): "override CE",
    # efn_pos_kds (Gelombang 15, SEC-77): override CE pos.session.load_data -> super() lalu catat
    # env.user (grup POS user) sebagai penerima notifikasi kasir KDS; tanpa data tambahan.
    ("pos.session", "load_data"): "override CE (+ catat penerima notifikasi KDS; efn_expiry_monitor: penanda "
    "cr.cache agar preload lot hanya dihitung saat load sesi, SEC-224)",
    # efn_online_order (Gelombang 17, E-28, docs/04 §10.4.3 + §10.12): 10 metode BFF lewat odoo-rpc-gateway.
    # `_efn_online_check_caller` = grup group_online_channel + user ∈ channel.user_ids + company kanal ∈ company
    # user + kanal aktif; context klien dibuang kecuali lang; tulis via sudo setelah cek; input divalidasi manual.
    (
        "efn.online.channel",
        "efn_online_catalog",
    ): "_efn_online_check_caller (baca, field whitelist)",
    ("efn.online.channel", "efn_online_stock"): "_efn_online_check_caller (baca)",
    (
        "efn.online.channel",
        "efn_online_image",
    ): "_efn_online_check_caller (baca, hanya produk kanal)",
    (
        "efn.online.channel",
        "efn_online_quote",
    ): "_efn_online_check_caller; tanpa promo new() tanpa tulis DB; dengan "
    "promo SO nyata di savepoint yang di-rollback (nomor urut SO terpakai, FOR UPDATE NOWAIT program sale_loyalty, "
    "kartu/poin ikut rollback; SEC-141)",
    (
        "efn.online.order",
        "efn_online_place",
    ): "_efn_online_check_caller + idempotency_key/payload_sha256/quote_hash",
    (
        "efn.online.order",
        "efn_online_mark_paid",
    ): "_efn_online_check_caller + FOR UPDATE + idempotency_key",
    (
        "efn.online.order",
        "efn_online_cancel",
    ): "_efn_online_check_caller + FOR UPDATE (ref asing -> absent)",
    (
        "efn.online.order",
        "efn_online_refund",
    ): "_efn_online_check_caller + idempotency_key + kumulatif <= dibayar",
    (
        "efn.online.order",
        "efn_online_refund_settled",
    ): "_efn_online_check_caller + refund milik kanal + idempotensi",
    (
        "efn.online.order",
        "efn_online_status",
    ): "_efn_online_check_caller (baca, hanya ref kanal itu)",
    (
        "efn.online.order",
        "efn_online_set_invoice_party",
    ): "G21 E-39: _efn_online_check_caller + validasi profil + "
    "FOR UPDATE + PT PPN + efn_pii aktif (L-63) + idempotency_key + hanya placed; hasil {state} tanpa PII",
    # 3 metode UI staf (web client lewat WireGuard, bukan gateway).
    (
        "efn.online.order",
        "action_efn_ready",
    ): "grup stock.group_stock_user + check_access(read) + company user",
    (
        "efn.online.order",
        "action_efn_retry_events",
    ): "grup sales_team.group_sale_manager + check_access + company",
    # efn_online_pos_sale (re-review G17 SEC-105): override metode publik CE pos_sale; hanya MENOLAK SO online
    # lalu super() (hak akses tetap ACL/record rule CE pos_sale).
    (
        "sale.order",
        "load_sale_order_from_pos",
    ): "override CE pos_sale (tolak SO online)",
    (
        "efn.online.handover.wizard",
        "action_confirm",
    ): "grup stock user + check_access(read) order + company; kode = verifikasi pbkdf2, 5x salah -> review",
    # G21 E-44 (efn_loyalty_accounting): tombol kebijakan poin & retry; cek grup + check_access + company + state.
    (
        "efn.loyalty.policy",
        "action_efn_approve",
    ): "Accounting Manager + check_access(read) + company + draft + bukan pembuat/penyunting terakhir",
    ("efn.loyalty.policy", "action_efn_reject"): "sama dengan action_efn_approve",
    (
        "efn.loyalty.policy.outbox",
        "action_efn_retry",
    ): "Loyalty Manager/Accounting Manager + check_access + company + state failed",
    (
        "efn.loyalty.accrual",
        "action_efn_retry",
    ): "Accounting Manager + check_access + company + state belum final",
    (
        "efn.online.order",
        "efn_online_counter_refund_authorize",
    ): "L-60: _efn_online_check_caller + FOR UPDATE + "
    "idempotency_key + refund requested/cancel tanpa faktur + nominal persis",
    (
        "pos.config",
        "efn_online_counter_lookup",
    ): "E-45: grup POS user + check_access(read) config + company + sesi "
    "terbuka + rate limit sesi/kasir; digest KDF per company + outlet = gudang config; hanya {order_label, amount}",
    # efn_role (G21, E-47/E-47c, docs/08 §12.3-§12.5): tombol UI staf (web client lewat WireGuard, bukan gateway).
    (
        "efn.role",
        "action_efn_apply_job_roles",
    ): "grup base.group_erp_manager + check_access(write) + record rule "
    "company + peran admin hanya base.group_system; sinkron baris jabatan via sudo setelah cek",
    (
        "efn.access.review",
        "action_efn_snapshot",
    ): "grup efn_audit.group_auditor / base.group_erp_manager + "
    "check_access(read) + record rule company; hanya draft; snapshot via sudo",
    (
        "efn.access.review",
        "action_efn_start_review",
    ): "grup efn_audit.group_auditor + check_access(write) + record rule company; draft -> in_review",
    (
        "efn.access.review",
        "action_efn_done",
    ): "grup efn_audit.group_auditor + check_access(write) + record rule company; in_review -> done (read-only)",
    (
        "efn.access.review",
        "action_efn_export_csv",
    ): "grup efn_audit.group_auditor / base.group_system + "
    "check_access(read) + record rule company; CSV hanya dari baris snapshot review (tanpa login/kontak) -> attachment",
    # efn_pos_bff_order (G22, E-27, docs/04 §14.A.5 path 13-15 + §14.7 L-70/L-76): 3 metode BFF lewat odoo-rpc-gateway.
    # `_efn_qr_check_caller` = grup group_qr_bff + user internal aktif dengan TEPAT satu company = company config +
    # tanpa grup lain selain Internal User (fail closed) + context klien dibuang kecuali lang; sudo setelah cek.
    (
        "efn.pos.qr.order",
        "efn_qr_menu",
    ): "_efn_qr_check_caller (baca; produk menu POS + harga/pajak dihitung server)",
    (
        "efn.pos.qr.order",
        "efn_qr_submit",
    ): "_efn_qr_check_caller + idempotency_key/payload_sha256 + sesi meja open & "
    "belum kedaluwarsa + sesi POS opened + touch_row sesi + batas kiriman/item/nominal; order dibangun server (L-70)",
    (
        "efn.pos.qr.order",
        "efn_qr_status",
    ): "_efn_qr_check_caller (baca; hanya kiriman config itu, ref asing -> absent)",
    # efn_table_booking (G23, W-35, docs/04 §15.3 path 16-19): `_efn_booking_check_caller` = grup group_booking_bff +
    # user internal aktif TEPAT satu company = company outlet + tanpa grup lain (fail closed) + context dibuang kecuali
    # lang; sudo setelah cek. Tombol staf = grup POS manager + check_access(write) + company.
    (
        "efn.table.booking",
        "efn_booking_availability",
    ): "_efn_booking_check_caller (baca; jam buka + meja + bentrok)",
    (
        "efn.table.booking",
        "efn_booking_create",
    ): "_efn_booking_check_caller + idempotency_key/request_sha256 + "
    "FOR UPDATE settings outlet + hitung ulang ketersediaan; teks tamu difilter SEC-168",
    (
        "efn.table.booking",
        "efn_booking_cancel",
    ): "_efn_booking_check_caller + FOR UPDATE + hanya requested/confirmed belum mulai; ref asing -> not_found",
    (
        "efn.table.booking",
        "efn_booking_status",
    ): "_efn_booking_check_caller (baca; hanya ref outlet itu)",
    (
        "efn.table.booking",
        "action_efn_confirm",
    ): "grup POS manager + check_access(write) + company + state",
    (
        "efn.table.booking",
        "action_efn_seat",
    ): "grup POS manager + check_access(write) + company + state",
    (
        "efn.table.booking",
        "action_efn_done",
    ): "grup POS manager + check_access(write) + company + state",
    (
        "efn.table.booking",
        "action_efn_no_show",
    ): "grup POS manager + check_access(write) + company + state + lewat tahan",
    (
        "efn.table.booking",
        "action_efn_cancel",
    ): "grup POS manager + check_access(write) + company + state",
    # efn_online_slot (G23, W-36, docs/04 §15.4 path 20): `_efn_online_check_caller` kanal online (baca).
    (
        "efn.online.channel",
        "efn_online_slots",
    ): "_efn_online_check_caller (baca; kapasitas slot outlet)",
    # efn_online_transfer (G26, docs/04 §17.15 path #12 + UI Verifikator lewat web client/WireGuard).
    (
        "efn.online.order",
        "efn_online_transfer_submit",
    ): "G26: _efn_online_check_caller + FOR UPDATE + "
    "idempotency_key/proof_id/payload_sha256 + order bank_transfer placed belum kedaluwarsa + JPEG <= 1,5 MiB + sha256",
    (
        "efn.online.transfer.proof",
        "action_efn_open_decide",
    ): "grup group_payment_verifier + check_access(write) + record rule company; hanya bukti menunggu/kedaluwarsa",
    (
        "efn.online.transfer.decide",
        "action_confirm",
    ): "wizard -> _efn_decide: grup verifier + check_access(write) "
    "bukti + FOR UPDATE order + nominal mutasi = amount_due + alasan allowlist",
    # efn_promo (G27, docs/04 §18.1 path #22-#24 + tombol Pengelola Promo di web client).
    (
        "efn.promo.banner",
        "efn_promo_feed",
    ): "G27: _efn_promo_check_caller (grup BFF promo saja, satu company) + field whitelist",
    ("efn.promo.banner", "efn_promo_image"): "G27: _efn_promo_check_caller + kind allowlist + record company caller",
    (
        "efn.promo.popup",
        "efn_promo_push_claim",
    ): "G27: _efn_promo_check_caller + FOR UPDATE SKIP LOCKED queued->sent; tanpa data member",
    (
        "efn.promo.popup",
        "action_efn_queue_push",
    ): "G27: ACL write (Pengelola Promo) + record rule company + promo sedang tayang",
    # 3 metode POS (kasir/pelayan): `_efn_qr_check_pos_caller` = grup POS user + check_access(read) config + company
    # user + sesi POS opened; BFF dipanggil server-side (service key tidak ke browser); QR dirender server.
    (
        "pos.config",
        "efn_qr_session_open",
    ): "_efn_qr_check_pos_caller + efn_qr_enabled + meja ∈ denah + order draft "
    "meja; hanya id sesi BFF disimpan, token tidak disimpan/di-log",
    (
        "pos.config",
        "efn_qr_session_close",
    ): "_efn_qr_check_pos_caller + meja ∈ denah; tutup closed_by_staff + outbox",
    (
        "pos.order",
        "efn_qr_claim_send",
    ): "grup POS user + check_access(read) order + company user + order QR draft + "
    "mode auto + sesi POS opened; UPDATE ... WHERE claimed IS NULL (satu terminal menang)",
    # G28 (back-office demo penuh). Override CE (button_*, do_scrap, init, create/write) tidak didaftar (bukan metode
    # baru). Metode baru di bawah = aksi tombol form; semuanya check_access + record rule company standar.
    (
        "efn.demand.forecast",
        "action_efn_apply",
    ): "G28: grup stock.group_stock_manager + check_access(write) + record rule company; hanya state draft",
    (
        "efn.demand.forecast",
        "action_efn_reject",
    ): "G28: grup stock.group_stock_manager + check_access(write) + record rule company",
    ("efn.demand.forecast", "action_efn_recompute"): "G28: check_access(write) + record rule company; hanya draft",
    # G44: wizard v1 berganti nama (efn.forecast.run kini model run v2, docs/04 §28.2).
    (
        "efn.forecast.run.wizard",
        "action_run",
    ): "G28: wizard; check_access(create) efn.demand.forecast + gudang terbaca user",
    # G44 (docs/04 §28.2 path gateway #25-#29, L-145): forecast-worker. `forecast_api.check_caller` = grup
    # group_forecast_bot + Internal User saja + user aktif non-share + TEPAT satu company (fail closed); context klien
    # dibuang; company_code / run PT lain -> 403 company_mismatch; validasi skema manual (additionalProperties false,
    # <= 500 item, <= 512 KB); tulis via sudo setelah cek.
    (
        "efn.forecast.calendar",
        "efn_forecast_calendar_upsert",
    ): "G44: check_caller + company_code + kunci unik (company, date, kind, name); manual tidak ditimpa",
    (
        "efn.forecast.run",
        "efn_forecast_run_open",
    ): "G44: check_caller + company_code + run_id UUIDv4 unik (buka ulang -> status)",
    (
        "efn.forecast.run",
        "efn_forecast_run_close",
    ): "G44: check_caller + run milik company + FOR UPDATE; tutup dua kali no-op; ok butuh semua chunk",
    (
        "efn.forecast.daily",
        "efn_forecast_ingest",
    ): "G44: check_caller + run milik company/open/kind daily + FOR UPDATE + idempotensi (run, chunk_no); "
    "baris ditolak per baris (gudang/produk PT, tanggal dalam horizon, p10<=yhat<=p90)",
    (
        "efn.demand.forecast.line",
        "efn_minmax_ingest",
    ): "G44: check_caller + run milik company/open/kind weekly_minmax + FOR UPDATE + idempotensi (run, chunk_no); "
    "usulan v2 draft (engine v2) / shadow (engine v1), approval planner v1",
    # G50 efn_campaign (docs/04 §28.7): bot = campaign_api.check_caller (group_campaign_bot + Internal User saja,
    ("efn.campaign", "efn_campaign_proposal_upsert"): "G50: check_caller + company_code + advisory lock + "
    "idempoten (company, run_id, segment_code); tanpa data member (pii_suspected)",
    (
        "efn.campaign",
        "efn_campaign_claim",
    ): "G50: check_caller + FOR UPDATE SKIP LOCKED queued->claimed, company caller",
    ("efn.campaign", "efn_campaign_ack"): "G50: check_caller + FOR UPDATE baris company caller; idempoten",
    ("efn.campaign", "action_efn_propose"): "G50: group_campaign_user + check_access(write) + company + draft",
    ("efn.campaign", "action_efn_reset_draft"): "G50: group_campaign_user + check_access(write) + company",
    ("efn.campaign", "action_efn_cancel"): "G50: group_campaign_user (+approver bila approved) + check_access(write)",
    ("efn.campaign", "action_efn_approve"): "G50: group_campaign_approver + check_access(read) + company + "
    "SoD (bukan pembuat/penyunting) + proposed + sakelar; voucher via wizard CE sudo",
    # G44 efn_assortment (docs/04 §28.5, L-150): override restriksi DC -> outlet.
    (
        "stock.picking",
        "action_efn_assortment_override",
    ): "G44: grup efn_assortment.group_assortment_manager + check_access(read) picking + company user; buka wizard",
    (
        "efn.assortment.override.wizard",
        "action_confirm",
    ): "G44: grup Assortment Manager + check_access(read) picking + company + alasan >= 10 karakter; "
    "hanya kode yang boleh di-override (bukan alcohol_license / non_halal_allowed); override via sudo, teraudit",
    # G44 efn_replenishment (docs/04 §28.4): approval kepala toko.
    (
        "efn.replenishment.proposal",
        "action_efn_approve",
    ): "G44: grup group_replenishment_store + check_access(read) + company + outlet ∈ user.efn_outlet_warehouse_ids "
    "+ state proposed + sebelum cut-off (lewat -> expired, tidak dikirim); procurement CE via sudo",
    (
        "efn.replenishment.proposal",
        "action_efn_reject",
    ): "G44: sama dengan action_efn_approve (tanpa procurement)",
    # G45 efn_expiry_monitor (docs/04 §28.5a): markdown per lot, alert near-expiry, override penerimaan, POS.
    (
        "efn.lot.markdown",
        "action_efn_activate",
    ): "G45: check_access(write) + record rule (outlet kepala toko / semua outlet manager) + company + draft + peran "
    "(kepala toko outlet ini / Markdown Manager) + batas diskon peran (Q-SM4) + periode; state via sudo, teraudit",
    (
        "efn.lot.markdown",
        "action_efn_cancel",
    ): "G45: check_access(write) + company + peran sama dengan action_efn_activate; hanya draft/aktif",
    (
        "efn.expiry.alert",
        "action_efn_create_markdown",
    ): "G45: check_access(write) + record rule + company; hanya mengembalikan action form (create = ACL markdown)",
    (
        "efn.expiry.alert",
        "action_efn_transfer",
    ): "G45: check_access(write) + record rule + company; hanya mengembalikan action wizard",
    ("efn.expiry.alert", "action_efn_close"): "G45: check_access(write) + record rule + company; state via sudo",
    (
        "efn.expiry.transfer.wizard",
        "action_confirm",
    ): "G45: check_access(write) alert + company + tahap bukan expired + qty <= alert + tujuan outlet non-DC PT sama "
    "+ _efn_assortment_allowed; picking draft dibuat dengan hak user (ACL stock.picking)",
    (
        "stock.picking",
        "action_efn_expiry_receipt_override",
    ): "G45: grup Markdown Manager / Inventory Administrator + check_access(read) + company; buka wizard",
    (
        "efn.expiry.receipt.override.wizard",
        "action_confirm",
    ): "G45: grup Markdown Manager / Inventory Administrator + check_access(read) picking + company + alasan >= 10; "
    "event append-only via sudo, teraudit",
    (
        "pos.config",
        "efn_expiry_lot_candidates",
    ): "G45: _efn_expiry_check_caller (grup POS user + check_access(read) config + company + sesi terbuka) + flag; "
    "produk milik company; hanya nama lot/tanggal/qty + markdown (tanpa data pelanggan)",
    (
        "pos.config",
        "efn_expiry_override_approvers",
    ): "G45: _efn_expiry_check_caller + flag; hanya {id, name} supervisor grup override ber-PIN, bukan pemanggil",
    (
        "pos.config",
        "efn_expiry_override_request",
    ): "G45: _efn_expiry_check_caller + flag + validasi input + PIN diverifikasi server (hash E-41) + kunci 5x/15 "
    "menit; persetujuan terikat config/sesi/uuid order/produk/lot/kasir, dipakai saat sync",
    # G28: override metode CE (hak akses = ACL + record rule CE; logika tambahan setelah super()).
    ("stock.picking", "button_validate"): "override CE (efn_agri: tolak validasi transfer QC tanpa inspeksi selesai)",
    ("stock.scrap", "do_scrap"): "override CE (efn_ck_production: alasan waste wajib)",
    ("account.move", "button_cancel"): "override CE (efn_intercompany: batalkan tagihan draft antar-PT)",
    ("account.move", "button_draft"): (
        "override CE (efn_intercompany: batalkan tagihan draft antar-PT; efn_account_deferred: cek lock date dulu, "
        "entri turunan di-reset/dihapus dengan hak user)"
    ),
    ("purchase.order", "button_approve"): "override CE (efn_intercompany: SO di PT penjual lewat user teknis)",
    ("purchase.order", "button_cancel"): "override CE (efn_intercompany: batalkan SO draft antar-PT)",
    ("purchase.order", "button_confirm"): "override CE (efn_intercompany: harga transfer sebelum konfirmasi)",
    ("efn.ck.waste.report", "init"): "hook ORM init (buat SQL view); tanpa argumen, idempoten",
    ("efn.ck.yield.report", "init"): "hook ORM init (buat SQL view); tanpa argumen, idempoten",
    (
        "efn.agri.inspection",
        "action_done",
    ): "G28: grup efn_agri.group_agri_inspector + check_access(write) + record rule company; hanya draft",
    ("efn.agri.inspection", "action_cancel"): "G28: check_access(write) + record rule company; hanya draft",
    (
        "efn.agri.inspection",
        "action_apply_suggested_grade",
    ): "G28: write biasa (ACL + record rule) ke grade_id",
    ("efn.agri.harvest", "action_create_purchase"): "G28: check_access(write) + ACL create purchase.order user",
    ("efn.agri.farmer", "action_view_purchases"): "G28: hanya mengembalikan action (baca, ACL purchase)",
    (
        "stock.picking",
        "action_efn_agri_create_inspections",
    ): "G28: check_access(write) picking + ACL create efn.agri.inspection",
    ("stock.picking", "action_efn_agri_view_inspections"): "G28: hanya mengembalikan action (baca)",
    (
        "stock.warehouse",
        "action_efn_agri_enable_qc_gate",
    ): "G28: check_access(write) gudang (Inventory Administrator) + record rule company",
    (
        "efn.financial.report",
        "action_pdf",
    ): "G28: _efn_check_access (grup akuntansi baca + PT dalam company_ids user) sebelum data dibaca sudo",
    ("efn.financial.report", "action_xlsx"): "G28: sama dengan action_pdf",
    (
        "efn.data.ask",
        "action_ask",
    ): "G38: grup efn_data_ask.group_data_ask + pemilik record + draft + PT terpilih <= user.company_ids + kill switch",
    ("efn.data.ask", "action_new_question"): "G38: hanya pemilik; create() biasa (ACL + record rule)",
    # G36: penyesuaian konsolidasi. _efn_check_manager (Accounting Manager + akses SEMUA PT) + empat mata.
    (
        "efn.consolidation.adjustment",
        "action_post",
    ): "G36: _efn_check_manager + draft + pembuat != pemosting + seimbang/tanpa kas",
    ("efn.consolidation.adjustment", "action_cancel"): "G36: _efn_check_manager + hanya posted",
    (
        "efn.financial.report",
        "action_drill",
    ): "G35: _efn_check_access + akun wajib milik PT laporan; action account.move.line TANPA sudo (ACL user)",
    # W-15 (G29c): settlement poin antar-PT. Semua: _efn_check_finance (Accounting Manager + akses KEDUA PT).
    (
        "efn.loyalty.settlement",
        "efn_prepare",
    ): "W-15: _efn_check_finance (group_account_manager + company_ids memuat kedua PT); hanya periode tertutup",
    ("efn.loyalty.settlement", "action_approve"): "W-15: _efn_check_finance + empat mata (penyiap != penyetuju)",
    ("efn.loyalty.settlement", "action_recompute"): "W-15: _efn_check_finance; hanya draft",
    ("efn.loyalty.settlement", "action_cancel"): "W-15: _efn_check_finance; hanya draft",
    ("efn.loyalty.settlement.wizard", "action_prepare"): "W-15: wizard -> efn_prepare (cek yang sama)",
    # G30 K25-10 (efn_mgm_policy): kebijakan MGM per PT, pola efn.loyalty.policy.
    (
        "efn.mgm.policy",
        "action_efn_approve",
    ): "G30: Accounting Manager + check_access(read) + company + draft + bukan pembuat/penyunting",
    ("efn.mgm.policy", "action_efn_reject"): "G30: sama dengan action_efn_approve",
    (
        "efn.mgm.policy",
        "efn_active_policy",
    ): "G30: @api.model baca sudo versi disetujui untuk engine (argumen = record company)",
    (
        "efn.mgm.policy.outbox",
        "action_efn_retry",
    ): "G31: super() ke efn.loyalty.policy.outbox (Loyalty/Accounting Manager + check_access + company + state failed)",
    # G56 efn_web_home: tanpa argumen; hanya data env.user + env.company dengan hak user (menu = load_menus user itu;
    # sudo hanya nama pintasan milik user sendiri + metadata kategori modul terpasang). Tanpa data PT lain.
    ("res.users", "efn_home_bootstrap"): "G56: tanpa argumen; env.user + env.company saja, hak user pemanggil",
    # G54 efn_setup_pos (SEC-G54-01): wizard transient, ACL hanya POS manager + record rule company; action_run
    # memanggil _efn_check_access (company diizinkan + POS manager; apply juga Accounting manager) sebelum sudo.
    ("efn.pos.setup.wizard", "action_run"): "_efn_check_access",
    ("efn.pos.setup.wizard", "default_get"): "G54: baca pos.config dari context dengan hak user, tanpa sudo",
    # G59 efn_account_deferred: hanya membuka act_window entri turunan (ensure_one + check_access read, tanpa sudo).
    ("account.move", "action_efn_open_deferred_entries"): "G59: ensure_one + check_access('read'), act_window saja",
    # G57 efn_account_asset: _efn_check_manager = grup Asset Manager + check_access('write') + company ⊆ env.companies,
    # dijalankan sebelum sudo; action_view_* = check_access('read') lalu act_window saja.
    ("efn.account.asset", "action_confirm"): "_efn_check_manager",
    ("efn.account.asset", "action_cancel"): "_efn_check_manager",
    ("efn.account.asset", "action_reset_draft"): "_efn_check_manager",
    ("efn.account.asset", "action_post_selected"): "_efn_check_manager",
    ("efn.account.asset", "action_open_dispose_wizard"): "_efn_check_manager",
    ("efn.account.asset", "action_open_revaluation_wizard"): "_efn_check_manager",
    ("efn.account.asset", "action_open_partial_disposal_wizard"): "_efn_check_manager",
    ("efn.account.asset", "action_view_partial_disposals"): "G57: check_access('read'), act_window saja",
    ("efn.account.asset", "action_view_merged_assets"): "G57: check_access('read'), act_window saja",
    ("efn.account.asset", "action_view_revaluations"): "G57: check_access('read'), act_window saja",
    (
        "efn.account.asset.group",
        "action_efn_reseed",
    ): "efn_check_asset_manager (seed hanya PT env.companies ber-CoA id)",
    ("efn.account.asset.depreciation.line", "action_post_now"): "asset_id._efn_check_manager",
    ("efn.account.asset.depreciation.line", "action_reverse"): "asset_id._efn_check_manager",
    ("efn.account.asset.disposal.wizard", "action_dispose"): "asset_id._efn_check_manager",
    ("efn.account.asset.revaluation.wizard", "action_revalue"): "asset_id._efn_check_manager",
    ("efn.account.asset.partial.disposal.wizard", "action_retire"): "asset_id._efn_check_manager",
    ("efn.account.asset.post.wizard", "action_post"): "efn_check_asset_manager + company ∩ env.companies",
    ("efn.account.asset.register.wizard", "action_xlsx"): "_efn_check_access (grup aset/readonly + company)",
    ("efn.account.asset.register.wizard", "action_pdf"): "_efn_check_access (grup aset/readonly + company)",
    # G57 efn_petty_cash: 4-eyes; submit/cancel/reset = check_access('write') + state; approve/reject =
    # _efn_check_approver; disburse/settle/close = _efn_check_finance; post = _efn_check_poster; view_* = read only.
    ("efn.petty.cash.request", "action_submit"): "G57: check_access('write') + state draft",
    ("efn.petty.cash.request", "action_cancel"): "G57: check_access('write') + state",
    ("efn.petty.cash.request", "action_reset_to_draft"): "G57: check_access('write') + state",
    ("efn.petty.cash.request", "action_approve"): "_efn_check_approver",
    ("efn.petty.cash.request", "action_reject"): "_efn_check_approver",
    ("efn.petty.cash.request", "action_disburse"): "_efn_check_finance",
    ("efn.petty.cash.request", "action_return_balance"): "_efn_check_finance",
    ("efn.petty.cash.request", "action_reimburse_shortfall"): "_efn_check_finance",
    ("efn.petty.cash.request", "action_settle"): "_efn_check_finance",
    ("efn.petty.cash.request", "action_open_realization"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.request", "action_view_moves"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.request", "action_view_realizations"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.realization", "action_submit"): "G57: check_access('write') + state",
    ("efn.petty.cash.realization", "action_cancel"): "G57: check_access('write') + state",
    ("efn.petty.cash.realization", "action_reset_to_draft"): "G57: check_access('write') + state",
    ("efn.petty.cash.realization", "action_post"): "_efn_check_poster",
    ("efn.petty.cash.realization", "action_view_bills"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.fund", "action_request_replenishment"): "G57: check_access('read') + kustodian/grup finance",
    ("efn.petty.cash.fund", "action_close_fund"): "_efn_check_finance",
    ("efn.petty.cash.fund", "action_view_requests"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.fund", "action_view_realizations"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.fund", "action_view_moves"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.type", "action_view_requests"): "G57: check_access('read'), act_window saja",
    ("efn.petty.cash.report.wizard", "action_xlsx"): "_efn_check_access (grup finance/readonly + company)",
    ("efn.petty.cash.report.wizard", "action_pdf"): "_efn_check_access (grup finance/readonly + company)",
    # G58 efn_account_reconcile / efn_bank_import / efn_account_batch_payment.
    ("account.bank.statement.line", "action_efn_open_match_wizard"): "_efn_check_reconcile_access",
    ("account.bank.statement.line", "action_efn_auto_match"): "_efn_check_reconcile_access",
    ("efn.bank.reconcile.wizard", "default_get"): "st_line._efn_check_reconcile_access",
    ("efn.bank.reconcile.wizard", "action_search_more"): "_efn_check",
    ("efn.bank.reconcile.wizard", "action_efn_suggest"): "_efn_check",
    ("efn.bank.reconcile.wizard", "action_reconcile"): "_efn_check",
    ("efn.account.reconcile.wizard", "default_get"): "_efn_validate_lines (grup user + check_access write + company)",
    ("efn.account.reconcile.wizard", "action_reconcile"): "_efn_validate_lines",
    ("efn.reconcile.account", "init"): "G58: hook ORM init (buat view SQL), tanpa argumen klien",
    ("efn.reconcile.account", "action_open_lines"): "G58: check_access('read'), act_window tanpa sudo",
    ("efn.bank.import.wizard", "action_import"): "_efn_check_access (grup user + read jurnal + create baris + company)",
    ("efn.account.batch.payment", "action_validate"): "_efn_check_group (account.group_account_user + 4-eyes)",
    ("efn.account.batch.payment", "action_open_payments"): "_efn_check_group (read)",
    ("efn.account.batch.payment", "action_generate_export_file"): "_efn_check_group (validator ≠ pengekspor, keyring)",
    ("efn.account.batch.payment", "action_draft"): "_efn_check_group",
    ("account.payment", "action_efn_create_batch"): "G58: grup user + check_access('write') + company + satu jurnal",
    ("account.payment", "action_post"): (
        "override CE (efn_account_reconcile: tolak pembayaran ganda; efn_account_localization: tahan di atas ambang "
        "persetujuan), lalu super() dengan hak user"
    ),
    # G60 efn_account_localization.
    ("account.payment", "action_draft"): "override CE (G60: super() lalu gugurkan persetujuan)",
    ("account.payment", "action_efn_request_approval"): "_efn_check_company_access + check_access('write') + state",
    ("account.payment", "action_efn_approve"): "_efn_check_approver (Accounting Manager + 4-eyes + company)",
    ("account.payment", "action_efn_reject"): "_efn_check_approver (Accounting Manager + 4-eyes + company)",
    ("efn.outlet.analytic.wizard", "action_check"): "_efn_check_access (Accounting Manager + company)",
    ("efn.outlet.analytic.wizard", "action_apply"): "_efn_check_access (Accounting Manager + company)",
    # efn_setup_pos: override CE gabung meja; sudo hanya parent_id bila POS User + config_id milik company user
    # bersesi opened + meja di lantai config itu (SECURITY_REVIEW_2026-11-23_pos-table-merge SEC-01/02).
    ("restaurant.table", "set_parent_id"): "_efn_cashier_may_link (override CE, sudo hanya parent_id)",
    # efn_esb_identity (G66b, ADR-051 A1): duplikasi login ESB -> shadow user arsip.
    ("efn.esb.identity", "efn_esb_provision"): (
        "check_caller (group_esb_provisioner + Internal User saja, aktif, non-share) + payload tertutup"
    ),
    ("efn.esb.identity", "action_efn_activate"): "base.group_system + check_access(write)",
    # G64 efn_wms (W-10): resolver scan untuk efn_wms_scan. Grup efn_wms.group_wms_operator; semua pencarian dengan
    # hak user (tanpa sudo) + dibatasi env.company; barcode PT lain / tak dikenal -> {"type": "unknown"} netral.
    ("stock.location", "efn_scan_resolve"): "G64: grup WMS Operator + hak user + env.company, tanpa sudo",
    # G64 efn_wms 19.0.1.1.0 (W-09): RPC layar efn_wms_scan. Semua: scan_common.check_group (WMS Operator; review/apply
    # hitung = stock.group_stock_manager) + record dicari dengan hak user (ACL + record rule CE) DAN company_id =
    # env.company (PT lain -> not_found netral) + input divalidasi manual; tanpa sudo untuk data bisnis (sudo hanya
    # ir.config_parameter kebijakan). Tulis lewat ORM CE (move line picked/quantity, button_validate, action_done batch,
    # quant inventory_mode tanpa apply).
    ("stock.location", "efn_scan_home"): "G64: WMS Operator + env.company; hanya penghitung + hak + kebijakan",
    ("stock.location", "efn_scan_override_reasons"): "G64: WMS Operator; kind allowlist; rule efn.wms.reason",
    ("stock.picking", "efn_scan_receive_list"): "G64: WMS Operator + incoming assigned env.company, hak user",
    ("stock.picking", "efn_scan_receive_open"): "G64: WMS Operator + picking incoming env.company, hak user",
    (
        "stock.picking",
        "efn_scan_receive_set",
    ): "G64: WMS Operator + picking incoming assigned env.company + produk di dokumen + assortment + toleransi",
    (
        "stock.picking",
        "efn_scan_receive_validate",
    ): "G64: WMS Operator + picking env.company; button_validate CE hak user (backorder diputuskan, skip_expired "
    "hanya setelah operator menerima)",
    ("stock.move.line", "efn_scan_putaway_list"): "G64: WMS Operator + baris Input->Stock env.company, hak user",
    (
        "stock.move.line",
        "efn_scan_putaway_confirm",
    ): "G64: WMS Operator + baris putaway env.company + bin child_of tujuan + _check_can_be_used + alasan data",
    ("stock.picking.batch", "efn_scan_pick_waves"): "G64: WMS Operator + wave in_progress env.company, hak user",
    ("stock.picking.batch", "efn_scan_pick_claim"): "G64: WMS Operator + wave env.company; dipegang orang lain ditolak",
    ("stock.picking.batch", "efn_scan_pick_next"): "G64: WMS Operator + wave env.company dipegang pemanggil",
    (
        "stock.picking.batch",
        "efn_scan_pick_confirm",
    ): "G64: WMS Operator + wave dipegang pemanggil + lokasi/produk/lot langkah + assortment + alasan short (data)",
    ("stock.picking.batch", "efn_scan_pick_skip"): "G64: WMS Operator + wave dipegang pemanggil + alasan (data)",
    ("stock.picking.batch", "efn_scan_stage_list"): "G64: WMS Operator + wave in_progress env.company",
    ("stock.picking.batch", "efn_scan_stage_confirm"): "G64: WMS Operator + baris wave env.company + lane child_of",
    (
        "stock.picking.batch",
        "efn_scan_stage_close",
    ): "G64: WMS Operator + semua baris diambil & di lane; action_done CE hak user",
    ("stock.quant", "efn_scan_count_list"): "G64: WMS Operator + bin env.company; qty sistem hanya bila blind=false",
    (
        "stock.quant",
        "efn_scan_count_submit",
    ): "G64: WMS Operator + bin env.company; inventory_quantity mode inventaris CE, TANPA apply",
    ("stock.quant", "efn_scan_count_review"): "G64: stock.group_stock_manager + bin env.company",
    ("stock.quant", "efn_scan_count_apply"): "G64: stock.group_stock_manager (SoD) + bin env.company; apply CE",
}

MODEL_BASES = {"Model", "AbstractModel", "TransientModel"}


def _decorators(func):
    return {ast.unparse(dec) for dec in func.decorator_list}


def _class_models(cls_node):
    """(nama model, jenis base) kelas model Odoo, atau (None, None) untuk kelas biasa."""
    kind = None
    for base in cls_node.bases:
        text = ast.unparse(base)
        if text.split(".")[-1] in MODEL_BASES:
            kind = text.split(".")[-1]
    if not kind:
        return None, None
    names = []
    for stmt in cls_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        targets = [t.id for t in stmt.targets if isinstance(t, ast.Name)]
        if "_name" in targets and isinstance(stmt.value, ast.Constant):
            return [stmt.value.value], kind
        if "_inherit" in targets:
            value = ast.literal_eval(stmt.value)
            names = [value] if isinstance(value, str) else list(value)
    return names, kind


def scan_public_methods(addons_dir=ADDONS_DIR):
    """[(addon, file, model, method, kind)] metode publik non-``@api.private`` di model efn_*."""
    found = []
    for path in sorted(addons_dir.glob("efn_*/**/*.py")):
        rel = path.relative_to(addons_dir)
        if rel.parts[1] in ("tests", "migrations"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            models_, kind = _class_models(node)
            if not models_:
                continue
            for stmt in node.body:
                if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if stmt.name.startswith("_") or "api.private" in _decorators(stmt):
                    continue
                for model in models_:
                    found.append((rel.parts[0], str(rel), model, stmt.name, kind))
    return found


@tagged("post_install", "-at_install", "efn")
class TestEfnRpcSurfaceStatic(BaseCase):
    """Tanpa database: murni scan AST sumber addon (cepat; juga gagal di CI sebelum install)."""

    def test_scanner_sees_addons(self):
        self.assertTrue((ADDONS_DIR / "efn_core" / "__manifest__.py").is_file())
        found = {(model, method) for _a, _f, model, method, _k in scan_public_methods()}
        # Sanity: scanner benar-benar menemukan metode publik yang diketahui.
        self.assertIn(("pos.config", "efn_otp_request"), found)

    def test_efn_abstract_models_have_no_public_methods(self):
        offenders = [
            f"{file}: {model}.{method}"
            for _addon, file, model, method, kind in scan_public_methods()
            if kind == "AbstractModel" and model.startswith("efn.")
        ]
        self.assertFalse(
            offenders,
            "AbstractModel efn.* tidak boleh punya metode publik (RPC-callable, SEC-58). "
            "Beri awalan '_' atau @api.private: " + ", ".join(offenders),
        )

    def test_public_methods_are_allowlisted(self):
        offenders = sorted(
            f"{file}: {model}.{method}"
            for _addon, file, model, method, _kind in scan_public_methods()
            if method not in ORM_OVERRIDES and (model, method) not in RPC_ALLOWLIST
        )
        self.assertFalse(
            offenders,
            "Metode publik baru di addon efn_* dapat dipanggil siapa pun lewat /web/dataset/call_kw "
            "dan /json/2. Jadikan privat ('_' / @api.private) atau tambahkan cek grup/sesi/company "
            "eksplisit lalu daftarkan di RPC_ALLOWLIST (review security): " + ", ".join(offenders),
        )

    def test_allowlist_has_no_stale_entries(self):
        found = {(model, method) for _a, _f, model, method, _k in scan_public_methods()}
        self.assertFalse(set(RPC_ALLOWLIST) - found, "Entri RPC_ALLOWLIST tanpa metode (hapus).")


@tagged("post_install", "-at_install", "efn")
class TestEfnRpcSurfaceRegistry(TransactionCase):
    def _efn_new_public(self, model_name):
        """Nama metode publik RPC-callable yang DIPERKENALKAN kelas efn_* (bukan override CE)."""
        cls = type(self.env[model_name])
        efn_names, other_names = set(), set()
        for klass in cls.__mro__[1:]:
            module = getattr(klass, "__module__", "") or ""
            target = efn_names if module.startswith("odoo.addons.efn_") else other_names
            for name, value in vars(klass).items():
                if not name.startswith("_") and inspect.isfunction(value):
                    target.add(name)
        result = set()
        for name in efn_names - other_names:
            try:
                get_public_method(self.env[model_name], name)
            except (AccessError, AttributeError):
                continue
            result.add(name)
        return result

    def test_bff_client_has_no_rpc_methods(self):
        self.assertFalse(self._efn_new_public("efn.bff.client"))
        for name in (
            "post",
            "get",
            "_efn_post",
            "_efn_get",
            "_efn_request",
            "_read_api_key",
        ):
            denied = False
            try:
                get_public_method(self.env["efn.bff.client"], name)
            except (AccessError, AttributeError):
                denied = True
            self.assertTrue(denied, f"efn.bff.client.{name} dapat dipanggil RPC")

    def test_installed_models_new_public_methods_allowlisted(self):
        offenders = []
        for model_name in self.env.registry:
            for method in self._efn_new_public(model_name):
                if (model_name, method) not in RPC_ALLOWLIST:
                    offenders.append(f"{model_name}.{method}")
        self.assertFalse(sorted(offenders), "Metode RPC publik efn_* di luar RPC_ALLOWLIST (SEC-58)")


@tagged("post_install", "-at_install", "efn")
class TestEfnBffClientRpcDenied(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            login="efn_rpc_plain",
            password="efn_rpc_plain_pw",
            groups="base.group_user",
        )

    def setUp(self):
        super().setUp()
        base = "odoo.addons.efn_core.models.efn_bff_client.requests"
        self.http_post = patch(f"{base}.post").start()
        self.http_get = patch(f"{base}.get").start()
        self.addCleanup(patch.stopall)

    def _call_kw(self, method, args):
        response = self.url_open(
            "/web/dataset/call_kw",
            data=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "call",
                    "id": 1,
                    "params": {
                        "model": "efn.bff.client",
                        "method": method,
                        "args": args,
                        "kwargs": {},
                    },
                }
            ),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_call_kw_denied_for_internal_user(self):
        self.authenticate("efn_rpc_plain", "efn_rpc_plain_pw")
        earn = {
            "idempotency_key": "pos_earn:x",
            "order_ref": "x",
            "member_ref": "6281200000000",
        }
        for method, args in (
            ("post", ["/v1/pos/loyalty/earn", earn]),
            ("get", ["/v1/pos/privacy/erasures", {"store": "odoo"}]),
            ("_efn_post", ["/v1/pos/loyalty/earn", earn]),
            ("_efn_get", ["/v1/pos/privacy/erasures", {"store": "odoo"}]),
            ("_efn_request", ["POST", "/v1/pos/otp/request", earn]),
            ("_read_api_key", []),
        ):
            with self.subTest(method=method), mute_logger("odoo.http"):
                payload = self._call_kw(method, args)
                self.assertIn("error", payload, method)
                self.assertNotIn("result", payload)
        self.http_post.assert_not_called()
        self.http_get.assert_not_called()
