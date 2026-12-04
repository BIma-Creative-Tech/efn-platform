/**
 * View-model halaman Anomali Penjualan (G70, docs/04 §34; kontrak view = docs/agent-reports/g70-contract.md A.5).
 * Murni (tanpa I/O): daftar kind, label, penjelasan + tindak lanjut (Bahasa Indonesia), severity, urutan kartu, dan
 * penggabungan baris ringkasan ClickHouse menjadi kartu per kind (kind tanpa baris tetap tampil dengan nol).
 */

export const ANOMALY_KINDS = ['date_shift', 'retail_sc', 'summary_gap', 'payment_gap', 'bill_seq_gap'] as const;
export type AnomalyKind = (typeof ANOMALY_KINDS)[number];
export type AnomalySeverity = 'warn' | 'info';

export const isAnomalyKind = (s: unknown): s is AnomalyKind => typeof s === 'string' && (ANOMALY_KINDS as readonly string[]).includes(s);

export interface KindInfo {
  label: string;
  /** Peringatan (`warn`) atau informasi (`info`). Nomor struk hilang = info: terjadi juga di hari normal (kemungkinan void). */
  severity: AnomalySeverity;
  /** Satu kalimat: apa artinya. */
  explain: string;
  /** Satu kalimat: tindak lanjut yang disarankan. */
  followUp: string;
  /** Arti kolom "Nilai" di kartu (kosong = nilai tidak bermakna untuk kind ini). */
  amountLabel: string | null;
  /** Nama tabel ekspor CSV detail (table-defs.ts). */
  table: 'anom-date-shift' | 'anom-retail-sc' | 'anom-summary-gap' | 'anom-payment-gap' | 'anom-bill-seq-gap';
}

export const KIND_INFO: Readonly<Record<AnomalyKind, KindInfo>> = {
  date_shift: {
    label: 'Tanggal bisnis bergeser',
    severity: 'warn',
    explain: 'Tanggal penjualan di ESB berbeda dari hari bisnis menurut jam masuk struk (biasanya karena end-day terlambat).',
    followUp: 'Minta outlet menutup hari (end-day) tepat waktu; saat membaca laporan, gunakan hari bisnis, bukan tanggal ESB.',
    amountLabel: 'Total struk',
    table: 'anom-date-shift',
  },
  retail_sc: {
    label: 'Service charge pada barang retail',
    severity: 'warn',
    explain: 'Baris kategori retail (mis. merchandise, kemasan) terkena service charge dan pajaknya, padahal seharusnya hanya PPN.',
    followUp: 'Periksa pengaturan pajak menu retail di ESB dan tagih koreksi ke outlet; nilai di kolom "Lebih tagih" adalah kelebihan yang perlu dikembalikan.',
    amountLabel: 'Lebih tagih',
    table: 'anom-retail-sc',
  },
  summary_gap: {
    label: 'Selisih struk vs ringkasan ESB',
    severity: 'warn',
    explain: 'Jumlah struk atau grand total dari data struk tidak sama dengan ringkasan harian ESB pada cabang-hari yang sama.',
    followUp: 'Tarik ulang data hari itu; bila selisih tetap, bandingkan struk satu per satu dengan laporan ESB.',
    amountLabel: 'Selisih grand total',
    table: 'anom-summary-gap',
  },
  payment_gap: {
    label: 'Selisih tagihan vs pembayaran',
    // v1 (T-5): info, bukan peringatan; belum terverifikasi apakah paymentTotal ESB sudah termasuk uang kembalian tunai.
    severity: 'info',
    explain: 'Dalam satu grup pembayaran (struk induk dan struk anak gabungan), total tagihan tidak sama dengan total yang dibayar. Info, perlu verifikasi: belum pasti apakah total bayar ESB sudah memuat uang kembalian tunai.',
    followUp: 'Periksa struk induk dan anak pada grup tersebut; pastikan pembayaran gabungan dicatat pada struk induk dan bedakan dari kembalian tunai.',
    amountLabel: 'Selisih bayar',
    table: 'anom-payment-gap',
  },
  bill_seq_gap: {
    label: 'Nomor struk loncat',
    severity: 'info',
    explain: 'Ada nomor urut struk yang tidak muncul. Ini juga terjadi di hari normal (kemungkinan struk di-void), jadi hanya informasi.',
    followUp: 'Tidak perlu tindakan rutin; tinjau hanya bila jumlah nomor hilang tiba-tiba melonjak pada satu cabang.',
    amountLabel: null,
    table: 'anom-bill-seq-gap',
  },
};

export const KIND_LABEL = (kind: string): string => (isAnomalyKind(kind) ? KIND_INFO[kind].label : kind);
export const SEVERITY_LABEL: Readonly<Record<AnomalySeverity, string>> = { warn: 'Peringatan', info: 'Info' };

/** Severity dari kontrak view; kind tak dikenal diperlakukan sebagai peringatan (fail-safe: tidak disembunyikan). */
export const severityOf = (kind: string, fromView?: unknown): AnomalySeverity => {
  if (isAnomalyKind(kind)) return KIND_INFO[kind].severity;
  return fromView === 'info' ? 'info' : 'warn';
};

const num = (v: unknown): number => {
  const n = Number(v ?? 0);
  return Number.isFinite(n) ? n : 0;
};

export interface SummaryRaw {
  kind: string;
  severity?: string;
  items_sum: number | string;
  amount_sum: number | string;
}

export interface KindCard {
  kind: AnomalyKind;
  items: number;
  amount: number;
}

/** Satu kartu per kind kontrak, urutan tetap; kind di luar kontrak diabaikan (dihitung di `unknown`). */
export function buildKindCards(rows: readonly SummaryRaw[]): { cards: KindCard[]; unknown: number } {
  const acc = new Map<AnomalyKind, KindCard>(ANOMALY_KINDS.map((k) => [k, { kind: k, items: 0, amount: 0 }]));
  let unknown = 0;
  for (const r of rows) {
    if (!isAnomalyKind(r.kind)) {
      unknown += 1;
      continue;
    }
    const c = acc.get(r.kind);
    if (c) {
      c.items += num(r.items_sum);
      c.amount += num(r.amount_sum);
    }
  }
  return { cards: ANOMALY_KINDS.map((k) => acc.get(k) as KindCard), unknown };
}

/** Kind terpilih untuk drill-down: param sah, selain itu kind peringatan pertama yang punya item, selain itu null. */
export function pickKind(param: string | undefined, cards: readonly KindCard[]): AnomalyKind | null {
  if (isAnomalyKind(param)) return param;
  return cards.find((c) => c.items > 0 && KIND_INFO[c.kind].severity === 'warn')?.kind ?? null;
}

/** Hanya kind kontrak yang boleh jadi nilai param `kind` di URL; selain itu undefined (diabaikan, bukan galat). */
export function parseKindParam(v: string | string[] | undefined): string | undefined {
  const s = Array.isArray(v) ? v[0] : v;
  return isAnomalyKind(s) ? s : undefined;
}
