/**
 * Halaman "Bahan & produksi CK" (/bahan, G71, docs/04 §35): logika murni (tanpa I/O), diuji tests/bahan*.test.ts.
 *
 * Data = empat mart harian hasil `efn_esb refresh-material` (view `efn_insight.v_esb_mat_daily`, `v_esb_mat_item`,
 * `v_esb_ck_product`, `v_esb_mat_issue`; kolom persis §35.3 tanpa `_version`). Algoritme (explosion BOM, normalisasi BATCH,
 * outlier, ABC/XYZ, ROP) dijalankan di job esb-extract; modul ini hanya memilih query menurut peran, memetakan baris, dan
 * menyusun tampilan (pivot harian, matriks ABC-XYZ, status, isu).
 *
 * L-288: kolom Rupiah (th_value, waste_value, value) HANYA diambil bila `canValue` (persona exec). Pilihan dilakukan di server
 * lewat `bahanQueryNames`: peran lain menjalankan query yang memang tidak memuat kolom itu (bukan menyembunyikannya di UI).
 */
import { addDays, eachDay } from './dates';
import { toCsv, type CsvColumn } from './csv';
import { fmtDayShort, WEEKDAYS } from './format';
import type { ColumnDef } from './table-defs';
import type { QueryName } from './queries';
import type { ChartSpec, ColorToken } from './chart-spec';
import { summarize } from './chart-spec';

export const PIVOT_DAYS = 28;
/** Ambang `prod_imbalance` (§35.3): out_ratio di luar [0,85; 1,15]. */
export const IMBALANCE_LOW = 0.85;
export const IMBALANCE_HIGH = 1.15;
/** Maks baris isu per jenis yang diminta ke tabel rinci (jumlah per jenis tetap dari query hitung). */
export const ISSUE_ROWS_MAX = 3000;

// ------------------------------------------------------------------ tab

export const BAHAN_TABS = ['harian', 'teoretis', 'abc', 'produksi', 'kualitas'] as const;
export type BahanTab = (typeof BAHAN_TABS)[number];

export const BAHAN_TAB_LABEL: Readonly<Record<BahanTab, string>> = {
  harian: 'Kebutuhan harian',
  teoretis: 'Teoretis vs kiriman',
  abc: 'ABC-XYZ & ROP',
  produksi: 'Produksi CK',
  kualitas: 'Kualitas data',
};

/** `?tab=` -> tab sah; selain itu (kosong, tidak dikenal, berulang) = `harian`. */
export function parseTab(v: string | string[] | undefined): BahanTab {
  const s = Array.isArray(v) ? v[0] : v;
  return (BAHAN_TABS as readonly string[]).includes(s ?? '') ? (s as BahanTab) : 'harian';
}

// ------------------------------------------------------------------ pemilihan query menurut peran (L-288)

export interface BahanQueryNames {
  branches: QueryName;
  daily: QueryName;
  /** Garis bulanan Rp teoretis; null untuk peran tanpa Rupiah. */
  monthly: QueryName | null;
  item: QueryName;
  ck: QueryName;
  issueCount: QueryName;
  issue: QueryName;
}

/** Nama query katalog per peran. `canValue` = persona exec; selain itu hanya query yang tidak memuat kolom Rupiah. */
export function bahanQueryNames(canValue: boolean): BahanQueryNames {
  return canValue
    ? {
        branches: 'mat_branches',
        daily: 'mat_daily_val',
        monthly: 'mat_monthly_val',
        item: 'mat_item_val',
        ck: 'mat_ck_product_val',
        issueCount: 'mat_issue_count',
        issue: 'mat_issue_val',
      }
    : {
        branches: 'mat_branches',
        daily: 'mat_daily',
        monthly: null,
        item: 'mat_item',
        ck: 'mat_ck_product',
        issueCount: 'mat_issue_count',
        issue: 'mat_issue',
      };
}

// ------------------------------------------------------------------ label

/** Urutan status rasio kiriman/teoretis (§35.2 langkah 6). */
export const STATUS_ORDER = ['none', 'uom_mismatch', 'outlier', 'much_lower', 'lower', 'ok', 'higher', 'much_higher'] as const;

export const MAT_STATUS_LABEL: Readonly<Record<string, string>> = {
  none: 'Tidak ada kiriman',
  uom_mismatch: 'Satuan beda',
  outlier: 'Outlier (dikeluarkan)',
  much_lower: 'Kiriman jauh di bawah teoretis',
  lower: 'Kiriman di bawah teoretis',
  ok: 'Wajar',
  higher: 'Kiriman di atas teoretis',
  much_higher: 'Kiriman jauh di atas teoretis',
};

const STATUS_COLOR: Readonly<Record<string, ColorToken>> = {
  none: 'muted',
  uom_mismatch: 'muted',
  outlier: 'warn',
  much_lower: 'bad',
  lower: 'warn',
  ok: 'good',
  higher: 'warn',
  much_higher: 'bad',
};

export const statusLabel = (s: string): string => MAT_STATUS_LABEL[s] ?? s;

/** Urutan jenis isu kualitas data (§35.3). */
export const ISSUE_ORDER = [
  'prod_outlier',
  'bom_excluded',
  'bom_scaled',
  'ratio_assumed',
  'prod_imbalance',
  'mat_outlier',
  'mat_much_lower',
  'mat_much_higher',
  'mat_uom_mismatch',
  'mat_no_delivery',
] as const;

export const MAT_ISSUE_LABEL: Readonly<Record<string, string>> = {
  prod_outlier: 'Outlier produksi',
  bom_excluded: 'Dikeluarkan dari explosion (tanpa BOM / rasio tak valid / isi batch tak diketahui)',
  bom_scaled: 'BOM dinormalisasi massa',
  ratio_assumed: 'Rasio batch diasumsikan 1',
  prod_imbalance: 'Produksi vs keluar tidak seimbang',
  mat_outlier: 'Kiriman outlier',
  mat_much_lower: 'Kiriman jauh di bawah teoretis',
  mat_much_higher: 'Kiriman jauh di atas teoretis',
  mat_uom_mismatch: 'Satuan kirim beda',
  mat_no_delivery: 'Tidak ada kiriman',
};

export const issueLabel = (k: string): string => MAT_ISSUE_LABEL[k] ?? k;

/** Nilai `lead_src` persis yang ditulis esb-extract (material.py `lead_time`): `po_median` | `default`. */
export const LEAD_SRC_LABEL: Readonly<Record<string, string>> = { default: 'Bawaan (tanpa data PO)', po_median: 'Median PO' };
export const leadSrcLabel = (s: string): string => LEAD_SRC_LABEL[s] ?? s;

/** Nilai `ratio_src` persis yang ditulis esb-extract (material.py `SRC_*`); diuji sama di tests/test_material.py. */
export const RATIO_SRC_LABEL: Readonly<Record<string, string>> = {
  bom_ratio: 'Rasio dari BOM',
  assumed_1: 'Rasio diasumsikan 1',
  batch_scaled_by_mass: 'Batch dinormalisasi massa',
  excluded_batch_unknown: 'Dikeluarkan (isi batch tak diketahui)',
  no_bom: 'Dikeluarkan (tanpa BOM)',
  bad_ratio: 'Dikeluarkan (rasio BOM tidak valid)',
};
export const ratioSrcLabel = (s: string): string => RATIO_SRC_LABEL[s] ?? s;

// ------------------------------------------------------------------ pemetaan baris

type Raw = Record<string, unknown>;

const toStr = (v: unknown): string => String(v ?? '');
const toNum = (v: unknown): number => {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? n : 0;
};
const toNumOrNull = (v: unknown): number | null => {
  if (v === null || v === undefined) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};
const toDateOrNull = (v: unknown): string | null => (v === null || v === undefined || v === '' ? null : String(v));

/** `<brand>:<branch_id>` -> nama cabang (dari `list_branches`); label cadangan bila tak dikenal. */
export function branchNameMap(rows: readonly Raw[]): Map<string, string> {
  const m = new Map<string, string>();
  for (const r of rows) {
    const name = toStr(r.branch_name);
    if (name !== '') m.set(`${toStr(r.brand)}:${toNum(r.branch_id)}`, name);
  }
  return m;
}

export const branchLabel = (names: ReadonlyMap<string, string>, brand: string, id: number): string =>
  names.get(`${brand}:${id}`) ?? `Cabang #${id}`;

export interface CkBranch {
  key: string;
  label: string;
}

/** Opsi filter cabang CK dari data (`mat_branches`), unik dan urut kunci. */
export function ckBranchOptions(rows: readonly Raw[], names: ReadonlyMap<string, string>): CkBranch[] {
  const seen = new Map<string, CkBranch>();
  for (const r of rows) {
    const brand = toStr(r.brand);
    const id = toNum(r.branch_id);
    const key = `${brand}:${id}`;
    if (!seen.has(key)) seen.set(key, { key, label: branchLabel(names, brand, id) });
  }
  return Array.from(seen.values()).sort((a, b) => a.key.localeCompare(b.key));
}

export interface MatDailyRow {
  brand: string;
  company_code: string;
  code: string;
  name: string;
  uom: string;
  day: string;
  qty: number;
  /** null untuk peran tanpa Rupiah (kolom tidak diambil). */
  value: number | null;
}

export function toDailyRow(r: Raw, canValue: boolean): MatDailyRow {
  return {
    brand: toStr(r.brand),
    company_code: toStr(r.company_code),
    code: toStr(r.material_code),
    name: toStr(r.name_text),
    uom: toStr(r.uom),
    day: toStr(r.day),
    qty: toNum(r.qty_sum),
    value: canValue ? toNum(r.value_sum) : null,
  };
}

export interface MatItem {
  brand: string;
  company_code: string;
  branch_id: number;
  period_start: string;
  period_end: string;
  code: string;
  name: string;
  uom: string;
  used_in_products: number;
  th_qty: number;
  th_value: number | null;
  avg_daily: number;
  cv_weekly: number | null;
  abc: string;
  xyz: string;
  delivered_qty: number;
  delivered_uom: string;
  ratio: number | null;
  implied_per_unit: number | null;
  status: string;
  waste_qty: number;
  waste_value: number | null;
  lead_days: number;
  lead_src: string;
  safety_stock: number;
  rop: number;
  stock_qty: number | null;
  stock_date: string | null;
  cover_days: number | null;
}

export function toItem(r: Raw, canValue: boolean): MatItem {
  return {
    brand: toStr(r.brand),
    company_code: toStr(r.company_code),
    branch_id: toNum(r.branch_id),
    period_start: toStr(r.period_start),
    period_end: toStr(r.period_end),
    code: toStr(r.material_code),
    name: toStr(r.material_name),
    uom: toStr(r.uom),
    used_in_products: toNum(r.used_in_products),
    th_qty: toNum(r.th_qty),
    th_value: canValue ? toNum(r.th_value) : null,
    avg_daily: toNum(r.avg_daily),
    cv_weekly: toNumOrNull(r.cv_weekly),
    abc: toStr(r.abc),
    xyz: toStr(r.xyz),
    delivered_qty: toNum(r.delivered_qty),
    delivered_uom: toStr(r.delivered_uom),
    ratio: toNumOrNull(r.ratio),
    implied_per_unit: toNumOrNull(r.implied_per_unit),
    status: toStr(r.status),
    waste_qty: toNum(r.waste_qty),
    waste_value: canValue ? toNum(r.waste_value) : null,
    lead_days: toNum(r.lead_days),
    lead_src: toStr(r.lead_src),
    safety_stock: toNum(r.safety_stock),
    rop: toNum(r.rop),
    stock_qty: toNumOrNull(r.stock_qty),
    stock_date: toDateOrNull(r.stock_date),
    cover_days: toNumOrNull(r.cover_days),
  };
}

export interface CkProduct {
  brand: string;
  company_code: string;
  branch_id: number;
  period_start: string;
  period_end: string;
  code: string;
  name: string;
  uom: string;
  ratio_src: string;
  produced: number;
  prod_days: number;
  avg_per_prod_day: number;
  cv_per_prod_day: number | null;
  delivered_out: number;
  outlets: number;
  internal_use: number;
  out_ratio: number | null;
  waste_qty: number;
  waste_value: number | null;
  /** Rata-rata qty per hari-minggu, Senin..Minggu (selalu 7 nilai). */
  dow: number[];
}

/** `dow_avg` -> tepat 7 angka (dipotong/diisi 0 bila panjang tak sesuai). */
export function parseDow(v: unknown): number[] {
  const a = Array.isArray(v) ? v.map(toNum) : [];
  return Array.from({ length: 7 }, (_, i) => a[i] ?? 0);
}

export function toCkProduct(r: Raw, canValue: boolean): CkProduct {
  return {
    brand: toStr(r.brand),
    company_code: toStr(r.company_code),
    branch_id: toNum(r.branch_id),
    period_start: toStr(r.period_start),
    period_end: toStr(r.period_end),
    code: toStr(r.product_code),
    name: toStr(r.product_name),
    uom: toStr(r.uom),
    ratio_src: toStr(r.ratio_src),
    produced: toNum(r.produced),
    prod_days: toNum(r.prod_days),
    avg_per_prod_day: toNum(r.avg_per_prod_day),
    cv_per_prod_day: toNumOrNull(r.cv_per_prod_day),
    delivered_out: toNum(r.delivered_out),
    outlets: toNum(r.outlets),
    internal_use: toNum(r.internal_use),
    out_ratio: toNumOrNull(r.out_ratio),
    waste_qty: toNum(r.waste_qty),
    waste_value: canValue ? toNum(r.waste_value) : null,
    dow: parseDow(r.dow_avg),
  };
}

export interface MatIssue {
  brand: string;
  company_code: string;
  branch_id: number;
  kind: string;
  code: string;
  name: string;
  day: string | null;
  qty: number | null;
  ref_qty: number | null;
  value: number | null;
}

export function toIssue(r: Raw, canValue: boolean): MatIssue {
  return {
    brand: toStr(r.brand),
    company_code: toStr(r.company_code),
    branch_id: toNum(r.branch_id),
    kind: toStr(r.kind),
    code: toStr(r.code),
    name: toStr(r.name),
    day: toDateOrNull(r.day),
    qty: toNumOrNull(r.qty),
    ref_qty: toNumOrNull(r.ref_qty),
    value: canValue ? toNumOrNull(r.value) : null,
  };
}

// ------------------------------------------------------------------ tab 1: pivot harian

export interface PivotRow {
  key: string;
  company_code: string;
  code: string;
  name: string;
  uom: string;
  /** Qty per hari, selaras `Pivot.days` (hari tanpa baris = 0). */
  cells: number[];
  total: number;
  /** Total nilai teoretis (Rp); null bila peran tanpa Rupiah. */
  value: number | null;
}

export interface Pivot {
  days: string[];
  rows: PivotRow[];
  canValue: boolean;
}

/**
 * Pivot bahan x `n` hari berakhir di hari terbaru yang ada di data (kalender menerus; hari tanpa baris = 0). Urut: nilai
 * menurun untuk exec, qty total menurun untuk lainnya; seri diurutkan menurut nama lalu kode. Baris di luar jendela diabaikan.
 */
export function pivotDaily(rows: readonly MatDailyRow[], canValue: boolean, n = PIVOT_DAYS): Pivot {
  if (rows.length === 0) return { days: [], rows: [], canValue };
  let maxDay = rows[0].day;
  for (const r of rows) if (r.day > maxDay) maxDay = r.day;
  const days = eachDay(addDays(maxDay, -(n - 1)), maxDay);
  const index = new Map(days.map((d, i) => [d, i]));
  const by = new Map<string, PivotRow>();
  for (const r of rows) {
    const i = index.get(r.day);
    if (i === undefined) continue;
    const key = `${r.brand}|${r.company_code}|${r.code}|${r.uom}`;
    let p = by.get(key);
    if (!p) {
      p = { key, company_code: r.company_code, code: r.code, name: r.name, uom: r.uom, cells: days.map(() => 0), total: 0, value: canValue ? 0 : null };
      by.set(key, p);
    }
    p.cells[i] += r.qty;
    p.total += r.qty;
    if (canValue && p.value !== null && r.value !== null) p.value += r.value;
  }
  const out = Array.from(by.values());
  out.sort((a, b) => {
    if (canValue) {
      const d = (b.value ?? 0) - (a.value ?? 0);
      if (d !== 0) return d;
    }
    return b.total - a.total || a.name.localeCompare(b.name) || a.code.localeCompare(b.code);
  });
  return { days, rows: out, canValue };
}

const dayKey = (i: number): string => `d${i}`;

/** Kolom tabel pivot: bahan, satuan, total (+ nilai untuk exec), lalu satu kolom per hari. */
export function pivotColumns(p: Pivot): ColumnDef[] {
  const cols: ColumnDef[] = [
    { key: 'name', header: 'Bahan', align: 'left' },
    { key: 'uom', header: 'Satuan', align: 'left', filterable: true },
    { key: 'total', header: `Total ${p.days.length} hari (qty)`, fmt: 'num', align: 'right' },
  ];
  if (p.canValue) cols.push({ key: 'value', header: 'Nilai teoretis total (Rp)', fmt: 'idr', align: 'right' });
  p.days.forEach((d, i) => cols.push({ key: dayKey(i), header: fmtDayShort(d), fmt: 'num', align: 'right' }));
  return cols;
}

export type CellRow = Record<string, string | number | boolean | null>;

export function pivotTableRows(p: Pivot): CellRow[] {
  return p.rows.map((r) => {
    const o: CellRow = { name: r.name === '' ? r.code : r.name, uom: r.uom, total: r.total };
    if (p.canValue) o.value = r.value;
    r.cells.forEach((v, i) => {
      o[dayKey(i)] = v;
    });
    return o;
  });
}

/** CSV pivot (kode, bahan, satuan, qty per hari berjudul tanggal ISO, total, + nilai untuk exec). */
export function pivotCsv(p: Pivot): string {
  const cols: CsvColumn[] = [
    { key: 'code', header: 'Kode bahan' },
    { key: 'name', header: 'Bahan' },
    { key: 'uom', header: 'Satuan' },
    ...p.days.map((d, i) => ({ key: dayKey(i), header: d })),
    { key: 'total', header: 'Total qty' },
  ];
  if (p.canValue) cols.push({ key: 'value', header: 'Nilai teoretis total (Rp)' });
  const rows = p.rows.map((r) => {
    const o: Record<string, string | number | null> = { code: r.code, name: r.name, uom: r.uom, total: r.total };
    if (p.canValue) o.value = r.value;
    r.cells.forEach((v, i) => {
      o[dayKey(i)] = v;
    });
    return o;
  });
  return toCsv(cols, rows);
}

/** Hari terbaru yang ada di data harian (null bila kosong). */
export function latestDay(rows: readonly { day: string }[]): string | null {
  let m: string | null = null;
  for (const r of rows) if (m === null || r.day > m) m = r.day;
  return m;
}

// ------------------------------------------------------------------ tab 2: teoretis vs kiriman

/** Status yang tidak ikut total rasio (§35.5): `outlier` dan `uom_mismatch`. */
export const RATIO_EXCLUDED: readonly string[] = ['outlier', 'uom_mismatch'];

export interface UomRatio {
  uom: string;
  items: number;
  th_qty: number;
  delivered_qty: number;
  /** delivered / th; null bila teoretis 0. */
  ratio: number | null;
}

/**
 * Rasio total kiriman/teoretis PER SATUAN (qty tidak dijumlah lintas satuan). Bahan berstatus `outlier`/`uom_mismatch` tidak
 * ikut; `none` ikut (kiriman 0 = informasi sah). Urut: teoretis terbesar dulu.
 */
export function ratioByUom(items: readonly MatItem[]): UomRatio[] {
  const by = new Map<string, UomRatio>();
  for (const i of items) {
    if (RATIO_EXCLUDED.includes(i.status)) continue;
    const a = by.get(i.uom) ?? { uom: i.uom, items: 0, th_qty: 0, delivered_qty: 0, ratio: null };
    a.items += 1;
    a.th_qty += i.th_qty;
    a.delivered_qty += i.delivered_qty;
    by.set(i.uom, a);
  }
  const out = Array.from(by.values()).map((a) => ({ ...a, ratio: a.th_qty > 0 ? a.delivered_qty / a.th_qty : null }));
  out.sort((a, b) => b.th_qty - a.th_qty || a.uom.localeCompare(b.uom));
  return out;
}

export interface StatusCount {
  status: string;
  label: string;
  count: number;
}

/** Jumlah bahan per status, urut `STATUS_ORDER` (status nol tetap tampil); status tak dikenal ditambahkan di akhir. */
export function statusCounts(items: readonly MatItem[]): StatusCount[] {
  const n = new Map<string, number>();
  for (const i of items) n.set(i.status, (n.get(i.status) ?? 0) + 1);
  const known: string[] = [...STATUS_ORDER];
  const extra = Array.from(n.keys()).filter((s) => !known.includes(s)).sort();
  return [...known, ...extra].map((s) => ({ status: s, label: statusLabel(s), count: n.get(s) ?? 0 }));
}

export function statusSpec(counts: readonly StatusCount[]): ChartSpec {
  const cats = counts.map((c) => c.label);
  const data = counts.map((c) => c.count);
  return {
    id: 'status',
    tabLabel: 'Jumlah bahan per status',
    kind: 'barH',
    fmt: 'int',
    categories: cats,
    series: [{ name: 'Jumlah bahan', data, color: 'c1', itemColors: counts.map((c) => STATUS_COLOR[c.status] ?? 'muted') }],
    summary: summarize('Jumlah bahan per status kiriman', cats, data, 'int', true),
  };
}

export interface MonthPoint {
  month: string;
  value: number;
}

export function toMonthPoints(rows: readonly Raw[]): MonthPoint[] {
  return rows.map((r) => ({ month: toStr(r.month_start), value: toNum(r.value_sum) })).sort((a, b) => a.month.localeCompare(b.month));
}

/** Garis bulanan Rp teoretis (exec). `fmtMonth` disuntikkan agar modul tetap murni. */
export function monthlySpec(points: readonly MonthPoint[], fmtMonth: (iso: string) => string): ChartSpec {
  const cats = points.map((p) => fmtMonth(p.month));
  const data = points.map((p) => p.value);
  return {
    id: 'monthly',
    tabLabel: 'Nilai teoretis per bulan',
    kind: 'line',
    fmt: 'idr',
    axisFmt: 'idr-short',
    categories: cats,
    series: [{ name: 'Nilai teoretis (Rp)', data, color: 'c1' }],
    summary: summarize('Nilai kebutuhan bahan teoretis per bulan', cats, data, 'idr-short', false),
  };
}

// ------------------------------------------------------------------ tab 3: ABC-XYZ & ROP

export const ABC_CLASSES = ['A', 'B', 'C'] as const;
export const XYZ_CLASSES = ['X', 'Y', 'Z'] as const;

export interface AbcXyzMatrix {
  /** cells[abc][xyz] = jumlah bahan. */
  cells: number[][];
  rowTotals: number[];
  colTotals: number[];
  total: number;
  /** Bahan dengan kelas di luar A/B/C x X/Y/Z (tidak ikut matriks). */
  other: number;
}

export function abcXyzMatrix(items: readonly MatItem[]): AbcXyzMatrix {
  const cells = ABC_CLASSES.map(() => XYZ_CLASSES.map(() => 0));
  let other = 0;
  for (const i of items) {
    const a = (ABC_CLASSES as readonly string[]).indexOf(i.abc);
    const x = (XYZ_CLASSES as readonly string[]).indexOf(i.xyz);
    if (a < 0 || x < 0) other += 1;
    else cells[a][x] += 1;
  }
  const rowTotals = cells.map((r) => r.reduce((s, v) => s + v, 0));
  const colTotals = XYZ_CLASSES.map((_, x) => cells.reduce((s, r) => s + r[x], 0));
  return { cells, rowTotals, colTotals, total: rowTotals.reduce((s, v) => s + v, 0), other };
}

export type RopState = 'below' | 'ok' | 'unknown';

export const ROP_LABEL: Readonly<Record<RopState, string>> = {
  below: 'Di bawah ROP',
  ok: 'Stok cukup',
  unknown: 'Stok tidak diketahui',
};

/** Stok < ROP = perlu pesan; stok tidak diketahui (tidak ada snapshot) dinyatakan eksplisit, bukan dianggap cukup. */
export function ropState(i: { stock_qty: number | null; rop: number }): RopState {
  if (i.stock_qty === null) return 'unknown';
  return i.stock_qty < i.rop ? 'below' : 'ok';
}

export const countBelowRop = (items: readonly MatItem[]): number => items.filter((i) => ropState(i) === 'below').length;

// ------------------------------------------------------------------ tab 4: produksi CK

/** `out_ratio` di luar [0,85; 1,15] = tidak seimbang (§35.3 prod_imbalance); null = tidak dapat dinilai. */
export function balanceLabel(outRatio: number | null): string {
  if (outRatio === null) return '-';
  return outRatio < IMBALANCE_LOW || outRatio > IMBALANCE_HIGH ? 'Tidak seimbang' : 'Seimbang';
}

export const DOW_LABELS: readonly string[] = WEEKDAYS;

export const dowKey = (i: number): string => `dow${i}`;

// ------------------------------------------------------------------ tab 5: kualitas data

export interface IssueCount {
  kind: string;
  label: string;
  count: number;
}

/** Jumlah isu per jenis (urut `ISSUE_ORDER`, jenis tak dikenal di akhir); jenis tanpa isu tidak ditampilkan. */
export function issueCounts(rows: readonly Raw[]): IssueCount[] {
  const n = new Map<string, number>();
  for (const r of rows) n.set(toStr(r.kind), (n.get(toStr(r.kind)) ?? 0) + toNum(r.issues));
  const known: string[] = [...ISSUE_ORDER];
  const extra = Array.from(n.keys()).filter((k) => !known.includes(k)).sort();
  return [...known, ...extra].filter((k) => (n.get(k) ?? 0) > 0).map((k) => ({ kind: k, label: issueLabel(k), count: n.get(k) ?? 0 }));
}

// ------------------------------------------------------------------ rentang data

/** Rentang jendela statistik (period_start terkecil .. period_end terbesar) dari baris mart; null bila kosong. */
export function statWindow(rows: readonly { period_start: string; period_end: string }[]): { from: string; to: string } | null {
  if (rows.length === 0) return null;
  let from = rows[0].period_start;
  let to = rows[0].period_end;
  for (const r of rows) {
    if (r.period_start < from) from = r.period_start;
    if (r.period_end > to) to = r.period_end;
  }
  return { from, to };
}
