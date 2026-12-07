/**
 * Identitas modul Produksi pada mode `insight` (docs/04 §30.18.2, ADR-051 A3). Murni (tanpa I/O).
 *
 * Mode `insight`: gerbang = sesi Insight `eis3` + `ppAccessDenial` (lib/prodplan-access.ts); identitas ke prodplan = asersi
 * `ppa3` yang dibuat dari sesi terverifikasi (lib/prodplan-token.ts). Tidak ada sesi ESB, tidak ada `GET /v1/session`: tampilan
 * sesi (`SessionView`) disusun dari klaim Odoo. Nama brand/lingkungan datang dari `GET /v1/meta`.
 *
 * `PpCaller` = pemanggil prodplan: string = `sid` sesi ESB (mode `esb`, asersi `ppa2`), objek = aktor Insight (mode `insight`).
 */
import { esbCodesOf, ppRolesOf } from './claims';
import type { SessionView } from './prodplan-session';
import type { InsightActor } from './prodplan-token';

export type PpCaller = string | InsightActor;

export const isInsightCaller = (c: PpCaller): c is InsightActor => typeof c !== 'string';

export interface InsightSessionLike {
  sub: number;
  name: string;
  codes: readonly string[];
  roles: readonly string[];
  exp?: number;
}

/** Klaim ppa3 dari sesi: codes ∩ ESB_CODES dan roles ∩ PP_ROLES (urut naik), uid Odoo, nama tampilan (<= 64 code point). */
export function insightActorOf(s: InsightSessionLike): InsightActor {
  const name = Array.from(s.name).slice(0, 64).join('');
  return {
    sub: s.sub,
    name: name === '' ? '-' : name,
    codes: [...esbCodesOf(s.codes)].sort(),
    roles: [...ppRolesOf(s.roles)].sort(),
  };
}

/** `SessionView` sintetis untuk mode `insight` (tanpa panggilan prodplan). `actor_id` tidak diketahui (id aktor prodplan != uid Odoo). */
export function insightViewOf(s: InsightSessionLike): SessionView {
  const a = insightActorOf(s);
  return {
    name: a.name,
    esb_env: 'unknown',
    esb_brand: '',
    company_code: a.codes[0] ?? '',
    roles: [...ppRolesOf(a.roles)],
    doc_access: { insert: [], delete: [] },
    branches: [],
    expires_at_sec: typeof s.exp === 'number' ? s.exp : null,
    actor_id: null,
  };
}
