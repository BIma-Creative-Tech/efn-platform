'use client';
/**
 * Aksi "Impor ke rencana" pada `/produksi/forecast` (docs/04 §30.18.7 `POST /v1/plans/{id}/demand-forecast`): memilih rencana
 * draf lalu mengirim baris forecast yang sedang tampil (maks 500). Server membulatkan ke kelipatan MOQ, mengelompokkan per
 * produk, dan MENGGANTI semua baris forecast rencana itu; baris impor PR/manual tidak tersentuh. `row_version` rencana ikut
 * dikirim (409 bila rencana berubah). Validasi di sini hanya UX; prodplan tetap sumber validasi.
 */
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useId, useState, useTransition } from 'react';
import { announce } from '@/lib/client-nav';
import { useBusy } from '@/lib/loading-store';
import { callAction } from '@/lib/prodplan-call';
import { IMPORT_REJECT_LABEL, parseImportResult, type ImportLine, type ImportResult } from '@/lib/prodplan-moq';

export interface ImportablePlan {
  id: string;
  label: string;
  /** null = ringkasan daftar tidak memuat versi: buka rencananya dulu (tidak bisa diimpor dari sini). */
  rowVersion: number | null;
}

export function ForecastImport({
  plans,
  lines,
  skippedNote,
  initialPlanId,
}: {
  plans: readonly ImportablePlan[];
  lines: readonly ImportLine[];
  /** Keterangan baris yang tidak ikut diimpor (duplikat, di luar jendela, melebihi 500). */
  skippedNote: string | null;
  initialPlanId?: string;
}): React.ReactNode {
  const router = useRouter();
  const uid = useId();
  const usable = plans.filter((p) => p.rowVersion !== null);
  const [planId, setPlanId] = useState<string>(usable.find((p) => p.id === initialPlanId)?.id ?? usable[0]?.id ?? '');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ planId: string; r: ImportResult } | null>(null);
  const [pending, start] = useTransition();
  useBusy(pending);

  const plan = usable.find((p) => p.id === planId);
  const blocked = lines.length === 0 ? 'Tidak ada baris forecast untuk diimpor pada filter ini.' : usable.length === 0 ? 'Belum ada rencana draf untuk pemasok ini. Buat rencana baru dulu.' : null;

  const submit = (): void => {
    if (!plan || plan.rowVersion === null) return;
    setError(null);
    setResult(null);
    start(async () => {
      const res = await callAction('demand-forecast', { id: plan.id, row_version: plan.rowVersion, lines });
      if (!res.ok) {
        const names = res.fields.length > 0 ? ` (isian: ${res.fields.join(', ')})` : '';
        setError(`${res.message}${names}`);
        announce(res.message);
        return;
      }
      const parsed = parseImportResult(res.data);
      if (!parsed) {
        setError('Respons impor tidak dikenali. Buka rencana untuk memeriksa hasilnya.');
        return;
      }
      const text = `Impor selesai: ${parsed.lines} baris untuk ${parsed.products} produk.`;
      setResult({ planId: plan.id, r: parsed });
      announce(text);
      router.refresh();
    });
  };

  return (
    <section className="card pp-forecast-import" aria-labelledby={`${uid}-h`}>
      <h3 className="card-title" id={`${uid}-h`}>
        Impor ke rencana
      </h3>
      <p className="muted small">
        Mengimpor {lines.length} baris yang tampil sebagai permintaan sumber &quot;Forecast pesanan toko&quot;. Jumlah dibulatkan ke atas ke kelipatan MOQ oleh server, dan impor ini <strong>mengganti</strong> semua baris forecast di rencana yang dipilih.
        Baris impor PR dan manual tidak berubah. Hasil hitung perlu diperbarui setelahnya.
      </p>
      {skippedNote ? (
        <p className="muted small" role="note">
          {skippedNote}
        </p>
      ) : null}
      <div className="pp-form">
        <div className="pp-field">
          <label htmlFor={`${uid}-plan`}>Rencana draf tujuan</label>
          <select id={`${uid}-plan`} className="input" value={planId} disabled={pending || usable.length === 0} onChange={(e) => setPlanId(e.target.value)}>
            {usable.length === 0 ? <option value="">Tidak ada rencana draf</option> : null}
            {usable.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
        {plans.length > usable.length ? (
          <p className="muted small">{plans.length - usable.length} rencana draf tidak bisa dipilih di sini karena versinya tidak diketahui; buka rencananya langsung.</p>
        ) : null}
        <div className="pp-form-actions">
          <button type="button" className="btn btn-primary" disabled={pending || blocked !== null || !plan} aria-describedby={blocked ? `${uid}-why` : undefined} onClick={submit}>
            {pending ? 'Mengimpor...' : 'Impor ke rencana'}
          </button>
        </div>
        {blocked ? (
          <p id={`${uid}-why`} className="muted small pp-reason">
            {blocked}
          </p>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="pp-msg pp-msg-error">
          <strong>Gagal:</strong> {error}
        </p>
      ) : null}
      {result ? (
        <div role="status" className="pp-msg pp-msg-ok">
          <p>
            <strong>Selesai:</strong> {result.r.lines} baris untuk {result.r.products} produk diimpor
            {result.r.roundedLines > 0 ? `; ${result.r.roundedLines} baris dibulatkan ke kelipatan MOQ` : ''}. Hasil hitung kedaluwarsa: hitung ulang di rencana.{' '}
            <Link href={`/produksi/${encodeURIComponent(result.planId)}`}>Buka rencana</Link>
          </p>
          {result.r.rejected.length > 0 ? (
            <details>
              <summary>{result.r.rejected.length} produk tidak diimpor</summary>
              <ul>
                {result.r.rejected.map((x, i) => (
                  <li key={`${x.code}-${i}`}>
                    <code>{x.code}</code>: {IMPORT_REJECT_LABEL[x.reason] ?? 'Ditolak'}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
