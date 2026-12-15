import { errorResponse } from '@/lib/prodplan-guard';
import { handleLogout } from '@/lib/prodplan-login';
import { getConfig, getKey } from '@/lib/runtime';

export const dynamic = 'force-dynamic';

/**
 * `POST /api/prodplan/logout` (docs/04 §30.17.2): akhiri sesi ESB di prodplan, hapus cookie, kembali ke halaman masuk.
 * Mode `insight` (§30.18.2): tidak ada sesi ESB (keluar = `/logout` Insight biasa) -> 404.
 */
export async function POST(req: Request): Promise<Response> {
  const cfg = getConfig();
  if (cfg.ppAuthMode === 'insight') return errorResponse(404, 'not_found');
  return handleLogout(req, { enabled: cfg.ppEnabled, pp: { baseUrl: cfg.ppEnabled ? cfg.ppUrl : null, key: getKey('ppassert') } });
}
