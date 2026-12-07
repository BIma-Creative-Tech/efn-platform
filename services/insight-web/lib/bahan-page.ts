/**
 * Pintu masuk halaman `/bahan` (server-only; docs/04 §35.5): lapis kedua pemeriksaan akses (setelah proxy.ts), validasi filter
 * global dari URL (hanya ESB: `pt=SMD` ditolak sebagai tidak valid), dan konteks query. Penolakan = redirect ke halaman
 * informasi ramah. Cakupan data selalu dari SESI (sig3), bukan dari URL. `canValue` (Rupiah) ditentukan di sini dari peran sesi,
 * lalu dipakai memilih query (lib/bahan.ts `bahanQueryNames`).
 */
import 'server-only';
import { redirect } from 'next/navigation';
import { requireSession } from './auth';
import { BAHAN_DENIAL_PATH, BAHAN_PATH, bahanCanSeeValue, bahanRouteDenial } from './bahan-access';
import { esbCodesOf } from './claims';
import { parseFilters, type RawParams } from './filters';
import type { Ctx } from './loaders';
import { getConfig } from './runtime';

export type BahanSearchParams = Promise<Record<string, string | string[] | undefined>>;

export interface BahanPage {
  ctx: Ctx;
  /** true bila param filter global ditolak/diganti bawaan. */
  adjusted: boolean;
  raw: Record<string, string | string[] | undefined>;
  /** Persona exec: kolom Rupiah boleh diambil. */
  canValue: boolean;
}

export async function bahanPage(searchParams: BahanSearchParams): Promise<BahanPage> {
  const session = await requireSession();
  const denial = bahanRouteDenial(BAHAN_PATH, session, { materialEnabled: getConfig().materialEnabled });
  if (denial) redirect(BAHAN_DENIAL_PATH[denial]);
  const raw = await searchParams;
  const { filters, prev, adjusted } = parseFilters(raw as RawParams, esbCodesOf(session.codes), new Date());
  return { ctx: { session, filters, prev }, adjusted, raw, canValue: bahanCanSeeValue(session.roles) };
}
