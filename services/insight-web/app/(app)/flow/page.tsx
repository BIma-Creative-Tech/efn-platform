import type { Metadata } from 'next';
import { Block } from '@/components/blocks';
import { ChartCard } from '@/components/ChartCard';
import { CkMovementCard, type GroupRow } from '@/components/CkMovementCard';
import { CoverageNotice } from '@/components/CoverageNotice';
import { DataTable, type TableRow } from '@/components/DataTable';
import { FilterNotice } from '@/components/FilterNotice';
import { SellThroughSection } from '@/components/oms/SellThroughSection';
import { MixedScopeNote, NotApplicableSmd } from '@/components/SmdNotice';
import { InfoTip, KpiRow, KpiTile, PageHeader, Section } from '@/components/ui';
import { summarize, type ChartSpec, type ColorToken } from '@/lib/chart-spec';
import { comparable, deltaGuards } from '@/lib/coverage';
import { fmtDayShort, fmtQty, fmtRange } from '@/lib/format';
import { flowBasis, loadCoverage, loadFlowProducts, num, numOrNull, run, settle, TABLE_LOADERS } from '@/lib/loaders';
import type { FinHourlyRaw, FreshnessRaw, QualityRaw, SupplyRaw } from '@/lib/oms-vm';
import { pageCtx, type SearchParams } from '@/lib/page-ctx';
import { TABLES } from '@/lib/table-defs';
import { sellThroughStatus, STATUS_LABEL, T, type Status } from '@/lib/thresholds';
import { pctOf } from '@/lib/vm';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Produksi vs Penjualan' };

/** G73 (L-292): ringkasan perbandingan per produk (hanya produk dengan produksi/pasokan DAN penjualan pada periode). */
interface Summary {
  matched_n: number; nonprod_n: number; unsold_n: number;
  base_cur: number; sold_cur: number; base_prev: number; sold_prev: number;
  nonprod_sold: number; unsold_base: number; over_n: number; over_qty: number;
}
interface BranchRow { brand: string; branch_id: number; branch_label: string; supply: number; sold_qty: number; sold_no_supply: number; sell_through_pct: number | null }
interface TrendRow { period: string; base: number; sold: number }

const statusColor = (s: Status): ColorToken => (s === 'good' ? 'good' : s === 'warn' ? 'warn' : s === 'bad' ? 'bad' : 'muted');

export default async function FlowPage({ searchParams }: { searchParams: SearchParams }) {
  const { ctx, adjusted, sel } = await pageCtx(searchParams);
  const { from, to, product } = ctx.filters;
  const single = product.length === 1 ? product[0] : null;

  // G51 B1: halaman khusus F&B. Hanya SMD dipilih -> tanpa query ESB; campuran -> brand ESB saja + catatan.
  if (!sel.esb) {
    return (
      <>
        <PageHeader title="Produksi vs Penjualan" question="Apakah yang diproduksi dan dikirim sebanding dengan yang terjual? Di mana barang menumpuk atau kurang?" />
        <FilterNotice adjusted={adjusted} />
        <NotApplicableSmd reason="Produksi CK, produk FIN, dan sell-through adalah konsep brand F&B. Pilih brand F&B pada filter Brand / PT." />
      </>
    );
  }

  // G69: sell-through per jam hanya bermakna per outlet: query OMS hanya dijalankan bila tepat satu cabang terpilih; selain itu
  // hanya kesegaran (untuk memutuskan apakah petunjuk "pilih satu outlet" relevan, yaitu OMS aktif pada cakupan ini).
  const oneBranch = ctx.filters.branch.length === 1;
  // G73 (L-292): mode brand (filter Cabang kosong) membandingkan produksi CK + toko; mode cabang membandingkan pasokan.
  const branchMode = flowBasis(ctx.filters.branch) === 0;
  const baseName = branchMode ? 'Pasokan' : 'Produksi (CK + toko)';
  const ratioName = branchMode ? 'Terjual / pasokan' : 'Terjual / produksi';
  const unsoldName = branchMode ? 'Dipasok tanpa penjualan' : 'Diproduksi tanpa penjualan';
  const [sumR, brR, dailyR, weeklyR, outR, prodR, detailR, cov, groupR, catR, omsFinR, omsSupplyR, omsQualityR, omsFreshR] = await Promise.all([
    settle(run<Summary>('flow_match_summary', ctx)),
    settle(run<BranchRow>('flow_by_branch', ctx)),
    settle(run<TrendRow>('flow_match_trend', ctx, { weekly: 0 })),
    settle(run<TrendRow>('flow_match_trend', ctx, { weekly: 1 })),
    settle(TABLE_LOADERS['flow-outliers'](ctx)),
    settle(loadFlowProducts(ctx)),
    single ? settle(run<{ day: string; ck_prod: number; ck_out: number; received: number; store_prod: number; base: number; sold: number }>('flow_product_daily', ctx, { product_key: single })) : Promise.resolve(null),
    loadCoverage(ctx),
    settle(run<GroupRow>('mov_by_group', ctx)),
    settle(TABLE_LOADERS['mov-category'](ctx)),
    // G69: sell-through per jam untuk hari terakhir periode (ESB OMS); gagal/kosong = bagian disembunyikan.
    oneBranch ? settle(run<FinHourlyRaw>('foms_fin_hourly', ctx, { ref_day: to })) : Promise.resolve(null),
    oneBranch ? settle(run<SupplyRaw>('foms_fin_supply', ctx, { ref_day: to })) : Promise.resolve(null),
    oneBranch ? settle(run<QualityRaw>('foms_fin_quality', ctx, { ref_day: to })) : Promise.resolve(null),
    oneBranch ? Promise.resolve(null) : settle(run<FreshnessRaw>('foms_freshness', ctx)),
  ]);
  // Sell-through membandingkan produksi/kirim dengan penjualan: periode lalu hanya bermakna bila produksi, pengiriman, dan penjualan FIN ada di data.
  const { pctDelta, ppDelta } = deltaGuards(comparable(cov, ['production', 'delivery', 'fin_sold'], ctx.filters, ctx.prev));

  const trendSpec = (id: string, tab: string, rows: TrendRow[]): ChartSpec => {
    const cats = rows.map((r) => fmtDayShort(String(r.period)));
    const base = rows.map((r) => num(r.base));
    return {
      id,
      tabLabel: tab,
      kind: 'bar',
      fmt: 'num',
      categories: cats,
      series: [
        { name: baseName, data: base, color: 'c1' },
        { name: 'Terjual', data: rows.map((r) => num(r.sold)), color: 'c2' },
      ],
      summary: summarize(`${baseName} per periode (produk yang dibandingkan)`, cats, base, 'num', true),
    };
  };

  return (
    <>
      <PageHeader title="Produksi vs Penjualan" question="Apakah yang diproduksi dan dikirim sebanding dengan yang terjual? Di mana barang menumpuk atau kurang?" />
      <FilterNotice adjusted={adjusted} />
      {sel.smd ? <MixedScopeNote /> : null}
      <p className="notice">
        Perbandingan dilakukan per produk yang sama (kode produk ESB), hanya produk jadi (FIN, satuan EA). Indikator dan grafik hanya memuat produk yang pada periode ini
        punya {branchMode ? 'pasokan' : 'produksi'} dan penjualan. Item non-produksi dan produk tanpa penjualan dicantumkan terpisah. ESB tidak mencatat stok awal dan
        stok akhir, jadi selisih kecil antara produksi dan penjualan itu wajar.
      </p>
      <CoverageNotice rows={cov} entities={['production', 'delivery', 'fin_sold']} range={{ from, to }} />
      <p className="muted small">
        Periode: {fmtRange(from, to)}. Dasar perbandingan: {baseName}
        {branchMode
          ? ' (diterima dari CK dan sumber lain + produksi toko + transfer masuk - transfer keluar), karena produksi CK tidak terjadi di toko.'
          : ' dari semua cabang yang dipilih.'}{' '}
        CK juga mengirim barang setengah jadi (WIP); bahan baku, kemasan, dan supplies dikirim gudang. Lihat kartu &ldquo;Kiriman barang per asal dan kelompok&rdquo; di bawah.
      </p>

      <Section title="Indikator utama" id="kpi">
        <Block result={sumR} title="Indikator utama">
          {(rows) => {
            const s = rows[0];
            if (!s) return <p>Tidak ada data arus barang pada periode ini.</p>;
            const stCur = pctOf(num(s.sold_cur), num(s.base_cur));
            const stPrev = pctOf(num(s.sold_prev), num(s.base_prev));
            return (
              <KpiRow>
                <KpiTile label="Produk dibandingkan" value={num(s.matched_n)} fmt="int" info={`Produk (kode produk ESB) yang pada periode ini punya ${branchMode ? 'pasokan' : 'produksi'} dan penjualan. Hanya produk ini yang dihitung di indikator dan grafik.`} />
                <KpiTile
                  label={baseName}
                  value={num(s.base_cur)}
                  fmt="num"
                  delta={{ value: pctDelta(num(s.base_cur), num(s.base_prev)), kind: 'pct', goodWhen: 'neutral' }}
                  info={branchMode ? 'Jumlah (EA) pasokan produk yang dibandingkan: diterima dari CK dan sumber lain + produksi toko + transfer masuk - transfer keluar.' : 'Jumlah (EA) produksi produk yang dibandingkan: produksi CK ditambah produksi toko (FINS/FINK).'}
                />
                <KpiTile label="Terjual" value={num(s.sold_cur)} fmt="num" delta={{ value: pctDelta(num(s.sold_cur), num(s.sold_prev)), kind: 'pct', goodWhen: 'up' }} info="Hanya produk yang dibandingkan." />
                <KpiTile
                  label={ratioName}
                  value={stCur}
                  fmt="pct"
                  status={sellThroughStatus(stCur)}
                  delta={{ value: ppDelta(stCur, stPrev), kind: 'pp', goodWhen: 'up' }}
                  info="Berdasarkan arus barang, bukan stok. Dapat melebihi 100% karena stok awal tidak tercatat. Ambang 70% dan 85% adalah proposal (Q-INS1)."
                />
                <KpiTile
                  label="Terjual > produksi"
                  value={num(s.over_n)}
                  fmt="int"
                  note={`produk, selisih ${fmtQty(num(s.over_qty))} EA`}
                  info={`Produk yang terjualnya melebihi ${branchMode ? 'pasokan' : 'produksi'} pada periode ini. Biasanya karena stok awal atau beda hari produksi dan penjualan.`}
                />
                <KpiTile
                  label="Item non-produksi"
                  value={num(s.nonprod_n)}
                  fmt="int"
                  note={`${fmtQty(num(s.nonprod_sold))} EA terjual`}
                  info={`Produk yang terjual tetapi tidak punya ${branchMode ? 'pasokan' : 'produksi'} tercatat (kemungkinan barang jadi beli atau titipan). Tidak ikut perbandingan; lihat tabel di bawah.`}
                />
                <KpiTile label={unsoldName} value={num(s.unsold_n)} fmt="int" info="Produk yang ada produksi atau pasokannya tetapi tidak terjual pada periode ini. Tidak ikut perbandingan." />
              </KpiRow>
            );
          }}
        </Block>
      </Section>

      <div className="grid-2">
        <Block result={brR} title="Sell-through per cabang">
          {(rows) => {
            const used = rows.filter((r) => r.sell_through_pct !== null).slice(0, 25);
            const sts = used.map((r) => sellThroughStatus(numOrNull(r.sell_through_pct)));
            const cats = used.map((r, i) => `${r.branch_label} (${STATUS_LABEL[sts[i]]})`);
            const vals = used.map((r) => num(r.sell_through_pct));
            const noSupply = rows.reduce((a, r) => a + num(r.sold_no_supply), 0);
            return (
              <>
                <ChartCard
                  title="Sell-through per cabang"
                  subtitle="25 terendah; garis acuan 70% dan 85%"
                  height={Math.max(280, used.length * 26 + 40)}
                  specs={[
                    {
                      id: 'st',
                      kind: 'barH',
                      fmt: 'pct',
                      categories: cats,
                      series: [{ name: 'Sell-through', data: vals, color: 'muted', itemColors: sts.map(statusColor) }],
                      refLines: [{ value: T.sellThroughWarn, label: '70%' }, { value: T.sellThroughGood, label: '85%' }],
                      drill: { param: 'branch', values: used.map((r) => `${r.brand}:${r.branch_id}`), label: 'cabang' },
                      summary: summarize('Sell-through per cabang', cats, vals, 'pct', false),
                    },
                  ]}
                />
                <p className="muted small">
                  Hanya produk yang dipasok ke cabang tersebut pada periode ini.
                  {noSupply > 0 ? ` Penjualan produk tanpa pasokan tercatat di cabang (${fmtQty(noSupply)} EA) tidak ikut dihitung.` : ''}
                </p>
              </>
            );
          }}
        </Block>
        <div className="wide">
          <Block result={dailyR} title="Produksi vs terjual">
            {(daily) => (
              <ChartCard
                title={`${baseName} vs terjual (produk yang dibandingkan)`}
                specs={[trendSpec('d', 'Harian', daily), trendSpec('w', 'Mingguan', weeklyR.ok ? weeklyR.data : [])]}
                wide
              />
            )}
          </Block>
        </div>
      </div>

      {detailR ? (
        <Section title="Detail produk" id="detail">
          <Block result={detailR} title="Detail produk">
            {(rows) => {
              const cats = rows.map((r) => fmtDayShort(String(r.day)));
              const sold = rows.map((r) => num(r.sold));
              return (
                <ChartCard
                  title={`${baseName} dan terjual harian`}
                  subtitle={single ?? ''}
                  specs={[{ id: 'pd', kind: 'line', fmt: 'num', categories: cats, series: [{ name: baseName, data: rows.map((r) => num(r.base)), color: 'c1' }, { name: 'Terjual', data: sold, color: 'c2' }], summary: summarize('Terjual harian', cats, sold, 'num', true) }]}
                />
              );
            }}
          </Block>
        </Section>
      ) : null}

      <SellThroughSection day={to} oneBranch={oneBranch} freshR={omsFreshR} finR={omsFinR} supplyR={omsSupplyR} qualityR={omsQualityR} />

      <Section title="Cabang dan produk" id="outliers">
        <Block result={outR} title="Tabel sell-through">
          {(rows) => (
            <DataTable
              caption={TABLES['flow-outliers'].caption}
              columns={TABLES['flow-outliers'].columns}
              rows={rows as TableRow[]}
              csvName="flow-outliers"
              defaultSort={{ key: 'sell_through_pct', dir: 'asc' }}
              quickFilter={{ label: 'Hanya yang bermasalah', statuses: ['bad', 'warn'] }}
            />
          )}
        </Block>
        {/* div, bukan p: InfoTip = <details> (konten blok) tidak sah di dalam <p> -> hydration error #418. */}
        <div className="muted small">
          Produk berlabel &ldquo;belum dipetakan&rdquo; berasal dari alias ESB tanpa pemetaan; lihat halaman Kualitas Data.{' '}
          <InfoTip label="Sell-through">Cabang CK (produksi/kirim tanpa penjualan) tampil n/a.</InfoTip>
        </div>
      </Section>

      <Section title="Produk dibandingkan" id="products">
        <Block result={prodR} title="Tabel produk dibandingkan">
          {(g) =>
            g.matched.length === 0 ? (
              <p className="muted">Tidak ada produk yang punya {branchMode ? 'pasokan' : 'produksi'} dan penjualan pada periode ini.</p>
            ) : (
              <DataTable
                caption={TABLES['flow-products'].caption}
                columns={TABLES['flow-products'].columns}
                rows={g.matched as TableRow[]}
                csvName="flow-products"
                defaultSort={{ key: 'sold_qty', dir: 'desc' }}
              />
            )
          }
        </Block>
      </Section>

      <Section title="Item non-produksi" id="nonprod">
        <Block result={prodR} title="Tabel item non-produksi">
          {(g) =>
            g.nonprod.length === 0 ? (
              <p className="muted">Tidak ada item yang terjual tanpa {branchMode ? 'pasokan' : 'produksi'} pada periode ini.</p>
            ) : (
              <>
                <p className="muted small">
                  Terjual tetapi tidak ada {branchMode ? 'pasokan' : 'produksi'} tercatat; kemungkinan barang jadi beli atau titipan. Tidak ikut indikator dan grafik di atas.
                </p>
                <DataTable
                  caption={TABLES['flow-products-nonprod'].caption}
                  columns={TABLES['flow-products-nonprod'].columns}
                  rows={g.nonprod as TableRow[]}
                  csvName="flow-products-nonprod"
                  defaultSort={{ key: 'sold_qty', dir: 'desc' }}
                />
              </>
            )
          }
        </Block>
      </Section>

      <Section title={unsoldName} id="unsold">
        <Block result={prodR} title={`Tabel ${unsoldName.toLowerCase()}`}>
          {(g) =>
            g.unsold.length === 0 ? (
              <p className="muted">Semua produk yang {branchMode ? 'dipasok' : 'diproduksi'} terjual pada periode ini.</p>
            ) : (
              <DataTable
                caption={TABLES['flow-products-unsold'].caption}
                columns={TABLES['flow-products-unsold'].columns}
                rows={g.unsold as TableRow[]}
                csvName="flow-products-unsold"
                defaultSort={{ key: 'base', dir: 'desc' }}
              />
            )
          }
        </Block>
      </Section>

      <CkMovementCard groupR={groupR} catR={catR} />
    </>
  );
}
