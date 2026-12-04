/**
 * Gerbang proxy.ts untuk `/bahan` (G71, docs/04 §35.5): flag INSIGHT_MATERIAL_ENABLED (default mati, hanya "true" persis),
 * persona exec lolos, persona lain dan sesi ber-cabang ditolak, halaman informasi publik. Data sintetis saja
 * (token uji dari helpers-v3: E = exec, F = marketing, D = kepala toko ber-cabang).
 */
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { NextRequest } from 'next/server';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { proxy } from '@/proxy';
import { SESSION_COOKIE, createSessionValue } from '@/lib/session';
import { verifySsoTokenV3 } from '@/lib/token';
import { IAT, KEY, TOKEN_D, TOKEN_E, TOKEN_F } from './helpers-v3';

const SESSION_KEY = 'ef'.repeat(32);
let dir = '';
const saved: Record<string, string | undefined> = {};
const ENV_KEYS = ['INSIGHT_ENABLED', 'INSIGHT_SM_ENABLED', 'INSIGHT_FNB_PERSONA_ENABLED', 'INSIGHT_MATERIAL_ENABLED', 'INSIGHT_SESSION_KEY_FILE', 'APP_ENV', 'EFN_INSIGHT_ODOO_URL'];
const resetRuntime = (): void => {
  delete (globalThis as unknown as { __insightRuntime?: unknown }).__insightRuntime;
};

beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), 'insight-bahan-'));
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
  process.env.INSIGHT_FNB_PERSONA_ENABLED = 'false';
  process.env.INSIGHT_MATERIAL_ENABLED = 'true';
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

describe('proxy: gerbang /bahan', () => {
  it('flag aktif + exec -> lanjut (flag F&B tidak ikut menentukan)', () => {
    expect(rewriteOf(proxy(req('/bahan', cookieFor(TOKEN_E))))).toBeNull();
    expect(rewriteOf(proxy(req('/bahan?tab=abc', cookieFor(TOKEN_E))))).toBeNull();
  });

  it('flag mati/tidak "true" persis -> rewrite /bahan-belum-aktif (tanpa Location)', () => {
    for (const v of ['false', 'TRUE', '']) {
      process.env.INSIGHT_MATERIAL_ENABLED = v;
      resetRuntime();
      const res = proxy(req('/bahan', cookieFor(TOKEN_E)));
      expect(rewriteOf(res), v).toContain('/bahan-belum-aktif');
      expect(res.headers.get('location')).toBeNull();
    }
    delete process.env.INSIGHT_MATERIAL_ENABLED;
    resetRuntime();
    expect(rewriteOf(proxy(req('/bahan', cookieFor(TOKEN_E))))).toContain('/bahan-belum-aktif');
  });

  it('marketing dan kepala toko ber-cabang -> tidak-berwenang', () => {
    expect(rewriteOf(proxy(req('/bahan', cookieFor(TOKEN_F))))).toContain('/tidak-berwenang');
    expect(rewriteOf(proxy(req('/bahan', cookieFor(TOKEN_D))))).toContain('/tidak-berwenang');
  });

  it('halaman lain tidak terpengaruh flag /bahan', () => {
    process.env.INSIGHT_MATERIAL_ENABLED = 'false';
    resetRuntime();
    expect(rewriteOf(proxy(req('/sales', cookieFor(TOKEN_E))))).toBeNull();
  });

  it('/bahan-belum-aktif bersifat publik', () => {
    const res = proxy(new NextRequest('https://insight.test/bahan-belum-aktif'));
    expect(rewriteOf(res)).toBeNull();
  });
});
