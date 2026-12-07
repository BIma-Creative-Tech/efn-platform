/**
 * Logika murni dan katalog query Anomali Penjualan (G70, docs/04 §34): kartu per kind, kind terpilih untuk drill-down,
 * penjelasan + tindak lanjut, severity bill_seq_gap = info, serta pemeriksaan statis tujuh query (view dan parameter).
 * Data sintetis saja (tanpa angka klien).
 */
import { describe, expect, it } from 'vitest';
import {
  ANOMALY_KINDS,
  buildKindCards,
  isAnomalyKind,
  KIND_INFO,
  KIND_LABEL,
  parseKindParam,
  pickKind,
  severityOf,
} from '@/lib/anomaly-vm';
import { PARAM_TYPES, QUERIES, type QueryName } from '@/lib/queries';
import { isTableName, TABLES } from '@/lib/table-defs';

describe('kind dan penjelasan', () => {
  it('lima kind kontrak; tiap kind punya label, penjelasan, tindak lanjut Indonesia, dan tabel CSV terdaftar', () => {
    expect([...ANOMALY_KINDS]).toEqual(['date_shift', 'retail_sc', 'summary_gap', 'payment_gap', 'bill_seq_gap']);
    for (const k of ANOMALY_KINDS) {
      const i = KIND_INFO[k];
      expect(i.label.length, k).toBeGreaterThan(3);
      expect(i.explain.endsWith('.'), k).toBe(true);
      expect(i.followUp.endsWith('.'), k).toBe(true);
      expect(isTableName(i.table), k).toBe(true);
      expect(TABLES[i.table].columns.length).toBeGreaterThan(0);
    }
  });
  it('bill_seq_gap dan payment_gap (belum terverifikasi, T-5) = info; selainnya peringatan; kind asing = peringatan', () => {
    for (const k of ANOMALY_KINDS) expect(severityOf(k), k).toBe(k === 'bill_seq_gap' || k === 'payment_gap' ? 'info' : 'warn');
    expect(KIND_INFO.payment_gap.explain).toContain('perlu verifikasi');
    expect(severityOf('kind_baru')).toBe('warn');
    expect(severityOf('kind_baru', 'info')).toBe('info');
    expect(KIND_INFO.bill_seq_gap.amountLabel).toBeNull();
    expect(KIND_INFO.bill_seq_gap.explain).toContain('informasi');
  });
  it('isAnomalyKind / KIND_LABEL / parseKindParam menolak nilai di luar kontrak', () => {
    expect(isAnomalyKind('retail_sc')).toBe(true);
    expect(isAnomalyKind('retail_sc; DROP')).toBe(false);
    expect(isAnomalyKind(undefined)).toBe(false);
    expect(KIND_LABEL('payment_gap')).toBe('Selisih tagihan vs pembayaran');
    expect(KIND_LABEL('lain')).toBe('lain');
    expect(parseKindParam('date_shift')).toBe('date_shift');
    expect(parseKindParam(['date_shift', 'retail_sc'])).toBe('date_shift');
    expect(parseKindParam('x')).toBeUndefined();
    expect(parseKindParam(undefined)).toBeUndefined();
  });
});

describe('buildKindCards dan pickKind', () => {
  it('semua kind tampil dengan nol bila tak ada baris; urutan tetap', () => {
    const { cards, unknown } = buildKindCards([]);
    expect(cards.map((c) => c.kind)).toEqual([...ANOMALY_KINDS]);
    expect(cards.every((c) => c.items === 0 && c.amount === 0)).toBe(true);
    expect(unknown).toBe(0);
  });
  it('menjumlahkan items dan amount (angka dari ClickHouse bisa string); kind asing dihitung terpisah', () => {
    const { cards, unknown } = buildKindCards([
      { kind: 'retail_sc', severity: 'warn', items_sum: '3', amount_sum: '1500.5' },
      { kind: 'retail_sc', severity: 'warn', items_sum: 2, amount_sum: 10 },
      { kind: 'bill_seq_gap', severity: 'info', items_sum: 4, amount_sum: 0 },
      { kind: 'tak_dikenal', items_sum: 9, amount_sum: 9 },
    ]);
    const by = Object.fromEntries(cards.map((c) => [c.kind, c]));
    expect(by.retail_sc).toMatchObject({ items: 5, amount: 1510.5 });
    expect(by.bill_seq_gap.items).toBe(4);
    expect(by.date_shift.items).toBe(0);
    expect(unknown).toBe(1);
  });
  it('angka tak terbaca dianggap 0', () => {
    const { cards } = buildKindCards([{ kind: 'date_shift', items_sum: 'abc', amount_sum: null as unknown as number }]);
    expect(cards[0]).toMatchObject({ items: 0, amount: 0 });
  });
  it('pickKind: param sah menang; bawaan = peringatan pertama yang punya item; info tidak dipilih otomatis; kosong = null', () => {
    const { cards } = buildKindCards([
      { kind: 'bill_seq_gap', items_sum: 10, amount_sum: 0 },
      { kind: 'summary_gap', items_sum: 1, amount_sum: 5 },
    ]);
    expect(pickKind('bill_seq_gap', cards)).toBe('bill_seq_gap');
    expect(pickKind(undefined, cards)).toBe('summary_gap');
    expect(pickKind('x', cards)).toBe('summary_gap');
    expect(pickKind(undefined, buildKindCards([{ kind: 'bill_seq_gap', items_sum: 3, amount_sum: 0 }]).cards)).toBeNull();
    expect(pickKind(undefined, buildKindCards([]).cards)).toBeNull();
  });
});

describe('katalog query G70', () => {
  const NAMES = ['anom_summary', 'anom_branch_day', 'anom_date_shift', 'anom_retail_sc', 'anom_summary_gap', 'anom_payment_gap', 'anom_bill_seq_gap'] as const;
  const sqlOf = (n: QueryName): string => QUERIES[n].sql;
  const VIEW: Record<(typeof NAMES)[number], string> = {
    anom_summary: 'v_esb_oms_anomaly_daily',
    anom_branch_day: 'v_esb_oms_anomaly_daily',
    anom_date_shift: 'v_esb_oms_anom_date_shift',
    anom_retail_sc: 'v_esb_oms_anom_retail_sc',
    anom_summary_gap: 'v_esb_oms_anom_summary_gap',
    anom_payment_gap: 'v_esb_oms_anom_payment_gap',
    anom_bill_seq_gap: 'v_esb_oms_anomaly_daily',
  };

  it('tepat tujuh query anom_*', () => {
    expect(Object.keys(QUERIES).filter((n) => n.startsWith('anom_')).sort()).toEqual([...NAMES].sort());
  });
  it.each(NAMES)('%s: hanya membaca view efn_insight terbungkus, parameter terdeklarasi, filter PT + cabang + tanggal', (n) => {
    const sql = sqlOf(n);
    const tables = Array.from(sql.matchAll(/FROM\s+([\w.]+)/g)).map((m) => m[1]);
    expect(tables).toEqual([`efn_insight.${VIEW[n]}`]);
    expect(sql).not.toMatch(/efn_dwh|fact_esb_|v_esb_oms_recon_daily/);
    expect(QUERIES[n].params).toEqual(['from', 'to', 'pt', 'branch']);
    for (const p of QUERIES[n].params) expect(PARAM_TYPES[p]).toBeDefined();
    expect(sql).toContain('has({pt:Array(String)}, company_code)');
    expect(sql).toContain("concat(brand, ':', toString(branch_id))");
    expect(sql).toMatch(/BETWEEN \{from:Date\} AND \{to:Date\}/);
    expect(sql).toMatch(/LIMIT \d+\s*$/);
  });
  it('rentang tanggal tiap detail memakai kolom tanggal yang sama dengan ringkasan harian view (date_shift = hari bisnis, lainnya = tanggal ESB)', () => {
    expect(sqlOf('anom_date_shift')).toContain('business_date BETWEEN');
    expect(sqlOf('anom_retail_sc')).toMatch(/WHERE sales_date BETWEEN/); // kolom view = sales_date (alias esb_sales_date hanya di SELECT)
    expect(sqlOf('anom_summary_gap')).toContain('sales_date BETWEEN');
    expect(sqlOf('anom_payment_gap')).toContain('sales_date BETWEEN');
    expect(sqlOf('anom_bill_seq_gap')).toContain("kind = 'bill_seq_gap'");
  });
  it.each(NAMES)('%s: alias SELECT tidak menimpa kolom tanggal yang dipakai WHERE/ORDER BY (ClickHouse: alias menang atas kolom)', (n) => {
    const sql = sqlOf(n);
    const aliases = Array.from(sql.matchAll(/\bAS\s+(\w+)/g)).map((m) => m[1]);
    for (const col of ['day', 'sales_date', 'business_date']) {
      if (!new RegExp(`\\b${col}\\s+BETWEEN`).test(sql)) continue;
      expect(aliases, `${n}: alias ${col} menimpa kolom Date di WHERE`).not.toContain(col);
    }
  });
  it('ringkasan mengelompokkan per kind dan severity', () => {
    expect(sqlOf('anom_summary')).toMatch(/GROUP BY kind, severity/);
  });
});
