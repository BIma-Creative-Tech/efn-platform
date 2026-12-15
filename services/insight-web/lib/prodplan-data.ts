/**
 * Pemuat data halaman Production Order (server-only): semua data lewat API prodplan (lib/prodplan-client.ts), tidak pernah
 * ClickHouse/PostgreSQL/ESB. Setiap pemuat mengembalikan `PpLoad<T>`: data atau galat siap tampil (pesan Indonesia).
 * Parameter `caller`: mode `esb` = isi cookie `__Host-epp` (§30.17; prodplan memakai token ESB milik pengguna itu); mode
 * `insight` = aktor dari sesi Insight (§30.18; asersi ppa3, prodplan membaca ESB dengan akun service).
 */
import 'server-only';
import { cache } from 'react';
import { BOM_LIMIT, UUID_RE } from './prodplan-actions';
import { ppQuery, ppRequest, type PpResult } from './prodplan-client';
import { mapPpError, type PpErrorBody } from './prodplan-errors';
import type { PpCaller } from './prodplan-insight';
import {
  parseBoms,
  parseMeta,
  parseMoqItems,
  parseMoqSuggestions,
  parsePackRules,
  type BomItem,
  parsePlan,
  parsePlanList,
  parsePreview,
  type MoqItem,
  type MoqSuggestion,
  type PackRule,
  type PlanSummary,
  type Plan,
  type PostPhase,
  type PostPreview,
  type PpMeta,
} from './prodplan-types';

export type PpLoad<T> = { ok: true; data: T } | { ok: false; error: PpErrorBody };

const badResponse = (): PpLoad<never> => ({ ok: false, error: mapPpError(502, { error: { code: 'bad_response' } }) });

function lift<T>(res: PpResult<unknown>, parse: (raw: unknown) => T | null): PpLoad<T> {
  if (!res.ok) return { ok: false, error: res.error };
  const v = parse(res.data);
  return v === null ? badResponse() : { ok: true, data: v };
}

/** Peta janji per request render; kunci = sid atau uid aktor (objek aktor baru tiap panggilan, jadi tidak bisa jadi kunci `cache`). */
const metaStore = cache(() => new Map<string, Promise<PpLoad<PpMeta>>>());

/** Meta dimuat sekali per request render (layout + halaman memakai hasil yang sama). */
export function loadMeta(caller: PpCaller): Promise<PpLoad<PpMeta>> {
  const key = typeof caller === 'string' ? `s:${caller}` : `i:${caller.sub}`;
  const store = metaStore();
  let p = store.get(key);
  if (!p) {
    p = ppRequest(caller, 'GET', '/v1/meta').then((res) => lift(res, parseMeta));
    store.set(key, p);
  }
  return p;
}

export interface PlanListQuery {
  brand?: string;
  from?: string;
  to?: string;
  status?: string;
  limit?: number;
  offset?: number;
}

export async function loadPlans(caller: PpCaller, q: PlanListQuery): Promise<PpLoad<{ items: PlanSummary[]; count: number }>> {
  const qs = ppQuery({ brand: q.brand, from: q.from, to: q.to, status: q.status, limit: q.limit ?? 50, offset: q.offset ?? 0 });
  return lift(await ppRequest(caller, 'GET', `/v1/plans${qs}`), (raw) => parsePlanList(raw));
}

export async function loadPlan(caller: PpCaller, id: string): Promise<PpLoad<Plan>> {
  if (!UUID_RE.test(id)) return { ok: false, error: mapPpError(404, { error: { code: 'not_found' } }) };
  return lift(await ppRequest(caller, 'GET', `/v1/plans/${id}`), parsePlan);
}

export async function loadPreview(caller: PpCaller, id: string, phase: PostPhase): Promise<PpLoad<PostPreview>> {
  if (!UUID_RE.test(id)) return { ok: false, error: mapPpError(404, { error: { code: 'not_found' } }) };
  return lift(await ppRequest(caller, 'GET', `/v1/plans/${id}/post-preview${ppQuery({ phase })}`), parsePreview);
}

export async function loadBoms(caller: PpCaller, brand: string, q: string): Promise<PpLoad<BomItem[]>> {
  return lift(await ppRequest(caller, 'GET', `/v1/boms${ppQuery({ brand, q, limit: BOM_LIMIT })}`), (raw) => parseBoms(raw));
}

export async function loadPackRules(caller: PpCaller, brand: string): Promise<PpLoad<PackRule[]>> {
  return lift(await ppRequest(caller, 'GET', `/v1/pack-rules${ppQuery({ brand })}`), (raw) => parsePackRules(raw));
}

/** `GET /v1/order-moq?brand=` (§30.18.7). */
export async function loadOrderMoq(caller: PpCaller, brand: string): Promise<PpLoad<MoqItem[]>> {
  return lift(await ppRequest(caller, 'GET', `/v1/order-moq${ppQuery({ brand })}`), (raw) => parseMoqItems(raw));
}

/** `GET /v1/moq-suggestions?brand=&codes=A,B` (§30.18.7): 1..50 kode, sinkron; `codes` sudah divalidasi pemanggil. */
export async function loadMoqSuggestions(caller: PpCaller, brand: string, codes: readonly string[]): Promise<PpLoad<MoqSuggestion[]>> {
  return lift(await ppRequest(caller, 'GET', `/v1/moq-suggestions${ppQuery({ brand, codes: codes.join(',') })}`), (raw) => parseMoqSuggestions(raw));
}
