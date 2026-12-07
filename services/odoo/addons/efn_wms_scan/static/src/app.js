/** @odoo-module **/
// efn_wms_scan (G64 W-09, ADR-052 Proposed): client action OWL aplikasi scan gudang. Spesifikasi UX
// docs/design/efn-wms-scan.md. Hanya online: offline -> banner merah, semua aksi tulis + scan dinonaktifkan, tidak
// ada antrean / data operasional di localStorage. Semua keputusan bisnis di server (efn_wms RPC efn_scan_*).

import { Component, onMounted, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { Feedback, MESSAGES, ScanError, toScanError } from "./common";
import { CountScreen } from "./count";
import { HomeScreen } from "./home";
import { PickScreen } from "./pick";
import { PutawayScreen } from "./putaway";
import { ReceiveScreen } from "./receive";
import { StageScreen } from "./stage";

const SCREENS = {
    home: { component: HomeScreen, title: "WMS Scan" },
    receive: { component: ReceiveScreen, title: "Terima Barang" },
    putaway: { component: PutawayScreen, title: "Simpan ke Rak" },
    pick: { component: PickScreen, title: "Ambil Barang" },
    stage: { component: StageScreen, title: "Staging" },
    count: { component: CountScreen, title: "Hitung Stok" },
};

const ERROR_BANNER_MS = 6000;

export class WmsScanApp extends Component {
    static template = "efn_wms_scan.App";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.barcode = useService("barcode");
        this.feedback = new Feedback();
        this.scanHandler = null;
        this.state = useState({
            screen: "home",
            screenKey: 1,
            params: {},
            online: typeof navigator === "undefined" ? true : navigator.onLine !== false,
            busy: false,
            banner: null, // {kind: ok|done|warn|error, text, detail}
            flash: null,
            history: [],
            showHistory: false,
            menuOpen: false,
            sound: true,
            vibrate: true,
            home: null,
        });
        useBus(this.barcode.bus, "barcode_scanned", (ev) => this.onGlobalScan(ev.detail.barcode));
        const goOnline = () => (this.state.online = true);
        const goOffline = () => (this.state.online = false);
        onMounted(() => {
            window.addEventListener("online", goOnline);
            window.addEventListener("offline", goOffline);
        });
        onWillUnmount(() => {
            window.removeEventListener("online", goOnline);
            window.removeEventListener("offline", goOffline);
            clearTimeout(this.bannerTimer);
            clearTimeout(this.flashTimer);
        });
    }

    // ------------------------------------------------------------------ navigasi
    get screen() {
        return SCREENS[this.state.screen] || SCREENS.home;
    }

    get screenProps() {
        return { app: this, params: this.state.params };
    }

    get companyName() {
        const home = this.state.home;
        if (!home) {
            return "";
        }
        const warehouse = home.warehouses && home.warehouses.length === 1 ? home.warehouses[0].code + " · " : "";
        return warehouse + home.company.name;
    }

    get isSupervisor() {
        return Boolean(this.state.home && this.state.home.rights.is_supervisor);
    }

    go(screen, params = {}) {
        this.scanHandler = null;
        this.state.screen = SCREENS[screen] ? screen : "home";
        this.state.params = params;
        this.state.screenKey += 1;
        this.state.menuOpen = false;
    }

    goHome() {
        this.go("home");
    }

    setHome(home) {
        this.state.home = home;
    }

    /** Layar aktif mendaftarkan handler scan saat mounted dan melepasnya saat unmount (hanya bila masih miliknya). */
    useScanHandler(screen) {
        const handler = (code) => screen.onScan(code);
        onMounted(() => (this.scanHandler = handler));
        onWillUnmount(() => {
            if (this.scanHandler === handler) {
                this.scanHandler = null;
            }
        });
    }

    refocus() {
        // Setelah dialog ditutup: fokus kembali ke kolom scan (wedge = papan ketik).
        setTimeout(() => {
            const input = document.querySelector(".o_wms_scan_input");
            if (input && !input.disabled) {
                input.focus();
            }
        }, 0);
    }

    toggleMenu() {
        this.state.menuOpen = !this.state.menuOpen;
    }

    toggleSound() {
        this.state.sound = !this.state.sound;
        this.feedback.sound = this.state.sound;
    }

    toggleVibrate() {
        this.state.vibrate = !this.state.vibrate;
        this.feedback.vibrate = this.state.vibrate;
    }

    toggleHistory() {
        this.state.showHistory = !this.state.showHistory;
        this.state.menuOpen = false;
    }

    // ------------------------------------------------------------------ scan
    async onGlobalScan(code) {
        await this.dispatchScan(code);
    }

    /** Satu pintu scan: offline / sedang menyimpan -> tidak diproses (tidak ditumpuk di memori). */
    async dispatchScan(code) {
        if (!this.state.online) {
            this.fail("offline");
            return;
        }
        if (this.state.busy || !this.scanHandler || !code) {
            return;
        }
        this.clearBanner("error");
        await this.scanHandler(code);
    }

    async resolve(code) {
        try {
            return await this.call("stock.location", "efn_scan_resolve", [code]);
        } catch (error) {
            this.handleError(error);
            return null;
        }
    }

    // ------------------------------------------------------------------ RPC
    async call(model, method, args = [], kwargs = {}) {
        if (!this.state.online) {
            throw new ScanError("offline");
        }
        try {
            const result = await this.orm.call(model, method, args, kwargs);
            this.state.online = true;
            return result;
        } catch (error) {
            const scanError = toScanError(error);
            if (scanError.code === "offline") {
                this.state.online = false;
            }
            throw scanError;
        }
    }

    /** Status Menyimpan: tombol utama nonaktif + teks, cegah submit ganda. */
    async busy(fn) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            await fn();
        } finally {
            this.state.busy = false;
            this.refocus();
        }
    }

    /** Tampilkan galat RPC (kode efn_wms:<kode> -> pesan §3; ``overrides`` = pesan khusus layar). */
    handleError(error, overrides = {}) {
        const scanError = toScanError(error);
        if (!this.state.online && scanError.code !== "offline") {
            scanError.code = "offline";
        }
        if (scanError.code === "offline") {
            this.state.online = false;
        }
        this.fail(scanError.code, overrides[scanError.code], scanError.detail);
        return scanError;
    }

    // ------------------------------------------------------------------ umpan balik
    setBanner(kind, text, detail = "") {
        clearTimeout(this.bannerTimer);
        this.state.banner = { kind, text, detail };
        this.historySeq = (this.historySeq || 0) + 1;
        this.state.history.unshift({
            id: this.historySeq,
            kind,
            text,
            time: new Date().toLocaleTimeString("id-ID"),
        });
        this.state.history.splice(30);
        if (kind !== "warn") {
            this.bannerTimer = setTimeout(() => this.clearBanner(kind), ERROR_BANNER_MS);
        }
    }

    clearBanner(kind) {
        if (this.state.banner && (!kind || this.state.banner.kind === kind)) {
            this.state.banner = null;
        }
    }

    flash(kind, ms) {
        clearTimeout(this.flashTimer);
        this.state.flash = kind;
        this.flashTimer = setTimeout(() => (this.state.flash = null), ms);
    }

    ok(text) {
        this.feedback.ok();
        this.flash("ok", 300);
        this.setBanner("ok", text);
    }

    done(text) {
        this.feedback.done();
        this.flash("ok", 300);
        this.setBanner("done", text);
    }

    warn(text) {
        this.feedback.warn();
        this.setBanner("warn", text);
    }

    fail(code, text = null, detail = "") {
        this.feedback.error();
        this.flash("error", 500);
        this.setBanner("error", text || MESSAGES[code] || MESSAGES.server, detail);
    }
}

registry.category("actions").add("efn_wms_scan.app", WmsScanApp);
