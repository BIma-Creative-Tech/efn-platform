/** @odoo-module **/
// efn_wms_scan (G64 W-09, ADR-052 Proposed): helper bersama. Pesan = docs/design/efn-wms-scan.md §3 (kamus label ID
// di satu tempat agar penyesuaian referensi Levi's, Q-SM58, cukup di sini).

import { ConnectionLostError, RPCError } from "@web/core/network/rpc";

const CODE_RE = /^efn_wms:([a-z_]+)/;

export const MESSAGES = {
    unknown: "Barcode tidak dikenal. Pindai ulang atau ketik kodenya.",
    not_found: "Lokasi ini bukan milik gudang Anda.",
    forbidden: "Anda tidak punya hak untuk langkah ini. Hubungi supervisor.",
    operator_only: "Anda tidak punya hak untuk langkah ini. Hubungi supervisor.",
    already_done: "Dokumen ini sudah selesai atau dipegang orang lain. Muat ulang daftar.",
    step_gone: "Langkah ini sudah dikerjakan. Layar dimuat ulang.",
    taken: "Dokumen ini sudah dipegang orang lain. Muat ulang daftar.",
    not_claimed: "Ambil wave ini dulu sebelum memindai.",
    conflict: "Data berubah sejak layar dibuka. Layar dimuat ulang; ulangi langkah terakhir.",
    offline: "Tidak ada koneksi. Pindai dan simpan dinonaktifkan sampai tersambung kembali.",
    server: "Gagal memproses. Coba lagi. Bila terulang, laporkan ke supervisor.",
    session: "Sesi berakhir. Masuk kembali; pekerjaan yang sudah dikonfirmasi tetap tersimpan.",
    bad_qty: "Isi jumlah lebih dari 0.",
    bad_input: "Masukan tidak valid. Pindai ulang.",
    bad_reason: "Pilih alasan dari daftar.",
    note_required: "Alasan ini butuh catatan.",
    bin_invalid: "Bin ini tidak bisa dipakai (penuh, beda zona, atau berisi produk lain). Pilih bin lain atau pakai saran.",
    over_quantity: "Jumlah melebihi sisa. Kurangi jumlahnya.",
    over_receipt: "Jumlah melebihi sisa. Kurangi jumlahnya.",
    product_not_in_document: "Produk tidak ada di dokumen ini.",
    lot_required: "Scan lot/ED pada kemasan atau isi lot.",
    lot_unknown: "Lot tidak dikenal untuk produk ini. Laporkan ke supervisor.",
    expiry_required: "Isi tanggal kedaluwarsa (ED) untuk lot baru.",
    bad_date: "Tanggal kedaluwarsa tidak valid.",
    serial_qty: "Produk ber-nomor seri: satu nomor seri per unit.",
    lot_not_fefo: "Lot ini bukan yang paling cepat kedaluwarsa. Ambil lot yang diminta.",
    lot_rejected: "Lot ini tidak boleh dikirim: ED terlalu dekat. Pilih lot lain atau laporkan ke supervisor.",
    wrong_location: "Salah lokasi. Scan lokasi yang diminta.",
    wrong_product: "Produk salah. Scan produk yang diminta.",
    wrong_lane: "Lane salah. Taruh di lane yang diminta.",
    nothing_done: "Belum ada barang yang diproses. Scan dulu.",
    not_complete: "Masih ada langkah pick yang belum selesai.",
    not_staged: "Masih ada barang yang belum ditaruh di lane.",
    validate_blocked: "Dokumen belum bisa diselesaikan. Laporkan ke supervisor.",
    expired_lot: "Ada lot kedaluwarsa. Laporkan ke supervisor.",
};

export const ASSORTMENT_TEXT = {
    denied: (outlet) => `Produk ini dilarang untuk ${outlet}.`,
    not_listed: (outlet) => `Produk belum terdaftar di assortment ${outlet}. Hubungi merchandising.`,
    missing_capability: (outlet, label) => `${outlet} belum punya kemampuan yang dibutuhkan: ${label}.`,
    dsd_only: () => "Produk ini dipasok langsung oleh pemasok (DSD), bukan lewat DC.",
    supplier_region: (outlet) => `Pemasok produk ini tidak diizinkan untuk wilayah ${outlet}.`,
};

/** Galat terstruktur untuk layar: ``code`` (kunci MESSAGES) + ``detail`` (untuk supervisor, tanpa traceback). */
export class ScanError extends Error {
    constructor(code, detail) {
        super(code);
        this.code = code;
        this.detail = detail || "";
    }
}

export function toScanError(error) {
    if (error instanceof ScanError) {
        return error;
    }
    if (error instanceof ConnectionLostError) {
        return new ScanError("offline");
    }
    if (error instanceof RPCError) {
        const name = error.exceptionName || (error.data && error.data.name) || "";
        if (name.includes("SessionExpired")) {
            return new ScanError("session");
        }
        const message = (error.data && error.data.message) || error.message || "";
        const match = CODE_RE.exec(message);
        if (match) {
            return new ScanError(match[1], message.replace(CODE_RE, "").replace(/^\s*—\s*/, ""));
        }
        if (name.includes("AccessError")) {
            return new ScanError("forbidden");
        }
        return new ScanError("server", message.slice(0, 300));
    }
    return new ScanError("server");
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];

/** "2027-01-12" -> "12 Jan 2027". */
export function formatDate(iso) {
    if (!iso) {
        return "";
    }
    const [year, month, day] = String(iso).slice(0, 10).split("-");
    const index = parseInt(month, 10) - 1;
    if (!year || !(index >= 0 && index < 12)) {
        return String(iso);
    }
    return `${parseInt(day, 10)} ${MONTHS[index]} ${year}`;
}

const NUMBER = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 3 });

export function formatQty(value) {
    return NUMBER.format(value || 0);
}

/** Produk/lot hasil ``efn_scan_resolve`` (tipe product, gs1, lot) -> {productId, lotName, lotId, expiry, qty}. */
export function scannedItem(result) {
    if (!result || !["product", "gs1", "lot"].includes(result.type) || !result.product) {
        return null;
    }
    return {
        productId: result.product.id,
        productName: result.product.name,
        tracking: result.product.tracking,
        lotId: (result.lot && result.lot.id) || false,
        lotName: result.lot_name || (result.lot && result.lot.name) || false,
        expiry: result.expiration_date || false,
        qty: result.quantity || false,
    };
}

/** Umpan balik suara (WebAudio buatan, tanpa file) + getar (bila didukung). Spesifikasi §1.1. */
export class Feedback {
    constructor() {
        this.sound = true;
        this.vibrate = true;
        this.audio = null;
    }

    _tone(frequency, durationMs, delayMs = 0) {
        if (!this.sound) {
            return;
        }
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) {
            return;
        }
        try {
            this.audio = this.audio || new AudioCtx();
            const oscillator = this.audio.createOscillator();
            const gain = this.audio.createGain();
            oscillator.frequency.value = frequency;
            gain.gain.value = 0.2;
            oscillator.connect(gain);
            gain.connect(this.audio.destination);
            const start = this.audio.currentTime + delayMs / 1000;
            oscillator.start(start);
            oscillator.stop(start + durationMs / 1000);
        } catch {
            // Audio diblokir browser: visual + teks tetap cukup.
        }
    }

    _buzz(pattern) {
        if (this.vibrate && typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
            try {
                navigator.vibrate(pattern);
            } catch {
                // Tidak didukung: abaikan.
            }
        }
    }

    ok() {
        this._tone(880, 120);
        this._buzz(80);
    }

    done() {
        this._tone(660, 120);
        this._tone(990, 120, 150);
        this._buzz([80, 80, 80]);
    }

    error() {
        this._tone(220, 400);
        this._buzz(400);
    }

    warn() {
        this._tone(330, 100);
        this._tone(330, 100, 180);
        this._buzz([150, 100, 150]);
    }
}
