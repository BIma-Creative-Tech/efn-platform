{
    "name": "EFN Role & Segregation of Duties",
    "summary": (
        "Peran per PT (jabatan -> himpunan grup), pemisahan tugas (SoD) ditegakkan pada grup efektif, "
        "pengecualian SoD oleh Superadmin, dan review akses bulanan (snapshot) per PT."
    ),
    # 19.0.1.2.1 (G26): hook _efn_default_rule_specs agar modul lain menambah aturan SoD bawaan (SOD-PAY-*).
    # 19.0.1.2.2 (G47): + 5 xmlid efn_insight_sm (persona exec/category/dc/marketing + kpi_admin) di
    # SENSITIVE_GROUP_XMLIDS (opsional, dilewati bila belum terpasang). Tanpa perubahan skema/data.
    # 19.0.1.2.3 (G52, docs/04 §28.15.2): xmlid persona exec/category/dc/marketing -> efn_insight.* (grup pindah modul,
    # id sama); kpi_admin tetap efn_insight_sm. Tanpa perubahan skema/data.
    # 19.0.1.2.4 (G64, docs/04 §28.17.3): + efn_insight.group_insight_admin di SENSITIVE_GROUP_XMLIDS. Tanpa perubahan
    # skema/data.
    # 19.0.1.2.5 (G66b, docs/04 §30.17.11): + efn_esb_identity.group_esb_provisioner di TECHNICAL_GROUP_XMLIDS
    # (opsional, dilewati bila belum terpasang). Tanpa perubahan skema/data.
    "version": "19.0.1.2.5",
    "category": "EFN",
    "author": "Era Food and Nourishment",
    # LGPL-3. Tanpa dependency OCA/Cybrosys (ADR-031). OCA `base_user_role` (LGPL-3) hanya dipelajari sebagai
    # referensi desain (peran = himpunan grup, baris peran bertanggal); tidak ada kode yang disalin. Lihat README.
    # Kontrak: docs/04_SERVICE_CONTRACTS.md §13.3 + §13.7 L-64, L-65, L-67. Spesifikasi: docs/08_ODOO_FIT_GAP.md
    # §12.3-§12.5. 19.0.1.1.0: perbaikan review keamanan r14 (SEC-154, SEC-155, SEC-158, SEC-159).
    # 19.0.1.2.0 (G22 E-47d, docs/04 §14.7 L-74): grup efn_pos_bff_order.group_qr_bff = grup teknis (tidak boleh diberi
    # peran); parameter efn_role.sensitive_group_xmlids = parameter kontrol efn_audit (selalu diaudit).
    "license": "LGPL-3",
    "website": "https://github.com/efn/efn-platform",
    # hr: hr.job (jabatan) + hr.employee (sinkron peran dari jabatan). mail: aktivitas ke auditor/Superadmin.
    # efn_audit: grup Auditor + aturan audit. Grup modul lain (point_of_sale, sales_team, account,
    # efn_loyalty_accounting, purchase, efn_pos_bff_order) dirujuk OPSIONAL lewat xmlid (env.ref
    # raise_if_not_found=False).
    "depends": [
        "hr",
        "mail",
        "efn_audit",
    ],
    "data": [
        "security/efn_role_groups.xml",
        "security/ir.model.access.csv",
        "security/efn_role_security.xml",
        "data/efn_audit_rule_data.xml",
        "data/ir_cron.xml",
        "views/efn_role_views.xml",
        "views/efn_sod_views.xml",
        "views/efn_access_review_views.xml",
        "views/efn_role_menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
