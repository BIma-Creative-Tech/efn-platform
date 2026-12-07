{
    "name": "EFN WMS (wave per tanggal kirim, urutan pick, resolver scan)",
    "summary": "G64 (fit-gap docs/fit-gap/G64_SMD_WMS.md, ADR-052 Proposed): tanggal kirim + cut-off di stock.move "
    "dari "
    "usulan efn_replenishment, wave CE tidak mencampur tanggal kirim, cron rilis wave draft saat cut-off (W-06); "
    "urutan pick per lokasi stock.location.efn_pick_sequence dari konvensi nama ZONA-LORONG-BAY-LEVEL (W-07); RPC "
    "efn_scan_resolve barcode/GS1 -> lokasi/produk/lot/paket per company (W-10); RPC efn_scan_* per layar aplikasi "
    "scan (receive, putaway, wave pick, staging, cycle count; W-09) + alasan operator sebagai data; grup WMS "
    "Operator/Supervisor.",
    "version": "19.0.1.1.1",
    "category": "EFN/Inventory",
    "author": "Era Food and Nourishment",
    # LGPL-3. Tanpa dependency modul pihak ketiga/Enterprise (ADR-031). Referensi desain (konsep saja, tidak disalin):
    # OCA stock_release_channel(_cutoff) (rilis per jam cut-off), OCA shopfloor (resolver scan per layar).
    "license": "LGPL-3",
    "website": "https://github.com/efn/efn-platform",
    "depends": [
        "stock",
        "stock_picking_batch",
        "product_expiry",
        "barcodes_gs1_nomenclature",
        "efn_core",
        "efn_assortment",
        "efn_replenishment",
    ],
    "data": [
        "security/efn_wms_security.xml",
        "security/ir.model.access.csv",
        "data/efn_wms_data.xml",
        "data/efn_wms_scan_data.xml",
        "views/efn_wms_views.xml",
    ],
    "installable": True,
    "application": False,
}
