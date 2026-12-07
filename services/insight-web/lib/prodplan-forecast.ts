/**
 * Pemuat forecast pesanan toko untuk `/produksi/forecast` (server-only; docs/04 §30.18.5, ADR-051 A3).
 * Sumber = view ClickHouse `efn_insight.v_esb_store_order_forecast` lewat katalog query bernama (`sof_*`, lib/queries.ts) dan
 * `chQuery`: cakupan PT dihitung dari SESI Insight terverifikasi (bukan dari URL); filter pemasok wajib. Tidak ada panggilan
 * ESB dan tidak ada akses prodplan di sini; MOQ dibaca halaman lewat prodplan (`loadOrderMoq`).
 * Kegagalan ClickHouse = `Result` gagal dengan referensi korelasi (halaman menampilkan kartu galat), bukan exception.
 */
import 'server-only';
import { esbCodesOf } from './claims';
import { chQuery } from './clickhouse';
import { settle, type Result } from './loaders';
import { FORECAST_IMPORT_MAX_LINES, parseForecastRow, type ForecastRow } from './prodplan-moq';
import type { Session } from './session';

export interface ForecastOption {
  /** `brand:branch_id` */
  value: string;
  label: string;
}

type Raw = Record<string, unknown>;

const optionValue = (brand: unknown, id: unknown): string | null => {
  const n = Number(id);
  return typeof brand === 'string' && /^[a-z]{2,8}$/.test(brand) && Number.isSafeInteger(n) && n >= 1 ? `${brand}:${n}` : null;
};

/** Pemasok yang punya forecast (brand:branch_id + nama), sesuai cakupan PT sesi. */
export async function loadForecastSuppliers(session: Session): Promise<Result<ForecastOption[]>> {
  const r = await settle(chQuery<Raw>('sof_suppliers', session, { pt: esbCodesOf(session.codes) }));
  if (!r.ok) return r;
  const out: ForecastOption[] = [];
  for (const row of r.data) {
    const value = optionValue(row.brand, row.supplier_branch_id);
    if (value) out.push({ value, label: typeof row.supplier_label === 'string' && row.supplier_label !== '' ? row.supplier_label : `Cabang #${String(row.supplier_branch_id)}` });
  }
  return { ok: true, data: out };
}

/** Toko peminta untuk satu pemasok (`supplier` = `brand:branch_id` yang sudah divalidasi ⊆ opsi pemasok). */
export async function loadForecastStores(session: Session, supplier: string): Promise<Result<ForecastOption[]>> {
  const r = await settle(chQuery<Raw>('sof_stores', session, { pt: esbCodesOf(session.codes), supplier: [supplier] }));
  if (!r.ok) return r;
  const out: ForecastOption[] = [];
  for (const row of r.data) {
    const value = optionValue(row.brand, row.requester_branch_id);
    if (value) out.push({ value, label: typeof row.requester_label === 'string' && row.requester_label !== '' ? row.requester_label : `Cabang #${String(row.requester_branch_id)}` });
  }
  return { ok: true, data: out };
}

export interface ForecastQuery {
  /** `brand:branch_id` pemasok (wajib). */
  supplier: string;
  /** Toko `brand:branch_id`; kosong = semua. */
  store: string | null;
  from: string;
  to: string;
}

export interface ForecastData {
  rows: ForecastRow[];
  /** true bila hasil menyentuh batas baris query (data lebih banyak daripada yang dimuat). */
  truncated: boolean;
}

export const FORECAST_QUERY_LIMIT = 5000;

export async function loadForecastRows(session: Session, q: ForecastQuery): Promise<Result<ForecastData>> {
  const r = await settle(
    chQuery<Raw>('sof_rows', session, {
      pt: esbCodesOf(session.codes),
      supplier: [q.supplier],
      branch: q.store ? [q.store] : [],
      from: q.from,
      to: q.to,
    }),
  );
  if (!r.ok) return r;
  const rows = r.data.map(parseForecastRow).filter((x): x is ForecastRow => x !== null);
  return { ok: true, data: { rows, truncated: r.data.length >= FORECAST_QUERY_LIMIT } };
}

/** Baris yang ditampilkan/diimpor sekaligus (= batas impor server). */
export const FORECAST_SHOWN_ROWS = FORECAST_IMPORT_MAX_LINES;
