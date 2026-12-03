from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Kode company sesuai docs/04_SERVICE_CONTRACTS.md §12.1 (G20, W-32/E-43, L-48; meralat §1). Perubahan = ubah
# kontrak dulu (kode dipakai BFF COMPANY_CODES, ETL dim_company, kanal online = kode PT). Kode lama RTL/FNB DIHAPUS
# (bukan alias): tidak ada migrasi data, DB dev/CI dibuat ulang (§12.1). ADR-001 (revisi 18 Okt, 6 entitas).
EFN_BRAND_CODES = [
    ("EFN", "EFN - Holding EFN / Agen Penagih"),
    ("GL", "GL - PT Grand Lucky (ritel, PPN)"),
    ("PB", "PB - PT Paris Baguette (F&B, PB1)"),
    ("BCR", "BCR - Bacha Coffee Retail (ritel, PPN)"),
    ("BCF", "BCF - Bacha Coffee F&B (F&B, PB1)"),
    # G24 (docs/04 §16.1, L-91): entitas ke-7, kios/takeaway Wetzel's Pretzels (nama legal menunggu klien, Q-WTZ1).
    ("WTZ", "WTZ - PT Wetzel's Pretzels (F&B, PB1)"),
    # G43 (keputusan user 18 Nov 2026): entitas ke-8/ke-9 brand ESB Core (kode = kode brand mart ESB G41, docs/04 §25).
    # Data PT (nama legal, NPWP, pajak) PLACEHOLDER sampai klien menjawab Q-ESB5.
    ("IMD", "IMD - PT Im Donut (F&B, PB1)"),
    ("CUP", "CUP - PT Curry Up (F&B, PB1)"),
    # G70 (K-G70-1, 4 Des 2026): brand ESB Oriental Kopi (kunci brand `ok`). Data PT PLACEHOLDER (Q-OK1).
    ("OK", "OK - PT Oriental Kopi (F&B, PB1)"),
    # G44 (docs/04 §12.1 revisi 18 Nov 2026, §28, L-144, ADR-045 Proposed): PT Supermarket Demo (placeholder; nama
    # legal/NPWP/kode final = fit-gap Q-SM1).
    ("SMD", "SMD - PT Supermarket Demo (ritel, PPN)"),
    ("FARM", "FARM - Collection Center / Farming"),
]

# Kode company -> jenis usaha (§12.1/§16.1: GL,BCR,SMD -> retail; PB,BCF,WTZ -> fnb; G43: IMD,CUP -> fnb;
# G70: OK -> fnb).
EFN_BRAND_BUSINESS_TYPE = {
    "EFN": "holding",
    "GL": "retail",
    "PB": "fnb",
    "BCR": "retail",
    "BCF": "fnb",
    "WTZ": "fnb",
    "IMD": "fnb",
    "CUP": "fnb",
    "OK": "fnb",
    "SMD": "retail",
    "FARM": "farm",
}


class ResCompany(models.Model):
    """Atribut per-PT yang dibutuhkan platform (kode brand, jenis usaha, agen penagih)."""

    _inherit = "res.company"

    efn_brand_code = fields.Selection(
        EFN_BRAND_CODES,
        string="Kode Company EFN",
        copy=False,
        help="Kode company yang dipakai BFF/Super-App (field `company_code` di kontrak "
        "docs/04_SERVICE_CONTRACTS.md §1). Unik per database.",
    )
    # Gelombang 3b (fit-gap E-8): compute stored + readonly dari efn_brand_code.
    # Dipilih (bukan dihapus) karena paling sedikit risiko: nama field & nilai tetap sama
    # untuk pembaca yang sudah ada (view, data efn_setup_company, BFF/ETL bila membaca),
    # tetapi tidak bisa lagi tidak konsisten. Stored agar bisa dipakai di domain/filter.
    # Rezim pajak TIDAK diturunkan dari field ini (pakai account_sale_tax_id/fiscal position).
    efn_business_type = fields.Selection(
        [
            ("retail", "Supermarket Retail (PPN)"),
            ("fnb", "F&B Restoran (PB1)"),
            ("holding", "Holding / Agen Penagih"),
            ("farm", "Farming / Collection Center"),
        ],
        string="Jenis Usaha",
        compute="_compute_efn_business_type",
        store=True,
        readonly=True,
        help="Diturunkan otomatis dari Kode Company EFN (tidak diisi manual).",
    )
    efn_is_merchant_of_record = fields.Boolean(
        string="Agen Penagih / Pemegang Akun Gateway",
        copy=False,
        help="PT pemegang akun payment gateway untuk unified cart yang menagih inter-company "
        "(ADR-019). Hanya SATU company boleh aktif.",
    )

    # Odoo 19: SQL constraint dideklarasikan dengan models.Constraint (pengganti _sql_constraints).
    # UNIQUE di PostgreSQL mengizinkan banyak NULL, jadi company tanpa kode tetap boleh.
    _efn_brand_code_unique = models.Constraint(
        "UNIQUE(efn_brand_code)",
        "Kode company EFN harus unik: satu kode hanya untuk satu company.",
    )

    @api.depends("efn_brand_code")
    def _compute_efn_business_type(self):
        for company in self:
            company.efn_business_type = EFN_BRAND_BUSINESS_TYPE.get(company.efn_brand_code) or False

    @api.constrains("efn_is_merchant_of_record")
    def _check_efn_single_merchant_of_record(self):
        if not self.filtered("efn_is_merchant_of_record"):
            return
        # Lintas company: sudo + active_test=False agar company arsip ikut dihitung.
        count = self.sudo().with_context(active_test=False).search_count([("efn_is_merchant_of_record", "=", True)])
        if count > 1:
            raise ValidationError(
                _("Hanya satu company yang boleh menjadi agen penagih / pemegang akun gateway (ADR-019).")
            )
