import type { Metadata } from 'next';
import { EnvBanner } from '@/components/pp/EnvBanner';
import { SessionClock } from '@/components/pp/SessionClock';
import { Shell } from '@/components/Shell';
import { odooHomeUrl } from '@/lib/config';
import { PREVIEW_BANNER_TEXT } from '@/lib/prodplan-format';
import { ppNavItemsFor, ppRoleLabel } from '@/lib/prodplan-access';
import { modeMismatch, redirectIfExpired, requirePpSession } from '@/lib/pp-page';
import { loadMeta } from '@/lib/prodplan-data';
import { getConfig } from '@/lib/runtime';
import { navGroups } from '@/lib/sm-personas';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = { title: { default: 'Production Order - EFN Insight', template: '%s - EFN Insight' } };

/**
 * Cangkang modul Production Order (docs/04 §30.12 + §30.17.2 + §30.18, G66/G72).
 *  - Mode `esb`: gerbang = sesi ESB (`__Host-epp`); header nama ESB, sisa waktu sesi, Keluar; tanpa navigasi Insight lain.
 *  - Mode `insight`: gerbang = sesi Insight; cangkang Insight biasa (navigasi grup + Keluar Insight), tanpa jam sesi ESB.
 * Tidak memuat data ClickHouse di layout: data lewat API prodplan. Banner lingkungan ESB + status tulis tampil di setiap halaman;
 * bila `meta.preview`, banner pratinjau (tidak ada dokumen dikirim ke ESB) juga tampil.
 */
export default async function ProdLayout({ children }: { children: React.ReactNode }) {
  const { caller, view, mode, insight } = await requirePpSession();
  const meta = await loadMeta(caller);
  redirectIfExpired(meta);
  const who = [ppRoleLabel(view.roles), view.company_code || view.esb_brand.toUpperCase()].filter(Boolean).join(' - ');
  const mismatch = modeMismatch(mode, meta);
  const preview = meta.ok && meta.data.preview;
  const below = (
    <>
      <EnvBanner meta={meta.ok ? meta.data : null} errorText={meta.ok ? undefined : meta.error.message} />
      {preview ? (
        <div className="banner banner-warn pp-banner pp-preview-banner" role="status">
          {PREVIEW_BANNER_TEXT}
        </div>
      ) : null}
      {mismatch ? (
        <div className="banner banner-bad pp-banner" role="alert">
          Konfigurasi mode masuk antara Insight dan layanan perencanaan produksi tidak sama. Hubungi administrator.
        </div>
      ) : null}
    </>
  );

  if (mode === 'insight' && insight) {
    const cfg = getConfig();
    return (
      <Shell
        session={insight}
        groups={navGroups(insight, cfg.smEnabled, cfg.fnbEnabled, cfg.ppEnabled, cfg.g68Enabled, cfg.g70Enabled)}
        odooUrl={odooHomeUrl(cfg)}
        roleLabel={who}
        footNote="Data: ESB Core melalui layanan perencanaan produksi"
        belowHeader={below}
      >
        {children}
      </Shell>
    );
  }

  return (
    <Shell
      session={{ name: view.name }}
      groups={[{ id: 'prod', title: 'Produksi', items: ppNavItemsFor('esb') }]}
      odooUrl={null}
      roleLabel={who}
      headerSlot={<SessionClock expiresAtSec={view.expires_at_sec} />}
      logoutAction="/api/prodplan/logout"
      standalone
      footNote="Data: ESB Core melalui layanan perencanaan produksi"
      belowHeader={below}
    >
      {children}
    </Shell>
  );
}
