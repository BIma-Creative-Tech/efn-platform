/** @odoo-module **/
// Cycle Count (spesifikasi §4.6): daftar bin jatuh tempo -> scan bin -> blind count (scan = +1) -> kirim (tanpa
// apply). Supervisor Inventory Administrator: tinjau selisih + terapkan (v1.1, RPC efn_scan_count_review/apply).

import { Component, onWillStart, useState } from "@odoo/owl";
import { formatQty, scannedItem } from "./common";
import { QtyStepper, ScanInput, WmsDialog } from "./widgets";

export class CountScreen extends Component {
    static template = "efn_wms_scan.Count";
    static components = { ScanInput, QtyStepper, WmsDialog };
    static props = ["*"];

    setup() {
        this.app = this.props.app;
        // Langganan reaktif komponen ini ke state root: tanpa ini layar tidak di-render ulang saat busy/online berubah.
        this.appState = useState(this.app.state);
        this.formatQty = formatQty;
        this.state = useState({
            loading: true,
            mode: "list", // list | count | lot | review
            bins: [],
            config: null,
            bin: null,
            entries: [], // {key, productId, productName, lotId, lotName, qty}
            selected: null,
            pendingProduct: null, // produk ber-lot menunggu scan lot
            confirmEmpty: false,
            review: null,
            confirmApply: false,
        });
        onWillStart(async () => {
            await this.load();
            this.state.loading = false;
        });
        this.app.useScanHandler(this);
    }

    get canApply() {
        return Boolean(this.app.state.home && this.app.state.home.rights.can_apply_count);
    }

    get instruction() {
        switch (this.state.mode) {
            case "list":
                return "Scan bin yang akan dihitung";
            case "lot":
                return `Scan lot ${this.state.pendingProduct.productName}`;
            case "review":
                return "Tinjau selisih hitung";
            default:
                return "Scan setiap produk dan hitung isinya";
        }
    }

    async load() {
        try {
            const result = await this.app.call("stock.quant", "efn_scan_count_list");
            this.state.bins = result.bins;
            this.state.config = result.config;
        } catch (error) {
            this.app.handleError(error);
        }
    }

    openBin(item) {
        this.state.bin = item;
        this.state.entries = [];
        this.state.selected = null;
        this.state.mode = "count";
        this.app.refocus();
    }

    back() {
        this.state.mode = "list";
        this.state.bin = null;
        this.state.review = null;
        return this.load();
    }

    addCount(product, lotId, lotName) {
        const key = `${product.productId}-${lotName || ""}`;
        let entry = this.state.entries.find((e) => e.key === key);
        if (entry) {
            entry.qty += 1;
        } else {
            entry = {
                key,
                productId: product.productId,
                productName: product.productName,
                lotId: lotId || false,
                lotName: lotName || false,
                qty: 1,
            };
            this.state.entries.push(entry);
        }
        this.state.selected = key;
        this.app.ok(`${product.productName}: ${formatQty(entry.qty)}`);
    }

    get selectedEntry() {
        return this.state.entries.find((e) => e.key === this.state.selected) || null;
    }

    setSelectedQty(value) {
        const entry = this.selectedEntry;
        if (entry) {
            entry.qty = value;
        }
    }

    selectEntry(entry) {
        this.state.selected = entry.key;
    }

    askEmpty(value) {
        this.state.confirmEmpty = value;
        if (!value) {
            this.app.refocus();
        }
    }

    askApply(value) {
        this.state.confirmApply = value;
    }

    removeEntry(entry) {
        this.state.entries = this.state.entries.filter((e) => e.key !== entry.key);
        if (this.state.selected === entry.key) {
            this.state.selected = null;
        }
        this.app.refocus();
    }

    async onScan(code) {
        const result = await this.app.resolve(code);
        if (!result) {
            return;
        }
        if (this.state.mode === "list") {
            if (result.type !== "location" || !result.location) {
                this.app.fail("unknown", "Scan barcode bin.");
                return;
            }
            const item = this.state.bins.find((b) => b.location.id === result.location.id) || {
                location: result.location,
                zone: false,
                due_days: 0,
            };
            this.app.ok("Lokasi cocok");
            this.openBin(item);
            return;
        }
        if (this.state.mode === "lot") {
            const pending = this.state.pendingProduct;
            const item = scannedItem(result);
            if (item && item.productId === pending.productId && item.lotName) {
                this.state.mode = "count";
                this.state.pendingProduct = null;
                this.addCount(pending, item.lotId, item.lotName);
            } else {
                this.app.fail("lot_required", "Scan lot pada kemasan produk yang sama.");
            }
            return;
        }
        if (this.state.mode !== "count") {
            return;
        }
        const item = scannedItem(result);
        if (!item) {
            this.app.fail("unknown");
            return;
        }
        if (item.tracking !== "none" && !item.lotName) {
            this.state.pendingProduct = item;
            this.state.mode = "lot";
            this.app.ok("Produk cocok. Scan lot.");
            return;
        }
        this.addCount(item, item.lotId, item.lotName);
    }

    async submit(empty = false) {
        if (!empty && !this.state.entries.length) {
            this.app.fail("bad_qty");
            return;
        }
        await this.app.busy(async () => {
            try {
                const lines = empty
                    ? []
                    : this.state.entries.map((e) => ({
                          product_id: e.productId,
                          lot_id: e.lotId || false,
                          lot_name: e.lotName || false,
                          qty: e.qty,
                      }));
                const result = await this.app.call("stock.quant", "efn_scan_count_submit", [
                    this.state.bin.location.id,
                    lines,
                    empty,
                ]);
                this.state.confirmEmpty = false;
                this.app.done(
                    result.recount_needed ? "Hitungan terkirim. Hitung ulang bin ini." : "Hitungan terkirim ke supervisor."
                );
                await this.back();
            } catch (error) {
                this.app.handleError(error);
            }
        });
    }

    async openReview(item) {
        try {
            this.state.review = await this.app.call("stock.quant", "efn_scan_count_review", [item.location.id]);
            this.state.bin = item;
            this.state.mode = "review";
        } catch (error) {
            this.app.handleError(error);
        }
    }

    async apply() {
        await this.app.busy(async () => {
            try {
                const result = await this.app.call("stock.quant", "efn_scan_count_apply", [this.state.bin.location.id]);
                this.state.confirmApply = false;
                this.app.done(`Selisih diterapkan (${result.applied} baris).`);
                await this.back();
            } catch (error) {
                this.state.confirmApply = false;
                this.app.handleError(error);
            }
        });
    }
}
