/** @odoo-module **/
// Putaway (spesifikasi §4.3): daftar -> pilih barang -> scan bin saran (atau bin lain + alasan) -> tersimpan.

import { Component, onWillStart, useState } from "@odoo/owl";
import { formatQty, scannedItem } from "./common";
import { QtyStepper, ScanInput, WmsDialog } from "./widgets";

export class PutawayScreen extends Component {
    static template = "efn_wms_scan.Putaway";
    static components = { ScanInput, QtyStepper, WmsDialog };
    static props = ["*"];

    setup() {
        this.app = this.props.app;
        // Langganan reaktif komponen ini ke state root: tanpa ini layar tidak di-render ulang saat busy/online berubah.
        this.appState = useState(this.app.state);
        this.formatQty = formatQty;
        this.state = useState({
            loading: true,
            mode: "list", // list | bin
            lines: [],
            line: null,
            qty: 0,
            split: false,
            override: null, // {location, suggested, reasons, reason, note}
        });
        onWillStart(async () => {
            await this.load();
            this.state.loading = false;
        });
        this.app.useScanHandler(this);
    }

    get instruction() {
        if (this.state.mode === "list") {
            return "Scan barang yang akan disimpan";
        }
        const suggested = this.state.line.suggested_location;
        return `Simpan di ${suggested.short_name || suggested.name}`;
    }

    get groups() {
        const groups = [];
        const index = {};
        for (const line of this.state.lines) {
            const key = line.picking.id;
            if (!(key in index)) {
                index[key] = groups.length;
                groups.push({ picking: line.picking, lines: [] });
            }
            groups[index[key]].lines.push(line);
        }
        return groups;
    }

    async load() {
        try {
            const result = await this.app.call("stock.move.line", "efn_scan_putaway_list");
            this.state.lines = result.lines;
        } catch (error) {
            this.app.handleError(error);
        }
    }

    select(line) {
        this.state.line = line;
        this.state.qty = line.quantity;
        this.state.split = false;
        this.state.mode = "bin";
        this.app.refocus();
    }

    back() {
        this.state.mode = "list";
        this.state.line = null;
        this.state.override = null;
    }

    async onScan(code) {
        const result = await this.app.resolve(code);
        if (!result) {
            return;
        }
        if (this.state.mode === "list") {
            const item = scannedItem(result);
            let line = null;
            if (result.type === "package" && result.package) {
                line = this.state.lines.find((l) => l.package && l.package.id === result.package.id);
            } else if (item) {
                line = this.state.lines.find(
                    (l) => l.product.id === item.productId && (!item.lotName || l.lot_name === item.lotName)
                );
            }
            if (!line) {
                this.app.fail(item ? "product_not_in_document" : "unknown");
                return;
            }
            this.app.ok("Barang cocok");
            this.select(line);
            return;
        }
        if (result.type !== "location" || !result.location) {
            this.app.fail("unknown", "Scan barcode bin (lokasi rak).");
            return;
        }
        await this.confirm(result.location);
    }

    async confirm(location, reasonCode = null, note = null) {
        const line = this.state.line;
        await this.app.busy(async () => {
            try {
                const result = await this.app.call(
                    "stock.move.line",
                    "efn_scan_putaway_confirm",
                    [line.move_line_id, location.id],
                    {
                        quantity: this.state.qty,
                        reason_code: reasonCode,
                        note,
                        version: line.version,
                    }
                );
                if (result.code === "override_required") {
                    this.state.override = {
                        location,
                        suggested: result.suggested_location,
                        reasons: result.reasons,
                        reason: null,
                        note: "",
                    };
                    this.app.warn(
                        `Bin berbeda dari saran (${result.suggested_location.short_name || result.suggested_location.name}). Pilih alasan.`
                    );
                    return;
                }
                this.state.override = null;
                this.app.done(`Tersimpan di ${location.name}`);
                this.back();
                await this.load();
            } catch (error) {
                const scanError = this.app.handleError(error, {
                    bin_invalid: `Bin ${location.name} tidak bisa dipakai (penuh, beda zona, atau berisi produk lain). Pilih bin lain atau pakai saran.`,
                });
                if (scanError.code === "conflict" || scanError.code === "already_done") {
                    this.back();
                    await this.load();
                }
            }
        });
    }

    setQty(value) {
        this.state.qty = value;
    }

    toggleSplit() {
        this.state.split = !this.state.split;
        if (!this.state.split) {
            this.state.qty = this.state.line.quantity;
        }
    }

    pickReason(reason) {
        this.state.override.reason = reason;
    }

    setNote(value) {
        this.state.override.note = value;
    }

    confirmOverride() {
        const override = this.state.override;
        if (!override.reason) {
            this.app.fail("bad_reason");
            return;
        }
        if (override.reason.needs_note && !override.note.trim()) {
            this.app.fail("note_required");
            return;
        }
        return this.confirm(override.location, override.reason.code, override.note);
    }

    cancelOverride() {
        this.state.override = null;
        this.app.refocus();
    }
}
