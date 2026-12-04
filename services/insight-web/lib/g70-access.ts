/**
 * Akses halaman Anomali Penjualan (`/anomalies`; G70, docs/04 §34, ADR-040/041 amandemen G70, Proposed). Murni (tanpa I/O):
 * dipakai proxy.ts (lapis pertama), halaman (lapis kedua, lib/g70-page.ts), navGroups, ekspor CSV, dan test.
 *
 * Aturan (urutan): flag INSIGHT_G70_ENABLED -> sesi eis3 -> kode ESB. Berbeda dari G68: sesi ber-cabang (kepala toko, kelas BR)
 * BOLEH masuk; cakupan cabangnya ditegakkan row policy kelas BR di ClickHouse (lapis ketiga) dan dipotong lagi di
 * lib/g70-page.ts. Eksekutif / Finance melihat semua cabang dalam cakupan PT sesi.
 */
import { esbCodesOf } from './claims';
import type { FnbDenial, FnbSessionLike } from './fnb-personas';
import type { NavItem } from './page-filters';

export const G70_PATH = '/anomalies';

export type G70Denial = 'g70-belum-aktif' | FnbDenial;

/** Halaman informasi publik tujuan rewrite/redirect saat flag mati (penolakan lain memakai FNB_DENIAL_PATH). */
export const G70_DISABLED_PATH = '/g70-belum-aktif';

export const G70_NAV: NavItem = { href: G70_PATH, label: 'Anomali Penjualan', icon: 'warn' };

/** Nama tabel ekspor CSV milik G70 (awalan `anom-`); ekspor ini boleh untuk sesi ber-cabang dan dikunci flag. */
export const isAnomTable = (name: string): boolean => name.startsWith('anom-');

/** `/anomalies` persis atau awalan segmen (`/anomalies/x`); `/anomaliesx` bukan. */
export function isG70Path(pathname: string): boolean {
  return pathname === G70_PATH || pathname.startsWith(`${G70_PATH}/`);
}

/** Keputusan akses (null = boleh). Selain rute G70 selalu null. */
export function g70RouteDenial(pathname: string, session: FnbSessionLike, cfg: { g70Enabled: boolean }): G70Denial | null {
  if (!isG70Path(pathname)) return null;
  if (!cfg.g70Enabled) return 'g70-belum-aktif';
  if (session.v < 3) return 'buka-ulang';
  if (esbCodesOf(session.codes).length === 0) return 'tidak-berwenang';
  return null;
}

/** Potong filter cabang ke cabang sesi (sesi ber-cabang). Murni. Sesi tanpa `brs` = filter apa adanya. */
export function clampBranches(requested: readonly string[], brs: readonly string[]): { branch: string[]; adjusted: boolean } {
  if (brs.length === 0) return { branch: [...requested], adjusted: false };
  const branch = requested.filter((b) => brs.includes(b));
  return { branch, adjusted: branch.length !== requested.length };
}

/** Item menu G70 yang boleh dilihat sesi (kosong bila flag mati atau sesi bukan eis3 ber-kode ESB). */
export function g70NavItems(s: FnbSessionLike, cfg: { g70Enabled: boolean }): NavItem[] {
  return g70RouteDenial(G70_PATH, s, cfg) === null ? [G70_NAV] : [];
}
