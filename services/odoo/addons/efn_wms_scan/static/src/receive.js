/** @odoo-module **/
// Receive (spesifikasi §4.2): pilih dokumen -> scan produk/GS1 -> (lot/ED) -> qty -> ulang -> ringkasan -> selesai.

import { Component, onWillStart, useState } from "@odoo/owl";
import { ASSORTMENT_TEXT, MESSAGES, formatDate, formatQty, scannedItem } from "./common";
import { QtyStepper, ScanInput, WmsDialog } from "./widgets";

export class ReceiveScreen extends Component {
    static template = "efn_wms_scan.Receive";
    static components = { ScanInput, QtyStepper, WmsDialog };
    static props = ["*"];

    setup() {
        this.app = this.props.app;
        // Langganan reaktif komponen ini ke state root: tanpa ini layar tidak di-render ulang saat busy/online berubah.
        this.appState = useState(this.app.state);
        this.formatDate = formatDate;
        this.formatQty = formatQty;
        this.state = useState({
            mode: "list", // list | items | lot | qty | summary
            loading: true,
            pickings: [],
            doc: null,
            current: null, // {line, lotName, expiry, qty}
            choice: null, // pending_choice server
            rejection: null,
        });
        onWillStart(async () => {
            if (this.props.params && this.props.params.doc) {
                this.setDoc(this.props.params.doc);
            } else {
                await this.loadList();
            }
            this.state.loading = false;
        });
        this.app.useScanHandler(this);
    }

    get instruction() {
        switch (this.state.mode) {
            case "list":
                return "Pilih dokumen atau scan barcode dokumen/PO";
            case "items":
                return "Scan produk (atau barcode GS1 pada kemasan)";
            case "lot":
                return "Scan lot/ED pada kemasan atau isi manual";
            case "qty":
                return "Atur jumlah lalu konfirmasi (scan produk lagi = +1)";
            default:
                return "Periksa ringkasan lalu selesaikan";
        }
    }

    async loadList() {
        try {
            const result = await this.app.call("stock.picking", "efn_scan_receive_list");
            this.state.pickings = result.pickings;
        } catch (error) {
            this.app.handleError(error);
        }
    }

    setDoc(doc) {
        this.state.doc = doc;
        this.state.mode = "items";
        this.state.current = null;
    }

    async openDoc(pickingId) {
        try {
            this.setDoc(await this.app.call("stock.picking", "efn_scan_receive_open", [pickingId]));
        } catch (error) {
            this.app.handleError(error);
        }
    }

    lineFor(productId) {
        return (this.state.doc.lines || []).find((line) => line.product.id === productId);
    }

    remaining(line) {
        return Math.max((line.demand || 0) - (line.done || 0), 0);
    }

    async onScan(code) {
        if (this.state.mode === "list") {
            try {
                this.setDoc(await this.app.call("stock.picking", "efn_scan_receive_open", [], { barcode: code }));
                this.app.ok("Dokumen ditemukan");
            } catch (error) {
                this.app.handleError(error);
            }
            return;
        }
        if (this.state.mode === "lot") {
            // Lot diketik/dipindai sebagai teks bila bukan GS1.
            const result = await this.app.resolve(code);
            if (!result) {
                return;
            }
            const item = scannedItem(result);
            const current = this.state.current;
            if (item && item.productId === current.line.product.id && item.lotName) {
                current.lotName = item.lotName;
                current.expiry = item.expiry || current.expiry;
            } else if (!item && result && result.type === "unknown") {
                current.lotName = code;
            } else {
                this.app.fail("lot_required");
                return;
            }
            this.app.ok("Lot terbaca");
            return;
        }
        if (this.state.mode !== "items" && this.state.mode !== "qty") {
            return;
        }
        const result = await this.app.resolve(code);
        if (!result) {
            return;
        }
        const item = scannedItem(result);
        if (!item) {
            this.app.fail("unknown");
            return;
        }
        const current = this.state.current;
        if (this.state.mode === "qty" && current) {
            const sameProduct = item.productId === current.line.product.id;
            const sameLot = !item.lotName || item.lotName === current.lotName;
            if (sameProduct && sameLot) {
                current.qty = (current.qty || 0) + 1;
                this.app.ok(`Produk cocok (+1 = ${formatQty(current.qty)})`);
            } else {
                this.app.fail("wrong_product", "Konfirmasi baris ini dulu sebelum memindai produk lain.");
            }
            return;
        }
        const line = this.lineFor(item.productId);
        if (!line) {
            this.app.fail("product_not_in_document");
            return;
        }
        this.state.current = {
            line,
            lotName: item.lotName || "",
            expiry: item.expiry || "",
            qty: item.qty || this.remaining(line) || 1,
        };
        const needsLot = line.product.tracking !== "none" && !item.lotName;
        this.state.mode = needsLot ? "lot" : "qty";
        this.app.ok("Produk cocok");
    }

    lotDone() {
        const current = this.state.current;
        if (!current.lotName) {
            this.app.fail("lot_required");
            return;
        }
        this.state.mode = "qty";
    }

    async confirmQty() {
        const current = this.state.current;
        if (!current || !(current.qty > 0)) {
            this.app.fail("bad_qty");
            return;
        }
        await this.app.busy(async () => {
            try {
                const result = await this.app.call(
                    "stock.picking",
                    "efn_scan_receive_set",
                    [this.state.doc.picking.id, current.line.product.id, current.qty],
                    {
                        move_id: current.line.move_id,
                        lot_name: current.lotName || false,
                        expiration_date: current.expiry || false,
                        mode: "add",
                    }
                );
                if (result.code === "assortment") {
                    this.showRejection(result);
                    return;
                }
                this.state.doc = result;
                this.state.current = null;
                this.state.mode = "items";
                if ((result.warnings || []).includes("over")) {
                    this.app.warn("Diterima melebihi permintaan (dalam toleransi).");
                } else {
                    this.app.ok(`Diterima ${formatQty(current.qty)} ${current.line.product.name}`);
                }
            } catch (error) {
                this.app.handleError(error);
            }
        });
    }

    showRejection(result) {
        const outlet = (result.outlet && (result.outlet.code || result.outlet.name)) || "outlet";
        const text = ASSORTMENT_TEXT[result.reason];
        this.state.rejection = {
            title: `Produk ini tidak boleh dikirim/diterima di ${outlet}`,
            text: text ? text(outlet, result.label || result.capability) : MESSAGES.server,
        };
        this.app.fail(null, this.state.rejection.title);
    }

    closeRejection() {
        this.state.rejection = null;
        this.state.current = null;
        this.state.mode = "items";
        this.app.refocus();
    }

    setQty(value) {
        this.state.current.qty = value;
    }

    backToItems() {
        this.state.mode = "items";
    }

    cancelLine() {
        this.state.current = null;
        this.state.mode = "items";
    }

    toSummary() {
        this.state.mode = "summary";
    }

    async validate(options = {}) {
        await this.app.busy(async () => {
            try {
                const result = await this.app.call(
                    "stock.picking",
                    "efn_scan_receive_validate",
                    [this.state.doc.picking.id],
                    options
                );
                if (result.pending_choice) {
                    this.state.choice = { ...result.pending_choice, options };
                    this.app.warn(
                        result.pending_choice.kind === "expiry"
                            ? "Ada lot dengan ED terlalu dekat/lewat. Pilih tindakan."
                            : "Sebagian barang belum diterima. Pilih tindakan."
                    );
                    return;
                }
                this.state.choice = null;
                this.app.done(
                    result.backorder
                        ? `Selesai. Sisa menjadi dokumen ${result.backorder.name}.`
                        : "Selesai. Penerimaan tersimpan."
                );
                this.state.doc = null;
                this.state.mode = "list";
                await this.loadList();
            } catch (error) {
                this.app.handleError(error);
            }
        });
    }

    choose(option) {
        const choice = this.state.choice;
        this.state.choice = null;
        if (choice.kind === "backorder") {
            return this.validate({ ...choice.options, backorder: option });
        }
        if (option === "accept") {
            return this.validate({ ...choice.options, accept_expired: true });
        }
        this.app.refocus();
    }

    async backToList() {
        this.state.doc = null;
        this.state.mode = "list";
        await this.loadList();
    }
}
