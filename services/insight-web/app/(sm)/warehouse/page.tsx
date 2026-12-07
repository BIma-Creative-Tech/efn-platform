import type { Metadata } from 'next';
import { ChartCard } from '@/components/ChartCard';
import { SmCardAuto, SmKpiTile } from '@/components/sm/SmCard';
import { SmFilterForm } from '@/components/sm/SmFilterForm';
import { SmFreshnessBadge } from '@/components/sm/SmFreshnessBadge';
import { SmTable } from '@/components/sm/SmTable';
import { Icon, KpiRow, PageHeader, StatusPill } from '@/components/ui';
import { summarize, type ChartSpec, type ColorToken } from '@/lib/chart-spec';
import { fmtDayShort, fmtInt, fmtPct } from '@/lib/format';
import { loadWarehouse } from '@/lib/sm-data';
import { MARTS } from '@/lib/sm-freshness';
import { fmtDeliveryDate, fmtStampWib } from '@/lib/sm-format';
import { smPage, type SmSearchParams } from '@/lib/sm-page';
import { cleanText, parseChDate, parseChDateTime, toNum, type Raw } from '@/lib/sm-parse';
import { binTotals, fmtLeadMin, parseBinZones, waveOnTime, zoneLabel } from '@/lib/sm-wms';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Gudang' };

const ERR = 'Tidak dapat dimuat';
const SERIES_COLORS: readonly ColorToken[] = ['c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7'];

/** Batang bertumpuk per zona per hari dari baris `sm_wh_daily` (satu spec per metrik). */
function dailySpecs(rows: readonly Raw[]): ChartSpec[] {
  const days = Array.from(new Set(rows.map((r) => parseChDate(r.day)).filter((d): d is string => d !== null))).sort();
  const zones = new Map<number, string>();
  for (const r of rows) {
    const id = toNum(r.zone_location_id);
    if (!zones.has(id)) zones.set(id, zoneLabel(id, r.zone_label));
  }
  const build = (id: string, tabLabel: string, field: 'lines_sum' | 'qty_sum', title: string, fmt: 'int' | 'num'): ChartSpec => {
    const series = Array.from(zones.entries()).map(([zid, name], i) => ({
      name,
      type: 'bar' as const,
      stack: 'zona',
      color: SERIES_COLORS[i % SERIES_COLORS.length],
      data: days.map((d) => {
        const row = rows.find((r) => parseChDate(r.day) === d && toNum(r.zone_location_id) === zid);
        return row ? toNum(row[field]) : 0;
      }),
    }));
    const totals = days.map((_, i) => series.reduce((a, s) => a + (s.data[i] ?? 0), 0));
    return {
      id,
      tabLabel,
      kind: 'bar',
      fmt,
      categories: days.map((d) => fmtDayShort(d)),
      series,
      summary: summarize(title, days, totals, fmt, true, true),
    };
  };
  return [
    build('wh-lines', 'Baris', 'lines_sum', 'Baris pengambilan per hari', 'int'),
    build('wh-qty', 'Qty', 'qty_sum', 'Qty pengambilan per hari', 'num'),
  ];
}

export default async function WarehousePage({ searchParams }: { searchParams: SmSearchParams }) {
  const { ctx, adjusted, chip } = await smPage('warehouse', searchParams, { defaultDays: 30 });
  const data = await loadWarehouse(ctx);
  const { base, now, filters } = ctx;
  // Gudang = DC dan outlet yang ada di cakupan sesi (picking juga terjadi di outlet).
  const whs = base.warehouses.filter((w) => ctx.session.wids.includes(w.id));

  const wave = data.waves.ok ? waveOnTime(data.waves.data) : null;
  const open = data.openWaves.ok ? data.openWaves.data : [];
  const bins = data.binZones.ok ? parseBinZones(data.binZones.data) : [];
  const tot = binTotals(bins);

  const leadRows = data.leadZones.ok ? data.leadZones.data : [];
  const binSpec: ChartSpec = {
    id: 'wh-bin',
    kind: 'barH',
    fmt: 'pct',
    categories: bins.map((b) => b.zone),
    series: [{ name: 'Utilisasi rata-rata', data: bins.map((b) => b.avgPct), color: 'c1' }],
    summary: summarize('Utilisasi rata-rata per zona', bins.map((b) => b.zone), bins.map((b) => b.avgPct), 'pct', false),
  };

  return (
    <>
      <PageHeader
        title="Gudang"
        question="Apakah gelombang ambil selesai tepat waktu dan rak masih punya ruang?"
        actions={
          <>
            <span className="persona-chip">{chip}</span>
            <SmFreshnessBadge marts={[MARTS.wmsPicking, MARTS.bin]} freshness={base.freshness} t={base.t} now={now} />
          </>
        }
      />
      <SmFilterForm
        path="/warehouse"
        filters={filters}
        yesterday={ctx.yesterday}
        outlets={whs.map((w) => ({ id: w.id, name: w.name }))}
        categories={[]}
        show={{ period: true, outlets: true, category: false }}
        adjusted={adjusted}
        whNoun="gudang"
      />

      <KpiRow>
        <SmKpiTile
          label="Gelombang tepat waktu"
          value={!data.waves.ok ? ERR : wave && wave.pct !== null ? fmtPct(wave.pct) : 'Belum ada gelombang selesai'}
          muted={!wave || wave.pct === null}
          note={wave && wave.pct !== null ? `${fmtInt(wave.onTime)} dari ${fmtInt(wave.judged)} gelombang` : undefined}
          info="Gelombang ambil yang selesai sebelum jadwalnya di Odoo, dibagi gelombang yang sudah selesai dan punya jadwal pada periode ini. Gelombang dengan satu zona telat dihitung telat."
        />
        <SmKpiTile
          label="Gelombang terbuka"
          value={!data.openWaves.ok ? ERR : `${open.length} gelombang`}
          muted={!data.openWaves.ok}
          note="Belum selesai di semua zona, semua tanggal"
        />
        <SmKpiTile
          label="Rak penuh (> 95%)"
          value={!data.binZones.ok ? ERR : tot.bins > 0 ? `${fmtInt(tot.full)} dari ${fmtInt(tot.bins)} rak` : 'Belum ada data'}
          muted={!data.binZones.ok || tot.bins === 0}
          note={tot.bins > 0 ? `${fmtInt(tot.empty)} rak kosong` : undefined}
        />
        <SmKpiTile
          label="Utilisasi rak rata-rata"
          value={!data.binZones.ok ? ERR : tot.avgPct !== null ? fmtPct(tot.avgPct) : 'Belum ada data'}
          muted={!data.binZones.ok || tot.avgPct === null}
          note={tot.avgPct !== null ? 'Hanya rak yang punya batas berat atau kapasitas qty' : undefined}
        />
      </KpiRow>

      <div className="sm-grid">
        <SmCardAuto
          id="wh1"
          title="Gelombang terbuka"
          mart={MARTS.wmsPicking}
          base={base}
          now={now}
          result={data.openWaves}
          hasRows={(d) => d.length > 0}
          zeroMeans="zero"
          texts={{ zero: 'Tidak ada gelombang yang masih terbuka.', off: 'Data gelombang ambil belum diaktifkan.' }}
          wide
        >
          {(rows) => (
            <SmTable
              caption="Gelombang ambil yang belum selesai, diurutkan menurut tanggal kirim dan batas order"
              rows={rows}
              rowKey={(r) => String(r.wave_id)}
              columns={[
                { header: 'Gelombang', cell: (r) => `#${toNum(r.wave_id)}` },
                { header: 'Gudang', cell: (r) => base.whNames.get(toNum(r.wh_key)) ?? `Gudang #${toNum(r.wh_key)}` },
                {
                  header: 'Tanggal kirim',
                  cell: (r) => {
                    const d = parseChDate(r.delivery_key);
                    return d ? fmtDeliveryDate(d) : '-';
                  },
                },
                {
                  header: 'Batas order',
                  cell: (r) => {
                    const d = parseChDateTime(r.cutoff_key);
                    return d ? fmtStampWib(d, now) : '-';
                  },
                },
                {
                  header: 'Jadwal selesai',
                  cell: (r) => {
                    const d = parseChDateTime(r.deadline_key);
                    if (!d) return '-';
                    return d.getTime() < now.getTime() ? (
                      <>
                        {fmtStampWib(d, now)} <StatusPill status="bad" label="Lewat jadwal" />
                      </>
                    ) : (
                      fmtStampWib(d, now)
                    );
                  },
                },
                { header: 'Zona selesai', align: 'right', cell: (r) => `${fmtInt(toNum(r.done_n))} dari ${fmtInt(toNum(r.zones_n))}` },
                { header: 'Baris selesai', align: 'right', cell: (r) => `${fmtInt(toNum(r.lines_done_sum))} dari ${fmtInt(toNum(r.lines_sum))}` },
              ]}
            />
          )}
        </SmCardAuto>

        <SmCardAuto
          id="wh2"
          title="Lead time per zona"
          mart={MARTS.wmsPicking}
          base={base}
          now={now}
          result={data.leadZones}
          hasRows={(d) => d.length > 0}
          zeroMeans="no-data"
          texts={{ zero: 'Tidak ada pekerjaan selesai.', off: 'Data gelombang ambil belum diaktifkan.', noData: 'Belum ada pekerjaan gudang yang selesai pada periode ini.' }}
        >
          {() => (
            <>
              <p className="muted small">Median waktu dari pekerjaan dibuat sampai selesai, per zona.</p>
              <SmTable
                caption="Median lead time pekerjaan gudang per zona"
                rows={leadRows}
                rowKey={(r) => String(r.zone_location_id)}
                columns={[
                  { header: 'Zona', cell: (r) => zoneLabel(r.zone_location_id, r.zone_label) },
                  { header: 'Median lead time', align: 'right', cell: (r) => fmtLeadMin(toNum(r.lead_med)) },
                  { header: 'Jumlah pekerjaan', align: 'right', cell: (r) => fmtInt(toNum(r.done_rows)) },
                ]}
              />
            </>
          )}
        </SmCardAuto>

        <SmCardAuto
          id="wh3"
          title="Beban ambil per zona per hari"
          mart={MARTS.wmsPicking}
          base={base}
          now={now}
          result={data.daily}
          hasRows={(d) => d.length > 0}
          zeroMeans="no-data"
          texts={{ zero: 'Tidak ada pengambilan.', off: 'Data gelombang ambil belum diaktifkan.', noData: 'Belum ada pengambilan gudang pada periode ini.' }}
          wide
        >
          {(rows) => (
            <>
              <p className="muted small">Hari = tanggal pekerjaan dibuat (WIB). Baris dan qty mencakup semua status, bukan hanya yang selesai.</p>
              <ChartCard title="Baris dan qty per zona" specs={dailySpecs(rows)} />
            </>
          )}
        </SmCardAuto>

        <SmCardAuto
          id="wh4"
          title="Isi rak per zona"
          mart={MARTS.bin}
          base={base}
          now={now}
          result={data.binZones}
          hasRows={(d) => d.length > 0}
          zeroMeans="no-data"
          texts={{ zero: 'Tidak ada rak.', off: 'Data isi rak belum diaktifkan.', noData: 'Belum ada data isi rak untuk gudang ini.' }}
        >
          {() => (
            <>
              {tot.missingBins > 0 ? (
                <div className="sm-banner" role="note">
                  <Icon name="warn" size={16} />
                  <span>
                    {fmtInt(tot.missingBins)} rak berisi SKU tanpa berat di master produk, sehingga utilisasi berat terhitung kurang. Lengkapi berat produk di Odoo.
                  </span>
                </div>
              ) : null}
              <SmTable
                caption="Isi rak per zona pada snapshot stok terakhir"
                rows={bins}
                rowKey={(b) => String(b.zoneId)}
                columns={[
                  { header: 'Zona', cell: (b) => b.zone },
                  { header: 'Rak', align: 'right', cell: (b) => fmtInt(b.bins) },
                  { header: 'Kosong', align: 'right', cell: (b) => fmtInt(b.empty) },
                  { header: 'Penuh (> 95%)', align: 'right', cell: (b) => fmtInt(b.full) },
                  { header: 'Utilisasi rata-rata', align: 'right', cell: (b) => (b.avgPct === null ? '-' : fmtPct(b.avgPct)) },
                  { header: 'Berat belum lengkap', align: 'right', cell: (b) => (b.missingBins > 0 ? `${fmtInt(b.missingBins)} rak` : '-') },
                ]}
              />
              {bins.some((b) => b.avgPct !== null) ? <ChartCard title="Utilisasi rata-rata per zona" specs={[binSpec]} /> : null}
            </>
          )}
        </SmCardAuto>

        <SmCardAuto
          id="wh5"
          title="Rak paling penuh"
          mart={MARTS.bin}
          base={base}
          now={now}
          result={data.fullBins}
          hasRows={(d) => d.length > 0}
          zeroMeans="zero"
          texts={{ zero: 'Tidak ada rak yang penuh (> 95%).', off: 'Data isi rak belum diaktifkan.' }}
          wide
        >
          {(rows) => (
            <SmTable
              caption="Rak dengan utilisasi di atas 95%, tertinggi di atas"
              rows={rows}
              rowKey={(r) => String(r.location_id)}
              columns={[
                { header: 'Rak', cell: (r) => cleanText(r.location_name) || `Rak #${toNum(r.location_id)}` },
                { header: 'Zona', cell: (r) => zoneLabel(0, r.zone_name) },
                { header: 'Kategori simpan', cell: (r) => cleanText(r.storage_category) || '-' },
                { header: 'Utilisasi', align: 'right', cell: (r) => fmtPct(toNum(r.utilization) * 100) },
                { header: 'Utilisasi berat', align: 'right', cell: (r) => (r.utilization_weight === null ? '-' : fmtPct(toNum(r.utilization_weight) * 100)) },
                { header: 'Utilisasi qty', align: 'right', cell: (r) => (r.utilization_qty === null ? '-' : fmtPct(toNum(r.utilization_qty) * 100)) },
                { header: 'SKU', align: 'right', cell: (r) => fmtInt(toNum(r.sku_count)) },
                {
                  header: 'Catatan',
                  cell: (r) => (toNum(r.weight_missing_skus) > 0 ? `${fmtInt(toNum(r.weight_missing_skus))} SKU tanpa berat` : '-'),
                },
              ]}
            />
          )}
        </SmCardAuto>
      </div>
    </>
  );
}
