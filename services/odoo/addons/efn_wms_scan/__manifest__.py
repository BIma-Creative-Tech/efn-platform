{
    "name": "EFN WMS Scan (aplikasi scan gudang)",
    "summary": "G64 W-09 (fit-gap docs/fit-gap/G64_SMD_WMS.md §6, ADR-052 Proposed): client action OWL handheld untuk "
    "Receive, Putaway, Wave Pick, Staging, Cycle Count di atas RPC efn_wms efn_scan_*; scan lewat service barcode "
    "Odoo + kolom ketik; hanya online. Spesifikasi UX docs/design/efn-wms-scan.md.",
    "version": "19.0.1.0.0",
    "category": "EFN/Inventory",
    "author": "Era Food and Nourishment",
    # LGPL-3. Tanpa dependency modul pihak ketiga/Enterprise (stock_barcode = Enterprise, tidak dipakai; ADR-031).
    # Referensi desain (konsep saja, tidak disalin): OCA shopfloor (skenario per layar); UX gudang Levi's (Q-SM58,
    # menyusul) hanya referensi tampilan (ADR-052 §3.1 butir 5).
    "license": "LGPL-3",
    "website": "https://github.com/efn/efn-platform",
    "depends": ["web", "barcodes", "efn_wms"],
    "data": [
        "views/efn_wms_scan_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "efn_wms_scan/static/src/scan_app.scss",
            "efn_wms_scan/static/src/common.js",
            "efn_wms_scan/static/src/widgets.js",
            "efn_wms_scan/static/src/home.js",
            "efn_wms_scan/static/src/receive.js",
            "efn_wms_scan/static/src/putaway.js",
            "efn_wms_scan/static/src/pick.js",
            "efn_wms_scan/static/src/stage.js",
            "efn_wms_scan/static/src/count.js",
            "efn_wms_scan/static/src/app.js",
            "efn_wms_scan/static/src/templates.xml",
        ],
        "web.assets_tests": [
            "efn_wms_scan/static/tests/tours/efn_wms_scan_tour.js",
        ],
    },
    "installable": True,
    "application": False,
}
