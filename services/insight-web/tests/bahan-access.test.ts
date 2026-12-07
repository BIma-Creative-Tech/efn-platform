/**
 * Akses, flag, navigasi, dan filter halaman `/bahan` (G71, docs/04 §35.5, L-288). Data sintetis saja.
 */
import { describe, expect, it } from 'vitest';
import { parseConfig } from '@/lib/config';
import {
  BAHAN_DENIAL_PATH,
  BAHAN_NAV,
  bahanCanSeeValue,
  bahanNavItems,
  bahanRouteDenial,
  isBahanPath,
} from '@/lib/bahan-access';
import { fnbRouteDenial, isExecOnlyPath, type FnbSessionLike } from '@/lib/fnb-personas';
import { appliesTo, DATE_NA_REASON, selectableCodes } from '@/lib/page-filters';
import { navGroups } from '@/lib/sm-personas';

const s3 = (roles: string[], codes: string[] = ['PB'], brs: string[] = [], v = 3): FnbSessionLike => ({ v, roles, codes, brs });
const ON = { materialEnabled: true };
const OFF = { materialEnabled: false };
const TW = 'tidak-berwenang';

describe('flag INSIGHT_MATERIAL_ENABLED', () => {
  it('default mati; aktif hanya string persis "true"', () => {
    expect(parseConfig({}).materialEnabled).toBe(false);
    for (const v of ['1', 'TRUE', 'True', 'yes', '', ' true']) expect(parseConfig({ INSIGHT_MATERIAL_ENABLED: v }).materialEnabled, v).toBe(false);
    expect(parseConfig({ INSIGHT_MATERIAL_ENABLED: 'true' }).materialEnabled).toBe(true);
  });

  it('tidak bergantung flag lain (G68/F&B)', () => {
    expect(parseConfig({ INSIGHT_G68_ENABLED: 'true', INSIGHT_FNB_PERSONA_ENABLED: 'true' }).materialEnabled).toBe(false);
    expect(parseConfig({ INSIGHT_MATERIAL_ENABLED: 'true' }).g68Enabled).toBe(false);
  });
});

describe('bahanRouteDenial', () => {
  it('mengenali rute persis atau awalan segmen', () => {
    expect(isBahanPath('/bahan')).toBe(true);
    expect(isBahanPath('/bahan/x')).toBe(true);
    for (const p of ['/bahanx', '/margin-bahan', '/', '/produksi']) expect(isBahanPath(p), p).toBe(false);
    expect(bahanRouteDenial('/sales', s3(['user']), ON)).toBeNull();
    expect(bahanRouteDenial('/bahanx', s3(['user']), OFF)).toBeNull();
  });

  it('flag mati -> belum aktif, walau exec atau peran PP', () => {
    expect(bahanRouteDenial('/bahan', s3(['exec', 'user']), OFF)).toBe('bahan-belum-aktif');
    expect(bahanRouteDenial('/bahan', s3(['pp_planner', 'user']), OFF)).toBe('bahan-belum-aktif');
    expect(bahanRouteDenial('/bahan', s3(['user']), OFF)).toBe('bahan-belum-aktif');
  });

  it('exec boleh', () => {
    expect(bahanRouteDenial('/bahan', s3(['exec', 'user']), ON)).toBeNull();
    expect(bahanRouteDenial('/bahan/x', s3(['exec', 'user']), ON)).toBeNull();
  });

  it('peran PP planner atau gudang boleh (tanpa persona exec)', () => {
    expect(bahanRouteDenial('/bahan', s3(['pp_planner', 'user']), ON)).toBeNull();
    expect(bahanRouteDenial('/bahan', s3(['pp_warehouse', 'user']), ON)).toBeNull();
    expect(bahanRouteDenial('/bahan', s3(['pp_planner', 'pp_warehouse', 'user']), ON)).toBeNull();
  });

  it('peran lain ditolak: marketing, store, user biasa, all_brands tanpa persona', () => {
    expect(bahanRouteDenial('/bahan', s3(['marketing', 'user']), ON)).toBe(TW);
    expect(bahanRouteDenial('/bahan', s3(['store', 'user']), ON)).toBe(TW);
    expect(bahanRouteDenial('/bahan', s3(['user']), ON)).toBe(TW);
    expect(bahanRouteDenial('/bahan', s3(['all_brands']), ON)).toBe(TW);
  });

  it('tanpa kode ESB, sesi ber-cabang, dan sesi lama ditolak', () => {
    expect(bahanRouteDenial('/bahan', s3(['exec', 'user'], ['SMD']), ON)).toBe(TW);
    expect(bahanRouteDenial('/bahan', s3(['pp_planner', 'user'], ['SMD']), ON)).toBe(TW);
    expect(bahanRouteDenial('/bahan', s3(['exec', 'user'], ['PB'], ['pb:7']), ON)).toBe(TW);
    expect(bahanRouteDenial('/bahan', s3(['exec', 'user'], ['PB'], [], 2), ON)).toBe('buka-ulang');
    expect(bahanRouteDenial('/bahan', s3(['pp_planner', 'user'], ['PB'], [], 1), ON)).toBe('buka-ulang');
  });

  it('setiap penolakan punya halaman informasi', () => {
    expect(BAHAN_DENIAL_PATH).toEqual({
      'bahan-belum-aktif': '/bahan-belum-aktif',
      'tidak-berwenang': '/tidak-berwenang',
      'buka-ulang': '/buka-ulang',
    });
  });

  it('/bahan tidak masuk gerbang exec-only margin-bahan (peran PP harus bisa membukanya)', () => {
    expect(isExecOnlyPath('/bahan')).toBe(false);
    expect(fnbRouteDenial('/bahan', s3(['pp_planner', 'user']), true)).toBeNull();
    expect(fnbRouteDenial('/bahan', s3(['pp_planner', 'user']), false)).toBeNull();
  });
});

describe('Rupiah hanya untuk exec (L-288)', () => {
  it('exec ya; peran PP dan lainnya tidak', () => {
    expect(bahanCanSeeValue(['exec', 'user'])).toBe(true);
    expect(bahanCanSeeValue(['exec', 'pp_planner', 'user'])).toBe(true);
    expect(bahanCanSeeValue(['pp_planner', 'user'])).toBe(false);
    expect(bahanCanSeeValue(['pp_warehouse', 'user'])).toBe(false);
    expect(bahanCanSeeValue(['marketing', 'user'])).toBe(false);
    expect(bahanCanSeeValue([])).toBe(false);
  });
});

describe('menu "Bahan & produksi CK"', () => {
  const hrefs = (x: Parameters<typeof navGroups>[0], material: boolean) =>
    navGroups(x, false, false, false, false, false, material).flatMap((gr) => gr.items.map((i) => i.href));

  it('bahanNavItems konsisten dengan bahanRouteDenial', () => {
    expect(bahanNavItems(s3(['exec', 'user']), ON)).toEqual([BAHAN_NAV]);
    expect(bahanNavItems(s3(['pp_planner', 'user']), ON)).toEqual([BAHAN_NAV]);
    expect(bahanNavItems(s3(['exec', 'user']), OFF)).toEqual([]);
    expect(bahanNavItems(s3(['marketing', 'user']), ON)).toEqual([]);
    expect(BAHAN_NAV.label).toBe('Bahan & produksi CK');
    expect(BAHAN_NAV.href).toBe('/bahan');
  });

  it('navGroups: ada untuk exec dan peran PP bila flag aktif; tidak ada bila flag mati, peran lain, ber-cabang, sesi lama', () => {
    expect(hrefs({ codes: ['PB'], roles: ['exec', 'user'], v: 3 }, true)).toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['pp_planner', 'user'], v: 3 }, true)).toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['pp_warehouse', 'user'], v: 3 }, true)).toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['exec', 'user'], v: 3 }, false)).not.toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['marketing', 'user'], v: 3 }, true)).not.toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['store', 'user'], v: 3 }, true)).not.toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['exec', 'user'], v: 3, brs: ['pb:7'] }, true)).not.toContain('/bahan');
    expect(hrefs({ codes: ['PB'], roles: ['exec', 'user'], v: 2 }, true)).not.toContain('/bahan');
  });

  it('navGroups: argumen flag bahan bersifat opsional dan default mati', () => {
    const all = navGroups({ codes: ['PB'], roles: ['exec', 'user'], v: 3 }, false, true, false, true).flatMap((gr) => gr.items.map((i) => i.href));
    expect(all).not.toContain('/bahan');
  });
});

describe('filter halaman /bahan', () => {
  it('hanya Brand / PT global; SMD tidak ditawarkan; alasan tanpa rentang tanggal tersedia', () => {
    expect(appliesTo('/bahan', 'pt')).toBe(true);
    expect(appliesTo('/bahan', 'date')).toBe(false);
    expect(appliesTo('/bahan', 'branch')).toBe(false);
    expect(selectableCodes('/bahan', ['PB', 'SMD'])).toEqual(['PB']);
    expect(DATE_NA_REASON['/bahan']).toBeTruthy();
  });
});
