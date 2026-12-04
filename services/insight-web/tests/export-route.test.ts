/**
 * Route ekspor CSV (SEC-189 batas 5 / 10 menit per sub, pool 'export'; SEC-194 log audit). auth, loaders, runtime di-mock.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

const { loaderFn, authFn, flags } = vi.hoisted(() => ({ loaderFn: vi.fn(), authFn: vi.fn(), flags: { g70: true } }));

vi.mock('@/lib/auth', () => ({ authFromRequest: authFn }));
vi.mock('@/lib/runtime', async () => {
  const { RateLimiter } = await import('@/lib/rate-limit');
  const l = new RateLimiter(5, 600_000);
  return { getExportLimiter: () => l, getConfig: () => ({ g70Enabled: flags.g70 }) };
});
vi.mock('@/lib/loaders', () => ({
  TABLE_LOADERS: { 'branch-rank': (c: unknown) => loaderFn(c), 'anom-date-shift': (c: unknown) => loaderFn(c) },
  TABLE_QUERIES: { 'branch-rank': 'exec_branch_rank', 'anom-date-shift': 'anom_date_shift' },
  settle: async (p: Promise<unknown>) => ({ ok: true, data: await p }),
}));

import { GET } from '@/app/api/export/[name]/route';

const session = (sub: number, brs: string[] = []) => ({ sub, name: 'Budi Rahasia', codes: ['PB'], cids: [1], roles: ['user'], brs, iat: 1, exp: 2 });
const asUser = (sub: number) => authFn.mockReturnValue({ status: 'ok', session: session(sub) });
const call = (name = 'branch-rank') =>
  GET(new Request(`https://insight.test/api/export/${name}?from=2020-01-01&to=2020-01-31`, { headers: { cookie: '__Host-eis=RAHASIA' } }), {
    params: Promise.resolve({ name }),
  });

afterEach(() => {
  vi.restoreAllMocks();
  loaderFn.mockReset();
  authFn.mockReset();
  flags.g70 = true;
});

function rowsFixture() {
  loaderFn.mockResolvedValue([
    { branch_key: 'pb:1', branch_label: '=Cabang A', company_code: 'PB', net_sales: 1000, trx: 2, avg_trx: 500, hpp_pct: 30 },
  ]);
}

describe('GET /api/export/<tabel>', () => {
  it('5 ekspor lolos, ke-6 -> 429 + Retry-After; pengguna lain tidak terdampak', async () => {
    rowsFixture();
    asUser(101);
    for (let i = 0; i < 5; i += 1) expect((await call()).status).toBe(200);
    const over = await call();
    expect(over.status).toBe(429);
    expect(Number(over.headers.get('retry-after'))).toBeGreaterThanOrEqual(1);
    expect(await over.text()).toBe('');
    expect(loaderFn).toHaveBeenCalledTimes(5);
    asUser(102);
    expect((await call()).status).toBe(200);
  });

  it('G52: sesi ber-cabang (kepala toko F&B) ditolak 403 tanpa memuat data', async () => {
    rowsFixture();
    authFn.mockReturnValue({ status: 'ok', session: { ...session(103, ['pb:7']), roles: ['store', 'user'] } });
    expect((await call()).status).toBe(403);
    expect(loaderFn).not.toHaveBeenCalled();
  });

  describe('G70: tabel anom-*', () => {
    const anomRows = () =>
      loaderFn.mockResolvedValue([
        { business_date: '2026-11-27', esb_sales_date: '2026-11-26', branch_name: 'Cabang Uji', bill_num: 'X0001', visit_purpose_name: 'Dine In', ts_in: '2026-11-27 01:00:00', ts_out: '2026-11-27 02:00:00', grand_total: 1000, payment_total: 1000 },
      ]);
    const branchSession = (sub: number) => ({ status: 'ok', session: { ...session(sub, ['ok:7']), v: 3, roles: ['store', 'user'], codes: ['OK'] } });

    it('flag G70 mati -> 403 tanpa memuat data (juga untuk sesi tanpa cabang)', async () => {
      anomRows();
      flags.g70 = false;
      authFn.mockReturnValue({ status: 'ok', session: { ...session(201), v: 3 } });
      expect((await call('anom-date-shift')).status).toBe(403);
      flags.g70 = true;
      expect(loaderFn).not.toHaveBeenCalled();
    });

    it('sesi ber-cabang BOLEH mengekspor tabel anom-* (flag aktif); filter cabang dipotong ke brs sesi', async () => {
      anomRows();
      authFn.mockReturnValue(branchSession(202));
      const res = await GET(
        new Request('https://insight.test/api/export/anom-date-shift?from=2020-01-01&to=2020-01-31&branch=ok:7,ok:9', { headers: { cookie: '__Host-eis=RAHASIA' } }),
        { params: Promise.resolve({ name: 'anom-date-shift' }) },
      );
      expect(res.status).toBe(200);
      expect(res.headers.get('content-disposition')).toContain('anomali-tanggal-bergeser');
      expect(loaderFn.mock.calls[0][0]).toMatchObject({ pool: 'export', filters: { branch: ['ok:7'] } });
      expect(await res.text()).toContain('Cabang Uji');
    });

    it('sesi < eis3 -> 403; tabel non-anom tetap 403 untuk sesi ber-cabang', async () => {
      anomRows();
      authFn.mockReturnValue({ status: 'ok', session: { ...session(203), v: 2 } });
      expect((await call('anom-date-shift')).status).toBe(403);
      authFn.mockReturnValue(branchSession(204));
      expect((await call('branch-rank')).status).toBe(403);
      expect(loaderFn).not.toHaveBeenCalled();
    });
  });

  it('CSV: header, escape formula (C3), pool ekspor dipakai pemuat', async () => {
    rowsFixture();
    asUser(103);
    const res = await call();
    expect(res.headers.get('content-type')).toBe('text/csv; charset=utf-8');
    expect(res.headers.get('content-disposition')).toContain('efn-insight-peringkat-cabang-2020-01-01_2020-01-31.csv');
    expect(res.headers.get('cache-control')).toBe('no-store');
    expect(await res.text()).toContain("'=Cabang A");
    expect(loaderFn.mock.calls[0][0]).toMatchObject({ pool: 'export' });
  });

  it('tidak berwenang / dimatikan / tabel tak dikenal ditolak SEBELUM menghabiskan jatah', async () => {
    rowsFixture();
    authFn.mockReturnValue({ status: 'unauthenticated' });
    for (let i = 0; i < 7; i += 1) expect((await call()).status).toBe(401);
    authFn.mockReturnValue({ status: 'disabled' });
    expect((await call()).status).toBe(503);
    asUser(104);
    for (let i = 0; i < 7; i += 1) expect((await call('tidak-ada')).status).toBe(404);
    for (let i = 0; i < 5; i += 1) expect((await call()).status).toBe(200);
  });

  it('log audit memuat pt, rentang, nama query, rows; tanpa nama user atau cookie (SEC-194)', async () => {
    rowsFixture();
    asUser(105);
    const spy = vi.spyOn(console, 'info').mockImplementation(() => undefined);
    await call();
    const lines = spy.mock.calls.map((c) => String(c[0]));
    const line = lines.find((l) => l.includes('"event":"export"'));
    expect(line).toBeDefined();
    const rec = JSON.parse(line as string) as Record<string, unknown>;
    expect(rec).toMatchObject({ table: 'branch-rank', query: 'exec_branch_rank', pt: 'PB', from: '2020-01-01', to: '2020-01-31', rows: 1, sub: 105 });
    expect(line).not.toContain('Budi');
    expect(line).not.toContain('RAHASIA');
    expect(line).not.toContain('name');
  });
});
