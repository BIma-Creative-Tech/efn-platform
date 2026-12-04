/**
 * Bahan & produksi CK (/bahan, G71, docs/04 §35.5; ADR-040/041 Proposed). Akses dicek di server (`bahanPage`): flag
 * INSIGHT_MATERIAL_ENABLED, persona exec ATAU peran PP (sesi Odoo eis3). Kolom Rupiah hanya untuk exec: query dipilih di server
 * (`bahanQueryNames`, L-288), bukan disembunyikan di UI. Lima tab lewat `?tab=` (server component, tanpa state klien baru);
 * hanya query tab aktif yang dijalankan. Semua hitungan di lib/bahan.ts.
 */
import type { Metadata } from 'next';
import Link from 'next/link';
import type { ReactNode } from 'react';
import { ErrorCard } from '@/components/blocks';
import { ChartCard } from '@/components/ChartCard';
import { DataTable, type TableRow } from '@/components/DataTable';
import { FilterNotice } from '@/components/FilterNotice';
import { G68Form } from '@/components/g68/G68Form';
import { EmptyState, KpiRow, KpiTile, PageHeader, Section } from '@/components/ui';
import {
  abcXyzMatrix,
  ABC_CLASSES,
  BAHAN_TABS,
  BAHAN_TAB_LABEL,
  balanceLabel,
  bahanQueryNames,
  branchLabel,
  branchNameMap,
  ckBranchOptions,
  countBelowRop,
  DOW_LABELS,
  dowKey,
  issueCounts,
  issueLabel,
  latestDay,
  leadSrcLabel,
  monthlySpec,
  parseTab,
  pivotColumns,
  pivotDaily,
  pivotTableRows,
  ratioByUom,
  ratioSrcLabel,
  ropState,
  ROP_LABEL,
  statWindow,
  statusCounts,
  statusLabel,
  statusSpec,
  toCkProduct,
  toDailyRow,
  toIssue,
  toItem,
  toMonthPoints,
  XYZ_CLASSES,
  type BahanTab,
  type CellRow,
  type MatItem,
} from '@/lib/bahan';
import { bahanPage, type BahanSearchParams } from '@/lib/bahan-page';
import { codeName } from '@/lib/brands';
import { fmtDate, fmtInt, fmtMonth, fmtPct, fmtQty, fmtRange } from '@/lib/format';
import { run, settle, type Result } from '@/lib/loaders';
import { ppRoleLabel } from '@/lib/prodplan-access';
import type { QueryName } from '@/lib/queries';
import type { ColumnDef } from '@/lib/table-defs';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Bahan & produksi CK' };

type Raw = Record<string, unknown>;
const L = 'left' as const;
const R = 'right' as const;

const one = (v: string | string[] | undefined): string | undefined => (Array.isArray(v) ? v[0] : v);
/** Rasio (1,0 = 100%) -> persen; null tetap null. */
const pct = (v: number | null): number | null => (v === null ? null : v * 100);

function fail(r: Result<unknown>, title: string): ReactNode | null {
  return r.ok ? null : <ErrorCard title={title} refId={r.ref} reason={r.reason} />;
}

function tabHref(raw: Record<string, string | string[] | undefined>, tab: BahanTab): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(raw)) {
    if (k === 'tab' || v === undefined) continue;
    for (const x of Array.isArray(v) ? v : [v]) p.append(k, x);
  }
  p.set('tab', tab);
  return `/bahan?${p.toString()}`;
}

const NO_DATA = (
  <EmptyState
    title="Belum ada data bahan untuk pilihan ini."
    reason="Penyegaran harian belum berjalan atau brand ini belum diaktifkan untuk analisis bahan. Coba pilih Brand / PT lain."
  />
);

// ------------------------------------------------------------------ kolom tabel

const itemColumns = (canValue: boolean): ColumnDef[] => [
  { key: 'name', header: 'Bahan', align: L },
  { key: 'ck', header: 'Cabang CK', align: L, filterable: true },
  { key: 'company', header: 'Brand / PT', align: L, filterable: true },
  { key: 'uom', header: 'Satuan', align: L, filterable: true },
  { key: 'th_qty', header: 'Teoretis (qty)', fmt: 'num', align: R },
  ...(canValue ? ([{ key: 'th_value', header: 'Nilai teoretis (Rp)', fmt: 'idr', align: R }] as ColumnDef[]) : []),
  { key: 'delivered_qty', header: 'Kiriman (qty)', fmt: 'num', align: R },
  { key: 'delivered_uom', header: 'Satuan kiriman', align: L },
  { key: 'ratio', header: 'Kiriman / teoretis', fmt: 'pct', align: R },
  { key: 'status', header: 'Status', align: L, filterable: true },
  { key: 'implied', header: 'Teoretis per 1 satuan kiriman', fmt: 'num', align: R },
  { key: 'waste_qty', header: 'Waste (qty)', fmt: 'num', align: R },
  ...(canValue ? ([{ key: 'waste_value', header: 'Waste (Rp)', fmt: 'idr', align: R }] as ColumnDef[]) : []),
];

const UOM_RATIO_COLS: ColumnDef[] = [
  { key: 'uom', header: 'Satuan', align: L },
  { key: 'items', header: 'Jumlah bahan', fmt: 'int', align: R },
  { key: 'th_qty', header: 'Teoretis (qty)', fmt: 'num', align: R },
  { key: 'delivered_qty', header: 'Kiriman (qty)', fmt: 'num', align: R },
  { key: 'ratio', header: 'Kiriman / teoretis', fmt: 'pct', align: R },
];

const ROP_COLS: ColumnDef[] = [
  { key: 'name', header: 'Bahan', align: L },
  { key: 'ck', header: 'Cabang CK', align: L, filterable: true },
  { key: 'uom', header: 'Satuan', align: L, filterable: true },
  { key: 'abc', header: 'Kelas ABC', align: L, filterable: true },
  { key: 'xyz', header: 'Kelas XYZ', align: L, filterable: true },
  { key: 'avg_daily', header: 'Rata-rata harian', fmt: 'num', align: R },
  { key: 'cv', header: 'CV mingguan', fmt: 'pct', align: R },
  { key: 'lead_days', header: 'Lead time (hari)', fmt: 'num', align: R },
  { key: 'lead_src', header: 'Sumber lead time', align: L, filterable: true },
  { key: 'safety_stock', header: 'Stok pengaman (SS)', fmt: 'num', align: R },
  { key: 'rop', header: 'Titik pesan ulang (ROP)', fmt: 'num', align: R },
  { key: 'stock_qty', header: 'Stok', fmt: 'num', align: R },
  { key: 'cover_days', header: 'Hari cover', fmt: 'num', align: R },
  { key: 'rop_state', header: 'Status stok', align: L, filterable: true },
];

const ckColumns = (canValue: boolean): ColumnDef[] => [
  { key: 'name', header: 'Produk', align: L },
  { key: 'ck', header: 'Cabang CK', align: L, filterable: true },
  { key: 'uom', header: 'Satuan', align: L, filterable: true },
  { key: 'ratio_src', header: 'Sumber rasio batch', align: L, filterable: true },
  { key: 'produced', header: 'Diproduksi (qty)', fmt: 'num', align: R },
  { key: 'prod_days', header: 'Hari produksi', fmt: 'int', align: R },
  { key: 'avg_per_prod_day', header: 'Rata-rata per hari produksi', fmt: 'num', align: R },
  { key: 'cv', header: 'CV per hari produksi', fmt: 'pct', align: R },
  { key: 'delivered_out', header: 'Dikirim ke cabang lain', fmt: 'num', align: R },
  { key: 'outlets', header: 'Jumlah cabang tujuan', fmt: 'int', align: R },
  { key: 'internal_use', header: 'Dipakai internal CK', fmt: 'num', align: R },
  { key: 'out_ratio', header: 'Keluar / diproduksi', fmt: 'pct', align: R },
  { key: 'balance', header: 'Keseimbangan', align: L, filterable: true },
  { key: 'waste_qty', header: 'Waste (qty)', fmt: 'num', align: R },
  ...(canValue ? ([{ key: 'waste_value', header: 'Waste (Rp)', fmt: 'idr', align: R }] as ColumnDef[]) : []),
  ...DOW_LABELS.map((d, i): ColumnDef => ({ key: dowKey(i), header: `Rata-rata ${d}`, fmt: 'num', align: R })),
];

const issueColumns = (canValue: boolean): ColumnDef[] => [
  { key: 'kind', header: 'Jenis isu', align: L, filterable: true },
  { key: 'ck', header: 'Cabang CK', align: L, filterable: true },
  { key: 'name', header: 'Bahan / produk', align: L },
  { key: 'code', header: 'Kode', align: L },
  { key: 'day', header: 'Tanggal', fmt: 'date', align: L },
  { key: 'qty', header: 'Qty', fmt: 'num', align: R },
  { key: 'ref_qty', header: 'Qty pembanding', fmt: 'num', align: R },
  ...(canValue ? ([{ key: 'value', header: 'Nilai (Rp)', fmt: 'idr', align: R }] as ColumnDef[]) : []),
];

const ISSUE_COUNT_COLS: ColumnDef[] = [
  { key: 'label', header: 'Jenis isu', align: L },
  { key: 'count', header: 'Jumlah', fmt: 'int', align: R },
];

// ------------------------------------------------------------------ halaman

export default async function BahanPageRoute({ searchParams }: { searchParams: BahanSearchParams }) {
  const { ctx, adjusted, raw, canValue } = await bahanPage(searchParams);
  const tab = parseTab(raw.tab);
  const names = bahanQueryNames(canValue);
  const q = (name: QueryName): Promise<Result<Raw[]>> => settle(run<Raw>(name, ctx));
  const co = (code: string): string => codeName(code);

  // Opsi cabang CK (dari data, tanpa filter cabang) dan nama cabang (best effort; gagal -> "Cabang #id").
  const [branchesR, namesR] = await Promise.all([q(names.branches), q('list_branches')]);
  const nameMap = branchNameMap(namesR.ok ? namesR.data : []);
  const options = ckBranchOptions(branchesR.ok ? branchesR.data : [], nameMap);
  const selected = ctx.filters.branch.length === 1 ? ctx.filters.branch[0] : '';
  const ck = (brand: string, id: number): string => branchLabel(nameMap, brand, id);

  const csvParams = new URLSearchParams();
  csvParams.set('pt', ctx.filters.pt.join(','));
  if (ctx.filters.branch.length > 0) csvParams.set('branch', ctx.filters.branch.join(','));

  const header = (
    <>
      <PageHeader
        title="Bahan & produksi CK"
        question="Berapa kebutuhan bahan menurut produksi Central Kitchen, seberapa cocok dengan kiriman gudang, dan bahan mana yang perlu dipesan ulang?"
        actions={<span className="persona-chip">{canValue ? 'Direksi · F&B' : ppRoleLabel(ctx.session.roles)}</span>}
      />
      <FilterNotice adjusted={adjusted} />
      <nav className="tabs-links" aria-label="Bagian halaman Bahan & produksi CK">
        {BAHAN_TABS.map((t) => (
          <Link key={t} className="btn btn-sm" href={tabHref(raw, t)} aria-current={tab === t ? 'true' : undefined}>
            {BAHAN_TAB_LABEL[t]}
          </Link>
        ))}
      </nav>
      <G68Form
        path="/bahan"
        label="Pilih cabang CK"
        carry={{ pt: one(raw.pt), tab }}
        summary={<>Brand / PT: {ctx.filters.pt.map(co).join(', ')}. Cabang CK diambil dari data mart; kosong = semua cabang CK.</>}
      >
        <label htmlFor="bahan-ck">Cabang CK</label>
        <select id="bahan-ck" name="branch" className="input" defaultValue={selected}>
          <option value="">Semua cabang CK</option>
          {options.map((o) => (
            <option key={o.key} value={o.key}>
              {o.label}
            </option>
          ))}
        </select>
      </G68Form>
    </>
  );

  // ---------------------------------------------------------------- tab 1
  const dailyTab = async (): Promise<ReactNode> => {
    const r = await q(names.daily);
    if (!r.ok) return fail(r, 'Kebutuhan harian');
    const rows = r.data.map((x) => toDailyRow(x, canValue));
    const pivot = pivotDaily(rows, canValue);
    if (pivot.rows.length === 0) return NO_DATA;
    const last = latestDay(rows);
    const first = pivot.days[0];
    return (
      <>
        <p className="muted small">
          Metode: kebutuhan teoretis = produksi CK dipecah lewat BOM satu level (bahan antara yang juga diproduksi CK tidak dihitung sebagai bahan beli).
          Produksi outlier dan BOM yang isi batchnya tidak diketahui dikeluarkan (lihat tab Kualitas data).
          {canValue ? ' Nilai = qty x HPP terakhir bahan; urut menurut nilai.' : ' Urut menurut qty total.'} Jendela: {pivot.days.length} hari terakhir yang ada di data
          ({fmtRange(first, pivot.days[pivot.days.length - 1])}); data harian terbaru {last ? fmtDate(last) : 'tidak ada'}; disegarkan harian.
        </p>
        <Section title="Kebutuhan bahan per hari" id="harian">
          <p>
            <a className="btn btn-sm" href={`/api/bahan/daily?${csvParams.toString()}`} download>
              Unduh CSV
            </a>
          </p>
          <DataTable
            caption={`Kebutuhan teoretis bahan per hari, ${pivot.days.length} hari terakhir`}
            columns={pivotColumns(pivot)}
            rows={pivotTableRows(pivot) as TableRow[]}
          />
        </Section>
      </>
    );
  };

  // ---------------------------------------------------------------- tab 2
  const theoryTab = async (): Promise<ReactNode> => {
    const [itemR, monthR] = await Promise.all([q(names.item), names.monthly ? q(names.monthly) : Promise.resolve<Result<Raw[]> | null>(null)]);
    if (!itemR.ok) return fail(itemR, 'Teoretis vs kiriman');
    const items = itemR.data.map((x) => toItem(x, canValue));
    if (items.length === 0) return NO_DATA;

    const byUom = ratioByUom(items);
    const top = byUom[0];
    const counts = statusCounts(items);
    const count = (s: string): number => counts.find((c) => c.status === s)?.count ?? 0;
    const rated = items.length - count('outlier') - count('uom_mismatch');
    const win = statWindow(items);
    const points = monthR && monthR.ok ? toMonthPoints(monthR.data) : [];
    const specs = [...(points.length > 0 ? [monthlySpec(points, fmtMonth)] : []), statusSpec(counts)];
    const totalValue = canValue ? items.reduce((s, i) => s + (i.th_value ?? 0), 0) : null;

    const rows: TableRow[] = items.map(
      (i): CellRow => ({
        name: i.name === '' ? i.code : i.name,
        ck: ck(i.brand, i.branch_id),
        company: co(i.company_code),
        uom: i.uom,
        th_qty: i.th_qty,
        ...(canValue ? { th_value: i.th_value } : {}),
        delivered_qty: i.delivered_qty,
        delivered_uom: i.delivered_uom === '' ? '-' : i.delivered_uom,
        ratio: pct(i.ratio),
        status: statusLabel(i.status),
        implied: i.implied_per_unit,
        waste_qty: i.waste_qty,
        ...(canValue ? { waste_value: i.waste_value } : {}),
      }),
    );
    const uomRows: TableRow[] = byUom.map((u) => ({ uom: u.uom, items: u.items, th_qty: u.th_qty, delivered_qty: u.delivered_qty, ratio: pct(u.ratio) }));

    return (
      <>
        <p className="muted small">
          Metode: kiriman = pengiriman ke cabang CK dari cabang bukan-CK (bukan barang jadi) pada jendela statistik{win ? ` ${fmtRange(win.from, win.to)}` : ''}; rasio = kiriman / teoretis
          dalam satuan BOM yang sama. Status: tanpa kiriman, satuan beda (tidak dibandingkan), outlier (rasio di atas 10, dikeluarkan dari total), jauh di bawah (di bawah 0,5), di bawah
          (di bawah 0,8), wajar (0,8 sampai 1,25), di atas (sampai 2), jauh di atas (di atas 2). Rasio total dihitung per satuan karena qty tidak dijumlah lintas satuan.
        </p>
        <Section title="Indikator utama" id="kpi">
          <KpiRow>
            <KpiTile
              label={top ? `Rasio kiriman / teoretis (${top.uom})` : 'Rasio kiriman / teoretis'}
              value={top ? pct(top.ratio) : null}
              fmt="pct"
              note={byUom.length > 1 ? `Satuan dengan teoretis terbesar; ${byUom.length - 1} satuan lain di tabel` : undefined}
              info="Total kiriman dibagi total kebutuhan teoretis, tanpa bahan berstatus outlier atau satuan beda. Mendekati 100% berarti kiriman gudang cocok dengan produksi."
            />
            <KpiTile label="Bahan dinilai" value={rated} fmt="int" info="Jumlah bahan x cabang CK yang ikut rasio (tanpa outlier dan satuan beda)." />
            <KpiTile label="Bahan tanpa kiriman" value={count('none')} fmt="int" />
            <KpiTile label="Outlier atau satuan beda" value={count('outlier') + count('uom_mismatch')} fmt="int" info="Tidak ikut rasio total; muncul di tab Kualitas data." />
            {canValue ? <KpiTile label="Nilai teoretis (jendela statistik)" value={totalValue} fmt="idr-short" /> : null}
          </KpiRow>
        </Section>
        <ChartCard
          title={canValue ? 'Nilai teoretis per bulan dan jumlah bahan per status' : 'Jumlah bahan per status kiriman'}
          subtitle={canValue ? 'Bulan pertama dan terakhir pada jendela data bisa parsial' : 'Berdasarkan rasio kiriman / teoretis'}
          specs={specs}
        />
        <Section title="Rasio per satuan" id="uom">
          <DataTable caption="Rasio kiriman terhadap teoretis per satuan" columns={UOM_RATIO_COLS} rows={uomRows} pageSize={10} stickyFirstCol={false} />
        </Section>
        <Section title="Per bahan" id="items">
          <DataTable
            caption="Teoretis vs kiriman per bahan dan cabang CK"
            columns={itemColumns(canValue)}
            rows={rows}
            defaultSort={canValue ? { key: 'th_value', dir: 'desc' } : { key: 'th_qty', dir: 'desc' }}
          />
        </Section>
      </>
    );
  };

  // ---------------------------------------------------------------- tab 3
  const abcTab = async (): Promise<ReactNode> => {
    const itemR = await q(names.item);
    if (!itemR.ok) return fail(itemR, 'ABC-XYZ dan ROP');
    const items: MatItem[] = itemR.data.map((x) => toItem(x, canValue));
    if (items.length === 0) return NO_DATA;
    const m = abcXyzMatrix(items);
    const below = countBelowRop(items);
    const unknown = items.filter((i) => ropState(i) === 'unknown').length;
    const win = statWindow(items);

    const rows: TableRow[] = items.map(
      (i): CellRow => ({
        name: i.name === '' ? i.code : i.name,
        ck: ck(i.brand, i.branch_id),
        uom: i.uom,
        abc: i.abc === '' ? '-' : i.abc,
        xyz: i.xyz === '' ? '-' : i.xyz,
        avg_daily: i.avg_daily,
        cv: pct(i.cv_weekly),
        lead_days: i.lead_days,
        lead_src: leadSrcLabel(i.lead_src),
        safety_stock: i.safety_stock,
        rop: i.rop,
        stock_qty: i.stock_qty,
        cover_days: i.cover_days,
        rop_state: ROP_LABEL[ropState(i)],
      }),
    );

    return (
      <>
        <p className="muted small">
          Metode: ABC menurut nilai teoretis kumulatif (A sampai 80%, B sampai 95%, C sisanya); XYZ menurut variasi qty mingguan (CV di bawah 25% = X stabil, di bawah 50% = Y, selebihnya Z).
          Kelas ABC adalah usulan dari nilai, bukan kelas mutu bahan (seasoning, umur simpan pendek), yang ditetapkan QC/SCM kemudian. Lead time = median selisih tanggal butuh dan tanggal PO
          (bawaan 3 hari bila tidak ada data). SS = 1,65 x simpangan baku harian x akar lead time; ROP = rata-rata harian x lead time + SS. Stok = snapshot terbaru di cabang CK dan cabang asal kiriman.
          Jendela statistik {win ? fmtRange(win.from, win.to) : 'tidak diketahui'}; disegarkan harian.
        </p>
        <Section title="Indikator utama" id="kpi">
          <KpiRow>
            <KpiTile label="Bahan di bawah ROP" value={below} fmt="int" info="Stok snapshot terbaru lebih kecil dari titik pesan ulang." />
            <KpiTile label="Stok tidak diketahui" value={unknown} fmt="int" info="Tidak ada snapshot stok untuk bahan ini; tidak dianggap cukup." />
            <KpiTile label="Total bahan" value={items.length} fmt="int" />
          </KpiRow>
        </Section>
        <Section title="Matriks ABC-XYZ" id="matrix">
          <div className="card table-card">
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Matriks ABC-XYZ, jumlah bahan">
              <table className="table">
                <caption className="sr-only">Jumlah bahan menurut kelas ABC (baris) dan XYZ (kolom)</caption>
                <thead>
                  <tr>
                    <th scope="col">Kelas ABC \ XYZ</th>
                    <th scope="col" className="num">X (stabil)</th>
                    <th scope="col" className="num">Y (sedang)</th>
                    <th scope="col" className="num">Z (tidak menentu)</th>
                    <th scope="col" className="num">Jumlah</th>
                  </tr>
                </thead>
                <tbody>
                  {ABC_CLASSES.map((a, ai) => (
                    <tr key={a}>
                      <th scope="row">{a}</th>
                      {XYZ_CLASSES.map((x, xi) => (
                        <td key={x} className="num">
                          {fmtInt(m.cells[ai][xi])}
                        </td>
                      ))}
                      <td className="num">{fmtInt(m.rowTotals[ai])}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="row-subtotal">
                    <th scope="row">Jumlah</th>
                    {m.colTotals.map((v, xi) => (
                      <td key={XYZ_CLASSES[xi]} className="num">
                        {fmtInt(v)}
                      </td>
                    ))}
                    <td className="num">{fmtInt(m.total)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
            {m.other > 0 ? <p className="muted small pager-note">{fmtInt(m.other)} bahan tanpa kelas lengkap tidak ikut matriks.</p> : null}
          </div>
        </Section>
        <Section title="SS, ROP, dan stok per bahan" id="rop">
          <p className="muted small">Bahan di bawah ROP tampil lebih dulu (kolom Status stok bertulis &quot;Di bawah ROP&quot;).</p>
          <DataTable caption="Stok pengaman, titik pesan ulang, dan stok per bahan" columns={ROP_COLS} rows={rows} defaultSort={{ key: 'rop_state', dir: 'asc' }} />
        </Section>
      </>
    );
  };

  // ---------------------------------------------------------------- tab 4
  const productionTab = async (): Promise<ReactNode> => {
    const r = await q(names.ck);
    if (!r.ok) return fail(r, 'Produksi CK');
    const prods = r.data.map((x) => toCkProduct(x, canValue));
    if (prods.length === 0) return NO_DATA;
    const win = statWindow(prods);
    const rows: TableRow[] = prods.map((p): CellRow => {
      const o: CellRow = {
        name: p.name === '' ? p.code : p.name,
        ck: ck(p.brand, p.branch_id),
        uom: p.uom,
        ratio_src: ratioSrcLabel(p.ratio_src),
        produced: p.produced,
        prod_days: p.prod_days,
        avg_per_prod_day: p.avg_per_prod_day,
        cv: pct(p.cv_per_prod_day),
        delivered_out: p.delivered_out,
        outlets: p.outlets,
        internal_use: p.internal_use,
        out_ratio: pct(p.out_ratio),
        balance: balanceLabel(p.out_ratio),
        waste_qty: p.waste_qty,
      };
      if (canValue) o.waste_value = p.waste_value;
      p.dow.forEach((v, i) => {
        o[dowKey(i)] = v;
      });
      return o;
    });
    const imbalanced = prods.filter((p) => balanceLabel(p.out_ratio) === 'Tidak seimbang').length;

    return (
      <>
        <p className="muted small">
          Metode: produksi per produk CK pada jendela statistik{win ? ` ${fmtRange(win.from, win.to)}` : ''} (qty satuan produk = batch x rasio). Keluar = dikirim ke cabang lain + dipakai
          sebagai bahan antara di CK; tidak seimbang bila keluar / diproduksi di luar 85% sampai 115%. Pola hari = rata-rata qty per hari-minggu (Senin sampai Minggu; total dibagi jumlah
          minggu). Rasio batch &quot;diasumsikan 1&quot; berarti BOM tidak punya rasio terdaftar. Disegarkan harian.
        </p>
        <Section title="Indikator utama" id="kpi">
          <KpiRow>
            <KpiTile label="Produk CK" value={prods.length} fmt="int" />
            <KpiTile label="Produk tidak seimbang" value={imbalanced} fmt="int" info="Keluar / diproduksi di luar 85% sampai 115%; rinciannya di tab Kualitas data." />
          </KpiRow>
        </Section>
        <Section title="Produksi per produk dan pola hari" id="ck">
          <DataTable caption="Produksi CK per produk dengan pola rata-rata per hari dalam minggu" columns={ckColumns(canValue)} rows={rows} defaultSort={{ key: 'produced', dir: 'desc' }} />
        </Section>
      </>
    );
  };

  // ---------------------------------------------------------------- tab 5
  const qualityTab = async (): Promise<ReactNode> => {
    const [countR, issueR] = await Promise.all([q(names.issueCount), q(names.issue)]);
    if (!countR.ok) return fail(countR, 'Kualitas data');
    if (!issueR.ok) return fail(issueR, 'Kualitas data');
    const counts = issueCounts(countR.data);
    const total = counts.reduce((s, c) => s + c.count, 0);
    const issues = issueR.data.map((x) => toIssue(x, canValue));
    if (total === 0 && issues.length === 0) {
      return (
        <EmptyState
          title="Tidak ada isu kualitas data untuk pilihan ini."
          reason="Belum ada data penyegaran, atau semua baris lolos pemeriksaan."
          tone="positive"
        />
      );
    }
    const countRows: TableRow[] = counts.map((c) => ({ label: c.label, count: c.count }));
    const rows: TableRow[] = issues.map(
      (i): CellRow => ({
        kind: issueLabel(i.kind),
        ck: ck(i.brand, i.branch_id),
        name: i.name === '' ? i.code : i.name,
        code: i.code,
        day: i.day,
        qty: i.qty,
        ref_qty: i.ref_qty,
        ...(canValue ? { value: i.value } : {}),
      }),
    );

    return (
      <>
        <p className="muted small">
          Isu ditandai oleh job penyegaran dan tidak dikoreksi otomatis: koreksi dilakukan di ESB oleh pemilik data. Outlier produksi (di atas 10 kali median) dan outlier kiriman
          (di atas 10 kali teoretis) dikeluarkan dari total.
        </p>
        <Section title="Jumlah isu per jenis" id="counts">
          <DataTable caption="Jumlah isu kualitas data per jenis" columns={ISSUE_COUNT_COLS} rows={countRows} pageSize={10} stickyFirstCol={false} />
        </Section>
        <Section title="Rincian isu" id="issues">
          {issues.length < total ? (
            <p className="muted small">
              Menampilkan {fmtQty(issues.length)} dari {fmtQty(total)} isu ({fmtPct((issues.length / total) * 100)}); persempit dengan filter cabang CK.
            </p>
          ) : null}
          <DataTable caption="Rincian isu kualitas data" columns={issueColumns(canValue)} rows={rows} />
        </Section>
      </>
    );
  };

  const tabs: Record<BahanTab, () => Promise<ReactNode>> = {
    harian: dailyTab,
    teoretis: theoryTab,
    abc: abcTab,
    produksi: productionTab,
    kualitas: qualityTab,
  };
  const body = await tabs[tab]();

  return (
    <>
      {header}
      {body}
    </>
  );
}
