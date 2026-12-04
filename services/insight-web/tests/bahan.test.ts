/**
 * Logika murni, katalog query, dan view-model halaman /bahan (G71, docs/04 §35). Data sintetis: nama generik, tanpa
 * produk/supplier klien.
 */
import { describe, expect, it } from 'vitest';
import { PARAM_TYPES, QUERIES } from '@/lib/queries';
import {
  abcXyzMatrix,
  balanceLabel,
  bahanQueryNames,
  BAHAN_TABS,
  branchLabel,
  branchNameMap,
  ckBranchOptions,
  countBelowRop,
  IMBALANCE_HIGH,
  IMBALANCE_LOW,
  ISSUE_ORDER,
  issueCounts,
  issueLabel,
  latestDay,
  LEAD_SRC_LABEL,
  leadSrcLabel,
  MAT_ISSUE_LABEL,
  MAT_STATUS_LABEL,
  monthlySpec,
  parseDow,
  parseTab,
  pivotColumns,
  pivotCsv,
  pivotDaily,
  pivotTableRows,
  PIVOT_DAYS,
  ratioByUom,
  RATIO_SRC_LABEL,
  ratioSrcLabel,
  ropState,
  statWindow,
  statusCounts,
  statusLabel,
  statusSpec,
  STATUS_ORDER,
  toCkProduct,
  toDailyRow,
  toIssue,
  toItem,
  toMonthPoints,
  type MatDailyRow,
  type MatItem,
} from '@/lib/bahan';
import { fmtMonth } from '@/lib/format';

// ------------------------------------------------------------------ katalog query

const MAT_NAMES = Object.keys(QUERIES).filter((n) => n.startsWith('mat_')) as (keyof typeof QUERIES)[];
const RUPIAH = /th_value|waste_value|value_sum|\bvalue\b/i;

describe('katalog query /bahan: L-288 (Rupiah hanya di query exec)', () => {
  it('query peran non-exec tidak mengandung kolom Rupiah dan tidak memakai SELECT *', () => {
    const n = bahanQueryNames(false);
    const used = [n.branches, n.daily, n.item, n.ck, n.issueCount, n.issue] as const;
    expect(n.monthly).toBeNull();
    for (const name of used) {
      const sql = QUERIES[name].sql;
      expect(sql, name).not.toMatch(RUPIAH);
      expect(sql, name).not.toMatch(/SELECT\s+\*/i);
      expect(name.endsWith('_val'), name).toBe(false);
    }
  });

  it('query exec memuat kolom Rupiah yang dikontrakkan (§35.5)', () => {
    const n = bahanQueryNames(true);
    expect(n.monthly).toBe('mat_monthly_val');
    expect(QUERIES[n.daily].sql).toContain('sum(th_value) AS value_sum');
    expect(QUERIES[n.monthly as 'mat_monthly_val'].sql).toContain('sum(th_value)');
    expect(QUERIES[n.item].sql).toContain('th_value, waste_value');
    expect(QUERIES[n.ck].sql).toContain('waste_value');
    expect(QUERIES[n.issue].sql).toMatch(/,\s*value\s*\nFROM/);
  });

  it('setiap query mat_* yang memuat Rupiah berakhiran _val (tidak ada query Rupiah "nyasar")', () => {
    expect(MAT_NAMES.length).toBeGreaterThanOrEqual(10);
    for (const name of MAT_NAMES) {
      if (RUPIAH.test(QUERIES[name].sql)) expect(name.endsWith('_val'), name).toBe(true);
    }
    // Pasangan: setiap _val punya padanan non-Rupiah kecuali garis bulanan (hanya exec).
    for (const name of MAT_NAMES.filter((x) => x.endsWith('_val') && x !== 'mat_monthly_val')) {
      expect(MAT_NAMES, name).toContain(name.replace(/_val$/, ''));
    }
  });

  it('semua nama yang dipilih ada di katalog, dan kedua peran memakai query hitung isu yang sama', () => {
    for (const canValue of [false, true]) {
      const n = bahanQueryNames(canValue);
      for (const name of Object.values(n)) if (name !== null) expect(Object.keys(QUERIES)).toContain(name);
    }
    expect(bahanQueryNames(false).issueCount).toBe(bahanQueryNames(true).issueCount);
    expect(bahanQueryNames(false).branches).toBe(bahanQueryNames(true).branches);
  });

  it.each(MAT_NAMES)('%s: terparameter (hanya pt/branch), view wrapper efn_insight, filter PT, tanpa _version/supplier', (name) => {
    const def = QUERIES[name];
    const found = new Map<string, string>();
    for (const m of def.sql.matchAll(/\{(\w+):([A-Za-z0-9()]+)\}/g)) found.set(m[1], m[2]);
    expect(Array.from(found.keys()).every((p) => p === 'pt' || p === 'branch')).toBe(true);
    expect(Array.from(found.keys()).sort()).toEqual([...def.params].sort());
    for (const [p, t] of found) expect(PARAM_TYPES[p as keyof typeof PARAM_TYPES]).toBe(t);
    expect(def.sql).toContain('has({pt:Array(String)}, company_code)');
    expect(def.sql).not.toContain('${');
    expect(def.sql).not.toMatch(/_version|supplier/i);
    const tables = Array.from(def.sql.matchAll(/FROM\s+([\w.]+)/g)).map((m) => m[1]);
    expect(tables.length).toBeGreaterThan(0);
    for (const t of tables) expect(t).toMatch(/^efn_insight\.v_esb_(mat_daily|mat_item|ck_product|mat_issue)$/);
    if (/GROUP BY|DISTINCT/.test(def.sql)) expect(def.sql).toMatch(/LIMIT \d+\s*$/);
    expect(def.sql).toMatch(/LIMIT \d+\s*$/);
  });

  it('kolom sesuai kontrak §35.3 (urutan view, tanpa _version)', () => {
    expect(QUERIES.mat_item.sql).toContain(
      'brand, company_code, branch_id, period_start, period_end, material_code, material_name, uom, used_in_products, th_qty, avg_daily, cv_weekly, abc, xyz, delivered_qty, delivered_uom, ratio, implied_per_unit, status, waste_qty, lead_days, lead_src, safety_stock, rop, stock_qty, stock_date, cover_days',
    );
    expect(QUERIES.mat_ck_product.sql).toContain(
      'brand, company_code, branch_id, period_start, period_end, product_code, product_name, uom, ratio_src, produced, prod_days, avg_per_prod_day, cv_per_prod_day, delivered_out, outlets, internal_use, out_ratio, waste_qty, dow_avg',
    );
    expect(QUERIES.mat_issue.sql).toContain('brand, company_code, branch_id, kind, code, name, day, qty, ref_qty');
    expect(QUERIES.mat_daily.sql).toContain('FROM efn_insight.v_esb_mat_daily');
    expect(QUERIES.mat_item.sql).toContain('FROM efn_insight.v_esb_mat_item');
    expect(QUERIES.mat_ck_product.sql).toContain('FROM efn_insight.v_esb_ck_product');
    expect(QUERIES.mat_issue.sql).toContain('FROM efn_insight.v_esb_mat_issue');
  });

  it('pivot harian: jendela 28 hari dari hari terbaru di data, mengikuti filter PT dan cabang', () => {
    for (const name of ['mat_daily', 'mat_daily_val'] as const) {
      const sql = QUERIES[name].sql;
      expect(sql).toContain('(SELECT max(day) FROM efn_insight.v_esb_mat_daily WHERE has({pt:Array(String)}, company_code)');
      expect(sql).toContain(') - 28');
      expect(sql).toContain('has({branch:Array(String)}');
    }
    expect(PIVOT_DAYS).toBe(28);
  });

  it('opsi cabang CK tidak disaring cabang (daftar tidak menyempit)', () => {
    expect(QUERIES.mat_branches.params).toEqual(['pt']);
  });
});

// ------------------------------------------------------------------ akses data: pemetaan baris menurut peran

describe('pemetaan baris: kolom Rupiah dibuang untuk non-exec', () => {
  it('toDailyRow / toItem / toCkProduct / toIssue mengabaikan nilai Rupiah bila canValue=false', () => {
    expect(toDailyRow({ day: '2026-11-01', qty_sum: 5, value_sum: 99 }, false).value).toBeNull();
    expect(toDailyRow({ day: '2026-11-01', qty_sum: 5, value_sum: 99 }, true).value).toBe(99);
    expect(toItem({ th_value: 10, waste_value: 3 }, false)).toMatchObject({ th_value: null, waste_value: null });
    expect(toItem({ th_value: 10, waste_value: 3 }, true)).toMatchObject({ th_value: 10, waste_value: 3 });
    expect(toCkProduct({ waste_value: 4 }, false).waste_value).toBeNull();
    expect(toCkProduct({ waste_value: 4 }, true).waste_value).toBe(4);
    expect(toIssue({ kind: 'prod_outlier', value: 7 }, false).value).toBeNull();
    expect(toIssue({ kind: 'prod_outlier', value: 7 }, true).value).toBe(7);
  });

  it('nilai null/NaN dari ClickHouse tidak menjadi NaN', () => {
    const i = toItem({ cv_weekly: null, ratio: null, stock_qty: null, stock_date: null, cover_days: null, th_qty: 'x' }, true);
    expect(i.cv_weekly).toBeNull();
    expect(i.ratio).toBeNull();
    expect(i.stock_qty).toBeNull();
    expect(i.stock_date).toBeNull();
    expect(i.th_qty).toBe(0);
  });
});

// ------------------------------------------------------------------ tab

describe('parseTab', () => {
  it('tab sah diterima; selain itu harian', () => {
    for (const t of BAHAN_TABS) expect(parseTab(t)).toBe(t);
    expect(parseTab(undefined)).toBe('harian');
    expect(parseTab('')).toBe('harian');
    expect(parseTab('lain')).toBe('harian');
    expect(parseTab(['abc', 'produksi'])).toBe('abc');
    expect(parseTab(['x', 'abc'])).toBe('harian');
    expect(parseTab('__proto__')).toBe('harian');
  });
});

// ------------------------------------------------------------------ pivot harian

const row = (code: string, day: string, qty: number, value: number | null = null, uom = 'GR', name = `Bahan ${code}`): MatDailyRow => ({
  brand: 'aa',
  company_code: 'AA',
  code,
  name,
  uom,
  day,
  qty,
  value,
});

describe('pivotDaily', () => {
  it('28 hari menerus berakhir di hari terbaru; hari kosong = 0; total = jumlah sel', () => {
    const p = pivotDaily([row('X1', '2026-11-30', 5), row('X1', '2026-11-28', 2), row('X1', '2026-11-03', 1)], false);
    expect(p.days).toHaveLength(28);
    expect(p.days[27]).toBe('2026-11-30');
    expect(p.days[0]).toBe('2026-11-03');
    const r = p.rows[0];
    expect(r.cells).toHaveLength(28);
    expect(r.cells[27]).toBe(5);
    expect(r.cells[25]).toBe(2);
    expect(r.cells[0]).toBe(1);
    expect(r.cells[26]).toBe(0);
    expect(r.total).toBe(8);
  });

  it('baris sebelum jendela diabaikan', () => {
    const p = pivotDaily([row('X1', '2026-11-30', 5), row('X1', '2026-11-02', 100)], false);
    expect(p.days[0]).toBe('2026-11-03');
    expect(p.rows[0].total).toBe(5);
  });

  it('jendela melewati batas bulan dan tahun', () => {
    const p = pivotDaily([row('X1', '2027-01-05', 1)], false);
    expect(p.days[0]).toBe('2026-12-09');
    expect(p.days[27]).toBe('2027-01-05');
  });

  it('hari berulang pada bahan yang sama dijumlah; satuan berbeda = baris berbeda', () => {
    const p = pivotDaily([row('X1', '2026-11-30', 5), row('X1', '2026-11-30', 3), row('X1', '2026-11-30', 7, null, 'ML')], false);
    expect(p.rows).toHaveLength(2);
    expect(p.rows.find((r) => r.uom === 'GR')?.total).toBe(8);
    expect(p.rows.find((r) => r.uom === 'ML')?.total).toBe(7);
  });

  it('exec: urut nilai menurun; non-exec: urut qty menurun dan nilai null', () => {
    const rows = [row('A', '2026-11-30', 100, 10), row('B', '2026-11-30', 1, 500), row('C', '2026-11-30', 50, 20)];
    const exec = pivotDaily(rows, true);
    expect(exec.rows.map((r) => r.code)).toEqual(['B', 'C', 'A']);
    expect(exec.rows[0].value).toBe(500);
    const pp = pivotDaily(rows.map((r) => ({ ...r, value: null })), false);
    expect(pp.rows.map((r) => r.code)).toEqual(['A', 'C', 'B']);
    expect(pp.rows.every((r) => r.value === null)).toBe(true);
  });

  it('non-exec mengabaikan nilai walau baris membawanya', () => {
    const pp = pivotDaily([row('A', '2026-11-30', 1, 999)], false);
    expect(pp.rows[0].value).toBeNull();
  });

  it('seri nilai/qty diurutkan stabil menurut nama', () => {
    const p = pivotDaily([row('B', '2026-11-30', 1, null, 'GR', 'Bahan Z'), row('A', '2026-11-30', 1, null, 'GR', 'Bahan M')], false);
    expect(p.rows.map((r) => r.name)).toEqual(['Bahan M', 'Bahan Z']);
  });

  it('kosong -> tanpa hari dan tanpa baris', () => {
    expect(pivotDaily([], true)).toEqual({ days: [], rows: [], canValue: true });
    expect(latestDay([])).toBeNull();
    expect(latestDay([{ day: '2026-11-01' }, { day: '2026-11-09' }, { day: '2026-11-05' }])).toBe('2026-11-09');
  });
});

describe('tabel dan CSV pivot', () => {
  const rows = [row('A', '2026-11-30', 4, 40), row('A', '2026-11-29', 2, 20), row('=B', '2026-11-30', 1, 5, 'GR', '=cmd')];

  it('kolom: bahan, satuan, total, (nilai), lalu satu per hari; header hari "d Bln"', () => {
    const pp = pivotColumns(pivotDaily(rows, false));
    expect(pp.map((c) => c.key).slice(0, 3)).toEqual(['name', 'uom', 'total']);
    expect(pp).toHaveLength(3 + 28);
    expect(pp.some((c) => c.key === 'value')).toBe(false);
    expect(pp[pp.length - 1].header).toBe('30 Nov');
    const ex = pivotColumns(pivotDaily(rows, true));
    expect(ex).toHaveLength(3 + 1 + 28);
    expect(ex.find((c) => c.key === 'value')?.fmt).toBe('idr');
  });

  it('baris tabel: kunci kolom hari selaras kolom; non-exec tanpa kunci value', () => {
    const p = pivotDaily(rows, false);
    const t = pivotTableRows(p)[0];
    expect(Object.keys(t)).not.toContain('value');
    expect(t.d27).toBeTypeOf('number');
    for (const c of pivotColumns(p)) expect(Object.keys(t)).toContain(c.key);
    expect(Object.keys(pivotTableRows(pivotDaily(rows, true))[0])).toContain('value');
  });

  it('CSV non-exec tanpa kolom nilai; CSV exec memuatnya; BOM, CRLF, header tanggal ISO', () => {
    const csv = pivotCsv(pivotDaily(rows, false));
    expect(csv.startsWith('﻿Kode bahan,Bahan,Satuan,')).toBe(true);
    expect(csv).toContain('2026-11-30');
    expect(csv).toContain('Total qty');
    expect(csv).not.toMatch(/Nilai|Rp/);
    expect(csv.split('\r\n').length).toBe(1 + 2 + 1); // header + 2 baris + akhir kosong
    const ex = pivotCsv(pivotDaily(rows, true));
    expect(ex).toContain('Nilai teoretis total (Rp)');
  });

  it('CSV: sel berawalan "=" diberi apostrof (formula injection)', () => {
    const csv = pivotCsv(pivotDaily(rows, false));
    expect(csv).toContain("'=B,'=cmd,");
    expect(csv).not.toMatch(/(^|,)=cmd/m);
  });
});

// ------------------------------------------------------------------ label

describe('label status dan isu (Bahasa Indonesia)', () => {
  it('status persis sesuai spesifikasi', () => {
    expect(MAT_STATUS_LABEL).toEqual({
      none: 'Tidak ada kiriman',
      uom_mismatch: 'Satuan beda',
      outlier: 'Outlier (dikeluarkan)',
      much_lower: 'Kiriman jauh di bawah teoretis',
      lower: 'Kiriman di bawah teoretis',
      ok: 'Wajar',
      higher: 'Kiriman di atas teoretis',
      much_higher: 'Kiriman jauh di atas teoretis',
    });
    for (const s of STATUS_ORDER) expect(statusLabel(s)).toBe(MAT_STATUS_LABEL[s]);
    expect(statusLabel('baru')).toBe('baru');
  });

  it('isu persis sesuai spesifikasi (§35.3 kind)', () => {
    expect(MAT_ISSUE_LABEL).toEqual({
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
    });
    expect([...ISSUE_ORDER].sort()).toEqual(Object.keys(MAT_ISSUE_LABEL).sort());
    expect(issueLabel('x_baru')).toBe('x_baru');
  });

  it('ratio_src dan lead_src = nilai persis yang ditulis esb-extract (material.py SRC_* / lead_time)', () => {
    expect(Object.keys(RATIO_SRC_LABEL).sort()).toEqual(
      ['assumed_1', 'bad_ratio', 'batch_scaled_by_mass', 'bom_ratio', 'excluded_batch_unknown', 'no_bom'].sort(),
    );
    expect(Object.keys(LEAD_SRC_LABEL).sort()).toEqual(['default', 'po_median']);
    // Tidak ada nilai yang jatuh ke teks mentah.
    for (const k of Object.keys(RATIO_SRC_LABEL)) expect(ratioSrcLabel(k)).not.toBe(k);
    for (const k of Object.keys(LEAD_SRC_LABEL)) expect(leadSrcLabel(k)).not.toBe(k);
    expect(leadSrcLabel('po_median')).toBe('Median PO');
    expect(ratioSrcLabel('batch_scaled_by_mass')).toBe('Batch dinormalisasi massa');
    expect(ratioSrcLabel('nilai_baru')).toBe('nilai_baru');
  });
});

// ------------------------------------------------------------------ teoretis vs kiriman

const item = (over: Partial<MatItem> = {}): MatItem => ({
  brand: 'aa',
  company_code: 'AA',
  branch_id: 1,
  period_start: '2026-09-07',
  period_end: '2026-11-29',
  code: 'M1',
  name: 'Bahan M1',
  uom: 'GR',
  used_in_products: 1,
  th_qty: 100,
  th_value: null,
  avg_daily: 1,
  cv_weekly: 0.2,
  abc: 'A',
  xyz: 'X',
  delivered_qty: 100,
  delivered_uom: 'GR',
  ratio: 1,
  implied_per_unit: null,
  status: 'ok',
  waste_qty: 0,
  waste_value: null,
  lead_days: 3,
  lead_src: 'default',
  safety_stock: 2,
  rop: 10,
  stock_qty: 50,
  stock_date: '2026-11-29',
  cover_days: 50,
  ...over,
});

describe('ratioByUom', () => {
  it('rasio total per satuan tanpa outlier dan satuan beda; status none ikut', () => {
    const items = [
      item({ code: 'a', th_qty: 100, delivered_qty: 90, status: 'ok' }),
      item({ code: 'b', th_qty: 100, delivered_qty: 0, status: 'none' }),
      item({ code: 'c', th_qty: 1000, delivered_qty: 99999, status: 'outlier' }),
      item({ code: 'd', th_qty: 1000, delivered_qty: 0, status: 'uom_mismatch' }),
      item({ code: 'e', uom: 'ML', th_qty: 50, delivered_qty: 60, delivered_uom: 'ML', status: 'higher' }),
    ];
    const r = ratioByUom(items);
    expect(r.map((u) => u.uom)).toEqual(['GR', 'ML']);
    expect(r[0]).toMatchObject({ uom: 'GR', items: 2, th_qty: 200, delivered_qty: 90 });
    expect(r[0].ratio).toBeCloseTo(0.45);
    expect(r[1].ratio).toBeCloseTo(1.2);
  });

  it('teoretis nol -> rasio null; kosong -> kosong', () => {
    expect(ratioByUom([item({ th_qty: 0, delivered_qty: 5, status: 'higher' })])[0].ratio).toBeNull();
    expect(ratioByUom([])).toEqual([]);
  });
});

describe('statusCounts / statusSpec', () => {
  it('urut STATUS_ORDER, status nol tetap tampil, status asing di akhir', () => {
    const c = statusCounts([item({ status: 'ok' }), item({ status: 'ok' }), item({ status: 'none' }), item({ status: 'baru' })]);
    expect(c.map((x) => x.status)).toEqual([...STATUS_ORDER, 'baru']);
    expect(c.find((x) => x.status === 'ok')?.count).toBe(2);
    expect(c.find((x) => x.status === 'much_higher')?.count).toBe(0);
    expect(c.find((x) => x.status === 'none')?.label).toBe('Tidak ada kiriman');
  });

  it('spec chart: kategori = label Indonesia, warna per butir selaras, ringkasan berisi total', () => {
    const c = statusCounts([item({ status: 'ok' }), item({ status: 'lower' })]);
    const s = statusSpec(c);
    expect(s.kind).toBe('barH');
    expect(s.categories).toEqual(c.map((x) => x.label));
    expect(s.series[0].data).toEqual(c.map((x) => x.count));
    expect(s.series[0].itemColors).toHaveLength(c.length);
    expect(s.summary).toContain('total 2');
  });
});

describe('garis bulanan Rp (exec)', () => {
  it('titik diurut menurut bulan; spec memakai label bulan Indonesia', () => {
    const pts = toMonthPoints([
      { month_start: '2026-11-01', value_sum: 30 },
      { month_start: '2026-10-01', value_sum: 20 },
    ]);
    expect(pts.map((p) => p.month)).toEqual(['2026-10-01', '2026-11-01']);
    const s = monthlySpec(pts, fmtMonth);
    expect(s.kind).toBe('line');
    expect(s.categories).toEqual(['Okt 2026', 'Nov 2026']);
    expect(s.series[0].data).toEqual([20, 30]);
  });
});

// ------------------------------------------------------------------ ABC-XYZ & ROP

describe('abcXyzMatrix', () => {
  it('matriks 3x3 jumlah bahan, total baris/kolom, dan kelas di luar matriks', () => {
    const m = abcXyzMatrix([
      item({ abc: 'A', xyz: 'X' }),
      item({ abc: 'A', xyz: 'X' }),
      item({ abc: 'A', xyz: 'Z' }),
      item({ abc: 'B', xyz: 'Y' }),
      item({ abc: 'C', xyz: 'Z' }),
      item({ abc: '', xyz: 'X' }),
      item({ abc: 'A', xyz: '?' }),
    ]);
    expect(m.cells).toEqual([
      [2, 0, 1],
      [0, 1, 0],
      [0, 0, 1],
    ]);
    expect(m.rowTotals).toEqual([3, 1, 1]);
    expect(m.colTotals).toEqual([2, 1, 2]);
    expect(m.total).toBe(5);
    expect(m.other).toBe(2);
  });

  it('kosong -> semua nol', () => {
    const m = abcXyzMatrix([]);
    expect(m.total).toBe(0);
    expect(m.cells.flat().every((v) => v === 0)).toBe(true);
  });
});

describe('ropState', () => {
  it('stok < ROP = di bawah; sama dengan ROP = cukup; tanpa snapshot = tidak diketahui (bukan cukup)', () => {
    expect(ropState({ stock_qty: 9.99, rop: 10 })).toBe('below');
    expect(ropState({ stock_qty: 10, rop: 10 })).toBe('ok');
    expect(ropState({ stock_qty: 0, rop: 0 })).toBe('ok');
    expect(ropState({ stock_qty: null, rop: 10 })).toBe('unknown');
    expect(countBelowRop([item({ stock_qty: 1, rop: 5 }), item({ stock_qty: 9, rop: 5 }), item({ stock_qty: null, rop: 5 })])).toBe(1);
  });
});

// ------------------------------------------------------------------ produksi CK

describe('produksi CK', () => {
  it('keseimbangan: di luar [0,85; 1,15] = tidak seimbang; null = tidak dinilai', () => {
    expect(IMBALANCE_LOW).toBe(0.85);
    expect(IMBALANCE_HIGH).toBe(1.15);
    expect(balanceLabel(0.84)).toBe('Tidak seimbang');
    expect(balanceLabel(0.85)).toBe('Seimbang');
    expect(balanceLabel(1)).toBe('Seimbang');
    expect(balanceLabel(1.15)).toBe('Seimbang');
    expect(balanceLabel(1.16)).toBe('Tidak seimbang');
    expect(balanceLabel(null)).toBe('-');
  });

  it('pola hari: tepat 7 nilai Senin..Minggu (dipotong/diisi 0)', () => {
    expect(parseDow([1, 2, 3, 4, 5, 6, 7])).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(parseDow([1, 2])).toEqual([1, 2, 0, 0, 0, 0, 0]);
    expect(parseDow([1, 2, 3, 4, 5, 6, 7, 8, 9])).toHaveLength(7);
    expect(parseDow(null)).toEqual([0, 0, 0, 0, 0, 0, 0]);
    expect(parseDow(['3', 'x'])).toEqual([3, 0, 0, 0, 0, 0, 0]);
    expect(toCkProduct({ dow_avg: [9, 8] }, false).dow).toEqual([9, 8, 0, 0, 0, 0, 0]);
  });
});

// ------------------------------------------------------------------ kualitas data & rentang

describe('issueCounts', () => {
  it('urut ISSUE_ORDER, jumlah dijumlah per jenis, jenis nol tidak tampil, label Indonesia', () => {
    const c = issueCounts([
      { kind: 'mat_outlier', issues: 2 },
      { kind: 'prod_outlier', issues: 3 },
      { kind: 'prod_outlier', issues: 1 },
      { kind: 'bom_scaled', issues: 0 },
      { kind: 'jenis_baru', issues: 1 },
    ]);
    expect(c.map((x) => x.kind)).toEqual(['prod_outlier', 'mat_outlier', 'jenis_baru']);
    expect(c[0]).toEqual({ kind: 'prod_outlier', label: 'Outlier produksi', count: 4 });
    expect(c[1].label).toBe('Kiriman outlier');
  });
});

describe('cabang CK dan rentang data', () => {
  it('nama cabang dari list_branches; cadangan "Cabang #id"; opsi unik dan urut', () => {
    const names = branchNameMap([{ brand: 'aa', branch_id: 4, branch_name: 'CK Contoh' }]);
    expect(branchLabel(names, 'aa', 4)).toBe('CK Contoh');
    expect(branchLabel(names, 'aa', 38)).toBe('Cabang #38');
    const opts = ckBranchOptions(
      [
        { brand: 'aa', company_code: 'AA', branch_id: 38 },
        { brand: 'aa', company_code: 'AA', branch_id: 4 },
        { brand: 'aa', company_code: 'AA', branch_id: 4 },
      ],
      names,
    );
    expect(opts).toEqual([
      { key: 'aa:38', label: 'Cabang #38' },
      { key: 'aa:4', label: 'CK Contoh' },
    ]);
  });

  it('statWindow = awal terkecil .. akhir terbesar; kosong -> null', () => {
    expect(statWindow([])).toBeNull();
    expect(
      statWindow([
        { period_start: '2026-09-07', period_end: '2026-11-29' },
        { period_start: '2026-09-14', period_end: '2026-12-06' },
      ]),
    ).toEqual({ from: '2026-09-07', to: '2026-12-06' });
  });
});
