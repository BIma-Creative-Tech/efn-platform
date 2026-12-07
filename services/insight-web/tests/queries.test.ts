import { describe, expect, it } from 'vitest';
import { buildChSearchParams, CH_FIXED_SETTINGS, ParamError, serializeParam } from '@/lib/ch-params';
import { PARAM_TYPES, QUERIES, type QueryName } from '@/lib/queries';
import { scopeSettings } from '@/lib/scope';

const names = Object.keys(QUERIES) as QueryName[];
const PLACEHOLDER = /\{(\w+):([A-Za-z0-9()]+)\}/g;

describe('katalog query', () => {
  it('memuat query kanonik docs/04 §26.8', () => {
    for (const n of [
      'exec_kpi', 'exec_trend_daily', 'exec_branch_rank', 'flow_match_summary', 'flow_match_trend', 'flow_by_branch', 'flow_by_product', 'flow_outliers',
      'sales_by_weekday', 'sales_by_category', 'sales_channel_split', 'sales_top_menu', 'menu_mix_by_branch',
      'pay_by_method', 'pay_trend', 'dist_ck_delivery', 'dist_transfer',
      'dq_freshness', 'dq_last_run', 'dq_alias_unmapped', 'dq_non_ea', 'dq_store_no_sales',
      'list_branches', 'list_categories', 'list_products',
    ]) {
      expect(names).toContain(n);
    }
  });

  it.each(names)('%s: placeholder = params terdeklarasi, tipe sesuai, filter PT lapis 1, LIMIT literal', (n) => {
    const def = QUERIES[n];
    const found = new Map<string, string>();
    for (const m of def.sql.matchAll(PLACEHOLDER)) found.set(m[1], m[2]);
    expect(Array.from(found.keys()).sort()).toEqual([...def.params].sort());
    for (const [p, t] of found) expect(PARAM_TYPES[p as keyof typeof PARAM_TYPES]).toBe(t);
    expect(def.sql).toContain('has({pt:Array(String)}, company_code)');
    expect(def.sql).not.toContain('${');
    expect(def.sql).not.toMatch(/LIMIT\s*\{/);
    // Agregat tunggal (tanpa GROUP BY/DISTINCT) = 1 baris; selebihnya wajib LIMIT literal.
    if (/GROUP BY|DISTINCT/.test(def.sql)) expect(def.sql).toMatch(/LIMIT \d+\s*$/);
    expect(def.sql.trim().endsWith(';')).toBe(false);
  });

  it('semua query membaca hanya view efn_insight.v_esb_*', () => {
    for (const n of names) {
      const tables = Array.from(QUERIES[n].sql.matchAll(/FROM\s+([\w.]+)/g)).map((m) => m[1]);
      for (const t of tables) expect(t).toMatch(/^efn_insight\.v_esb_[a-z_]+$/);
    }
  });

  it('query baru review 21 Nov 2026 terdaftar (pergerakan, cakupan, kategori produk)', () => {
    for (const n of ['mov_by_group', 'mov_by_category', 'mov_ck_product', 'esb_coverage', 'product_categories']) expect(names).toContain(n);
    expect(QUERIES.mov_by_group.sql).toContain('v_esb_movement_daily');
    expect(QUERIES.mov_ck_product.sql).toContain('v_esb_movement_daily');
    expect(QUERIES.esb_coverage.sql).toContain('v_esb_coverage');
    // qty tidak boleh dijumlah lintas uom: selalu dikelompokkan per uom.
    expect(QUERIES.mov_by_group.sql).toMatch(/GROUP BY origin_kind, dest_kind, item_group, uom/);
    expect(QUERIES.mov_by_category.sql).toMatch(/GROUP BY origin_kind, item_group, category, uom/);
    // Bahan baku/kemasan dikirim gudang, bukan CK: kartu tidak boleh memfilter asal = CK saja.
    expect(QUERIES.mov_by_group.sql).not.toContain("origin_kind = 'ck'");
    expect(QUERIES.mov_by_category.sql).not.toContain("origin_kind = 'ck'");
  });

  it('cabang non-penjualan (HO/gudang/damage) dikeluarkan dari opsi filter dan peringkat per cabang', () => {
    expect(QUERIES.list_branches.sql).toContain('is_store = 1 OR is_ck = 1');
    for (const n of ['exec_branch_rank', 'flow_by_branch', 'flow_outliers', 'pay_by_branch'] as const) {
      expect(QUERIES[n].sql, n).toContain('FROM efn_insight.v_esb_branch_list WHERE is_store = 1 OR is_ck = 1');
    }
    // Pembayaran: branch_id 0 (branchCode tak dikenal) tetap tampil; transfer ke non-toko digabung, bukan dibuang.
    expect(QUERIES.pay_by_branch.sql).toContain('branch_id = 0 OR');
    expect(QUERIES.dist_transfer.sql).toContain("'Non-toko (HO/gudang/damage)'");
  });

  it('/flow per produk (G73, L-292): dasar perbandingan, klasifikasi, dan tanpa total campuran', () => {
    const base = 'if({basis:UInt8} = 1, ck_prod + store_prod, in_ck + in_other + store_prod + st_in - st_out)';
    for (const n of ['flow_match_summary', 'flow_match_trend', 'flow_by_product', 'flow_product_daily'] as const) {
      expect(QUERIES[n].params, n).toContain('basis');
      expect(QUERIES[n].sql, n).toContain('has({pt:Array(String)}, company_code)');
    }
    for (const n of ['flow_match_summary', 'flow_match_trend', 'flow_by_product'] as const) {
      expect(QUERIES[n].sql, n).toContain(base);
    }
    // flow_product_daily: alias ck_prod/store_prod menimpa kolom -> base dari alias agregat (uji ClickHouse 7 Des 2026)
    expect(QUERIES.flow_product_daily.sql).toContain(
      'if({basis:UInt8} = 1, ck_prod + store_prod, received + store_prod + toFloat64(sum(st_in - st_out))) AS base',
    );
    // query lama (total semua item dicampur) sudah dihapus
    expect(names as string[]).not.toContain('flow_summary');
    expect(names as string[]).not.toContain('flow_daily_trend');
    // tren: hanya produk yang dibandingkan pada seluruh rentang (dasar > 0 DAN terjual > 0), per (brand, product_code)
    const trend = QUERIES.flow_match_trend.sql;
    expect(trend).toContain('(brand, product_code) IN (');
    expect(trend).toMatch(/GROUP BY brand, product_code\s+HAVING sum\(.*\) > 0 AND sum\(sold\) > 0/);
    expect(QUERIES.flow_match_trend.params).toContain('weekly');
    // ringkasan: tiga kelompok, subquery per produk, selisih terjual > dasar
    const sum = QUERIES.flow_match_summary.sql;
    for (const c of ['matched', 'non_production', 'unsold']) expect(sum).toContain(`'${c}'`);
    for (const c of ['matched_n', 'nonprod_n', 'unsold_n', 'base_cur', 'sold_cur', 'base_prev', 'sold_prev', 'nonprod_sold', 'unsold_base', 'over_n', 'over_qty']) {
      expect(sum).toContain(`AS ${c}`);
    }
    expect(sum).toMatch(/FROM \(\s+SELECT brand, product_code,/);
    expect(sum).toMatch(/GROUP BY brand, product_code/);
    // tabel per produk: kategori + rasio NULL bila dasar <= 0
    const byProd = QUERIES.flow_by_product.sql;
    expect(byProd).toContain('AS category');
    expect(byProd).toContain('if(base <= 0, NULL');
    // cabang x produk: kategori berdasar pasokan (bukan basis); sell-through cabang hanya pasangan dengan pasokan > 0
    expect(QUERIES.flow_outliers.sql).toContain('AS category');
    expect(QUERIES.flow_outliers.params).not.toContain('basis');
    expect(QUERIES.flow_by_branch.sql).toContain('sold_no_supply');
    expect(QUERIES.flow_by_branch.sql).toContain('supply_bp > 0');
    // harian per produk: base + produksi toko
    expect(QUERIES.flow_product_daily.sql).toContain('AS store_prod');
    expect(QUERIES.flow_product_daily.sql).toContain('AS base');
  });

  it('KPI transaksi memakai v_esb_sales_branch_daily (Q-INS2)', () => {
    expect(QUERIES.exec_kpi.sql).toContain('v_esb_sales_branch_daily');
    expect(QUERIES.exec_trend_daily.sql).toContain('v_esb_sales_branch_daily');
  });
});

describe('serializeParam', () => {
  it('Array(String): kutip dan escape', () => {
    expect(serializeParam('Array(String)', ['PB', 'WTZ'])).toBe("['PB','WTZ']");
    expect(serializeParam('Array(String)', [])).toBe('[]');
    expect(serializeParam('Array(String)', ["Chef's"])).toBe("['Chef\\'s']");
  });
  it('menolak backslash, kontrol, terlalu panjang, bukan array', () => {
    expect(() => serializeParam('Array(String)', ['a\\b'])).toThrow(ParamError);
    expect(() => serializeParam('Array(String)', ['a\nb'])).toThrow(ParamError);
    expect(() => serializeParam('Array(String)', ['a'.repeat(129)])).toThrow(ParamError);
    expect(() => serializeParam('Array(String)', 'PB')).toThrow(ParamError);
  });
  it('Date / UInt8 / String', () => {
    expect(serializeParam('Date', '2026-11-17')).toBe('2026-11-17');
    expect(() => serializeParam('Date', "2026-11-17'; DROP")).toThrow(ParamError);
    expect(() => serializeParam('Date', '2026-02-31')).toThrow(ParamError);
    expect(serializeParam('UInt8', 1)).toBe('1');
    expect(() => serializeParam('UInt8', 2)).toThrow(ParamError);
    expect(serializeParam('String', 'net')).toBe('net');
    expect(() => serializeParam('String', "a'b")).toThrow(ParamError);
  });
});

describe('buildChSearchParams', () => {
  const scope = scopeSettings([1], ['PB'], [], 'ab'.repeat(32));
  const bag = { from: '2026-10-18', to: '2026-11-16', pt: ['PB'], branch: [], extra: 'x' } as never;

  it('pengaturan tetap + SQL_efn_* + hanya param terdeklarasi', () => {
    const sp = buildChSearchParams('exec_branch_rank', scope, bag);
    for (const [k, v] of Object.entries(CH_FIXED_SETTINGS)) expect(sp.get(k)).toBe(v);
    expect(sp.get('database')).toBe('efn_insight');
    expect(sp.get('output_format_json_quote_64bit_integers')).toBe('0');
    expect(sp.get('SQL_efn_cids')).toBe('1');
    expect(sp.get('SQL_efn_codes')).toBe('PB');
    // G52 (§28.15.6): SQL_efn_brs + SQL_efn_sig3 menggantikan SQL_efn_sig untuk view ESB.
    expect(sp.get('SQL_efn_brs')).toBe('');
    expect(sp.get('SQL_efn_sig3')).toBe(scope.SQL_efn_sig3);
    expect(sp.has('SQL_efn_sig')).toBe(false);
    expect(sp.get('param_from')).toBe('2026-10-18');
    expect(sp.get('param_pt')).toBe("['PB']");
    expect(sp.get('param_branch')).toBe('[]');
    expect(sp.has('param_extra')).toBe(false);
    expect(sp.has('param_cat')).toBe(false);
  });

  it('parameter wajib hilang -> ParamError', () => {
    expect(() => buildChSearchParams('exec_branch_rank', scope, { from: '2026-10-18' })).toThrow(ParamError);
  });
});
