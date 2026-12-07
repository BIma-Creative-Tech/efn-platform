/**
 * Pintu masuk halaman `/anomalies` (G70; server-only; docs/04 §34): lapis kedua pemeriksaan akses (setelah proxy.ts), validasi
 * filter global dari URL (hanya ESB), dan konteks query. Cakupan data selalu dari SESI (sig3), bukan dari URL; sesi ber-cabang
 * (kepala toko, kelas BR) dipotong ke `brs` sesi sehingga halaman tidak pernah menawarkan atau meminta cabang di luar cakupan
 * (lapis ketiga = row policy kelas BR di ClickHouse). Penolakan = redirect ke halaman informasi ramah.
 */
import 'server-only';
import { redirect } from 'next/navigation';
import { requireSession } from './auth';
import { esbCodesOf } from './claims';
import { FNB_DENIAL_PATH, isBranchScoped } from './fnb-personas';
import { clampBranches, G70_DISABLED_PATH, G70_PATH, g70RouteDenial } from './g70-access';
import { parseFilters, type RawParams } from './filters';
import type { Ctx } from './loaders';
import { getConfig } from './runtime';

export type G70SearchParams = Promise<Record<string, string | string[] | undefined>>;

export interface G70Page {
  ctx: Ctx;
  /** true bila param filter global ditolak/diganti bawaan. */
  adjusted: boolean;
  raw: Record<string, string | string[] | undefined>;
  /** Sesi ber-cabang: halaman tidak punya FilterBar global dan memakai formulir tanggal sendiri. */
  branched: boolean;
}

export async function g70Page(searchParams: G70SearchParams): Promise<G70Page> {
  const session = await requireSession();
  const cfg = getConfig();
  const denial = g70RouteDenial(G70_PATH, session, { g70Enabled: cfg.g70Enabled });
  if (denial) redirect(denial === 'g70-belum-aktif' ? G70_DISABLED_PATH : FNB_DENIAL_PATH[denial]);
  const raw = await searchParams;
  const parsed = parseFilters(raw as RawParams, esbCodesOf(session.codes), new Date());
  const clamp = clampBranches(parsed.filters.branch, session.brs);
  const filters = { ...parsed.filters, branch: clamp.branch };
  return {
    ctx: { session, filters, prev: parsed.prev },
    adjusted: parsed.adjusted || clamp.adjusted,
    raw,
    branched: isBranchScoped(session),
  };
}
