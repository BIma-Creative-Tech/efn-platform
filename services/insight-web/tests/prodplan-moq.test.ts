/**
 * MOQ, paket, forecast, dan saran repack (docs/04 §30.18): pembulatan ke atas, format, impor baris, hasil impor, glosarium.
 * Semua angka sintetis.
 */
import { describe, expect, it } from 'vitest';
import { termsIn } from '@/lib/glossary';
import { QUERIES } from '@/lib/queries';
import {
  ADVICE_LABEL,
  buildImportLines,
  filterForecastRows,
  fmtAdvice,
  fmtMoq,
  fmtPackages,
  fmtQty3,
  forecastDates,
  forecastLineView,
  isMoqMultiple,
  packageCount,
  parseCodeList,
  parseForecastRow,
  parseImportResult,
  parseMoq,
  roundUpToMoq,
  spikeNote,
  type ForecastRow,
} from '@/lib/prodplan-moq';

const row = (over: Partial<ForecastRow> = {}): ForecastRow => ({
  requester_branch_id: 7,
  requester_name: 'Toko A',
  supplier_branch_id: 3,
  supplier_name: 'CK Pusat',
  product_code: 'P-001',
  product_name: 'Adonan Roti',
  uom: 'KG',
  forecast_date: '2026-12-08',
  weekday: 2,
  forecast_qty: 12,
  basis_days: 4,
  spike_days_excluded: 0,
  ...over,
});

describe('parseMoq', () => {
  it('menerima bilangan bulat 1..1000 (number atau string)', () => {
    expect(parseMoq(1)).toBe(1);
    expect(parseMoq('25')).toBe(25);
    expect(parseMoq(' 1000 ')).toBe(1000);
  });
  it.each([0, 1001, -1, 2.5, '0', '1001', '1e2', '', 'abc', null, undefined, NaN])('menolak %s', (v) => {
    expect(parseMoq(v)).toBeNull();
  });
});

describe('roundUpToMoq / packageCount / isMoqMultiple', () => {
  it('membulatkan ke atas ke kelipatan MOQ', () => {
    expect(roundUpToMoq(12, 5)).toBe(15);
    expect(roundUpToMoq(10, 5)).toBe(10);
    expect(roundUpToMoq(0.5, 5)).toBe(5);
    expect(roundUpToMoq(10.001, 5)).toBe(15);
  });
  it('tanpa MOQ jumlah tidak berubah; qty nol/negatif tidak diubah', () => {
    expect(roundUpToMoq(12.5, null)).toBe(12.5);
    expect(roundUpToMoq(12.5, undefined)).toBe(12.5);
    expect(roundUpToMoq(12.5, 0)).toBe(12.5);
    expect(roundUpToMoq(0, 5)).toBe(0);
  });
  it('tidak terkena galat pecahan biner (0,1 + 0,2)', () => {
    expect(roundUpToMoq(0.1 + 0.2, 1)).toBe(1);
    expect(isMoqMultiple(0.3 * 10, 3)).toBe(true);
  });
  it('paket = qty / moq; null tanpa moq', () => {
    expect(packageCount(15, 5)).toBe(3);
    expect(packageCount(12, 5)).toBe(2.4);
    expect(packageCount(12, null)).toBeNull();
  });
  it('kelipatan MOQ', () => {
    expect(isMoqMultiple(15, 5)).toBe(true);
    expect(isMoqMultiple(12, 5)).toBe(false);
    expect(isMoqMultiple(12, null)).toBe(true);
  });
});

describe('format', () => {
  it('paket dan jumlah dalam format Indonesia', () => {
    expect(fmtPackages(3)).toBe('3 paket');
    expect(fmtPackages(2.5)).toBe('2,5 paket');
    expect(fmtPackages(null)).toBe('-');
    expect(fmtQty3(1250)).toBe('1.250');
    expect(fmtQty3(0.5)).toBe('0,5');
    expect(fmtQty3(null)).toBe('-');
  });
  it('MOQ kosong = Belum diatur', () => {
    expect(fmtMoq(null)).toBe('Belum diatur');
    expect(fmtMoq(10)).toBe('10');
  });
  it('catatan dasar forecast', () => {
    expect(spikeNote(4, 0)).toBe('dasar 4 hari');
    expect(spikeNote(3, 1)).toBe('dasar 3 hari, 1 hari lonjakan dibuang');
  });
  it('saran repack: label + rincian', () => {
    expect(fmtAdvice(null, 'ML')).toBe('-');
    expect(fmtAdvice({ advice: 'whole', reason: '', suggested_pouch_qty: null }, 'ML')).toBe(ADVICE_LABEL.whole);
    const s = fmtAdvice({ advice: 'repack', reason: 'exceeds_opened_shelf_life', suggested_pouch_qty: '250' }, 'ML');
    expect(s.startsWith('Repack (kantong 250 ML; ')).toBe(true);
    expect(fmtAdvice({ advice: 'unknown', reason: 'kode_baru', suggested_pouch_qty: null }, '')).toContain('Alasan tidak dikenal');
  });
});

describe('forecast', () => {
  it('parseForecastRow menerima angka string dan menolak baris rusak', () => {
    const ok = parseForecastRow({ ...row(), forecast_qty: '12.5', requester_branch_id: '7', supplier_branch_id: '3' });
    expect(ok?.forecast_qty).toBe(12.5);
    expect(ok?.requester_branch_id).toBe(7);
    expect(parseForecastRow({ ...row(), forecast_qty: 0 })).toBeNull();
    expect(parseForecastRow({ ...row(), product_code: '' })).toBeNull();
    expect(parseForecastRow({ ...row(), forecast_date: '08/12/2026' })).toBeNull();
    expect(parseForecastRow({ ...row(), requester_branch_id: 0 })).toBeNull();
    expect(parseForecastRow(null)).toBeNull();
  });

  it('forecastLineView membulatkan dan menandai kenaikan karena MOQ', () => {
    const v = forecastLineView(row({ forecast_qty: 12 }), 5);
    expect(v.qtyMoq).toBe(15);
    expect(v.packages).toBe(3);
    expect(v.raisedByMoq).toBe(true);
    const same = forecastLineView(row({ forecast_qty: 10 }), 5);
    expect(same.raisedByMoq).toBe(false);
    const none = forecastLineView(row({ forecast_qty: 12 }), null);
    expect(none.qtyMoq).toBe(12);
    expect(none.packages).toBeNull();
  });

  it('forecastDates = besok..H+7', () => {
    const d = forecastDates('2026-12-07');
    expect(d).toHaveLength(7);
    expect(d[0]).toBe('2026-12-08');
    expect(d[6]).toBe('2026-12-14');
  });

  it('filter kata kunci menurut kode atau nama', () => {
    const rows = [row(), row({ product_code: 'X-9', product_name: 'Susu Cair' })];
    expect(filterForecastRows(rows, '')).toHaveLength(2);
    expect(filterForecastRows(rows, 'susu')).toHaveLength(1);
    expect(filterForecastRows(rows, 'p-001')).toHaveLength(1);
  });
});

describe('buildImportLines', () => {
  const today = '2026-12-07';
  it('mengirim qty mentah (bukan yang dibulatkan MOQ)', () => {
    const b = buildImportLines([row({ forecast_qty: 12.3456 })], today);
    expect(b.lines).toEqual([{ product_code: 'P-001', qty: 12.346, requester_branch_id: 7, forecast_date: '2026-12-08' }]);
  });
  it('melewati duplikat, di luar jendela, dan batas baris', () => {
    const rows = [
      row(),
      row({ uom: 'PCS' }), // duplikat kunci
      row({ forecast_date: '2026-12-06' }), // kemarin
      row({ forecast_date: '2026-12-15' }), // H+8
      row({ product_code: 'P-002' }),
      row({ product_code: 'P-003' }),
    ];
    const b = buildImportLines(rows, today, 2);
    expect(b.lines.map((l) => l.product_code)).toEqual(['P-001', 'P-002']);
    expect(b.skipped).toEqual({ duplicate: 1, out_of_window: 2, bad_qty: 0, over_limit: 1 });
  });
  it('hari ini dan H+7 masih dalam jendela; qty melebihi batas dilewati', () => {
    const b = buildImportLines([row({ forecast_date: today }), row({ product_code: 'B', forecast_date: '2026-12-14' }), row({ product_code: 'C', forecast_qty: 2_000_000 })], today);
    expect(b.lines).toHaveLength(2);
    expect(b.skipped.bad_qty).toBe(1);
  });
});

describe('parseImportResult', () => {
  it('membaca ringkasan dan baris ditolak', () => {
    const r = parseImportResult({
      imported: { products: 3, lines: 9, rounded_lines: 2 },
      rejected: [{ product_code: 'P-9', reason: 'bom_not_assembly' }, { reason: 'x' }, 'bukan objek'],
    });
    expect(r).toEqual({ products: 3, lines: 9, roundedLines: 2, rejected: [{ code: 'P-9', reason: 'bom_not_assembly' }] });
  });
  it('bentuk salah -> null', () => {
    expect(parseImportResult(null)).toBeNull();
    expect(parseImportResult({ rejected: [] })).toBeNull();
  });
});

describe('parseCodeList', () => {
  it('memisah koma/spasi/baris, unik, memotong di batas', () => {
    expect(parseCodeList('A1, A2;A3\nA1  A4').codes).toEqual(['A1', 'A2', 'A3', 'A4']);
    const many = Array.from({ length: 60 }, (_, i) => `C${i}`).join(' ');
    const l = parseCodeList(many);
    expect(l.codes).toHaveLength(50);
    expect(l.tooMany).toBe(true);
  });
  it('mengumpulkan kode tidak sah', () => {
    const l = parseCodeList('ok1 bad<code> ../x');
    expect(l.codes).toEqual(['ok1']);
    expect(l.invalid).toEqual(['bad<code>', '../x']);
  });
});

describe('query forecast pesanan toko (ClickHouse)', () => {
  it('membaca view forecast, terkunci per PT, dengan LIMIT literal dan parameter sesuai', () => {
    for (const name of ['sof_suppliers', 'sof_stores', 'sof_rows'] as const) {
      const q = QUERIES[name];
      expect(q.sql).toContain('efn_insight.v_esb_store_order_forecast');
      expect(q.sql).toContain('has({pt:Array(String)}, company_code)');
      expect(q.sql).toMatch(/LIMIT \d+/);
      const used = [...q.sql.matchAll(/\{(\w+):/g)].map((m) => m[1]);
      expect([...new Set(used)].sort()).toEqual([...q.params].sort());
    }
  });
});

describe('glosarium MOQ', () => {
  it('MOQ, Paket, dan repack terdeteksi', () => {
    expect(termsIn('MOQ')).toContain('moq');
    expect(termsIn('Paket')).toContain('paket-moq');
    expect(termsIn('Saran repack')).toContain('repack');
    expect(termsIn('moq')).not.toContain('moq');
  });
});
