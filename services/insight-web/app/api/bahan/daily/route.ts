import { API_CSP } from '@/lib/csp';
import { authFromRequest } from '@/lib/auth';
import { BAHAN_PATH, bahanCanSeeValue, bahanRouteDenial } from '@/lib/bahan-access';
import { bahanQueryNames, latestDay, pivotCsv, pivotDaily, toDailyRow } from '@/lib/bahan';
import { esbCodesOf } from '@/lib/claims';
import { parseFilters } from '@/lib/filters';
import { run, settle, type Ctx } from '@/lib/loaders';
import { log } from '@/lib/log';
import { getConfig, getExportLimiter } from '@/lib/runtime';

export const dynamic = 'force-dynamic';

const BASE: Record<string, string> = {
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'Content-Security-Policy': API_CSP,
};

const empty = (status: number, extra: Record<string, string> = {}): Response => new Response(null, { status, headers: { ...BASE, ...extra } });

type Raw = Record<string, unknown>;

/**
 * Unduh CSV pivot "Kebutuhan harian" (docs/04 §35.5, G71). Akses = aturan `/bahan` (flag, sesi eis3, kode ESB, tanpa cabang,
 * exec atau peran PP); kolom Rupiah hanya bila exec (query dipilih di server, L-288). Filter = query string yang sama dengan
 * halaman (`pt`, `branch`). Jatah dan semaphore = ekspor CSV lain (SEC-189). Galat/otorisasi gagal -> status saja.
 */
export async function GET(req: Request): Promise<Response> {
  const auth = authFromRequest(req);
  if (auth.status === 'disabled' || auth.status === 'misconfigured') return empty(503);
  if (auth.status !== 'ok') return empty(401);

  const denial = bahanRouteDenial(BAHAN_PATH, auth.session, { materialEnabled: getConfig().materialEnabled });
  if (denial === 'bahan-belum-aktif') return empty(404);
  if (denial === 'buka-ulang') return empty(401);
  if (denial) return empty(403);

  const rl = getExportLimiter().hit(String(auth.session.sub), Date.now());
  if (!rl.allowed) {
    log('warn', 'export', { table: 'bahan-daily', sub: auth.session.sub, code: 'rate_limited', retry_after: rl.retryAfterSec });
    return empty(429, { 'Retry-After': String(rl.retryAfterSec) });
  }

  const canValue = bahanCanSeeValue(auth.session.roles);
  const names = bahanQueryNames(canValue);
  const { filters, prev } = parseFilters(new URL(req.url).searchParams, esbCodesOf(auth.session.codes), new Date());
  const c: Ctx = { session: auth.session, filters, prev, pool: 'export' };
  const audit = { table: 'bahan-daily', query: names.daily, pt: filters.pt.join(','), branch: filters.branch.length, sub: auth.session.sub };
  const res = await settle(run<Raw>(names.daily, c));
  if (!res.ok) {
    log('error', 'export', { ...audit, ref: res.ref });
    return empty(res.reason === 'rate_limited' ? 429 : 500);
  }

  const daily = res.data.map((r) => toDailyRow(r, canValue));
  const pivot = pivotDaily(daily, canValue);
  const body = pivotCsv(pivot);
  const last = latestDay(daily) ?? 'kosong';
  log('info', 'export', { ...audit, rows: pivot.rows.length });
  return new Response(body, {
    status: 200,
    headers: {
      ...BASE,
      'Content-Type': 'text/csv; charset=utf-8',
      'Content-Disposition': `attachment; filename="efn-insight-kebutuhan-bahan-harian-${last}.csv"`,
    },
  });
}
