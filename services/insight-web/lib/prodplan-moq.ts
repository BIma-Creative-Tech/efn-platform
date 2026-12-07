/**
 * MOQ, paket, saran repack, dan forecast pesanan toko untuk modul Produksi (docs/04 §30.18, ADR-051 A3). Murni (tanpa I/O).
 *
 * Aturan angka mengikuti server (`demand-forecast` §30.18.7): `qty_eff = ceil(qty / moq) * moq`; paket = `qty / moq`; bukan
 * bilangan bulat -> `not_moq_multiple` (ditampilkan, tidak memblokir). Hitung memakai milli-unit bilangan bulat agar tidak
 * terkena galat pecahan desimal (qty <= 3 desimal). Tampilan di sini hanya saran; server tetap sumber angka.
 */
import { addDays } from './dates';
import type { AttrSource, Dec, RepackAdvice, RepackVerdict, Temperature } from './prodplan-types';

export const MOQ_MIN = 1;
export const MOQ_MAX = 1000;
/** Maks kode per `GET /v1/moq-suggestions` (§30.18.7). */
export const MOQ_SUGGEST_MAX_CODES = 50;
/** Maks baris per `POST /v1/plans/{id}/demand-forecast` (§30.18.7). */
export const FORECAST_IMPORT_MAX_LINES = 500;
export const FORECAST_MAX_QTY = 1_000_000;
/** Jendela forecast: besok sampai H+7 (WIB). */
export const FORECAST_HORIZON_DAYS = 7;

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

// ---------------------------------------------------------------- hitung MOQ / paket

const milli = (n: number): number => Math.round(n * 1000);

/** MOQ sah: bilangan bulat 1..1000 (number atau string digit). null bila tidak sah. */
export function parseMoq(v: unknown): number | null {
  const n = typeof v === 'string' && /^[0-9]{1,4}$/.test(v.trim()) ? Number(v.trim()) : v;
  return typeof n === 'number' && Number.isSafeInteger(n) && n >= MOQ_MIN && n <= MOQ_MAX ? n : null;
}

/** Bulatkan ke atas ke kelipatan MOQ. MOQ kosong/tidak sah -> jumlah apa adanya. Hasil <= 3 desimal. */
export function roundUpToMoq(qty: number, moq: number | null | undefined): number {
  if (!Number.isFinite(qty) || qty <= 0) return qty;
  if (moq === null || moq === undefined || !Number.isSafeInteger(moq) || moq < 1) return qty;
  const step = moq * 1000;
  return (Math.ceil(milli(qty) / step) * step) / 1000;
}

/** Jumlah paket = qty / MOQ (maks 3 desimal); null bila tanpa MOQ. */
export function packageCount(qty: number, moq: number | null | undefined): number | null {
  if (moq === null || moq === undefined || !Number.isSafeInteger(moq) || moq < 1 || !Number.isFinite(qty)) return null;
  return Math.round((milli(qty) / (moq * 1000)) * 1000) / 1000;
}

/** qty kelipatan MOQ persis? Tanpa MOQ -> true (tidak ada yang dilanggar). */
export function isMoqMultiple(qty: number, moq: number | null | undefined): boolean {
  if (moq === null || moq === undefined || !Number.isSafeInteger(moq) || moq < 1) return true;
  return milli(qty) % (moq * 1000) === 0;
}

const nf = (max: number): Intl.NumberFormat => new Intl.NumberFormat('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: max });

/** "3 paket", "2,5 paket"; null -> "-". */
export function fmtPackages(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-';
  return `${nf(2).format(n)} paket`;
}

/** Jumlah (<= 3 desimal) format ID: "1.250", "0,5". */
export function fmtQty3(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return '-';
  return nf(3).format(n);
}

/** MOQ: angka format ID bila ada; kosong -> "Belum diatur". */
export const fmtMoq = (moq: number | null | undefined): string => (moq === null || moq === undefined ? 'Belum diatur' : `${nf(0).format(moq)}`);

// ---------------------------------------------------------------- label

export const ADVICE_LABEL: Readonly<Record<RepackVerdict, string>> = {
  whole: 'Pakai utuh',
  repack: 'Repack',
  unknown: 'Belum diketahui',
};

export const ADVICE_TONE: Readonly<Record<RepackVerdict, 'good' | 'warn' | 'neutral'>> = {
  whole: 'good',
  repack: 'warn',
  unknown: 'neutral',
};

/** Kode alasan saran repack (§30.18.6) -> kalimat Indonesia. */
export const ADVICE_REASON_LABEL: Readonly<Record<string, string>> = {
  override: 'Keputusan planner',
  bulk_pack: 'Kemasan curah (repack di gudang)',
  missing_data: 'Data pemakaian harian atau umur setelah dibuka belum lengkap',
  consumed_within_shelf_life: 'Habis terpakai sebelum umur setelah dibuka berakhir',
  exceeds_opened_shelf_life: 'Tidak habis sebelum umur setelah dibuka berakhir',
  pouch_too_small: 'Ukuran kantong terlalu kecil untuk dibuat',
};

export function adviceReason(code: string): string {
  return ADVICE_REASON_LABEL[code] ?? 'Alasan tidak dikenal';
}

/** Rincian saran tanpa vonis: "kantong 250 ML; Tidak habis sebelum umur setelah dibuka berakhir". Kosong bila tak ada. */
export function adviceDetail(a: RepackAdvice, uom: string): string {
  const parts: string[] = [];
  const pouch = toNumber(a.suggested_pouch_qty);
  if (pouch !== null && a.advice === 'repack') parts.push(`kantong ${nf(4).format(pouch)}${uom ? ` ${uom}` : ''}`);
  const codes = a.reasons && a.reasons.length > 0 ? a.reasons : a.reason.split(/[,;+\s]+/).filter(Boolean);
  for (const code of Array.from(new Set(codes))) parts.push(adviceReason(code));
  return parts.join('; ');
}

/** "Repack (kantong 250 ML; Tidak habis sebelum ...)". `advice` null -> "-". */
export function fmtAdvice(a: RepackAdvice | null, uom: string): string {
  if (!a) return '-';
  const d = adviceDetail(a, uom);
  return d === '' ? ADVICE_LABEL[a.advice] : `${ADVICE_LABEL[a.advice]} (${d})`;
}

/** Label sumber atribut (R-T06: sumber selalu tampil). */
export const ATTR_SOURCE_LABEL: Readonly<Record<AttrSource, string>> = {
  assumption: 'Asumsi',
  esb: 'ESB',
  manual: 'Manual',
  import: 'Impor',
  inferred: 'Perkiraan',
};

export const attrSourceLabel = (s: AttrSource | null | undefined): string => (s ? ATTR_SOURCE_LABEL[s] : '-');

export const TEMPERATURE_LABEL: Readonly<Record<Temperature, string>> = { chiller: 'Chiller', frozen: 'Beku', dry: 'Kering' };

export const MOQ_FLAG_LABEL: Readonly<Record<string, string>> = {
  no_assembly_bom: 'Tidak punya BOM Assembly',
  bom_cycle: 'Resep (BOM) memuat siklus',
  bom_too_deep: 'Resep (BOM) terlalu bertingkat',
  uom_mismatch: 'Satuan BOM berbeda dari master produk',
  no_pack_rules: 'Belum ada aturan kemasan untuk bahannya',
};

export const DEMAND_FLAG_LABEL: Readonly<Record<string, string>> = {
  not_moq_multiple: 'Bukan kelipatan MOQ',
};

export const SOURCE_FORECAST_LABEL = 'Forecast pesanan toko';

export const WEEKDAY_LABEL: Readonly<Record<number, string>> = { 1: 'Senin', 2: 'Selasa', 3: 'Rabu', 4: 'Kamis', 5: 'Jumat', 6: 'Sabtu', 7: 'Minggu' };

/** Keterangan dasar hitung forecast: "dasar 3 hari, 1 hari lonjakan dibuang"; null bila tak ada yang perlu dikatakan. */
export function spikeNote(basisDays: number, spikeDaysExcluded: number): string {
  const parts = [`dasar ${basisDays} hari`];
  if (spikeDaysExcluded > 0) parts.push(`${spikeDaysExcluded} hari lonjakan dibuang`);
  return parts.join(', ');
}

// ---------------------------------------------------------------- forecast pesanan toko (ClickHouse view, §30.18.5)

export interface ForecastRow {
  requester_branch_id: number;
  requester_name: string;
  supplier_branch_id: number;
  supplier_name: string;
  product_code: string;
  product_name: string;
  uom: string;
  /** YYYY-MM-DD */
  forecast_date: string;
  weekday: number;
  forecast_qty: number;
  basis_days: number;
  spike_days_excluded: number;
}

/** Baris mentah ClickHouse (angka bisa string/number) -> baris bertipe; null bila tidak sah (qty <= 0, kode kosong, tanggal salah). */
export function parseForecastRow(raw: unknown): ForecastRow | null {
  if (!isObj(raw)) return null;
  const n = (v: unknown): number => {
    const x = Number(v);
    return Number.isFinite(x) ? x : NaN;
  };
  const s = (v: unknown): string => (typeof v === 'string' ? v : '');
  const row: ForecastRow = {
    requester_branch_id: n(raw.requester_branch_id),
    requester_name: s(raw.requester_name),
    supplier_branch_id: n(raw.supplier_branch_id),
    supplier_name: s(raw.supplier_name),
    product_code: s(raw.product_code),
    product_name: s(raw.product_name),
    uom: s(raw.uom),
    forecast_date: s(raw.forecast_date),
    weekday: n(raw.weekday),
    forecast_qty: n(raw.forecast_qty),
    basis_days: n(raw.basis_days),
    spike_days_excluded: n(raw.spike_days_excluded),
  };
  if (!Number.isSafeInteger(row.requester_branch_id) || row.requester_branch_id < 1) return null;
  if (!Number.isSafeInteger(row.supplier_branch_id) || row.supplier_branch_id < 1) return null;
  if (row.product_code === '' || !/^\d{4}-\d{2}-\d{2}$/.test(row.forecast_date)) return null;
  if (!(row.forecast_qty > 0)) return null;
  if (!Number.isFinite(row.basis_days)) row.basis_days = 0;
  if (!Number.isFinite(row.spike_days_excluded)) row.spike_days_excluded = 0;
  return row;
}

export interface ForecastLineView {
  row: ForecastRow;
  moq: number | null;
  /** forecast_qty dibulatkan ke atas ke kelipatan MOQ (= forecast_qty bila tanpa MOQ). */
  qtyMoq: number;
  packages: number | null;
  /** qtyMoq > forecast_qty: MOQ menaikkan jumlah. */
  raisedByMoq: boolean;
}

export function forecastLineView(row: ForecastRow, moq: number | null): ForecastLineView {
  const qtyMoq = roundUpToMoq(row.forecast_qty, moq);
  return { row, moq, qtyMoq, packages: packageCount(qtyMoq, moq), raisedByMoq: milli(qtyMoq) > milli(row.forecast_qty) };
}

/** Tanggal forecast yang sah: besok sampai H+7 (WIB). `today` = tanggal WIB hari ini. */
export function forecastDates(today: string): string[] {
  return Array.from({ length: FORECAST_HORIZON_DAYS }, (_, i) => addDays(today, i + 1));
}

export interface ImportLine {
  product_code: string;
  qty: number;
  requester_branch_id: number;
  forecast_date: string;
}

export interface ImportBuild {
  lines: ImportLine[];
  /** Baris yang tidak dikirim, per alasan. */
  skipped: { duplicate: number; out_of_window: number; bad_qty: number; over_limit: number };
}

/**
 * Baris impor `POST /v1/plans/{id}/demand-forecast` (§30.18.7) dari baris forecast yang ditampilkan: tanggal ∈ [T, T+7],
 * qty > 0 <= 1e6 (<= 3 desimal), kunci (product_code, requester_branch_id, forecast_date) unik (duplikat, mis. satuan
 * berbeda, dilewati), maks 500 baris. `qty` = forecast_qty MENTAH: pembulatan MOQ dilakukan server.
 */
export function buildImportLines(rows: readonly ForecastRow[], today: string, max = FORECAST_IMPORT_MAX_LINES): ImportBuild {
  const skipped = { duplicate: 0, out_of_window: 0, bad_qty: 0, over_limit: 0 };
  const seen = new Set<string>();
  const lines: ImportLine[] = [];
  const last = addDays(today, FORECAST_HORIZON_DAYS);
  for (const r of rows) {
    if (r.forecast_date < today || r.forecast_date > last) {
      skipped.out_of_window += 1;
      continue;
    }
    const qty = Math.round(r.forecast_qty * 1000) / 1000;
    if (!(qty > 0) || qty > FORECAST_MAX_QTY) {
      skipped.bad_qty += 1;
      continue;
    }
    const key = `${r.product_code}|${r.requester_branch_id}|${r.forecast_date}`;
    if (seen.has(key)) {
      skipped.duplicate += 1;
      continue;
    }
    if (lines.length >= max) {
      skipped.over_limit += 1;
      continue;
    }
    seen.add(key);
    lines.push({ product_code: r.product_code, qty, requester_branch_id: r.requester_branch_id, forecast_date: r.forecast_date });
  }
  return { lines, skipped };
}

const CODE_RE = /^[A-Za-z0-9._/-]{1,40}$/;

export interface CodeList {
  /** Kode sah, unik, urutan masuk. */
  codes: string[];
  /** Potongan teks yang bukan kode sah (maks 5, untuk pesan). */
  invalid: string[];
  /** Kode sah melebihi batas 50 (hanya 50 pertama dipakai). */
  tooMany: boolean;
}

/** Daftar kode produk dari teks (dipisah koma, titik koma, spasi, atau baris baru). */
export function parseCodeList(text: string, max = MOQ_SUGGEST_MAX_CODES): CodeList {
  const seen = new Set<string>();
  const codes: string[] = [];
  const invalid: string[] = [];
  for (const part of text.split(/[\s,;]+/).filter(Boolean)) {
    if (!CODE_RE.test(part) || part.includes('..')) {
      if (invalid.length < 5) invalid.push(part.slice(0, 40));
      continue;
    }
    if (!seen.has(part)) {
      seen.add(part);
      codes.push(part);
    }
  }
  return { codes: codes.slice(0, max), invalid, tooMany: codes.length > max };
}

/** Label sumber MOQ (`order_moq.source`, §30.18.4). */
export const MOQ_SOURCE_LABEL: Readonly<Record<string, string>> = { manual: 'Manual', suggested: 'Saran sistem', import: 'Impor' };

/** Alasan baris ditolak saat impor forecast (§30.18.7) -> kalimat Indonesia. */
export const IMPORT_REJECT_LABEL: Readonly<Record<string, string>> = {
  bom_not_assembly: 'Tidak punya resep (BOM) Assembly',
  unknown_product: 'Produk tidak dikenal di ESB',
};

export interface ImportResult {
  products: number;
  lines: number;
  roundedLines: number;
  rejected: { code: string; reason: string }[];
}

/** Data sukses `POST /v1/plans/{id}/demand-forecast`: `{imported:{products, lines, rounded_lines}, rejected:[{product_code, reason}]}`. */
export function parseImportResult(data: unknown): ImportResult | null {
  if (!isObj(data) || !isObj(data.imported)) return null;
  const n = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
  const rejected = (Array.isArray(data.rejected) ? data.rejected : [])
    .filter(isObj)
    .map((r) => ({ code: typeof r.product_code === 'string' ? r.product_code : '', reason: typeof r.reason === 'string' ? r.reason : '' }))
    .filter((r) => r.code !== '')
    .slice(0, 200);
  return { products: n(data.imported.products), lines: n(data.imported.lines), roundedLines: n(data.imported.rounded_lines), rejected };
}

/** Saring baris menurut kata kunci produk (kode atau nama, tanpa peka huruf besar-kecil). Kosong = semua. */
export function filterForecastRows(rows: readonly ForecastRow[], q: string): ForecastRow[] {
  const t = q.trim().toLowerCase();
  if (t === '') return [...rows];
  return rows.filter((r) => r.product_code.toLowerCase().includes(t) || r.product_name.toLowerCase().includes(t));
}

function toNumber(v: Dec | undefined): number | null {
  if (v === null || v === undefined) return null;
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}
