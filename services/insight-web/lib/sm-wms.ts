/**
 * Turunan murni untuk halaman Gudang (/warehouse; docs/04 §28.17.2, ADR-052 §3.2). Tanpa I/O agar bisa diuji.
 * Ambang "penuh" = utilisasi > 95% (kontrak WH-5); sama dengan literal 0.95 di katalog query (sm_wh_bin_zones, sm_wh_full_bins).
 */
import { cleanText, toNum, toNumOrNull, type Raw } from './sm-parse';

export const FULL_BIN_RATIO = 0.95;

/** Nama zona untuk tampilan; zona 0 / nama kosong = lokasi di luar zona (Input, Output, lane staging). */
export function zoneLabel(id: unknown, name: unknown): string {
  const n = cleanText(name, 60);
  if (n !== '') return n;
  return toNum(id) > 0 ? `Zona #${toNum(id)}` : 'Di luar zona';
}

export interface WaveStats {
  /** Wave yang bisa dinilai (ada zona dengan jadwal dan selesai). */
  judged: number;
  onTime: number;
  /** Persen 0-100; null bila belum ada wave yang bisa dinilai. */
  pct: number | null;
}

/**
 * Tepat waktu per wave dari baris `sm_wh_waves` (satu baris per wave): wave dinilai bila SEMUA zonanya sudah dinilai
 * (selesai + punya jadwal), atau sudah pasti telat (ada zona telat). Telat bila ada zona telat. Wave yang masih punya zona
 * terbuka (belum selesai) tanpa zona telat tidak masuk penyebut, supaya tidak dihitung "tepat waktu" sebelum selesai (QA G64).
 */
export function waveOnTime(rows: readonly Raw[]): WaveStats {
  let judged = 0;
  let onTime = 0;
  for (const r of rows) {
    const late = toNum(r.late_n);
    if (toNum(r.judged_n) <= 0 || (late === 0 && toNum(r.judged_n) < toNum(r.zones_n))) continue;
    judged += 1;
    if (toNum(r.late_n) === 0) onTime += 1;
  }
  return { judged, onTime, pct: judged > 0 ? (onTime / judged) * 100 : null };
}

/** Menit -> "45 menit" / "2 jam 5 menit" / "1 hari 3 jam". */
export function fmtLeadMin(min: number): string {
  if (!Number.isFinite(min) || min < 0) return '-';
  const m = Math.round(min);
  if (m < 60) return `${m} menit`;
  const h = Math.floor(m / 60);
  if (h < 24) return m % 60 === 0 ? `${h} jam` : `${h} jam ${m % 60} menit`;
  const d = Math.floor(h / 24);
  return h % 24 === 0 ? `${d} hari` : `${d} hari ${h % 24} jam`;
}

export interface BinZoneRow {
  zoneId: number;
  zone: string;
  bins: number;
  empty: number;
  full: number;
  measured: number;
  /** Rata-rata utilisasi 0-100 (null = tidak ada rak ber-kapasitas). */
  avgPct: number | null;
  missingBins: number;
}

export function parseBinZones(rows: readonly Raw[]): BinZoneRow[] {
  return rows.map((r) => {
    const avg = toNumOrNull(r.util_avg);
    return {
      zoneId: toNum(r.zone_location_id),
      zone: zoneLabel(r.zone_location_id, r.zone_label),
      bins: toNum(r.bins_n),
      empty: toNum(r.empty_n),
      full: toNum(r.full_n),
      measured: toNum(r.measured_n),
      avgPct: avg === null ? null : avg * 100,
      missingBins: toNum(r.missing_bins),
    };
  });
}

export interface BinTotals {
  bins: number;
  empty: number;
  full: number;
  missingBins: number;
  /** Rata-rata tertimbang jumlah rak terukur (0-100); null bila tidak ada. */
  avgPct: number | null;
}

export function binTotals(zones: readonly BinZoneRow[]): BinTotals {
  let bins = 0;
  let empty = 0;
  let full = 0;
  let missing = 0;
  let wSum = 0;
  let wN = 0;
  for (const z of zones) {
    bins += z.bins;
    empty += z.empty;
    full += z.full;
    missing += z.missingBins;
    if (z.avgPct !== null && z.measured > 0) {
      wSum += z.avgPct * z.measured;
      wN += z.measured;
    }
  }
  return { bins, empty, full, missingBins: missing, avgPct: wN > 0 ? wSum / wN : null };
}
