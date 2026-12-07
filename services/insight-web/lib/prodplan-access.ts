/**
 * Modul Production Order (`/produksi*`, docs/04 §30.17, G66, ADR-051 §8). Murni (tanpa I/O).
 *
 * AKSES ke `/produksi*` bergantung `PRODPLAN_AUTH_MODE`:
 *  - `esb` (bawaan): SESI ESB per pengguna (cookie `__Host-epp`, lib/prodplan-session.ts; gerbang di proxy.ts + lib/pp-page.ts),
 *    BUKAN peran PP di sesi Odoo `eis3`; `ppAccessDenial` hanya menentukan tampilnya tautan menu (§30.17.2).
 *  - `insight` (§30.18.2, mode pratinjau): sesi Insight `eis3` + `ppAccessDenial` MENJADI gerbang akses; `__Host-epp` tidak dibaca.
 * Yang ada di sini:
 *  - `isProduksiPath`: pemisah jalur gerbang;
 *  - `ppAccessDenial` / `ppNavItems`: kelayakan menu "Produksi" (mode `esb`) dan gerbang akses (mode `insight`);
 *  - `ppCaps` / `ppRoleLabel`: dari peran di respons sesi prodplan (`SessionView.roles`).
 * `PP_ROLES` dan aturan T9 tidak dihapus (tujuan pemetaan migrasi, §30.17.11).
 */
import { esbCodesOf, ppRolesOf, type PpRole } from './claims';
import type { NavItem } from './page-filters';

export const PP_PREFIX = '/produksi';
/** Halaman masuk (§30.17.2): satu-satunya jalur `/produksi*` yang terbuka tanpa cookie sesi ESB. */
export const PP_LOGIN_PATH = '/produksi/masuk';

export type PpDenial = 'pp-belum-aktif' | 'tidak-berwenang' | 'buka-ulang';

export interface PpSessionLike {
  v: number;
  roles: readonly string[];
  codes: readonly string[];
  brs?: readonly string[];
}

/** `/produksi` persis atau awalan segmen (`/produksi/...`); `/produksix` bukan. */
export function isProduksiPath(pathname: string): boolean {
  return pathname === PP_PREFIX || pathname.startsWith(`${PP_PREFIX}/`);
}

export const hasPpRole = (roles: readonly string[]): boolean => ppRolesOf(roles).length > 0;

/** Kelayakan menampilkan menu "Produksi" untuk sesi Odoo (null = tampil). BUKAN gerbang akses (§30.17.2). */
export function ppAccessDenial(session: PpSessionLike, ppEnabled: boolean): PpDenial | null {
  if (!ppEnabled) return 'pp-belum-aktif';
  if (session.v < 3) return 'buka-ulang';
  if (!hasPpRole(session.roles)) return 'tidak-berwenang';
  if (esbCodesOf(session.codes).length === 0) return 'tidak-berwenang';
  if ((session.brs?.length ?? 0) > 0) return 'tidak-berwenang';
  return null;
}

export interface PpCaps {
  /** pp_planner: buat/ubah rencana, hitung, ajukan, batalkan, master kemasan, kirim ulang. */
  planner: boolean;
  /** pp_warehouse: setujui/tolak transfer dan rencana. */
  warehouse: boolean;
}

export function ppCaps(roles: readonly string[]): PpCaps {
  const r = new Set<PpRole>(ppRolesOf(roles));
  return { planner: r.has('pp_planner'), warehouse: r.has('pp_warehouse') };
}

export const PP_ROLE_LABEL: Readonly<Record<PpRole, string>> = {
  pp_planner: 'Planner CK',
  pp_warehouse: 'Kepala gudang',
};

/** Chip peran di topbar: "Planner CK", "Kepala gudang", atau "Planner CK + Kepala gudang". */
export function ppRoleLabel(roles: readonly string[]): string {
  const have = ppRolesOf(roles);
  return have.length === 0 ? 'Produksi' : have.map((r) => PP_ROLE_LABEL[r]).join(' + ');
}

export const PP_FORECAST_PATH = '/produksi/forecast';
export const PP_PACK_PATH = '/produksi/kemasan';

export const PP_NAV_ITEMS: readonly NavItem[] = [
  { href: '/produksi', label: 'Rencana produksi', icon: 'flow' },
  { href: PP_FORECAST_PATH, label: 'Forecast pesanan', icon: 'trend' },
  { href: PP_PACK_PATH, label: 'Kemasan & MOQ', icon: 'grid' },
];

/**
 * Menu modul Produksi menurut mode (§30.18): forecast membaca ClickHouse lewat sesi Insight, jadi hanya ada di mode `insight`
 * (mode `esb` hanya punya sesi ESB, tanpa cakupan ClickHouse).
 */
export function ppNavItemsFor(mode: 'esb' | 'insight'): readonly NavItem[] {
  return mode === 'insight' ? PP_NAV_ITEMS : PP_NAV_ITEMS.filter((i) => i.href !== PP_FORECAST_PATH);
}

/**
 * Gerbang `/produksi*` mode `insight` (§30.18.2): setelah sesi Insight sah, `ppAccessDenial` memutuskan. Mengembalikan path
 * halaman informasi ramah, atau null bila boleh.
 */
export const PP_DENIAL_PATH: Readonly<Record<PpDenial, string>> = {
  'pp-belum-aktif': '/pp-belum-aktif',
  'tidak-berwenang': '/tidak-berwenang',
  'buka-ulang': '/buka-ulang',
};

/**
 * Item menu "Produksi" untuk pengguna Odoo: hanya sesi yang lolos ppAccessDenial (flag aktif + peran PP). Sesi ber-cabang
 * tidak mendapat menu. Mengeklik tautan membawa ke halaman masuk ESB bila belum ada sesi ESB.
 */
export function ppNavItems(s: PpSessionLike, ppEnabled: boolean): readonly NavItem[] {
  return ppAccessDenial(s, ppEnabled) === null ? PP_NAV_ITEMS : [];
}

const under = (pathname: string, base: string): boolean => pathname === base || pathname.startsWith(`${base}/`);

/** Item menu aktif: "Rencana produksi" juga aktif di /produksi/baru dan /produksi/<id>; "Forecast" dan "Kemasan & MOQ" hanya di rutenya. */
export function ppNavActive(href: string, pathname: string): boolean {
  if (href === PP_PACK_PATH || href === PP_FORECAST_PATH) return under(pathname, href);
  if (href === PP_PREFIX) return isProduksiPath(pathname) && !under(pathname, PP_PACK_PATH) && !under(pathname, PP_FORECAST_PATH);
  return false;
}
