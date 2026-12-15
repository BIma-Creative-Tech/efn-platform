import type { Metadata } from 'next';
import Link from 'next/link';
import { ErrorCard } from '@/components/blocks';
import { ForecastImport, type ImportablePlan } from '@/components/pp/ForecastImport';
import { Term } from '@/components/Term';
import { EmptyState, PageHeader, Section } from '@/components/ui';
import { wibToday } from '@/lib/dates';
import { fmtDate } from '@/lib/format';
import { firstParam, redirectIfExpired, requirePpSession, type SearchParams } from '@/lib/pp-page';
import { FORECAST_SHOWN_ROWS, loadForecastRows, loadForecastStores, loadForecastSuppliers } from '@/lib/prodplan-forecast';
import { loadMeta, loadOrderMoq, loadPlans } from '@/lib/prodplan-data';
import { fmtPlace } from '@/lib/prodplan-format';
import {
  WEEKDAY_LABEL,
  buildImportLines,
  filterForecastRows,
  fmtMoq,
  fmtPackages,
  fmtQty3,
  forecastDates,
  forecastLineView,
  spikeNote,
} from '@/lib/prodplan-moq';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Forecast pesanan toko' };

/**
 * `/produksi/forecast` (docs/04 §30.18.5, ADR-051 A3, mode `insight`): perkiraan pesanan toko ke pemasok (CK 4 / CKWH 38 / gudang)
 * per toko x produk untuk H+1 sampai H+7, dibaca dari view ClickHouse lewat sesi Insight. Setiap baris menampilkan forecast,
 * MOQ (dari prodplan), jumlah setelah dibulatkan ke kelipatan MOQ, jumlah paket, dan dasar hitung (hari dipakai, lonjakan dibuang).
 * Hanya saran: planner meninjau lalu mengimpor ke rencana draf. Mode `esb` tidak punya cakupan ClickHouse -> penjelasan.
 */
export default async function ForecastPage({ searchParams }: { searchParams: SearchParams }) {
  const { caller, caps, mode, insight } = await requirePpSession();
  const header = (
    <PageHeader
      title="Forecast pesanan toko"
      question="Berapa kira-kira yang akan dipesan tiap toko ke CK dan gudang dalam 7 hari ke depan, dan berapa setelah dibulatkan ke MOQ?"
    />
  );
  if (mode !== 'insight' || !insight) {
    return (
      <>
        {header}
        <EmptyState
          title="Forecast hanya tersedia pada mode pratinjau."
          reason="Halaman ini membaca data forecast lewat sesi Insight. Minta administrator mengaktifkan mode pratinjau (PRODPLAN_AUTH_MODE=insight)."
          icon="info"
        />
      </>
    );
  }

  const raw = await searchParams;
  const today = wibToday(new Date());
  const dates = forecastDates(today);
  const metaRes = await loadMeta(caller);
  redirectIfExpired(metaRes);

  const supRes = await loadForecastSuppliers(insight);
  if (!supRes.ok) {
    return (
      <>
        {header}
        <ErrorCard title="Daftar pemasok forecast" refId={supRes.ref} reason={supRes.reason} />
      </>
    );
  }
  const suppliers = supRes.data;
  if (suppliers.length === 0) {
    return (
      <>
        {header}
        <EmptyState
          title="Belum ada data forecast."
          reason="Forecast dihitung dari permintaan transfer toko 8 minggu terakhir; belum ada permintaan yang tercatat untuk PT Anda."
          icon="clock"
        />
      </>
    );
  }

  // Pemasok bawaan: cabang CK yang boleh direncanakan (meta), jika tidak ada yang cocok -> opsi pertama. Nilai URL divalidasi ⊆ opsi.
  const ckValues = new Set(
    metaRes.ok ? metaRes.data.brands.flatMap((b) => b.ck.map((c) => `${b.esb_brand}:${c.branch_id}`)) : [],
  );
  const supplierParam = firstParam(raw, 'supplier');
  const supplier =
    suppliers.find((s) => s.value === supplierParam)?.value ?? suppliers.find((s) => ckValues.has(s.value))?.value ?? suppliers[0].value;
  const [brand, supplierIdStr] = supplier.split(':');
  const supplierId = Number(supplierIdStr);
  const supplierLabel = suppliers.find((s) => s.value === supplier)?.label ?? supplier;

  const dateParam = firstParam(raw, 'tgl');
  const date = dateParam && dates.includes(dateParam) ? dateParam : '';
  const q = (firstParam(raw, 'q') ?? '').slice(0, 64);

  const storesRes = await loadForecastStores(insight, supplier);
  const stores = storesRes.ok ? storesRes.data : [];
  const storeParam = firstParam(raw, 'toko');
  const store = stores.find((s) => s.value === storeParam)?.value ?? null;

  const fcRes = await loadForecastRows(insight, { supplier, store, from: date || dates[0], to: date || dates[dates.length - 1] });
  const moqRes = await loadOrderMoq(caller, brand);
  const moqMap = new Map<string, number>(moqRes.ok ? moqRes.data.map((m) => [m.product_code, m.moq]) : []);

  const plansRes = caps.planner ? await loadPlans(caller, { brand, status: 'draft', limit: 50 }) : null;
  const importablePlans: ImportablePlan[] =
    plansRes && plansRes.ok
      ? plansRes.data.items
          .filter((p) => p.branch_id === undefined || p.branch_id === supplierId)
          .map((p) => ({
            id: p.id,
            rowVersion: p.row_version ?? null,
            label: `${p.plan_no || p.id} - ${p.production_date ? fmtDate(p.production_date) : '-'} - ${fmtPlace(p.branch_name, p.branch_id, p.production_location_name, p.production_location_id)}`,
          }))
      : [];
  const planParam = firstParam(raw, 'plan');

  const shown = fcRes.ok ? filterForecastRows(fcRes.data.rows, q) : [];
  const visible = shown.slice(0, FORECAST_SHOWN_ROWS);
  const views = visible.map((r) => forecastLineView(r, moqMap.get(r.product_code) ?? null));
  const imp = buildImportLines(visible, today);
  const skippedParts: string[] = [];
  if (imp.skipped.duplicate > 0) skippedParts.push(`${imp.skipped.duplicate} baris ganda (kunci produk, toko, tanggal sama) dilewati`);
  if (imp.skipped.out_of_window > 0) skippedParts.push(`${imp.skipped.out_of_window} baris di luar jendela H sampai H+7 dilewati`);
  if (shown.length > FORECAST_SHOWN_ROWS) skippedParts.push(`${shown.length - FORECAST_SHOWN_ROWS} baris melebihi batas ${FORECAST_SHOWN_ROWS} dan tidak ikut`);

  const qs = (extra: Record<string, string>): string => {
    const p = new URLSearchParams({ supplier });
    if (date) p.set('tgl', date);
    if (store) p.set('toko', store);
    if (q) p.set('q', q);
    for (const [k, v] of Object.entries(extra)) p.set(k, v);
    return p.toString();
  };

  return (
    <>
      {header}
      <Section title="Saring forecast" id="pp-fc-filter">
        <form className="pp-filter" method="get" action="/produksi/forecast">
          {planParam ? <input type="hidden" name="plan" value={planParam} /> : null}
          <div className="pp-field">
            <label htmlFor="pp-fc-supplier">Pemasok (cabang yang dipesan toko)</label>
            <select id="pp-fc-supplier" name="supplier" className="input" defaultValue={supplier}>
              {suppliers.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="pp-field">
            <label htmlFor="pp-fc-date">Tanggal</label>
            <select id="pp-fc-date" name="tgl" className="input" defaultValue={date}>
              <option value="">Semua (7 hari ke depan)</option>
              {dates.map((d) => (
                <option key={d} value={d}>
                  {fmtDate(d)}
                </option>
              ))}
            </select>
          </div>
          <div className="pp-field">
            <label htmlFor="pp-fc-store">Toko</label>
            <select id="pp-fc-store" name="toko" className="input" defaultValue={store ?? ''}>
              <option value="">Semua toko</option>
              {stores.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="pp-field">
            <label htmlFor="pp-fc-q">Produk (kode atau nama)</label>
            <input id="pp-fc-q" name="q" type="search" className="input" maxLength={64} defaultValue={q} />
          </div>
          <div className="pp-field pp-field-btn">
            <button type="submit" className="btn">
              Terapkan
            </button>
          </div>
        </form>
        {!storesRes.ok ? <p className="muted small">Daftar toko belum bisa dimuat (ref {storesRes.ref}); filter Toko dinonaktifkan sementara.</p> : null}
      </Section>

      <p className="muted small">
        Forecast = rata-rata permintaan 4 hari sejenis terakhir (hari yang sama dalam minggu) dari permintaan transfer toko ke {supplierLabel}, dengan hari lonjakan (lebih dari 3 kali median) dibuang.
        Ini saran, bukan janji: tinjau sebelum diimpor. MOQ <Term id="moq" /> dan paket <Term id="paket-moq" /> berasal dari pengaturan di tab MOQ halaman Kemasan &amp; MOQ.
      </p>
      {!moqRes.ok ? (
        <p className="pp-msg pp-msg-error" role="status">
          MOQ belum bisa dimuat ({moqRes.error.message}). Kolom MOQ dan paket dikosongkan; impor tetap membulatkan ke MOQ di server.
        </p>
      ) : null}

      <Section title={`Forecast ${date ? fmtDate(date) : 'H+1 sampai H+7'}`} id="pp-fc-table">
        {!fcRes.ok ? (
          <ErrorCard title="Forecast pesanan toko" refId={fcRes.ref} reason={fcRes.reason} />
        ) : views.length === 0 ? (
          <EmptyState
            title="Tidak ada forecast yang cocok dengan penyaring."
            reason="Coba pilih tanggal lain, semua toko, atau kosongkan kata kunci produk."
            icon="info"
          />
        ) : (
          <>
            {fcRes.data.truncated ? (
              <p className="pp-msg pp-msg-error" role="status">
                Data forecast melebihi batas muat; sebagian baris tidak tampil. Persempit dengan memilih tanggal atau toko.
              </p>
            ) : null}
            <div className="table-wrap" tabIndex={0} role="region" aria-label="Tabel forecast pesanan toko">
              <table className="table">
                <caption className="sr-only">Forecast pesanan toko ke {supplierLabel} per toko, produk, dan tanggal</caption>
                <thead>
                  <tr>
                    <th scope="col">Produk</th>
                    <th scope="col">Toko</th>
                    <th scope="col">Tanggal</th>
                    <th scope="col" className="num">
                      Forecast
                    </th>
                    <th scope="col" className="num">
                      MOQ <Term id="moq" />
                    </th>
                    <th scope="col" className="num">
                      Qty ke kelipatan MOQ
                    </th>
                    <th scope="col" className="num">
                      Paket <Term id="paket-moq" />
                    </th>
                    <th scope="col">Dasar hitung</th>
                  </tr>
                </thead>
                <tbody>
                  {views.map((v, i) => (
                    <tr key={`${v.row.product_code}|${v.row.requester_branch_id}|${v.row.forecast_date}|${i}`}>
                      <th scope="row">
                        {v.row.product_name || v.row.product_code}
                        {v.row.product_name ? <span className="muted small"> ({v.row.product_code})</span> : null}
                      </th>
                      <td>{v.row.requester_name || `Cabang #${v.row.requester_branch_id}`}</td>
                      <td>
                        {fmtDate(v.row.forecast_date)}
                        <span className="muted small"> ({WEEKDAY_LABEL[v.row.weekday] ?? '-'})</span>
                      </td>
                      <td className="num">
                        {fmtQty3(v.row.forecast_qty)}
                        {v.row.uom ? <span className="muted small"> {v.row.uom}</span> : null}
                      </td>
                      <td className="num">{v.moq === null ? <span className="muted">{fmtMoq(null)}</span> : fmtMoq(v.moq)}</td>
                      <td className="num">
                        {fmtQty3(v.qtyMoq)}
                        {v.raisedByMoq ? <span className="muted small"> (naik karena MOQ)</span> : null}
                      </td>
                      <td className="num">{fmtPackages(v.packages)}</td>
                      <td className="wrap">
                        <span className="small">{spikeNote(v.row.basis_days, v.row.spike_days_excluded)}</span>
                        {v.row.basis_days < 4 || v.row.spike_days_excluded > 0 ? <span className="sr-only"> (data kurang dari 4 hari sejenis atau ada lonjakan)</span> : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted small">
              Menampilkan {views.length} baris{shown.length > views.length ? ` dari ${shown.length}` : ''}. Baris dengan dasar kurang dari 4 hari kurang andal.
            </p>
          </>
        )}
      </Section>

      {caps.planner ? (
        fcRes.ok ? (
          <ForecastImport plans={importablePlans} lines={imp.lines} skippedNote={skippedParts.length > 0 ? `${skippedParts.join('; ')}.` : null} initialPlanId={planParam} />
        ) : null
      ) : (
        <p className="muted" role="note">
          Hanya Planner CK yang dapat mengimpor forecast ke rencana.
        </p>
      )}
      <p className="muted small">
        Belum punya rencana draf untuk pemasok ini? <Link href="/produksi/baru">Buat rencana</Link>, lalu kembali ke halaman ini (<Link href={`/produksi/forecast?${qs({})}`}>muat ulang</Link>).
      </p>
    </>
  );
}
