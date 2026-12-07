/** @odoo-module **/
// Home: kartu tugas per peran (spesifikasi §4.1). Muat ulang otomatis 60 detik saat layar terlihat.

import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { ScanInput } from "./widgets";

const TASKS = {
    receive: { label: "Terima Barang", icon: "fa-truck", unit: "menunggu" },
    putaway: { label: "Simpan ke Rak", icon: "fa-archive", unit: "baris" },
    pick: { label: "Ambil Barang", icon: "fa-shopping-basket", unit: "wave" },
    stage: { label: "Staging", icon: "fa-th-large", unit: "baris" },
    count: { label: "Hitung Stok", icon: "fa-calculator", unit: "bin" },
};

export class HomeScreen extends Component {
    static template = "efn_wms_scan.Home";
    static components = { ScanInput };
    static props = ["*"];

    setup() {
        this.app = this.props.app;
        // Langganan reaktif komponen ini ke state root: tanpa ini layar tidak di-render ulang saat busy/online berubah.
        this.appState = useState(this.app.state);
        this.state = useState({ loading: true, failed: false, home: null });
        // State root (app.state) tidak boleh diubah sebelum layar ini mounted: Owl akan me-render ulang root yang
        // belum mounted, membuat HomeScreen baru, onWillStart -> load() lagi (loop RPC efn_scan_home tanpa henti).
        this.isMounted = false;
        this.pendingAppUpdate = null;
        onWillStart(() => this.load());
        this.app.useScanHandler(this);
        onMounted(() => {
            this.isMounted = true;
            if (this.pendingAppUpdate) {
                this.pendingAppUpdate();
                this.pendingAppUpdate = null;
            }
            this.timer = setInterval(() => {
                if (document.visibilityState === "visible" && this.app.state.online) {
                    this.load();
                }
            }, 60000);
        });
        onWillUnmount(() => clearInterval(this.timer));
    }

    updateApp(fn) {
        if (this.isMounted) {
            fn();
        } else {
            this.pendingAppUpdate = fn;
        }
    }

    async load() {
        try {
            const home = await this.app.call("stock.location", "efn_scan_home");
            this.state.home = home;
            this.state.failed = false;
            this.updateApp(() => this.app.setHome(home));
        } catch (error) {
            this.state.failed = true;
            this.updateApp(() => this.app.handleError(error));
        } finally {
            this.state.loading = false;
        }
    }

    get cards() {
        const home = this.state.home;
        if (!home) {
            return [];
        }
        const rights = home.rights || {};
        const allowed = {
            receive: rights.can_receive,
            putaway: rights.can_putaway,
            pick: rights.can_pick,
            stage: rights.can_stage,
            count: rights.can_count,
        };
        return home.tasks
            .filter((task) => allowed[task.task])
            .map((task) => ({ ...task, ...TASKS[task.task] }));
    }

    get isEmpty() {
        return this.cards.every((card) => !card.count);
    }

    open(task) {
        this.app.go(task);
    }

    /** Pintasan: barcode dokumen penerimaan (nama picking / PO) membuka Receive. */
    async onScan(code) {
        try {
            const doc = await this.app.call("stock.picking", "efn_scan_receive_open", [], { barcode: code });
            this.app.ok("Dokumen ditemukan");
            this.app.go("receive", { doc });
        } catch (error) {
            this.app.handleError(error);
        }
    }
}
