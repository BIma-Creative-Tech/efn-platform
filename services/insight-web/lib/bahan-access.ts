/**
 * Akses halaman `/bahan` ("Bahan & produksi CK", G71; docs/04 §35.5, L-288; ADR-040/041 Proposed). Murni (tanpa I/O): dipakai
 * proxy.ts (lapis pertama), lib/bahan-page.ts (lapis kedua), route CSV, navGroups, dan test.
 *
 * Aturan (urutan): flag INSIGHT_MATERIAL_ENABLED -> sesi eis3 -> kode ESB -> tanpa pembatasan cabang -> persona `exec` ATAU
 * peran PP (`pp_planner`/`pp_warehouse`) di sesi Odoo. Selain itu tidak-berwenang. Flag F&B (INSIGHT_FNB_PERSONA_ENABLED)
 * TIDAK ikut berlaku: `/bahan` punya saklar sendiri. `/bahan` BUKAN `/produksi*` (sesi ESB); ia memakai sesi Odoo `eis3`.
 *
 * Kolom Rupiah (th_value, waste_value, value) hanya untuk `exec` (`bahanCanSeeValue`): ditentukan di server dan dipakai untuk
 * MEMILIH query (lib/bahan.ts `bahanQueryNames`), bukan untuk menyembunyikan kolom di UI.
 */
import { esbCodesOf, ppRolesOf } from './claims';
import type { FnbSessionLike } from './fnb-personas';
import type { NavItem } from './page-filters';

export const BAHAN_PATH = '/bahan';

export type BahanDenial = 'bahan-belum-aktif' | 'tidak-berwenang' | 'buka-ulang';

/** Halaman informasi publik tujuan rewrite/redirect untuk tiap penolakan. */
export const BAHAN_DENIAL_PATH: Readonly<Record<BahanDenial, string>> = {
  'bahan-belum-aktif': '/bahan-belum-aktif',
  'tidak-berwenang': '/tidak-berwenang',
  'buka-ulang': '/buka-ulang',
};

export const BAHAN_NAV: NavItem = { href: BAHAN_PATH, label: 'Bahan & produksi CK', icon: 'grid' };

/** `/bahan` persis atau awalan segmen (`/bahan/x`); `/bahanx` bukan. */
export const isBahanPath = (pathname: string): boolean => pathname === BAHAN_PATH || pathname.startsWith(`${BAHAN_PATH}/`);

/** Persona exec F&B melihat Rupiah; peran PP tidak (L-288, harga = data komersial sensitif, L-260). */
export const bahanCanSeeValue = (roles: readonly string[]): boolean => roles.includes('exec');

/** Keputusan akses (null = boleh). Selain rute `/bahan` selalu null. */
export function bahanRouteDenial(pathname: string, session: FnbSessionLike, cfg: { materialEnabled: boolean }): BahanDenial | null {
  if (!isBahanPath(pathname)) return null;
  if (!cfg.materialEnabled) return 'bahan-belum-aktif';
  if (session.v < 3) return 'buka-ulang';
  if (esbCodesOf(session.codes).length === 0) return 'tidak-berwenang';
  if ((session.brs?.length ?? 0) > 0) return 'tidak-berwenang';
  if (bahanCanSeeValue(session.roles) || ppRolesOf(session.roles).length > 0) return null;
  return 'tidak-berwenang';
}

/** Item menu "Bahan & produksi CK" (kosong bila flag mati atau sesi tidak berhak). */
export function bahanNavItems(s: FnbSessionLike, cfg: { materialEnabled: boolean }): NavItem[] {
  return bahanRouteDenial(BAHAN_PATH, s, cfg) === null ? [BAHAN_NAV] : [];
}
