import { parseMoqSuggestQuery } from '@/lib/prodplan-actions';
import { ppCaps } from '@/lib/prodplan-access';
import { ppSessionView } from '@/lib/prodplan-client';
import { loadMoqSuggestions } from '@/lib/prodplan-data';
import { errorResponse, failResponse, guardApi, jsonResponse } from '@/lib/prodplan-guard';

export const dynamic = 'force-dynamic';

const STATUS_BY_CODE: Record<string, number> = {
  bad_input: 422,
  invalid_request: 422,
  forbidden: 403,
  actor_invalid: 401,
  session_expired: 401,
  branch_forbidden: 403,
  esb_access_missing: 403,
  rate_limited: 429,
  disabled: 503,
  not_found: 404,
  esb_unavailable: 502,
  call_budget_exceeded: 503,
};

/**
 * `GET /api/prodplan/moq-suggestions?brand=&codes=A,B` (docs/04 §30.18.7 `GET /v1/moq-suggestions`): saran MOQ untuk 1..50
 * produk pesanan. Sinkron di prodplan (maks 300 panggilan ESB per request), jadi hanya planner/gudang (peran PP mana pun) dan
 * dibatasi pembaca. Hanya `brand` dan `codes` yang divalidasi dan diteruskan.
 */
export async function GET(req: Request): Promise<Response> {
  const g = await guardApi(req, 'read');
  if (!g.ok) return g.response;
  const sess = await ppSessionView(g.caller, g.exp);
  if (!sess.ok) return failResponse(sess);
  const caps = ppCaps(sess.view.roles);
  if (!caps.planner && !caps.warehouse) return errorResponse(403, 'forbidden');
  const sp = new URL(req.url).searchParams;
  const parsed = parseMoqSuggestQuery(sp.get('brand'), sp.get('codes'));
  if (!parsed) return errorResponse(422, 'bad_input', {}, { fields: ['codes'] });
  const res = await loadMoqSuggestions(g.caller, parsed.brand, parsed.codes);
  if (!res.ok) return failResponse({ status: STATUS_BY_CODE[res.error.code] ?? 502, error: res.error });
  return jsonResponse(200, { ok: true, data: { items: res.data } });
}
