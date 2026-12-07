/** @odoo-module **/
// Wave Pick per zona (spesifikasi §4.4): pilih wave -> scan lokasi -> scan produk/lot (FEFO) -> qty -> berikutnya.
// Satu lokasi, satu produk, satu lot per langkah. Short pick + alasan; lewati + alasan; penolakan assortment.

import { Component, onWillStart, useState } from "@odoo/owl";
import { ASSORTMENT_TEXT, MESSAGES, formatDate, formatQty, scannedItem } from "./common";
import { QtyStepper, ScanInput, WmsDialog } from "./widgets";

export class PickScreen extends Component {
    static template = "efn_wms_scan.Pick";
    static components = { ScanInput, QtyStepper, WmsDialog };
    static props = ["*"];

    setup() {
        this.app = this.props.app;
        // Langganan reaktif komponen ini ke state root: tanpa ini layar tidak di-render ulang saat busy/online berubah.
        this.appState = useState(this.app.state);
        this.formatDate = formatDate;
        this.formatQty = formatQty;
        this.state = useState({
            loading: true,
            mode: "waves", // waves | location | product | lot | qty | done
            waves: [],
            batchId: null,
            step: null,
            summary: null,
            config: null,
            qty: 0,
            lot: null, // {id, name} lot yang dipindai
            showOutlets: false,
            dialog: null, // {kind: short|skip|lot|assortment, ...}
        });
        onWillStart(async () => {
            const batchId = this.props.params && this.props.params.batchId;
            if (batchId) {
                this.state.batchId = batchId;
                await this.loadNext();
            } else {
                await this.loadWaves();
            }
            this.state.loading = false;
        });
        this.app.useScanHandler(this);
    }

    get instruction() {
        const step = this.state.step;
        switch (this.state.mode) {
            case "waves":
                return "Pilih wave yang akan diambil";
            case "location":
                return `Scan lokasi ${step.location.short_name || step.location.name}`;
            case "product":
                return `Scan produk ${step.product.name}`;
            case "lot":
                return `Scan lot ${step.lot ? step.lot.name : ""}`;
            case "qty":
                return "Atur jumlah lalu konfirmasi (scan produk lagi = +1)";
            default:
                return "Wave selesai. Lanjut ke Staging";
        }
    }

    get scanTarget() {
        const step = this.state.step;
        if (!step) {
            return "";
        }
        if (this.state.mode === "location") {
            return step.location.barcode || step.location.short_name;
        }
        if (this.state.mode === "product") {
            return step.product.barcode || step.product.name;
        }
        if (this.state.mode === "lot") {
            return step.lot ? step.lot.name : "";
        }
        return "";
    }

    async loadWaves() {
        try {
            const result = await this.app.call("stock.picking.batch", "efn_scan_pick_waves");
            this.state.waves = result.waves;
            this.state.mode = "waves";
        } catch (error) {
            this.app.handleError(error);
        }
    }

    async claim(wave) {
        await this.app.busy(async () => {
            try {
                await this.app.call("stock.picking.batch", "efn_scan_pick_claim", [wave.id]);
                this.state.batchId = wave.id;
                this.app.ok(`Wave ${wave.name} diambil`);
                await this.loadNext();
            } catch (error) {
                this.app.handleError(error);
                await this.loadWaves();
            }
        });
    }

    async loadNext() {
        try {
            const result = await this.app.call("stock.picking.batch", "efn_scan_pick_next", [this.state.batchId]);
            this.state.lot = null;
            this.state.showOutlets = false;
            if (result.done) {
                this.state.step = null;
                this.state.summary = result.summary;
                this.state.mode = "done";
                return;
            }
            this.state.step = result.step;
            this.state.config = result.config;
            this.state.qty = result.step.qty_target;
            this.state.mode = "location";
        } catch (error) {
            this.app.handleError(error);
            await this.loadWaves();
        }
    }

    async onScan(code) {
        const mode = this.state.mode;
        if (!["location", "product", "lot", "qty"].includes(mode) || this.state.dialog) {
            return;
        }
        const step = this.state.step;
        const result = await this.app.resolve(code);
        if (!result) {
            return;
        }
        if (mode === "location") {
            if (result.type === "location" && result.location && result.location.id === step.location.id) {
                this.app.ok("Lokasi cocok");
                this.state.mode = "product";
            } else {
                const scanned = (result.location && result.location.name) || code;
                this.app.fail(
                    "wrong_location",
                    `Salah lokasi. Anda memindai ${scanned}, yang diminta ${step.location.short_name || step.location.name}.`
                );
            }
            return;
        }
        if (mode === "lot") {
            const item = scannedItem(result);
            const lotName = item && item.productId === step.product.id ? item.lotName : code;
            this.acceptLot(lotName, item && item.lotId);
            return;
        }
        const item = scannedItem(result);
        if (!item || item.productId !== step.product.id) {
            this.app.fail(
                "wrong_product",
                `Produk salah. Diminta ${step.product.name}, terpindai ${item ? item.productName : code}.`
            );
            return;
        }
        if (mode === "qty") {
            if (this.state.qty < step.qty_target) {
                this.state.qty = Math.min(step.qty_target, (this.state.qty || 0) + 1);
                this.app.ok(`Produk cocok (+1 = ${formatQty(this.state.qty)})`);
            } else {
                this.app.warn("Jumlah sudah sama dengan target.");
            }
            return;
        }
        // mode product
        if (step.product.tracking !== "none") {
            if (!item.lotName) {
                this.app.ok("Produk cocok. Scan lot.");
                this.state.mode = "lot";
                return;
            }
            this.acceptLot(item.lotName, item.lotId);
            return;
        }
        this.app.ok("Produk cocok");
        this.state.qty = item.qty && item.qty <= step.qty_target ? item.qty : step.qty_target;
        this.state.mode = "qty";
    }

    acceptLot(lotName, lotId) {
        const step = this.state.step;
        if (step.lot && lotName === step.lot.name) {
            this.state.lot = { id: step.lot.id, name: step.lot.name };
            this.state.mode = "qty";
            this.app.ok("Lot cocok");
            return;
        }
        if (!this.state.config || !this.state.config.lot_change_allowed) {
            const expected = step.lot
                ? `Ambil lot ${step.lot.name}${step.lot.expiration_date ? ` (ED ${formatDate(step.lot.expiration_date)})` : ""}.`
                : "";
            this.app.fail("lot_not_fefo", `Lot ini bukan yang paling cepat kedaluwarsa. ${expected}`);
            return;
        }
        // Kebijakan mengizinkan ganti lot: server memvalidasi dulu (lot_change_confirm) saat konfirmasi.
        this.state.lot = { id: lotId || false, name: lotName };
        this.state.mode = "qty";
        this.app.warn("Lot berbeda dari FEFO. Konfirmasi akan meminta persetujuan.");
    }

    setQty(value) {
        this.state.qty = value;
    }

    async confirm(extra = {}) {
        const step = this.state.step;
        if (this.state.qty < step.qty_target && !extra.short_reason_code) {
            await this.openReasons("short");
            return;
        }
        await this.app.busy(async () => {
            try {
                const lot = this.state.lot;
                const result = await this.app.call(
                    "stock.picking.batch",
                    "efn_scan_pick_confirm",
                    [this.state.batchId, step.step_id, step.location.id, step.product.id, this.state.qty],
                    {
                        lot_id: (lot && lot.id) || false,
                        lot_name: (lot && lot.name) || false,
                        version: step.version,
                        ...extra,
                    }
                );
                if (result.code === "assortment") {
                    const outlet = (result.outlet && (result.outlet.code || result.outlet.name)) || "outlet";
                    const text = ASSORTMENT_TEXT[result.reason];
                    this.state.dialog = {
                        kind: "assortment",
                        title: `Produk ini tidak boleh dikirim/diterima di ${outlet}`,
                        text: text ? text(outlet, result.label || result.capability) : MESSAGES.server,
                    };
                    this.app.fail(null, this.state.dialog.title);
                    return;
                }
                if (result.code === "lot_change_confirm") {
                    this.state.dialog = { kind: "lot", lot: result.alternative_lot, expected: result.expected_lot };
                    this.app.warn("Lot berbeda dari FEFO. Pakai lot ini?");
                    return;
                }
                if (result.code === "short_reason_required") {
                    this.state.dialog = { kind: "short", reasons: result.reasons, reason: null, note: "" };
                    return;
                }
                this.state.dialog = null;
                if (result.backorder && result.backorder !== "none") {
                    const verb = result.backorder === "created" ? "akan diproses di wave berikutnya" : "dibatalkan";
                    this.app.warn(`Kekurangan ${formatQty(result.short_qty)} dicatat. Sisa ${verb}.`);
                } else {
                    this.app.done("Selesai. Lanjut ke langkah berikutnya.");
                }
                await this.loadNext();
            } catch (error) {
                const scanError = this.app.handleError(error);
                if (["conflict", "step_gone", "not_claimed", "already_done"].includes(scanError.code)) {
                    await this.loadNext();
                }
            }
        });
    }

    async openReasons(kind) {
        try {
            const reasons = await this.app.call("stock.location", "efn_scan_override_reasons", [
                kind === "short" ? "short_pick" : "skip",
            ]);
            this.state.dialog = { kind, reasons, reason: null, note: "" };
            if (kind === "short") {
                this.app.warn(
                    `Ambil ${formatQty(this.state.qty)} dari ${formatQty(this.state.step.qty_target)}. Pilih alasan kekurangan.`
                );
            }
        } catch (error) {
            this.app.handleError(error);
        }
    }

    pickReason(reason) {
        this.state.dialog.reason = reason;
    }

    setNote(value) {
        this.state.dialog.note = value;
    }

    async submitReason() {
        const dialog = this.state.dialog;
        if (!dialog.reason) {
            this.app.fail("bad_reason");
            return;
        }
        if (dialog.reason.needs_note && !dialog.note.trim()) {
            this.app.fail("note_required");
            return;
        }
        if (dialog.kind === "short") {
            await this.confirm({ short_reason_code: dialog.reason.code, note: dialog.note });
            return;
        }
        await this.skip(dialog.reason.code, dialog.note);
    }

    async skip(reasonCode, note) {
        await this.app.busy(async () => {
            try {
                await this.app.call(
                    "stock.picking.batch",
                    "efn_scan_pick_skip",
                    [this.state.batchId, this.state.step.step_id, reasonCode],
                    { note }
                );
                this.state.dialog = null;
                this.app.ok("Langkah dipindah ke akhir rute.");
                await this.loadNext();
            } catch (error) {
                this.app.handleError(error);
            }
        });
    }

    toggleOutlets() {
        this.state.showOutlets = !this.state.showOutlets;
    }

    acceptLotChange() {
        return this.confirm({ lot_override: true });
    }

    closeDialog() {
        this.state.dialog = null;
        this.app.refocus();
    }

    flagProblem() {
        // Tanpa override di layar operator: tandai bermasalah = lewati dengan alasan "flagged" (chatter wave).
        return this.skip("flagged", "Penolakan assortment");
    }

    toStaging() {
        this.app.go("stage", { batchId: this.state.batchId });
    }
}
