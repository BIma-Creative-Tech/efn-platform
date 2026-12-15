import { errorResponse } from '@/lib/prodplan-guard';
import { handleLogin } from '@/lib/prodplan-login';
import { getConfig, getKey, getPpLoginLimiter } from '@/lib/runtime';

export const dynamic = 'force-dynamic';

/**
 * `POST /api/prodplan/login` (docs/04 §30.17.2): form username + password ESB -> sesi `__Host-epp`. Method lain -> 405.
 * Mode `insight` (§30.18.2): tidak ada login ESB -> 404.
 */
export async function POST(req: Request): Promise<Response> {
  const cfg = getConfig();
  if (cfg.ppAuthMode === 'insight') return errorResponse(404, 'not_found');
  return handleLogin(req, {
    enabled: cfg.ppEnabled,
    pp: { baseUrl: cfg.ppEnabled ? cfg.ppUrl : null, key: getKey('ppassert') },
    limiter: getPpLoginLimiter(),
    nowMs: () => Date.now(),
  });
}
