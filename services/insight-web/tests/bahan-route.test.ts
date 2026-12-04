/**
 * Route unduh CSV `/api/bahan/daily` (G71, SEC-MAT-02). Route /api/* tidak lewat proxy.ts, jadi gerbang di route ini
 * satu-satunya kontrol: flag, persona/peran, sesi ber-cabang, jatah ekspor, Rupiah hanya exec (L-288), galat tanpa badan.
 * auth, loaders, runtime di-mock. Data sintetis.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { runFn, authFn, cfg } = vi.hoisted(() => ({ runFn: vi.fn(), authFn: vi.fn(), cfg: { materialEnabled: true } }));

vi.mock('@/lib/auth', () => ({ authFromRequest: authFn }));
vi.mock('@/lib/runtime', async () => {
  const { RateLimiter } = await import('@/lib/rate-limit');
  const l = new RateLimiter(5, 600_000);
  return { getExportLimiter: () => l, getConfig: () => cfg };
});
vi.mock('@/lib/loaders', () => ({
  run: (name: string, c: unknown) => runFn(name, c),
  settle: async (p: Promise<unknown>) => {
    try {
      return { ok: true, data: await p };
    } catch {
      return { ok: false, ref: 'ref-uji' };
    }
  },
}));

import { GET } from '@/app/api/bahan/daily/route';

const session = (sub: number, roles: string[], brs: string[] = [], v = 3) => ({ sub, name: 'Budi Rahasia', codes: ['PB'], cids: [1], roles, brs, v, iat: 1, exp: 2 });
const as = (sub: number, roles: string[], brs: string[] = []) => authFn.mockReturnValue({ status: 'ok', session: session(sub, roles, brs) });
const call = () => GET(new Request('https://insight.test/api/bahan/daily?pt=PB', { headers: { cookie: '__Host-eis=RAHASIA' } }));

const ROWS = [{ brand: 'aa', company_code: 'PB', material_code: 'M1', name_text: 'Bahan A', uom: 'GR', day: '2026-11-30', qty_sum: 5, value_sum: 987654 }];

beforeEach(() => {
  cfg.materialEnabled = true;
  runFn.mockResolvedValue(ROWS);
});
afterEach(() => {
  vi.restoreAllMocks();
  runFn.mockReset();
  authFn.mockReset();
});

describe('GET /api/bahan/daily', () => {
  it('flag mati -> 404 tanpa memuat data', async () => {
    cfg.materialEnabled = false;
    as(201, ['exec', 'user']);
    const res = await call();
    expect(res.status).toBe(404);
    expect(await res.text()).toBe('');
    expect(runFn).not.toHaveBeenCalled();
  });

  it('persona marketing dan sesi ber-cabang -> 403 tanpa memuat data', async () => {
    as(202, ['marketing', 'user']);
    expect((await call()).status).toBe(403);
    as(203, ['store', 'user'], ['pb:7']);
    expect((await call()).status).toBe(403);
    as(204, ['exec', 'user'], ['pb:7']);
    expect((await call()).status).toBe(403);
    expect(runFn).not.toHaveBeenCalled();
  });

  it('tanpa sesi -> 401, dimatikan -> 503', async () => {
    authFn.mockReturnValue({ status: 'unauthenticated' });
    expect((await call()).status).toBe(401);
    authFn.mockReturnValue({ status: 'disabled' });
    expect((await call()).status).toBe(503);
    expect(runFn).not.toHaveBeenCalled();
  });

  it('peran PP -> 200, query varian non-_val, CSV tanpa kolom/nilai Rupiah', async () => {
    as(205, ['pp_planner', 'user']);
    const res = await call();
    expect(res.status).toBe(200);
    expect(res.headers.get('content-type')).toBe('text/csv; charset=utf-8');
    expect(res.headers.get('cache-control')).toBe('no-store');
    expect(runFn.mock.calls[0][0]).toBe('mat_daily');
    expect(runFn.mock.calls[0][1]).toMatchObject({ pool: 'export' });
    const csv = await res.text();
    expect(csv).toContain('Bahan A');
    expect(csv).not.toMatch(/Nilai|Rp/);
    expect(csv).not.toContain('987654');
  });

  it('exec -> 200, query varian _val, CSV memuat kolom Rupiah', async () => {
    as(206, ['exec', 'user']);
    const res = await call();
    expect(res.status).toBe(200);
    expect(runFn.mock.calls[0][0]).toBe('mat_daily_val');
    const csv = await res.text();
    expect(csv).toContain('Nilai teoretis total (Rp)');
    expect(csv).toContain('987654');
  });

  it('ekspor ke-6 dalam jendela kuota -> 429 + Retry-After; pengguna lain tidak terdampak', async () => {
    as(207, ['exec', 'user']);
    for (let i = 0; i < 5; i += 1) expect((await call()).status).toBe(200);
    const over = await call();
    expect(over.status).toBe(429);
    expect(Number(over.headers.get('retry-after'))).toBeGreaterThanOrEqual(1);
    expect(await over.text()).toBe('');
    expect(runFn).toHaveBeenCalledTimes(5);
    as(208, ['exec', 'user']);
    expect((await call()).status).toBe(200);
  });

  it('galat ClickHouse -> 500 tanpa badan detail', async () => {
    as(209, ['exec', 'user']);
    runFn.mockRejectedValue(new Error('DB::Exception host=ch-internal tabel rahasia'));
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const res = await call();
    expect(res.status).toBe(500);
    const body = await res.text();
    expect(body).toBe('');
    expect(body).not.toContain('ch-internal');
  });
});
