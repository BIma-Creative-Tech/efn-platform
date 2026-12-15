/**
 * Mode `insight` modul Produksi (docs/04 §30.18, ADR-051 A3): konfigurasi PRODPLAN_AUTH_MODE, gerbang proxy.ts, gerbang route API
 * (sesi Insight eis3 + ppAccessDenial; cookie `__Host-epp` tidak dibaca), asersi `ppa3` pada panggilan ke prodplan, dan route
 * login/logout/expired yang 404. Runtime NYATA (env + file kunci sementara); fetch ke sidecar palsu. Kunci sintetis.
 */
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { NextRequest } from 'next/server';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { proxy } from '@/proxy';
import { GET as expiredGET } from '@/app/api/prodplan/expired/route';
import { POST as loginPOST } from '@/app/api/prodplan/login/route';
import { POST as logoutPOST } from '@/app/api/prodplan/logout/route';
import { GET as moqGET } from '@/app/api/prodplan/moq-suggestions/route';
import { POST, PUT } from '@/app/api/prodplan/[action]/route';
import { parseConfig } from '@/lib/config';
import { ppAccessDenial } from '@/lib/prodplan-access';
import { insightActorOf, insightViewOf } from '@/lib/prodplan-insight';
import { ACTOR3_RE } from '@/lib/prodplan-token';
import { SESSION_COOKIE, createSessionValue } from '@/lib/session';
import { verifySsoTokenV3 } from '@/lib/token';
import { IAT, KEY, makeTokenV3 } from './helpers-v3';

const NOW = IAT + 10;
const never = () => false;
const SESSION_KEY = 'cd'.repeat(32);
const ASSERT_KEY = 'ab'.repeat(32);
const PLANNER = ['pp_planner', 'user'];
const WAREHOUSE = ['pp_warehouse', 'user'];
const SID = 'P'.repeat(43);

let dir = '';
const saved: Record<string, string | undefined> = {};
const ENV_KEYS = [
  'INSIGHT_ENABLED',
  'INSIGHT_SESSION_KEY_FILE',
  'PRODPLAN_ASSERT_KEY_FILE',
  'APP_ENV',
  'EFN_INSIGHT_ODOO_URL',
  'INSIGHT_PRODPLAN_ENABLED',
  'PRODPLAN_AUTH_MODE',
];

const resetRuntime = (): void => {
  delete (globalThis as unknown as { __insightRuntime?: unknown }).__insightRuntime;
};

beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), 'insight-pp-g72-'));
  writeFileSync(join(dir, 'session_key'), `${SESSION_KEY}\n`, 'ascii');
  writeFileSync(join(dir, 'assert_key'), `${ASSERT_KEY}\n`, 'ascii');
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

function setMode(mode: 'insight' | 'esb' | undefined, enabled = true): void {
  process.env.INSIGHT_ENABLED = 'true';
  process.env.INSIGHT_SESSION_KEY_FILE = join(dir, 'session_key');
  process.env.PRODPLAN_ASSERT_KEY_FILE = join(dir, 'assert_key');
  process.env.APP_ENV = 'development';
  process.env.EFN_INSIGHT_ODOO_URL = 'https://erp.test:9443';
  if (enabled) process.env.INSIGHT_PRODPLAN_ENABLED = 'true';
  else delete process.env.INSIGHT_PRODPLAN_ENABLED;
  if (mode) process.env.PRODPLAN_AUTH_MODE = mode;
  else delete process.env.PRODPLAN_AUTH_MODE;
  resetRuntime();
}

beforeEach(() => {
  setMode('insight');
  vi.spyOn(console, 'info').mockImplementation(() => undefined);
  vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

let n = 100;
function cookieFor(roles: string[], over: Record<string, unknown> = {}): string {
  n += 1;
  const t = verifySsoTokenV3(makeTokenV3({ jti: n.toString(16).padStart(32, '0'), roles, brs: [], codes: ['PB'], ...over }), KEY, NOW, never);
  if (!t.ok) throw new Error(`token tidak sah: ${t.code}`);
  return `${SESSION_COOKIE}=${createSessionValue(t.payload, SESSION_KEY, Math.floor(Date.now() / 1000))}`;
}

const epp = `__Host-epp=${SID}`;
const req = (path: string, ...cookies: string[]): NextRequest =>
  new NextRequest(`https://insight.test${path}`, { headers: cookies.length > 0 ? { cookie: cookies.join('; ') } : {} });
const rewriteOf = (res: Response): string | null => res.headers.get('x-middleware-rewrite');
const PP_PATHS = ['/produksi', '/produksi/baru', '/produksi/kemasan', '/produksi/forecast', '/produksi/0b0c0a0e-0000-4000-8000-000000000000'];

describe('config PRODPLAN_AUTH_MODE', () => {
  const base = { INSIGHT_PRODPLAN_ENABLED: 'true' };
  it('bawaan esb; insight dikenali; nilai asing = fail closed (modul mati)', () => {
    expect(parseConfig(base).ppAuthMode).toBe('esb');
    expect(parseConfig({ ...base, PRODPLAN_AUTH_MODE: 'insight' })).toMatchObject({ ppAuthMode: 'insight', ppEnabled: true, ppAuthModeInvalid: false });
    expect(parseConfig({ ...base, PRODPLAN_AUTH_MODE: 'esb' })).toMatchObject({ ppAuthMode: 'esb', ppEnabled: true });
    const bad = parseConfig({ ...base, PRODPLAN_AUTH_MODE: 'Insight' });
    expect(bad.ppAuthModeInvalid).toBe(true);
    expect(bad.ppEnabled).toBe(false);
  });
});

describe('ppAccessDenial + identitas dari sesi (mode insight)', () => {
  const s = (roles: string[], over: Record<string, unknown> = {}) => ({ v: 3, codes: ['PB'], roles, brs: [] as string[], ...over });
  it('alasan penolakan', () => {
    expect(ppAccessDenial(s(PLANNER), true)).toBeNull();
    expect(ppAccessDenial(s(PLANNER), false)).toBe('pp-belum-aktif');
    expect(ppAccessDenial(s(['user']), true)).toBe('tidak-berwenang');
    expect(ppAccessDenial(s(PLANNER, { brs: ['pb:7'] }), true)).not.toBeNull();
    expect(ppAccessDenial(s(PLANNER, { v: 2 }), true)).toBe('buka-ulang');
  });
  it('aktor hanya memuat kode ESB dan peran PP, urut naik; tampilan sesi disusun dari klaim', () => {
    const a = insightActorOf({ sub: 9, name: 'Rina', codes: ['SMD', 'PB', 'IMD'], roles: ['user', 'pp_warehouse', 'pp_planner'] });
    expect(a.codes).toEqual(['IMD', 'PB']);
    expect(a.roles).toEqual(['pp_planner', 'pp_warehouse']);
    const v = insightViewOf({ sub: 9, name: 'Rina', codes: ['PB'], roles: ['pp_planner', 'user'], exp: 1234 });
    expect(v.roles).toEqual(['pp_planner']);
    expect(v.actor_id).toBeNull();
    expect(v.expires_at_sec).toBe(1234);
  });
  it('nama kosong diganti "-" dan nama panjang dipotong 64 karakter', () => {
    expect(insightActorOf({ sub: 1, name: '', codes: ['PB'], roles: ['pp_planner'] }).name).toBe('-');
    expect(Array.from(insightActorOf({ sub: 1, name: 'x'.repeat(100), codes: ['PB'], roles: ['pp_planner'] }).name)).toHaveLength(64);
  });
});

describe('proxy.ts mode insight: /produksi* memakai sesi Insight', () => {
  it('/produksi/masuk = 404 (tidak ada halaman masuk ESB), juga bila flag mati', () => {
    expect(proxy(req('/produksi/masuk')).status).toBe(404);
    setMode('insight', false);
    expect(proxy(req('/produksi/masuk')).status).toBe(404);
  });

  it('flag mati -> /pp-belum-aktif walau sesi sah', () => {
    setMode('insight', false);
    expect(rewriteOf(proxy(req('/produksi', cookieFor(PLANNER))))).toContain('/pp-belum-aktif');
  });

  it('sesi eis3 ber-peran PP membuka semua sub-rute (termasuk forecast), tanpa __Host-epp', () => {
    const c = cookieFor(PLANNER);
    for (const p of PP_PATHS) expect(rewriteOf(proxy(req(p, c))), p).toBeNull();
    const w = cookieFor(WAREHOUSE);
    for (const p of PP_PATHS) expect(rewriteOf(proxy(req(p, w))), p).toBeNull();
  });

  it('__Host-epp saja tidak cukup -> /sesi-berakhir', () => {
    for (const p of PP_PATHS) expect(rewriteOf(proxy(req(p, epp))), p).toContain('/sesi-berakhir');
  });

  it('tanpa cookie -> /sesi-berakhir; sesi tanpa peran PP -> /tidak-berwenang', () => {
    expect(rewriteOf(proxy(req('/produksi')))).toContain('/sesi-berakhir');
    expect(rewriteOf(proxy(req('/produksi', cookieFor(['user']))))).toContain('/tidak-berwenang');
  });

  it('mode esb tetap: /produksi/masuk terbuka dan tanpa __Host-epp -> /produksi/masuk', () => {
    setMode('esb');
    expect(proxy(req('/produksi/masuk')).status).toBe(200);
    expect(rewriteOf(proxy(req('/produksi', cookieFor(PLANNER))))).toContain('/produksi/masuk');
    expect(rewriteOf(proxy(req('/produksi', epp)))).toBeNull();
  });
});

type FetchCall = { url: string; init: RequestInit };
let calls: FetchCall[] = [];
function stubFetch(status: number, body: unknown): void {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    }),
  );
}

const jsonReq = (method: 'POST' | 'PUT', action: string, body: unknown, ...cookies: string[]): [Request, { params: Promise<{ action: string }> }] => [
  new Request(`https://insight.test/api/prodplan/${action}`, {
    method,
    headers: { 'content-type': 'application/json', 'sec-fetch-site': 'same-origin', cookie: cookies.join('; ') },
    body: JSON.stringify(body),
  }),
  { params: Promise.resolve({ action }) },
];

const errCode = async (res: Response): Promise<string> => ((await res.json()) as { error: { code: string } }).error.code;

describe('route API mode insight: gerbang dan ppa3', () => {
  it('PUT order-moq oleh planner diteruskan dengan header ppa3 (11 kunci) tanpa cookie ESB', async () => {
    stubFetch(200, { product_code: 'ABC-1', moq: 5 });
    const res = await PUT(...jsonReq('PUT', 'order-moq', { brand: 'pb', product_code: 'ABC-1', moq: '5', source: 'manual' }, cookieFor(PLANNER)));
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('http://127.0.0.1:7443/v1/order-moq/pb/ABC-1');
    expect(calls[0].init.method).toBe('PUT');
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ moq: 5, source: 'manual' });
    const header = (calls[0].init.headers as Record<string, string>)['X-EFN-Actor'];
    expect(ACTOR3_RE.test(header)).toBe(true);
    const payload = JSON.parse(Buffer.from(header.split('.')[1], 'base64url').toString('utf8')) as Record<string, unknown>;
    expect(Object.keys(payload)).toEqual(['aud', 'bh', 'codes', 'exp', 'iat', 'jti', 'm', 'name', 'p', 'roles', 'sub']);
    expect(payload).toMatchObject({ aud: 'prodplan', m: 'PUT', p: '/v1/order-moq/pb/ABC-1', codes: ['PB'], roles: ['pp_planner'] });
    expect(Number.isSafeInteger(payload.sub) && (payload.sub as number) >= 1).toBe(true);
  });

  it('tidak ada panggilan GET /v1/session di mode insight (identitas dari klaim)', async () => {
    stubFetch(200, {});
    await POST(...jsonReq('POST', 'plan-submit', { id: '0b0c0a0e-1111-4222-8333-444455556666', row_version: 1 }, cookieFor(PLANNER)));
    expect(calls.every((c) => !c.url.endsWith('/v1/session'))).toBe(true);
  });

  it('hanya __Host-epp (tanpa eis3) -> 401 tanpa Set-Cookie dan tanpa memanggil prodplan', async () => {
    stubFetch(200, {});
    const res = await POST(...jsonReq('POST', 'plan-submit', { id: '0b0c0a0e-1111-4222-8333-444455556666', row_version: 1 }, epp));
    expect(res.status).toBe(401);
    expect(res.headers.get('set-cookie')).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it('peran gudang tidak boleh mengatur MOQ (403) dan prodplan tidak dipanggil', async () => {
    stubFetch(200, {});
    const res = await PUT(...jsonReq('PUT', 'order-moq', { brand: 'pb', product_code: 'ABC-1', moq: '5', source: 'manual' }, cookieFor(WAREHOUSE)));
    expect(res.status).toBe(403);
    expect(calls).toHaveLength(0);
  });

  it('sesi tanpa peran PP -> 403; flag mati -> 503', async () => {
    stubFetch(200, {});
    const body = { id: '0b0c0a0e-1111-4222-8333-444455556666', row_version: 1 };
    expect((await POST(...jsonReq('POST', 'plan-submit', body, cookieFor(['user'])))).status).toBe(403);
    setMode('insight', false);
    expect((await POST(...jsonReq('POST', 'plan-submit', body, cookieFor(PLANNER)))).status).toBe(503);
    expect(calls).toHaveLength(0);
  });

  it('lintas-origin ditolak sebelum prodplan; MOQ tidak sah = 422 tanpa panggilan', async () => {
    stubFetch(200, {});
    const c = cookieFor(PLANNER);
    const [r, ctx] = jsonReq('PUT', 'order-moq', { brand: 'pb', product_code: 'ABC-1', moq: '5', source: 'manual' }, c);
    const cross = new Request(r.url, { method: 'PUT', headers: { 'content-type': 'application/json', 'sec-fetch-site': 'cross-site', cookie: c }, body: '{}' });
    expect((await PUT(cross, ctx)).status).toBe(403);
    const bad = await PUT(...jsonReq('PUT', 'order-moq', { brand: 'pb', product_code: 'ABC-1', moq: '5000', source: 'manual' }, c));
    expect(bad.status).toBe(422);
    expect(calls).toHaveLength(0);
  });

  it('demand-forecast: baris diteruskan ke POST /v1/plans/{id}/demand-forecast; baris ganda = 422', async () => {
    stubFetch(200, { imported: { products: 1, lines: 1, rounded_lines: 0 }, rejected: [] });
    const c = cookieFor(PLANNER);
    const id = '0b0c0a0e-1111-4222-8333-444455556666';
    const line = { product_code: 'P-001', qty: '12.5', requester_branch_id: 7, forecast_date: '2026-12-08' };
    const ok = await POST(...jsonReq('POST', 'demand-forecast', { id, row_version: 3, lines: [line] }, c));
    expect(ok.status).toBe(200);
    expect(calls[0].url).toBe(`http://127.0.0.1:7443/v1/plans/${id}/demand-forecast`);
    expect(JSON.parse(String(calls[0].init.body))).toMatchObject({ row_version: 3, lines: [{ product_code: 'P-001', requester_branch_id: 7, forecast_date: '2026-12-08' }] });
    calls = [];
    const dup = await POST(...jsonReq('POST', 'demand-forecast', { id, row_version: 3, lines: [line, line] }, c));
    expect(dup.status).toBe(422);
    expect(calls).toHaveLength(0);
  });

  it('preview_mode dari prodplan dipetakan ke 403 berpesan Indonesia', async () => {
    stubFetch(403, { error: { code: 'preview_mode' } });
    const res = await POST(...jsonReq('POST', 'plan-submit', { id: '0b0c0a0e-1111-4222-8333-444455556666', row_version: 1 }, cookieFor(PLANNER)));
    expect(res.status).toBe(403);
    expect(await errCode(res)).toBe('preview_mode');
  });

  it('moq-suggestions: GET meneruskan brand + kode; >50 kode ditolak', async () => {
    stubFetch(200, []);
    const c = cookieFor(PLANNER);
    const get = (qs: string) => moqGET(new Request(`https://insight.test/api/prodplan/moq-suggestions?${qs}`, { headers: { cookie: c } }));
    const ok = await get('brand=pb&codes=A1,A2');
    expect(ok.status).toBe(200);
    expect(calls[0].url).toBe('http://127.0.0.1:7443/v1/moq-suggestions?brand=pb&codes=A1%2CA2');
    calls = [];
    const many = Array.from({ length: 51 }, (_, i) => `C${i}`).join(',');
    expect((await get(`brand=pb&codes=${many}`)).status).toBeGreaterThanOrEqual(400);
    expect(calls).toHaveLength(0);
  });
});

describe('route login/logout/expired mode insight = 404; mode esb tidak berubah', () => {
  it('404 tanpa menyentuh prodplan', async () => {
    stubFetch(200, {});
    const post = (path: string) => new Request(`https://insight.test${path}`, { method: 'POST', headers: { 'content-type': 'application/json', 'sec-fetch-site': 'same-origin' }, body: '{}' });
    expect((await loginPOST(post('/api/prodplan/login'))).status).toBe(404);
    expect((await logoutPOST(post('/api/prodplan/logout'))).status).toBe(404);
    expect((await expiredGET(new Request('https://insight.test/api/prodplan/expired'))).status).toBe(404);
    expect(calls).toHaveLength(0);
  });

  it('mode esb: login tanpa badan sah bukan 404', async () => {
    setMode('esb');
    stubFetch(200, {});
    const res = await loginPOST(new Request('https://insight.test/api/prodplan/login', { method: 'POST', headers: { 'content-type': 'application/json', 'sec-fetch-site': 'same-origin' }, body: '{}' }));
    expect(res.status).not.toBe(404);
  });
});
