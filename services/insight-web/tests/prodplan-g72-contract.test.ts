/**
 * Kontrak G72 sisi pembaca (insight-web) terhadap bentuk respons NYATA prodplan (efn_prodplan/service.py, moq.py):
 * angka desimal = string 4 desimal ("2.0000"), advice membawa `reasons`, `source_locations` di tingkat atas meta.
 * Contoh sintetis.
 */
import { describe, expect, it } from 'vitest';
import { fmtAdvice } from '@/lib/prodplan-moq';
import { parseMeta, parsePackRule, parsePlan } from '@/lib/prodplan-types';

describe('G72: respons prodplan -> parser', () => {
  it('demand[].packages string desimal ("2.0000") terbaca sebagai angka; null tetap null', () => {
    const plan = parsePlan({
      id: 'a',
      plan_no: 'PP-1',
      status: 'draft',
      calc_status: 'none',
      row_version: 1,
      demand: [
        { product_detail_id: 1, bom_id: 2, qty: '10.0000', source: 'forecast', moq: 5, packages: '2.0000', flags: [] },
        { product_detail_id: 3, bom_id: 4, qty: '7.0000', source: 'manual', moq: 5, packages: '1.4000', flags: ['not_moq_multiple'] },
        { product_detail_id: 5, bom_id: 6, qty: '3.0000', source: 'manual', moq: null, packages: null, flags: [] },
      ],
    });
    expect(plan?.demand.map((d) => d.packages)).toEqual([2, 1.4, null]);
    expect(plan?.demand[1].flags).toEqual(['not_moq_multiple']);
    expect(plan?.demand[2].moq).toBeNull();
  });

  it('advice: `reasons` dibawa dan pouch_too_small tampil; tanpa `reasons` memakai `reason`', () => {
    const rule = parsePackRule({
      product_code: 'RM1',
      base_uom: 'ML',
      pack_qty: '1000.0000',
      advice: { advice: 'repack', reason: 'exceeds_opened_shelf_life', reasons: ['exceeds_opened_shelf_life', 'pouch_too_small'], suggested_pouch_qty: null },
    });
    expect(rule.advice?.reasons).toEqual(['exceeds_opened_shelf_life', 'pouch_too_small']);
    const text = fmtAdvice(rule.advice, 'ML');
    expect(text).toContain('Tidak habis sebelum umur setelah dibuka berakhir');
    expect(text).toContain('Ukuran kantong terlalu kecil');
    const old = parsePackRule({ product_code: 'RM1', base_uom: 'ML', pack_qty: '1', advice: { advice: 'whole', reason: 'consumed_within_shelf_life', suggested_pouch_qty: null } });
    expect(old.advice?.reasons).toBeUndefined();
    expect(fmtAdvice(old.advice, 'ML')).toContain('Habis terpakai');
  });

  it('meta: auth_mode, preview, source_locations tingkat atas [{branch_id, location_ids}]', () => {
    const m = parseMeta({
      esb_env: 'staging',
      auth_mode: 'insight',
      preview: true,
      brands: [{ esb_brand: 'pb', company_code: 'PB', ck: [{ branch_id: 4, production_location_id: 7 }] }],
      source_locations: [{ branch_id: 4, location_ids: [7, 8] }, { branch_id: 'x' }, { branch_id: 5, location_ids: [9, 'z'] }],
    });
    expect(m).toMatchObject({
      auth_mode: 'insight',
      preview: true,
      source_locations: [
        { branch_id: 4, location_ids: [7, 8] },
        { branch_id: 0, location_ids: [] },
        { branch_id: 5, location_ids: [9] },
      ],
    });
    expect(parseMeta({ esb_env: 'staging' })?.source_locations).toEqual([]);
    expect(parseMeta({ esb_env: 'staging' })?.preview).toBe(false);
  });
});
