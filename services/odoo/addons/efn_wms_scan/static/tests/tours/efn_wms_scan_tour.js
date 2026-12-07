/** @odoo-module **/
/**
 * Tour efn_wms_scan (tag efn_tour, tests/test_scan_tour.py): Home -> Ambil Barang -> ambil wave TOUR-WMS -> scan
 * lokasi salah (galat) -> scan lokasi benar -> scan produk -> Konfirmasi ambil -> wave selesai -> Ke Staging.
 * Data (barcode lokasi/produk) dibuat test Python; nilai harus sama.
 */
import { registry } from "@web/core/registry";

const BIN = "WMS-TOUR-BIN1";
const WRONG_BIN = "WMS-TOUR-BIN2";
const PRODUCT = "4006381333962";

function scan(code) {
    return [
        { content: `ketik ${code}`, trigger: ".o_wms_scan_input:enabled", run: `edit ${code}` },
        { content: `kirim ${code}`, trigger: ".o_wms_scan_submit:enabled", run: "click" },
    ];
}

registry.category("web_tour.tours").add("EfnWmsScanPickTour", {
    steps: () =>
        [
            { content: "kartu Ambil Barang", trigger: ".o_wms_task[data-task='pick']", run: "click" },
            {
                content: "ambil wave tour",
                trigger: ".o_wms_wave:contains('TOUR-WMS') .o_wms_wave_claim:enabled",
                run: "click",
            },
            { content: "instruksi scan lokasi", trigger: ".o_wms_instruction:contains('Scan lokasi')" },
            scan(WRONG_BIN),
            { content: "galat salah lokasi", trigger: ".o_wms_banner_error:contains('Salah lokasi')" },
            scan(BIN),
            { content: "instruksi scan produk", trigger: ".o_wms_instruction:contains('Scan produk')" },
            scan(PRODUCT),
            { content: "stepper qty tampil", trigger: ".o_wms_qty_input" },
            { content: "konfirmasi ambil", trigger: ".o_wms_confirm:enabled", run: "click" },
            { content: "wave selesai", trigger: ".o_wms_done:contains('Wave selesai')" },
            { content: "ke staging", trigger: ".o_wms_to_stage", run: "click" },
            { content: "layar staging", trigger: ".o_wms_outlet_group" },
        ].flat(),
});
