/** @odoo-module **/
// Staging (spesifikasi §4.5): scan barang -> sistem menentukan outlet + lane -> scan lane -> tutup wave.

import { Component, onWillStart, useState } from "@odoo/owl";
import { formatQty, scannedItem } from "./common";
import { ScanInput } from "./widgets";

export class StageScreen extends Component {
    static template = "efn_wms_scan.Stage";
    static components = { ScanInput };
    static props = ["*"];

    setup() {
        this.app = this.props.app;
        // Langganan reaktif komponen ini ke state root: tanpa ini layar tidak di-render ulang saat busy/online berubah.
        this.appState = useState(this.app.state);
        this.formatQty = formatQty;
        this.state = useState({
            loading: true,
            mode: "waves", // waves | list | lane | done
            waves: [],
            batchId: null,
            data: null,
            current: null, // {group, lines}
        });
        onWillStart(async () => {
            const batchId = this.props.params && this.props.params.batchId;
            if (batchId) {
                this.state.batchId = batchId;
                await this.load();
            } else {
                await this.loadWaves();
            }
            this.state.loading = false;
        });
        this.app.useScanHandler(this);
    }

    get instruction() {
        if (this.state.mode === "waves") {
            return "Pilih wave untuk staging";
        }
        if (this.state.mode === "lane") {
            const lane = this.state.current.group.lane;
            return `Taruh di lane ${lane.short_name || lane.name}, lalu scan lane`;
        }
        if (this.state.mode === "done") {
            return "Wave ditutup";
        }
        return "Scan barang hasil pick";
    }

    get canClose() {
        const data = this.state.data;
        return data && !data.outlets.length && !data.pending_pick;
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

    async selectWave(wave) {
        this.state.batchId = wave.id;
        await this.load();
    }

    async load() {
        try {
            this.state.data = await this.app.call("stock.picking.batch", "efn_scan_stage_list", [this.state.batchId]);
            this.state.current = null;
            this.state.mode = "list";
        } catch (error) {
            this.app.handleError(error);
            await this.loadWaves();
        }
    }

    selectGroup(group) {
        this.state.current = { group, lines: group.lines };
        this.state.mode = "lane";
        this.app.refocus();
    }

    async onScan(code) {
        if (!["list", "lane"].includes(this.state.mode)) {
            return;
        }
        const result = await this.app.resolve(code);
        if (!result) {
            return;
        }
        if (this.state.mode === "list") {
            const item = scannedItem(result);
            if (!item) {
                this.app.fail("unknown");
                return;
            }
            for (const group of this.state.data.outlets) {
                const lines = group.lines.filter(
                    (line) =>
                        line.product.id === item.productId && (!item.lotName || (line.lot && line.lot.name === item.lotName))
                );
                if (lines.length) {
                    this.state.current = { group, lines };
                    this.state.mode = "lane";
                    this.app.ok(`Untuk ${group.outlet ? group.outlet.code : group.lane.name}`);
                    return;
                }
            }
            this.app.fail("product_not_in_document", "Barang ini tidak menunggu staging di wave ini.");
            return;
        }
        const current = this.state.current;
        if (result.type !== "location" || !result.location) {
            this.app.fail("unknown", "Scan barcode lane.");
            return;
        }
        await this.app.busy(async () => {
            try {
                await this.app.call("stock.picking.batch", "efn_scan_stage_confirm", [
                    this.state.batchId,
                    current.lines.map((line) => line.move_line_id),
                    result.location.id,
                ]);
                this.app.done(`Di lane ${current.group.lane.short_name || current.group.lane.name}`);
                await this.load();
            } catch (error) {
                const outlet = current.group.outlet ? current.group.outlet.code : "";
                const lane = current.group.lane.short_name || current.group.lane.name;
                this.app.handleError(error, {
                    wrong_lane: `Lane salah. Barang ini untuk ${outlet} (${lane}), terpindai ${result.location.name}.`,
                });
            }
        });
    }

    cancelLane() {
        this.state.current = null;
        this.state.mode = "list";
    }

    async close() {
        await this.app.busy(async () => {
            try {
                const result = await this.app.call("stock.picking.batch", "efn_scan_stage_close", [this.state.batchId]);
                const suffix =
                    result.backorder === "created"
                        ? " Kekurangan diproses di wave berikutnya."
                        : result.backorder === "cancelled"
                          ? " Kekurangan dibatalkan."
                          : "";
                this.app.done(`Wave ditutup.${suffix}`);
                this.state.mode = "done";
            } catch (error) {
                this.app.handleError(error);
            }
        });
    }
}
