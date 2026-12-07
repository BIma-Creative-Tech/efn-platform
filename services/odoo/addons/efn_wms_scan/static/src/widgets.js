/** @odoo-module **/
// efn_wms_scan: komponen kecil bersama (kolom scan, stepper qty, dialog). Spesifikasi §1, §5.

import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { formatQty } from "./common";

/**
 * Kolom scan: fokus otomatis, ``inputmode="none"`` (wedge, keyboard layar tidak muncul) sampai "Ketik manual".
 * Enter / tombol OK = kirim kode. Scanner keyboard-wedge mengetik ke kolom ini; bila fokus di luar kolom, service
 * ``barcode`` Odoo menangkap scan dan App meneruskannya ke handler layar yang sama.
 */
export class ScanInput extends Component {
    static template = "efn_wms_scan.ScanInput";
    static props = ["*"];

    setup() {
        this.input = useRef("input");
        this.state = useState({ manual: false, value: "" });
        this.cameraSupported = isBarcodeScannerSupported();
        onMounted(() => this.focus());
    }

    focus() {
        if (this.input.el && !this.props.disabled) {
            this.input.el.focus();
        }
    }

    async submit(ev) {
        ev.preventDefault();
        const code = (this.state.value || "").trim();
        this.state.value = "";
        if (!code || this.props.disabled) {
            return;
        }
        await this.props.onScan(code);
        this.focus();
    }

    toggleManual() {
        this.state.manual = !this.state.manual;
        this.focus();
    }

    async openCamera() {
        try {
            const code = await scanBarcode(this.env);
            if (code) {
                await this.props.onScan(code);
            }
        } catch {
            // Kamera dibatalkan / ditolak: kolom ketik tetap tersedia.
        }
        this.focus();
    }
}

/** Stepper qty besar (role spinbutton): -/+ 64 px, pintasan +1/+5/+10, angka dapat diketik. */
export class QtyStepper extends Component {
    static template = "efn_wms_scan.QtyStepper";
    static props = ["*"];

    get min() {
        return this.props.min ?? 0;
    }

    get max() {
        return this.props.max ?? null;
    }

    clamp(value) {
        let result = Number.isFinite(value) ? value : 0;
        result = Math.max(this.min, result);
        if (this.max !== null) {
            result = Math.min(this.max, result);
        }
        return Math.round(result * 1000) / 1000;
    }

    add(delta) {
        this.props.onChange(this.clamp((this.props.value || 0) + delta));
    }

    onInput(ev) {
        const raw = String(ev.target.value || "").replace(/\./g, "").replace(",", ".");
        this.props.onChange(this.clamp(parseFloat(raw)));
    }

    get display() {
        return formatQty(this.props.value);
    }
}

/** Dialog sederhana (role dialog, fokus ke tombol pertama). Isi lewat slot. */
export class WmsDialog extends Component {
    static template = "efn_wms_scan.Dialog";
    static props = ["*"];

    setup() {
        this.root = useRef("root");
        onMounted(() => {
            const target = this.root.el && this.root.el.querySelector("button, input, select, textarea");
            if (target) {
                target.focus();
            }
        });
    }
}
