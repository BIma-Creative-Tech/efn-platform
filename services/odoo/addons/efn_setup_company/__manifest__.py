{
    "name": "EFN Setup - Company & Pajak",
    "summary": (
        "Konfigurasi data-only: 10 company (Holding EFN, PT Grand Lucky, PT Paris Baguette, Bacha Coffee Retail, "
        "Bacha Coffee F&B, PT Wetzel's Pretzels, PT Im Donut, PT Curry Up, PT Oriental Kopi, FARM), IDR, "
        "CoA l10n_id; PB1 configurable (grup + default + fiscal position per kota/layanan) di PT F&B; "
        "pembulatan pajak per dokumen."
    ),
    # G20 (keputusan pemilik proyek 18 Okt 2026): 18-1 PB1 Non-Dine-in 0 %, 18-6 round_globally eksplisit,
    # 18-27 nama tampilan company. 19.0.1.7.0 = W-32/E-43 (docs/04 §12.1, L-48): kode GL/PB/BCR/BCF, company_bcr &
    # company_bcf (root, IDR, l10n_id), PB1 + SC + FP dine-in/non-dine-in BCF (sufiks _bcf). DB baru saja (noupdate).
    # 19.0.1.8.0 = G24 W-40 (docs/04 §16.1, L-91): company_wtz (WTZ, root, IDR, l10n_id), PB1 + SC + FP dine-in/
    # non-dine-in (sufiks _wtz). DB lama: company & pajak dibuat saat upgrade, CoA lewat try_loading bersyarat, label/
    # pembulatan/akses admin WTZ lewat migrations/19.0.1.8.0/post-migrate.py.
    # 19.0.1.9.0 = G43 (keputusan user 18 Nov 2026): company_imd (IMD, PT Im Donut) & company_cup (CUP, PT Curry Up),
    # pola WTZ (root, IDR, l10n_id, PB1 + SC + FP dine-in/non-dine-in, sufiks _imd/_cup); data PT placeholder (Q-ESB5).
    # DB lama: company & pajak dibuat saat upgrade, CoA/PB1 default lewat blok noupdate=0 bersyarat, label/pembulatan/
    # akses admin lewat migrations/19.0.1.9.0/post-migrate.py. Butuh efn_core >= 19.0.1.9.0 (Selection IMD/CUP).
    # 19.0.1.10.0 = G70 (keputusan pemilik proyek 4 Des 2026, K-G70-1): company_ok (OK, PT Oriental Kopi),
    # pola IMD/CUP (root, IDR, l10n_id, PB1 + SC + FP dine-in/non-dine-in, sufiks _ok); barang kemasan/merchandise =
    # PPN template tax_ST4 di produk (tanpa record pajak baru). DB lama: blok noupdate=0 bersyarat + migrations/
    # 19.0.1.10.0/post-migrate.py. Butuh efn_core dengan Selection `OK` (efn-odoo-engineer, G70) di PR yang sama.
    "version": "19.0.1.10.0",
    "category": "EFN/Setup",
    "author": "Era Food and Nourishment",
    "license": "LGPL-3",
    "website": "https://github.com/efn/efn-platform",
    # ADR-001 (satu DB multi-company, Proposed), ADR-019 (unified cart / agen penagih, Proposed).
    # Data-only: tidak ada model. Satu hook kecil (hooks.py, W-03): presisi IDR Rp1 sebelum jurnal pertama.
    # depends terverifikasi di odoo/odoo 19.0 (2026-10-05): l10n_id (account, base_iban, base_vat).
    "depends": [
        "efn_core",
        "l10n_id",
        # R3 (no_egress.xml): cron yang dinonaktifkan milik modul ini (sudah ikut l10n_id/efn_core).
        "base_vat",
        "mail",
    ],
    "data": [
        "data/res_company_data.xml",
        # R3: cron standar yang memanggil layanan internet Odoo S.A. dinonaktifkan.
        "data/no_egress.xml",
        # Harus SETELAH res_company_data.xml (butuh CoA/fiscal country dari try_loading).
        "data/account_tax_pb1_data.xml",
        # G19 W-14: SC 5% dine-in + fiscal position per layanan (dine-in / non-dine-in), setelah PB1 default.
        "data/account_tax_fnb_service_data.xml",
        # G17-QA-04: label pajak ke pelanggan (invoice_label + nama grup), setelah CoA dimuat.
        "data/account_tax_label_data.xml",
        # G20 18-6: tax_calculation_rounding_method = round_globally eksplisit di semua PT (noupdate).
        "data/account_tax_rounding_data.xml",
    ],
    "demo": [
        "demo/account_tax_demo.xml",
    ],
    "pre_init_hook": "pre_init_hook",
    "installable": True,
    "application": False,
}
