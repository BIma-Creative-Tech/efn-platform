{
    "name": "EFN Audit Log",
    "summary": (
        "Log audit nilai lama/baru per aturan model (create/write/unlink), PII ter-mask, "
        "immutable, multi-company, retensi otomatis. Pengganti OCA auditlog (ADR-031)."
    ),
    # 19.0.1.4.0 (G47): CONTROL_SPECS res.users + efn_outlet_warehouse_ids / efn_insight_categ_ids (cakupan data);
    # group_manager di privilege sendiri (widget Odoo 19). Tanpa perubahan skema/keanggotaan grup.
    # 19.0.1.5.0 (G52, docs/04 §28.15.3): CONTROL_SPECS res.users + efn_insight_esb_branch_ids, model kontrol baru
    # efn.insight.esb.branch (company_id, esb_brand, esb_branch_id, is_store, active). Tanpa perubahan skema.
    # 19.0.1.5.1 (G64, docs/04 §28.17.3): + efn_insight.group_insight_admin di CRITICAL_GROUP_XMLIDS. Tanpa perubahan
    # skema/data.
    "version": "19.0.1.5.1",
    "category": "EFN",
    "author": "Era Food and Nourishment",
    # LGPL-3. Tanpa dependency OCA/Cybrosys (ADR-031). OCA `auditlog` (AGPL-3) dan Cybrosys
    # `user_audit` (LGPL-3) hanya dipelajari sebagai referensi desain; tidak ada kode yang disalin
    # (lihat README bagian Referensi). Spesifikasi: docs/08_ODOO_FIT_GAP.md §5.1 (F-17).
    "license": "LGPL-3",
    "website": "https://github.com/efn/efn-platform",
    # efn_core: mask_phone (UU PDP). Aturan per model (product/stock/loyalty) ada di efn_setup_audit.
    "depends": [
        "base",
        "efn_core",
    ],
    "data": [
        "security/efn_audit_groups.xml",
        "security/ir.model.access.csv",
        "security/efn_audit_security.xml",
        "views/efn_audit_log_views.xml",
        "views/efn_audit_rule_views.xml",
        "views/efn_audit_menus.xml",
    ],
    "installable": True,
    "application": False,
}
