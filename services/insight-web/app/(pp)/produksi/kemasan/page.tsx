import type { Metadata } from 'next';
import Link from 'next/link';
import { MoqPanel } from '@/components/pp/MoqPanel';
import { PackRuleEditor } from '@/components/pp/PackRuleEditor';
import { EmptyState, PageHeader, Section } from '@/components/ui';
import { firstParam, redirectIfExpired, requirePpSession, type SearchParams } from '@/lib/pp-page';
import { loadMeta, loadOrderMoq, loadPackRules } from '@/lib/prodplan-data';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Kemasan & MOQ' };

/**
 * `/produksi/kemasan` (docs/04 §30.12 + §30.18): master kemasan utuh per brand (atribut bahan, saran repack, sumber atribut)
 * dan tab "MOQ produk" (`?tab=moq`). Planner CK dapat mengubah; kepala gudang hanya melihat.
 */
export default async function PackRulesPage({ searchParams }: { searchParams: SearchParams }) {
  const { caller, caps } = await requirePpSession();
  const raw = await searchParams;
  const metaRes = await loadMeta(caller);
  redirectIfExpired(metaRes);
  const brands = metaRes.ok ? metaRes.data.brands : [];
  const brandParam = firstParam(raw, 'brand');
  const brand = brands.find((b) => b.esb_brand === brandParam)?.esb_brand ?? brands[0]?.esb_brand;
  const tab = firstParam(raw, 'tab') === 'moq' ? 'moq' : 'kemasan';
  const rules = brand && tab === 'kemasan' ? await loadPackRules(caller, brand) : null;
  if (rules) redirectIfExpired(rules);
  const moqs = brand && tab === 'moq' ? await loadOrderMoq(caller, brand) : null;
  if (moqs) redirectIfExpired(moqs);
  const tabHref = (t: 'kemasan' | 'moq'): string => `/produksi/kemasan?${new URLSearchParams({ ...(brand ? { brand } : {}), ...(t === 'moq' ? { tab: 'moq' } : {}) }).toString()}`;

  return (
    <>
      <PageHeader
        title="Kemasan utuh & MOQ"
        question="Bahan apa yang hanya bisa dipakai per kemasan utuh, kapan perlu dikemas ulang (repack), dan berapa MOQ tiap produk?"
      />
      {brands.length > 1 ? (
        <Section title="Brand" id="pp-pack-brand">
          <form className="pp-filter" method="get" action="/produksi/kemasan">
            {tab === 'moq' ? <input type="hidden" name="tab" value="moq" /> : null}
            <div className="pp-field">
              <label htmlFor="pp-pack-brand-select">Brand</label>
              <select id="pp-pack-brand-select" name="brand" className="input" defaultValue={brand}>
                {brands.map((b) => (
                  <option key={b.esb_brand} value={b.esb_brand}>
                    {b.company_code} ({b.esb_brand})
                  </option>
                ))}
              </select>
            </div>
            <div className="pp-field pp-field-btn">
              <button type="submit" className="btn">
                Tampilkan
              </button>
            </div>
          </form>
        </Section>
      ) : null}
      <nav className="tabs-links" aria-label="Bagian kemasan dan MOQ">
        <Link className="btn btn-sm" href={tabHref('kemasan')} aria-current={tab === 'kemasan' ? 'true' : undefined}>
          Aturan kemasan
        </Link>
        <Link className="btn btn-sm" href={tabHref('moq')} aria-current={tab === 'moq' ? 'true' : undefined}>
          MOQ produk
        </Link>
      </nav>
      {tab === 'kemasan' ? (
        <Section title="Aturan kemasan utuh" id="pp-pack-rules">
          {!metaRes.ok ? (
            <EmptyState title="Data belum bisa dimuat." reason={metaRes.error.message} icon="warn" />
          ) : !brand ? (
            <EmptyState title="Belum ada brand yang diizinkan untuk Anda di modul produksi." reason="Hubungi administrator." icon="info" />
          ) : rules === null ? null : !rules.ok ? (
            <EmptyState title="Daftar kemasan belum bisa dimuat." reason={rules.error.message} icon="warn" />
          ) : (
            <PackRuleEditor key={brand} brand={brand} rules={rules.data} editable={caps.planner} />
          )}
        </Section>
      ) : (
        <Section title="MOQ produk" id="pp-moq">
          {!metaRes.ok ? (
            <EmptyState title="Data belum bisa dimuat." reason={metaRes.error.message} icon="warn" />
          ) : !brand ? (
            <EmptyState title="Belum ada brand yang diizinkan untuk Anda di modul produksi." reason="Hubungi administrator." icon="info" />
          ) : moqs === null ? null : !moqs.ok ? (
            <EmptyState title="Daftar MOQ belum bisa dimuat." reason={moqs.error.message} icon="warn" />
          ) : (
            <MoqPanel key={brand} brand={brand} items={moqs.data} editable={caps.planner} />
          )}
        </Section>
      )}
    </>
  );
}
