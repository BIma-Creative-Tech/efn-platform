/**
 * Gerbang, navigasi, konfigurasi, dan ekspor halaman Anomali Penjualan (G70, docs/04 §34): flag INSIGHT_G70_ENABLED (default mati,
 * hanya "true" persis), sesi ber-cabang BOLEH (cakupan dipotong), item menu, filter toolbar, gerbang proxy.ts. Data sintetis saja.
 */
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { NextRequest } from 'next/server';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { proxy } from '@/proxy';
import { parseConfig } from '@/lib/config';
import type { FnbSessionLike } from '@/lib/fnb-personas';
import { clampBranches, G70_PATH, g70NavItems, g70RouteDenial, isAnomTable, isG70Path } from '@/lib/g70-access';
import { appliesTo, selectableCodes } from '@/lib/page-filters';
import { SESSION_COOKIE, createSessionValue } from '@/lib/session';
import { navGroups } from '@/lib/sm-personas';
import { isTableName, TABLE_NAMES, TABLES } from '@/lib/table-defs';
import { verifySsoTokenV3 } from '@/lib/token';
import { IAT, KEY, TOKEN_D, TOKEN_E, TOKEN_F } from './helpers-v3';

const s3 = (roles: string[], codes: string[], brs: string[] = [], v = 3): FnbSessionLike => ({ v, roles, codes, brs });
const ON = { g70Enabled: true };
const TW = 'tidak-berwenang';

describe('flag INSIGHT_G70_ENABLED', () => {
  it('default mati; aktif hanya string persis "true"', () => {
    expect(parseConfig({}).g70Enabled).toBe(false);
    for (const v of ['1', 'TRUE', 'True', 'yes', '', ' true']) expect(parseConfig({ INSIGHT_G70_ENABLED: v }).g70Enabled, v).toBe(false);
    expect(parseConfig({ INSIGHT_G70_ENABLED: 'true' }).g70Enabled).toBe(true);
  });
});

describe('g70RouteDenial', () => {
  it('mengenali rute persis atau awalan segmen', () => {
    expect(isG70Path('/anomalies')).toBe(true);
    expect(isG70Path('/anomalies/x')).toBe(true);
    for (const p of ['/anomaliesx', '/anomali', '/', '/waste']) expect(isG70Path(p), p).toBe(false);
    expect(g70RouteDenial('/sales', s3(['user'], ['PB']), { g70Enabled: false })).toBeNull();
  });
  it('flag mati -> g70-belum-aktif walau sesi sah', () => {
    expect(g70RouteDenial(G70_PATH, s3(['exec', 'user'], ['PB']), { g70Enabled: false })).toBe('g70-belum-aktif');
  });
  it('eksekutif, Finance (user biasa), marketing, dan OK diizinkan; semua cabang dalam cakupan PT', () => {
    expect(g70RouteDenial(G70_PATH, s3(['exec', 'user'], ['PB']), ON)).toBeNull();
    expect(g70RouteDenial(G70_PATH, s3(['user'], ['IMD', 'OK', 'PB']), ON)).toBeNull();
    expect(g70RouteDenial(G70_PATH, s3(['marketing', 'user'], ['OK']), ON)).toBeNull();
  });
  it('sesi ber-cabang (kepala toko) BOLEH, tidak seperti halaman kelas PT G68', () => {
    expect(g70RouteDenial(G70_PATH, s3(['store', 'user'], ['OK'], ['ok:7']), ON)).toBeNull();
  });
  it('sesi < eis3 -> buka-ulang; tanpa kode ESB (SMD saja) -> tidak-berwenang', () => {
    expect(g70RouteDenial(G70_PATH, s3(['exec', 'user'], ['PB'], [], 2), ON)).toBe('buka-ulang');
    expect(g70RouteDenial(G70_PATH, s3(['exec', 'user'], ['SMD']), ON)).toBe(TW);
  });
});

describe('clampBranches (halaman tidak menawarkan cabang di luar cakupan)', () => {
  it('sesi tanpa brs: filter apa adanya', () => {
    expect(clampBranches(['pb:1', 'ok:2'], [])).toEqual({ branch: ['pb:1', 'ok:2'], adjusted: false });
  });
  it('sesi ber-cabang: cabang di luar brs dibuang dan ditandai adjusted', () => {
    expect(clampBranches(['ok:7', 'ok:8'], ['ok:7'])).toEqual({ branch: ['ok:7'], adjusted: true });
    expect(clampBranches(['ok:7'], ['ok:7'])).toEqual({ branch: ['ok:7'], adjusted: false });
    expect(clampBranches([], ['ok:7'])).toEqual({ branch: [], adjusted: false });
  });
});

describe('navigasi G70 (grup Food & Beverage)', () => {
  const hrefs = (g: { items: readonly { href: string }[] } | undefined): string[] => (g?.items ?? []).map((i) => i.href);
  const fnb = (s: Parameters<typeof navGroups>[0], g70: boolean, g68 = false) => navGroups(s, false, true, false, g68, g70).find((g) => g.id === 'fnb');

  it('flag mati -> item tidak muncul', () => {
    expect(hrefs(fnb({ codes: ['PB'], roles: ['exec', 'user'], v: 3, brs: [] }, false))).not.toContain(G70_PATH);
  });
  it('flag aktif -> item muncul sebelum Forecast, setelah item G68', () => {
    const h = hrefs(fnb({ codes: ['OK'], roles: ['exec', 'user'], v: 3, brs: [] }, true, true));
    expect(h).toContain(G70_PATH);
    expect(h.indexOf('/fill-rate')).toBeLessThan(h.indexOf(G70_PATH));
    expect(h.indexOf(G70_PATH)).toBeLessThan(h.indexOf('/forecast'));
  });
  it('sesi ber-cabang: Toko + Anomali Penjualan bila flag aktif; tanpa flag hanya Toko', () => {
    const s = { codes: ['OK'], roles: ['store', 'user'], v: 3, brs: ['ok:7'] };
    expect(navGroups(s, false, true, false, false, true).flatMap((x) => x.items).map((i) => i.href)).toEqual(['/fnb/store', G70_PATH]);
    expect(navGroups(s, false, true, false, false, false).flatMap((x) => x.items).map((i) => i.href)).toEqual(['/fnb/store']);
  });
  it('g70NavItems konsisten dengan g70RouteDenial', () => {
    expect(g70NavItems(s3(['exec'], ['PB']), { g70Enabled: false })).toEqual([]);
    expect(g70NavItems(s3(['exec'], ['PB']), ON).map((i) => i.href)).toEqual([G70_PATH]);
    expect(g70NavItems(s3(['exec'], ['PB'], [], 2), ON)).toEqual([]);
  });
});

describe('filter toolbar dan tabel ekspor G70', () => {
  it('SMD tidak ditawarkan; tanggal + PT + cabang berlaku; kategori tidak', () => {
    expect(selectableCodes(G70_PATH, ['OK', 'PB', 'SMD'])).toEqual(['OK', 'PB']);
    for (const k of ['date', 'pt', 'branch'] as const) expect(appliesTo(G70_PATH, k), k).toBe(true);
    expect(appliesTo(G70_PATH, 'cat')).toBe(false);
  });
  it('enam tabel anom-* terdaftar dan punya definisi kolom; isAnomTable hanya untuk awalan anom-', () => {
    const anom = TABLE_NAMES.filter((n) => n.startsWith('anom-'));
    expect(anom).toHaveLength(6);
    for (const n of anom) {
      expect(isAnomTable(n), n).toBe(true);
      expect(isTableName(n)).toBe(true);
      expect(TABLES[n].columns.length).toBeGreaterThan(0);
    }
    expect(isAnomTable('branch-rank')).toBe(false);
    expect(isAnomTable('dq-alias')).toBe(false);
  });
});

// ---------- gerbang proxy.ts ----------
const SESSION_KEY = 'ef'.repeat(32);
let dir = '';
const saved: Record<string, string | undefined> = {};
const ENV_KEYS = ['INSIGHT_ENABLED', 'INSIGHT_SM_ENABLED', 'INSIGHT_FNB_PERSONA_ENABLED', 'INSIGHT_G70_ENABLED', 'INSIGHT_SESSION_KEY_FILE', 'APP_ENV', 'EFN_INSIGHT_ODOO_URL'];
const resetRuntime = (): void => {
  delete (globalThis as unknown as { __insightRuntime?: unknown }).__insightRuntime;
};

beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), 'insight-g70-'));
  writeFileSync(join(dir, 'session_key'), `${SESSION_KEY}\n`, 'ascii');
  for (const k of ENV_KEYS) saved[k] = process.env[k];
});
afterAll(() => {
  rmSync(dir, { recursive: true, force: true });
  for (const k of ENV_KEYS) {
    if (saved[k] === undefined) delete process.env[k];
    else process.env[k] = saved[k];
  }
  resetRuntime();
});
beforeEach(() => {
  process.env.INSIGHT_ENABLED = 'true';
  process.env.INSIGHT_SM_ENABLED = 'false';
  process.env.INSIGHT_FNB_PERSONA_ENABLED = 'true';
  process.env.INSIGHT_G70_ENABLED = 'true';
  process.env.INSIGHT_SESSION_KEY_FILE = join(dir, 'session_key');
  process.env.APP_ENV = 'development';
  process.env.EFN_INSIGHT_ODOO_URL = 'https://erp.test:9443';
  resetRuntime();
});

function cookieFor(token: string): string {
  const r = verifySsoTokenV3(token, KEY, IAT + 10, () => false);
  if (!r.ok) throw new Error('token uji');
  return createSessionValue(r.payload, SESSION_KEY, Math.floor(Date.now() / 1000));
}
const req = (path: string, cookie: string): NextRequest =>
  new NextRequest(`https://insight.test${path}`, { headers: { cookie: `${SESSION_COOKIE}=${cookie}` } });
const rewriteOf = (res: Response): string | null => res.headers.get('x-middleware-rewrite');

describe('proxy: gerbang G70', () => {
  it('flag aktif: exec, marketing, dan sesi ber-cabang (kepala toko) lanjut', () => {
    for (const t of [TOKEN_E, TOKEN_F, TOKEN_D]) expect(rewriteOf(proxy(req(G70_PATH, cookieFor(t))))).toBeNull();
  });
  it('flag mati/tidak "true" persis -> rewrite /g70-belum-aktif (tanpa Location)', () => {
    for (const v of ['false', 'TRUE', '']) {
      process.env.INSIGHT_G70_ENABLED = v;
      resetRuntime();
      for (const t of [TOKEN_E, TOKEN_D]) {
        const res = proxy(req(G70_PATH, cookieFor(t)));
        expect(rewriteOf(res), v).toContain('/g70-belum-aktif');
        expect(res.headers.get('location')).toBeNull();
      }
    }
    delete process.env.INSIGHT_G70_ENABLED;
    resetRuntime();
    expect(rewriteOf(proxy(req(G70_PATH, cookieFor(TOKEN_E))))).toContain('/g70-belum-aktif');
  });
  it('/g70-belum-aktif bersifat publik', () => {
    expect(rewriteOf(proxy(new NextRequest('https://insight.test/g70-belum-aktif')))).toBeNull();
  });
});
