/**
 * Satu-satunya pemanggil API prodplan (docs/04 §30.1, §30.12; ADR-051 §2.3; ADR-041 §3.7). Server-only.
 *
 * - Tujuan: sidecar ghostunnel client di loopback (`http://127.0.0.1:7443`, lib/config.ts parsePpUrl). TLS/mTLS ke
 *   `prodplan-tls` dipegang sidecar; kunci TLS tidak ada di proses Node.
 * - Setiap request membawa `X-EFN-Actor: ppa2...` yang membawa `sid` (isi cookie `__Host-epp`), terikat method +
 *   path(+query) + hash body, umur 60 detik (lib/prodplan-token.ts, §30.17.7). Identitas/peran/cabang hanya dari sesi prodplan.
 * - Timeout 15 detik (§30.12). Galat dipetakan ke pesan Indonesia tanpa detail internal (lib/prodplan-errors.ts).
 * - Tidak mengikuti redirect. Tidak mencatat body (login memuat password), header aktor, sid, atau query ke log.
 */
import 'server-only';
import { cache } from 'react';
import { log } from './log';
import { getConfig, getKey } from './runtime';
import { mapPpError, type PpErrorBody } from './prodplan-errors';
import { insightViewOf, isInsightCaller, type PpCaller } from './prodplan-insight';
import { parseSessionView, type SessionView } from './prodplan-session';
import { ACTOR_HEADER, ActorError, isValidActorPath, signActor, signActorV3, type ActorSession, type InsightActor } from './prodplan-token';

/** Pemanggil: sesi ESB (`{sid}` -> ppa2, mode `esb`) atau aktor Insight (`{actor}` -> ppa3, mode `insight`). */
export type PpSession = ActorSession | { actor: InsightActor };

export const PP_TIMEOUT_MS = 15_000;
/** Batas ukuran respons yang dibaca (rencana besar + pratinjau): 8 MB. */
export const PP_MAX_RESPONSE_BYTES = 8 * 1024 * 1024;

export type PpResult<T> = { ok: true; status: number; data: T } | { ok: false; status: number; error: PpErrorBody };

export interface PpDeps {
  /** URL dasar sidecar; null = fitur nonaktif. */
  baseUrl: string | null;
  /** prodplan_assert_key (hex >= 64); null = tidak terbaca. */
  key: string | null;
  fetchFn?: typeof fetch;
  now?: () => number;
  timeoutMs?: number;
}

const localError = (status: number, code: string): PpResult<never> => ({ ok: false, status, error: mapPpError(status, { error: { code } }) });

/** Inti tanpa akses runtime (dapat diuji dengan fetch palsu). `bh` asersi = hash badan yang dikirim. */
export function ppCall(
  session: PpSession,
  method: 'GET' | 'POST' | 'PUT' | 'DELETE',
  path: string,
  body: Record<string, unknown> | undefined,
  deps: PpDeps,
): Promise<PpResult<unknown>> {
  const bodyStr = body === undefined ? '' : JSON.stringify(body);
  return ppSend(session, method, path, bodyStr, bodyStr, deps);
}

/**
 * Login (`POST /v1/session`, §30.17.18): badan memuat password, jadi `bh` asersi = hash NONCE `n` saja (bukan hash
 * badan). Password tidak pernah masuk ke fungsi hash; prodplan mencocokkan `bh` dengan `n` di badan.
 */
export function ppLogin(body: { username: string; password: string; n: string; c: string }, deps: PpDeps): Promise<PpResult<unknown>> {
  return ppSend({ sid: '' }, 'POST', '/v1/session', JSON.stringify(body), body.n, deps);
}

async function ppSend(
  session: PpSession,
  method: 'GET' | 'POST' | 'PUT' | 'DELETE',
  path: string,
  bodyStr: string,
  signed: string,
  deps: PpDeps,
): Promise<PpResult<unknown>> {
  if (!deps.baseUrl) return localError(503, 'disabled');
  if (!deps.key) {
    log('error', 'prodplan_client', { code: 'key_missing' });
    return localError(503, 'disabled');
  }
  if (!isValidActorPath(path)) return localError(400, 'bad_input');

  const nowMs = (deps.now ?? Date.now)();
  let actor: string;
  try {
    const nowSec = Math.floor(nowMs / 1000);
    actor =
      'actor' in session
        ? signActorV3({ actor: session.actor, method, path, body: signed, key: deps.key, nowSec })
        : signActor({ session, method, path, body: signed, key: deps.key, nowSec });
  } catch (e) {
    // sid tidak sah / path-method tidak sah / kunci rusak: fail closed, tanpa menyebut nilai apa pun.
    log('warn', 'prodplan_client', { code: e instanceof ActorError ? e.reason : 'actor_error' });
    return localError(e instanceof ActorError && e.reason === 'bad_sid' ? 401 : 403, e instanceof ActorError && e.reason === 'bad_sid' ? 'session_expired' : 'forbidden');
  }

  const headers: Record<string, string> = { Accept: 'application/json', [ACTOR_HEADER]: actor };
  if (bodyStr !== '') headers['Content-Type'] = 'application/json';

  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), deps.timeoutMs ?? PP_TIMEOUT_MS);
  const t0 = Date.now();
  try {
    const res = await (deps.fetchFn ?? fetch)(`${deps.baseUrl}${path}`, {
      method,
      headers,
      body: bodyStr === '' ? undefined : bodyStr,
      signal: ctl.signal,
      cache: 'no-store',
      redirect: 'error',
    });
    const text = await readLimited(res);
    let parsed: unknown = null;
    if (text !== null && text !== '') {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = undefined;
      }
    }
    const ms = Date.now() - t0;
    if (text === null) {
      log('warn', 'prodplan_client', { code: 'response_too_large', status: res.status, ms });
      return localError(502, 'bad_response');
    }
    if (res.ok) {
      if (parsed === undefined) {
        log('warn', 'prodplan_client', { code: 'bad_json', status: res.status, ms });
        return localError(502, 'bad_response');
      }
      return { ok: true, status: res.status, data: parsed };
    }
    const error = mapPpError(res.status, parsed);
    log('info', 'prodplan_client', { method, status: res.status, code: error.code, ms });
    return { ok: false, status: res.status, error };
  } catch (e) {
    const aborted = e instanceof Error && e.name === 'AbortError';
    log('warn', 'prodplan_client', { method, code: aborted ? 'timeout' : 'unreachable', ms: Date.now() - t0 });
    return localError(aborted ? 504 : 502, aborted ? 'timeout' : 'unreachable');
  } finally {
    clearTimeout(timer);
  }
}

/** Baca badan maksimum PP_MAX_RESPONSE_BYTES; null bila melebihi batas. */
async function readLimited(res: Response): Promise<string | null> {
  const len = Number(res.headers.get('content-length') ?? '0');
  if (Number.isFinite(len) && len > PP_MAX_RESPONSE_BYTES) return null;
  const text = await res.text();
  return Buffer.byteLength(text, 'utf8') > PP_MAX_RESPONSE_BYTES ? null : text;
}

/**
 * Pemanggil bertenaga runtime: baca konfigurasi + kunci dari file secret. `caller` = `sid` (isi cookie `__Host-epp`; '' hanya
 * login/meta, mode `esb`) atau aktor Insight (mode `insight`, asersi ppa3).
 */
export function ppRequest(
  caller: PpCaller,
  method: 'GET' | 'POST' | 'PUT' | 'DELETE',
  path: string,
  body?: Record<string, unknown>,
): Promise<PpResult<unknown>> {
  const cfg = getConfig();
  const session: PpSession = isInsightCaller(caller) ? { actor: caller } : { sid: caller };
  return ppCall(session, method, path, body, { baseUrl: cfg.ppEnabled ? cfg.ppUrl : null, key: getKey('ppassert') });
}

type SessionViewResult = { ok: true; view: SessionView } | { ok: false; status: number; error: PpErrorBody };

/** Mode `esb`: `GET /v1/session` (tanpa panggilan ESB), dedup per render. */
const ppEsbSessionView = cache(async (sid: string): Promise<SessionViewResult> => {
  const res = await ppRequest(sid, 'GET', '/v1/session');
  if (!res.ok) return { ok: false, status: res.status, error: res.error };
  const view = parseSessionView(res.data);
  return view ? { ok: true, view } : { ok: false, status: 502, error: mapPpError(502, { error: { code: 'bad_response' } }) };
});

/**
 * Tampilan sesi: mode `esb` dari prodplan; mode `insight` disusun dari klaim aktor (prodplan menolak `/v1/session*`, §30.18.2).
 * Nama/peran pada aktor insight berasal dari sesi Insight terverifikasi, bukan dari input browser.
 */
export async function ppSessionView(caller: PpCaller, exp?: number): Promise<SessionViewResult> {
  if (isInsightCaller(caller)) return { ok: true, view: insightViewOf({ ...caller, exp }) };
  return ppEsbSessionView(caller);
}

/** Pembuat query string aman (nilai kosong dibuang) untuk GET daftar. */
export function ppQuery(params: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && String(v) !== '') q.set(k, String(v));
  }
  const s = q.toString();
  return s === '' ? '' : `?${s}`;
}
