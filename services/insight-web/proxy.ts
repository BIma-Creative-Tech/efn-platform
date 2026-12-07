/**
 * Proxy (Next.js 16, runtime Node): untuk setiap halaman
 *  1. membuat nonce + CSP ketat (lib/csp.ts) dan meneruskannya ke Server Components lewat header permintaan;
 *  2. gerbang sesi: kill switch / kunci hilang -> /belum-aktif; cookie hilang/invalid/kedaluwarsa -> /sesi-berakhir
 *     (cookie dihapus bila ada). Halaman dan route data tetap memverifikasi ulang sendiri (lapis kedua).
 *     Pengecualian `/produksi*` (docs/04 §30.17.2): gerbang = cookie sesi ESB `__Host-epp`, bukan sesi Odoo.
 * Route handler (/api/*, /sso, /logout) dikecualikan: mereka memasang header & autentikasi sendiri.
 * Gerbang memakai rewrite internal (bukan redirect): host di belakang sidecar/Traefik tidak dipercaya untuk URL absolut.
 */
import { NextResponse, type NextRequest } from 'next/server';
import { buildCsp } from './lib/csp';
import { authenticate } from './lib/gate';
import { getConfig, getKey } from './lib/runtime';
import { SESSION_COOKIE, clearCookieHeader } from './lib/session';
import { FNB_DENIAL_PATH, fnbRouteDenial } from './lib/fnb-personas';
import { BAHAN_DENIAL_PATH, bahanRouteDenial } from './lib/bahan-access';
import { G68_DISABLED_PATH, g68RouteDenial } from './lib/g68-access';
import { G70_DISABLED_PATH, g70RouteDenial } from './lib/g70-access';
import { PP_LOGIN_PATH, isProduksiPath } from './lib/prodplan-access';
import { PP_COOKIE, isPpSid } from './lib/prodplan-session';
import { DENIAL_PATH, smRouteDenial } from './lib/sm-personas';

const PUBLIC_PATHS = new Set([
  '/pp-belum-aktif',
  '/belum-aktif',
  '/sesi-berakhir',
  '/keluar',
  '/sm-belum-aktif',
  '/fnb-belum-aktif',
  '/g68-belum-aktif',
  '/g70-belum-aktif',
  '/bahan-belum-aktif',
  '/tidak-berwenang',
  '/buka-ulang',
]);

// Rewrite internal ke halaman publik (URL di browser tetap). Redirect dengan Location relatif membuat proxy Next 16
// melempar `TypeError: Invalid URL` (500, ditemukan uji E2E G42); URL absolut dari request.url akan memuat host
// internal di belakang sidecar TLS. Rewrite tidak mengirim Location sama sekali.
function rewriteTo(
  request: NextRequest,
  path: string,
  csp: string,
  nonce: string,
  clearCookie: boolean,
): NextResponse {
  const url = request.nextUrl.clone();
  url.pathname = path;
  url.search = '';
  // Rewrite = proxy internal ke server Next.js sendiri, yang HANYA mendengarkan HTTP di loopback (TLS + mTLS oleh
  // sidecar insight-web-tls). nextUrl mewarisi `https` dari X-Forwarded-Proto Traefik -> tanpa baris ini Next memproxy
  // lewat TLS ke port plaintext (EPROTO "wrong version number", 500 di /belum-aktif & /sesi-berakhir; ditemukan di
  // gladi prod lokal 20 Nov 2026). Bukan downgrade: hop ini tetap di loopback namespace container.
  url.protocol = 'http:';
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set('x-nonce', nonce);
  requestHeaders.set('Content-Security-Policy', csp);
  const res = NextResponse.rewrite(url, { request: { headers: requestHeaders } });
  if (clearCookie) res.headers.append('Set-Cookie', clearCookieHeader());
  res.headers.set('Content-Security-Policy', csp);
  res.headers.set('Cache-Control', 'no-store');
  return res;
}

export function proxy(request: NextRequest): NextResponse {
  const isDev = process.env.NODE_ENV !== 'production';
  const nonce = Buffer.from(crypto.randomUUID()).toString('base64');
  const csp = buildCsp(nonce, isDev);
  const path = request.nextUrl.pathname;

  if (isProduksiPath(path)) {
    // G66 (§30.17.2): /produksi* memakai SESI ESB (`__Host-epp`), BUKAN sesi Odoo: autentikasi Odoo tidak dijalankan dan
    // cookie `__Host-eis` tidak dibaca. Lapis kedua (GET /v1/session) di lib/pp-page.ts.
    if (!getConfig().ppEnabled) return rewriteTo(request, '/pp-belum-aktif', csp, nonce, false);
    if (path !== PP_LOGIN_PATH && !isPpSid(request.cookies.get(PP_COOKIE)?.value)) {
      return rewriteTo(request, PP_LOGIN_PATH, csp, nonce, false);
    }
  } else if (!PUBLIC_PATHS.has(path)) {
    // Sebaliknya: selain /produksi* gerbang TIDAK PERNAH membaca `__Host-epp` (sesi ESB tidak membuka halaman Insight lain).
    const cfg = getConfig();
    const auth = authenticate(
      request.cookies.get(SESSION_COOKIE)?.value,
      cfg.enabled,
      getKey('session'),
      Math.floor(Date.now() / 1000),
      cfg.acceptEit1,
      cfg.acceptEit2,
    );
    if (auth.status === 'disabled' || auth.status === 'misconfigured') {
      return rewriteTo(request, '/belum-aktif', csp, nonce, false);
    }
    if (auth.status === 'unauthenticated') return rewriteTo(request, '/sesi-berakhir', csp, nonce, false);
    if (auth.status === 'invalid') return rewriteTo(request, '/sesi-berakhir', csp, nonce, true);
    // Lapis pertama akses persona (lapis kedua di halaman: lib/sm-page.ts). Rewrite = status 200 + halaman ramah.
    const denial = smRouteDenial(path, auth.session, cfg.smEnabled);
    if (denial) return rewriteTo(request, DENIAL_PATH[denial], csp, nonce, false);
    // G52 (§28.15.9): rute /fnb/* + penutupan halaman F&B lain untuk sesi ber-cabang. Tidak membaca INSIGHT_SM_ENABLED.
    const fnbDenial = fnbRouteDenial(path, auth.session, cfg.fnbEnabled);
    if (fnbDenial) return rewriteTo(request, FNB_DENIAL_PATH[fnbDenial], csp, nonce, false);
    // G68 (§32.8): /pnl, /waste, /fill-rate butuh INSIGHT_G68_ENABLED=true (mati -> halaman "Segera"); /pnl juga persona exec.
    const g68Denial = g68RouteDenial(path, auth.session, { g68Enabled: cfg.g68Enabled, fnbEnabled: cfg.fnbEnabled });
    if (g68Denial) return rewriteTo(request, g68Denial === 'g68-belum-aktif' ? G68_DISABLED_PATH : FNB_DENIAL_PATH[g68Denial], csp, nonce, false);
    // G70 (§34): /anomalies butuh INSIGHT_G70_ENABLED=true (mati -> halaman "Segera"); sesi ber-cabang (kelas BR) boleh.
    const g70Denial = g70RouteDenial(path, auth.session, { g70Enabled: cfg.g70Enabled });
    if (g70Denial) return rewriteTo(request, g70Denial === 'g70-belum-aktif' ? G70_DISABLED_PATH : FNB_DENIAL_PATH[g70Denial], csp, nonce, false);
    // G71 (§35.5): /bahan butuh INSIGHT_MATERIAL_ENABLED=true (mati -> halaman "belum aktif"); exec atau peran PP, tanpa cabang.
    const bahanDenial = bahanRouteDenial(path, auth.session, { materialEnabled: cfg.materialEnabled });
    if (bahanDenial) return rewriteTo(request, BAHAN_DENIAL_PATH[bahanDenial], csp, nonce, false);
  }

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set('x-nonce', nonce);
  requestHeaders.set('Content-Security-Policy', csp);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set('Content-Security-Policy', csp);
  return response;
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|theme-init.js|api/|sso$|logout$).*)'],
};
