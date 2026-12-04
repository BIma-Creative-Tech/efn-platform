import type { Metadata } from 'next';
import Link from 'next/link';
import type { ReactNode } from 'react';
import { Block, ErrorCard } from '@/components/blocks';
import { DataTable, type TableRow } from '@/components/DataTable';
import { FilterNotice } from '@/components/FilterNotice';
import { G68Form } from '@/components/g68/G68Form';
import { EmptyState, PageHeader, Section, StatusPill } from '@/components/ui';
import { buildKindCards, KIND_INFO, parseKindParam, pickKind, SEVERITY_LABEL, type KindCard, type SummaryRaw } from '@/lib/anomaly-vm';
import { codeName } from '@/lib/brands';
import { fmtIdr, fmtInt, fmtRange } from '@/lib/format';
import { g70Page, type G70SearchParams } from '@/lib/g70-page';
import { run, settle, TABLE_LOADERS } from '@/lib/loaders';
import { TABLES } from '@/lib/table-defs';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Anomali Penjualan' };

const one = (v: string | string[] | undefined): string | undefined => (Array.isArray(v) ? v[0] : v);

/** Tautan drill-down: param filter yang ada di URL dibawa, `kind` diganti. */
function kindHref(raw: Record<string, string | string[] | undefined>, kind: string): string {
  const sp = new URLSearchParams();
  for (const k of ['pt', 'branch', 'from', 'to']) {
    const v = one(raw[k]);
    if (v !== undefined && v !== '') sp.set(k, v);
  }
  sp.set('kind', kind);
  return `/anomalies?${sp.toString()}#detail`;
}

function KindCardView({ card, href, selected }: { card: KindCard; href: string; selected: boolean }): ReactNode {
  const info = KIND_INFO[card.kind];
  const isInfo = info.severity === 'info';
  // Info (nomor struk loncat) bukan peringatan: pil netral "Info", bukan "Perlu dicek".
  const status = card.items === 0 ? 'good' : isInfo ? 'unknown' : 'warn';
  const pill = card.items === 0 ? 'Tidak ada' : card.kind === 'payment_gap' ? 'Info, perlu verifikasi' : SEVERITY_LABEL[info.severity];
  return (
    <div className="kpi">
      <dt>
        <span>{info.label}</span>
      </dt>
      <dd>
        <span className="kpi-value">{fmtInt(card.items)} item</span>
        <StatusPill status={status} label={pill} />
        {info.amountLabel !== null ? (
          <span className="kpi-note">
            {info.amountLabel}: {fmtIdr(card.amount)}
          </span>
        ) : (
          <span className="kpi-note">Informasi saja, tidak ada nilai rupiah.</span>
        )}
        <span className="kpi-note">{info.explain}</span>
        <span className="kpi-note">Tindak lanjut: {info.followUp}</span>
        <Link href={href} aria-current={selected ? 'true' : undefined} aria-label={`Lihat rincian ${info.label}`}>
          {selected ? 'Rincian ditampilkan' : 'Lihat rincian'}
        </Link>
      </dd>
    </div>
  );
}

/**
 * Anomali Penjualan (docs/04 §34, G70): sumber = view `v_esb_oms_anom_*` (brand ber-data OMS). Kartu per jenis, tabel per
 * cabang-hari, rincian per jenis (drill-down) + ekspor CSV. Eksekutif / Finance melihat semua cabang dalam cakupan PT;
 * kepala toko hanya cabangnya (sesi ber-cabang dipotong di lib/g70-page.ts dan ditegakkan row policy kelas BR).
 */
export default async function AnomaliesPage({ searchParams }: { searchParams: G70SearchParams }) {
  const { ctx, adjusted, raw, branched } = await g70Page(searchParams);
  const { from, to } = ctx.filters;
  const ptNames = ctx.filters.pt.map(codeName).join(', ');

  const [sumR, dayR] = await Promise.all([settle(run<SummaryRaw>('anom_summary', ctx)), settle(TABLE_LOADERS['anom-branch-day'](ctx))]);
  const { cards } = sumR.ok ? buildKindCards(sumR.data) : { cards: [] as KindCard[] };
  const kind = sumR.ok ? pickKind(parseKindParam(raw.kind), cards) : null;
  const detailR = kind ? await settle(TABLE_LOADERS[KIND_INFO[kind].table](ctx)) : null;
  const total = cards.reduce((a, c) => a + c.items, 0);

  return (
    <>
      <PageHeader title="Anomali Penjualan" question="Di cabang dan hari mana data struk penjualan tidak wajar, dan apa tindak lanjutnya?" />
      <FilterNotice adjusted={adjusted} />

      {branched ? (
        <G68Form
          path="/anomalies"
          label="Pilih rentang tanggal"
          carry={{ kind: parseKindParam(raw.kind) }}
          summary={<>Periode: {fmtRange(from, to)}. Hanya cabang yang ditugaskan kepada Anda.</>}
        >
          <label>
            Dari tanggal <input type="date" name="from" defaultValue={from} required />
          </label>
          <label>
            Sampai tanggal <input type="date" name="to" defaultValue={to} required />
          </label>
        </G68Form>
      ) : (
        <p className="muted small">
          Periode: {fmtRange(from, to)}. PT: {ptNames}. Cabang dan tanggal diatur lewat filter di atas.
        </p>
      )}

      <p className="muted small">
        Pemeriksaan berasal dari data struk (OMS) dan hanya mencakup brand yang sudah memiliki data struk. Hari bisnis dihitung dari jam masuk struk
        dikurangi 4 jam. Data sampai kemarin (hari berjalan tidak dihitung). &quot;Nomor struk loncat&quot; dan &quot;Selisih tagihan vs pembayaran&quot; berstatus
        info (yang kedua perlu verifikasi), bukan peringatan.
      </p>

      {!sumR.ok ? (
        <ErrorCard title="Ringkasan anomali" refId={sumR.ref} reason={sumR.reason} />
      ) : total === 0 ? (
        <EmptyState
          tone="positive"
          title="Tidak ada anomali pada rentang ini."
          reason="Tidak ada temuan untuk cabang dan tanggal terpilih, atau brand ini belum memiliki data struk pada rentang tersebut."
        />
      ) : (
        <Section title="Ringkasan per jenis" id="summary">
          <dl className="kpi-row">
            {cards.map((c) => (
              <KindCardView key={c.kind} card={c} href={kindHref(raw, c.kind)} selected={kind === c.kind} />
            ))}
          </dl>
        </Section>
      )}

      {sumR.ok && total > 0 ? (
        <>
          <Section title="Per cabang dan hari" id="branch-day">
            <Block result={dayR} title="Anomali per cabang dan hari">
              {(rows) => (
                <DataTable
                  caption={TABLES['anom-branch-day'].caption}
                  columns={TABLES['anom-branch-day'].columns}
                  rows={rows as TableRow[]}
                  csvName="anom-branch-day"
                  defaultSort={{ key: 'day', dir: 'desc' }}
                  emptyTitle="Tidak ada anomali."
                />
              )}
            </Block>
          </Section>

          <Section title={kind ? `Rincian: ${KIND_INFO[kind].label}` : 'Rincian'} id="detail">
            {kind && detailR ? (
              <>
                <p className="muted small">
                  {KIND_INFO[kind].explain} Tindak lanjut: {KIND_INFO[kind].followUp}
                </p>
                <Block result={detailR} title={TABLES[KIND_INFO[kind].table].caption}>
                  {(rows) => (
                    <DataTable
                      caption={TABLES[KIND_INFO[kind].table].caption}
                      columns={TABLES[KIND_INFO[kind].table].columns}
                      rows={rows as TableRow[]}
                      csvName={KIND_INFO[kind].table}
                      emptyTitle="Tidak ada rincian pada rentang ini."
                    />
                  )}
                </Block>
              </>
            ) : (
              <p className="muted small">Pilih &quot;Lihat rincian&quot; pada salah satu jenis di atas untuk membuka daftar struk atau baris yang terkena.</p>
            )}
          </Section>
        </>
      ) : null}
    </>
  );
}
