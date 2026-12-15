/**
 * Lapis kedua gerbang `/produksi*` untuk halaman (server-only). Bergantung `PRODPLAN_AUTH_MODE`:
 *  - `esb` (docs/04 §30.17.2): sesi ESB, bukan grup Odoo: flag aktif -> cookie `__Host-epp` sah -> `GET /v1/session` (tanpa
 *    panggilan ESB). Tidak ada cookie/kedaluwarsa -> halaman masuk. Cookie sesi Odoo tidak dibaca.
 *  - `insight` (§30.18.2): sesi Insight `eis3` (requireSession) + `ppAccessDenial`; identitas = aktor dari klaim sesi (asersi
 *    ppa3). Cookie `__Host-epp` tidak dibaca.
 * Lapis pertama = proxy.ts; route handler API memakai lib/prodplan-guard.ts.
 */
import 'server-only';
import { cookies } from 'next/headers';
import { notFound, redirect } from 'next/navigation';
import { requireSession } from './auth';
import { PP_DENIAL_PATH, ppAccessDenial, ppCaps, type PpCaps } from './prodplan-access';
import { ppSessionView } from './prodplan-client';
import { insightActorOf, type PpCaller } from './prodplan-insight';
import { PP_COOKIE, isPpSid, type SessionView } from './prodplan-session';
import { getConfig } from './runtime';
import type { Session } from './session';

/** Route handler yang menghapus cookie lalu mengalihkan ke `/produksi/masuk?e=expired` (render tidak bisa menulis cookie). Mode `esb` saja. */
export const PP_EXPIRED_PATH = '/api/prodplan/expired';

export interface PpPageSession {
  /** Pemanggil prodplan: sid ESB (mode `esb`) atau aktor Insight (mode `insight`). */
  caller: PpCaller;
  view: SessionView;
  caps: PpCaps;
  /** Mode proses saat ini. */
  mode: 'esb' | 'insight';
  /** Sesi Insight terverifikasi (hanya mode `insight`): dipakai halaman yang membaca ClickHouse (forecast). */
  insight: Session | null;
}

export async function requirePpSession(): Promise<PpPageSession> {
  const cfg = getConfig();
  if (!cfg.ppEnabled) redirect('/pp-belum-aktif');
  if (cfg.ppAuthMode === 'insight') {
    const session = await requireSession();
    const denial = ppAccessDenial(session, cfg.ppEnabled);
    if (denial) redirect(PP_DENIAL_PATH[denial]);
    const caller = insightActorOf(session);
    const res = await ppSessionView(caller, session.exp);
    if (!res.ok) redirect('/belum-aktif');
    return { caller, view: res.view, caps: ppCaps(res.view.roles), mode: 'insight', insight: session };
  }
  const raw = (await cookies()).get(PP_COOKIE)?.value;
  if (!isPpSid(raw)) redirect('/produksi/masuk');
  const res = await ppSessionView(raw);
  if (!res.ok) {
    if (res.error.code === 'session_expired') redirect(PP_EXPIRED_PATH);
    redirect('/produksi/masuk?e=unavailable');
  }
  return { caller: raw, view: res.view, caps: ppCaps(res.view.roles), mode: 'esb', insight: null };
}

/** Halaman masuk ESB tidak ada di mode `insight` (§30.18.2): 404. */
export function assertEsbLoginMode(): void {
  if (getConfig().ppAuthMode === 'insight') notFound();
}

/**
 * Pemuat data yang dibalas `session_expired` di tengah render (sesi habis antara layout dan halaman) -> masuk ulang.
 * Mode `insight` tidak punya sesi ESB: sesi Insight yang habis -> `/sesi-berakhir`.
 */
export function redirectIfExpired(load: { ok: boolean; error?: { code: string } }): void {
  if (getConfig().ppAuthMode === 'insight') return;
  if (!load.ok && load.error?.code === 'session_expired') redirect(PP_EXPIRED_PATH);
}

/**
 * Mode tidak cocok (§30.18.2, ADR-051 §9.4 butir 1): prodplan membalas 401 `actor_invalid` untuk asersi dari mode lain, dan
 * `GET /v1/meta` memuat `auth_mode` untuk diagnosis. True = tampilkan pesan konfigurasi, bukan halaman.
 */
export function modeMismatch(mode: 'esb' | 'insight', meta: { ok: true; data: { auth_mode: string | null } } | { ok: false; error: { code: string } }): boolean {
  if (!meta.ok) return meta.error.code === 'actor_invalid';
  return meta.data.auth_mode !== null && meta.data.auth_mode !== mode;
}

export type SearchParams = Promise<Record<string, string | string[] | undefined>>;

/** Nilai pertama parameter query sebagai string (atau undefined). */
export function firstParam(raw: Record<string, string | string[] | undefined>, key: string): string | undefined {
  const v = raw[key];
  const s = Array.isArray(v) ? v[0] : v;
  return typeof s === 'string' ? s : undefined;
}
