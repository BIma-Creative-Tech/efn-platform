'use client';
/**
 * MOQ produk (docs/04 §30.18.4 + §30.18.7, G72): daftar `order-moq` per brand, saran MOQ (`GET /v1/moq-suggestions`, 1..50 kode,
 * sinkron) dan pengaturan/penghapusan MOQ oleh Planner CK (`PUT /v1/order-moq/{brand}/{code}`). Saran hanya usulan: baru
 * tersimpan setelah Planner menekan "Pakai saran" atau mengisi manual.
 */
import { useRouter } from 'next/navigation';
import { useId, useState, useTransition } from 'react';
import { Term } from '@/components/Term';
import { announce } from '@/lib/client-nav';
import { useBusy } from '@/lib/loading-store';
import { callAction, fetchMoqSuggestions } from '@/lib/prodplan-call';
import { MOQ_FLAG_LABEL, MOQ_MAX, MOQ_MIN, MOQ_SOURCE_LABEL, MOQ_SUGGEST_MAX_CODES, fmtMoq, parseCodeList, parseMoq } from '@/lib/prodplan-moq';
import type { MoqItem, MoqSuggestion } from '@/lib/prodplan-types';
import { fmtWibDateTime } from '@/lib/prodplan-format';

export function MoqPanel({ brand, items, editable }: { brand: string; items: readonly MoqItem[]; editable: boolean }): React.ReactNode {
  const router = useRouter();
  const uid = useId();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [extra, setExtra] = useState('');
  const [suggestions, setSuggestions] = useState<MoqSuggestion[] | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [newCode, setNewCode] = useState('');
  const [newMoq, setNewMoq] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [pending, start] = useTransition();
  useBusy(pending);

  const toggle = (code: string): void =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(code)) n.delete(code);
      else n.add(code);
      return n;
    });

  const suggest = (): void => {
    setError(null);
    setInfo(null);
    const typed = parseCodeList(extra, 10_000);
    const all = [...new Set([...selected, ...typed.codes])];
    if (typed.invalid.length > 0) {
      setError(`Kode tidak valid: ${typed.invalid.join(', ')}.`);
      return;
    }
    if (all.length === 0) {
      setError('Pilih atau ketik minimal satu kode produk.');
      return;
    }
    if (all.length > MOQ_SUGGEST_MAX_CODES) {
      setError(`Maksimal ${MOQ_SUGGEST_MAX_CODES} kode sekali ambil saran (sekarang ${all.length}).`);
      return;
    }
    start(async () => {
      const res = await fetchMoqSuggestions(brand, all);
      if (!res.ok) {
        setError(res.message);
        announce(res.message);
        return;
      }
      setSuggestions(res.items);
      announce(`${res.items.length} saran MOQ dimuat.`);
    });
  };

  const save = (code: string, raw: string, source: 'manual' | 'suggested'): void => {
    setError(null);
    setInfo(null);
    const blank = raw.trim() === '';
    if (!blank && parseMoq(raw.trim()) === null) {
      setError(`MOQ harus bilangan bulat ${MOQ_MIN}..${MOQ_MAX}.`);
      return;
    }
    start(async () => {
      const res = await callAction('order-moq', { brand, product_code: code, moq: blank ? null : raw.trim(), source }, 'PUT');
      if (!res.ok) {
        setError(res.message);
        announce(res.message);
        return;
      }
      setInfo(blank ? `MOQ ${code} dihapus.` : `MOQ ${code} disimpan.`);
      announce(blank ? 'MOQ dihapus.' : 'MOQ disimpan.');
      setDraft((d) => {
        const n = { ...d };
        delete n[code];
        return n;
      });
      router.refresh();
    });
  };

  return (
    <div className="stack">
      <p className="muted">
        <Term id="moq" /> = jumlah pesan minimum per paket. Jumlah forecast dibulatkan ke atas ke kelipatan MOQ; jumlah paket = jumlah ÷ MOQ <Term id="paket-moq" />.
      </p>

      <div className="table-wrap" tabIndex={0} role="region" aria-label="Tabel MOQ produk">
        <table className="table">
          <caption className="sr-only">MOQ produk untuk brand ini</caption>
          <thead>
            <tr>
              <th scope="col">Pilih</th>
              <th scope="col">Kode produk</th>
              <th scope="col" className="num">
                MOQ
              </th>
              <th scope="col">Sumber</th>
              <th scope="col">Diubah</th>
              {editable ? <th scope="col">Ubah MOQ</th> : null}
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={editable ? 6 : 5} className="muted">
                  Belum ada MOQ yang diatur untuk brand ini.
                </td>
              </tr>
            ) : null}
            {items.map((m) => {
              const id = `${uid}-${m.product_code}`;
              const value = draft[m.product_code] ?? String(m.moq);
              return (
                <tr key={m.product_code}>
                  <td>
                    <input id={`${id}-sel`} type="checkbox" checked={selected.has(m.product_code)} onChange={() => toggle(m.product_code)} />
                    <label className="sr-only" htmlFor={`${id}-sel`}>
                      Pilih {m.product_code} untuk saran MOQ
                    </label>
                  </td>
                  <th scope="row">{m.product_code}</th>
                  <td className="num">{fmtMoq(m.moq)}</td>
                  <td>{m.source ? (MOQ_SOURCE_LABEL[m.source] ?? m.source) : '-'}</td>
                  <td className="small">
                    {m.updated_by_name ?? '-'}
                    {m.updated_at ? <span className="muted"> - {fmtWibDateTime(m.updated_at)}</span> : null}
                  </td>
                  {editable ? (
                    <td>
                      <label className="sr-only" htmlFor={`${id}-moq`}>
                        MOQ baru untuk {m.product_code}
                      </label>
                      <input
                        id={`${id}-moq`}
                        className="input pp-moq-input"
                        inputMode="numeric"
                        value={value}
                        onChange={(e) => setDraft((d) => ({ ...d, [m.product_code]: e.target.value }))}
                      />{' '}
                      <button type="button" className="btn btn-sm" disabled={pending} onClick={() => save(m.product_code, value, 'manual')}>
                        Simpan<span className="sr-only"> MOQ {m.product_code}</span>
                      </button>{' '}
                      <button type="button" className="btn btn-sm" disabled={pending} onClick={() => save(m.product_code, '', 'manual')}>
                        Hapus<span className="sr-only"> MOQ {m.product_code}</span>
                      </button>
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {editable ? (
        <fieldset className="pp-fieldset">
          <legend>Atur MOQ produk baru</legend>
          <div className="pp-filter">
            <div className="pp-field">
              <label htmlFor={`${uid}-nc`}>Kode produk</label>
              <input id={`${uid}-nc`} className="input" value={newCode} onChange={(e) => setNewCode(e.target.value)} maxLength={40} />
            </div>
            <div className="pp-field">
              <label htmlFor={`${uid}-nm`}>MOQ ({MOQ_MIN}-{MOQ_MAX})</label>
              <input id={`${uid}-nm`} className="input pp-moq-input" inputMode="numeric" value={newMoq} onChange={(e) => setNewMoq(e.target.value)} />
            </div>
            <div className="pp-field pp-field-btn">
              <button
                type="button"
                className="btn"
                disabled={pending || newCode.trim() === '' || newMoq.trim() === ''}
                onClick={() => {
                  save(newCode.trim(), newMoq, 'manual');
                  setNewCode('');
                  setNewMoq('');
                }}
              >
                Simpan MOQ
              </button>
            </div>
          </div>
        </fieldset>
      ) : null}

      <fieldset className="pp-fieldset">
        <legend>Saran MOQ</legend>
        <p className="muted small">
          Centang produk di tabel atau ketik kode tambahan (pisahkan dengan koma atau spasi). Maksimal {MOQ_SUGGEST_MAX_CODES} kode. Saran dihitung dari resep dan aturan kemasan bahan; periksa sebelum dipakai.
        </p>
        <div className="pp-field">
          <label htmlFor={`${uid}-extra`}>Kode produk tambahan</label>
          <textarea id={`${uid}-extra`} className="input" rows={2} value={extra} onChange={(e) => setExtra(e.target.value)} />
        </div>
        <div className="pp-form-actions">
          <button type="button" className="btn btn-primary" disabled={pending} onClick={suggest}>
            {pending ? 'Memuat...' : 'Ambil saran MOQ'}
          </button>
        </div>
      </fieldset>

      {suggestions ? (
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Tabel saran MOQ">
          <table className="table">
            <caption className="sr-only">Saran MOQ per produk</caption>
            <thead>
              <tr>
                <th scope="col">Produk</th>
                <th scope="col" className="num">
                  Saran MOQ
                </th>
                <th scope="col" className="num">
                  MOQ sekarang
                </th>
                <th scope="col">Bahan pembatas</th>
                <th scope="col">Catatan</th>
                {editable ? <th scope="col">Aksi</th> : null}
              </tr>
            </thead>
            <tbody>
              {suggestions.length === 0 ? (
                <tr>
                  <td colSpan={editable ? 6 : 5} className="muted">
                    Tidak ada saran.
                  </td>
                </tr>
              ) : null}
              {suggestions.map((s) => (
                <tr key={s.product_code}>
                  <th scope="row">
                    {s.product_name || s.product_code}
                    {s.product_name ? <span className="muted small"> ({s.product_code})</span> : null}
                  </th>
                  <td className="num">
                    {s.suggested_moq === null ? 'Tidak tersedia' : fmtMoq(s.suggested_moq)}
                    {s.capped ? <span className="muted small"> (dibatasi maks {MOQ_MAX})</span> : null}
                  </td>
                  <td className="num">{fmtMoq(s.current_moq)}</td>
                  <td className="wrap">{s.limiting_codes.length === 0 ? '-' : s.limiting_codes.join(', ')}</td>
                  <td className="wrap">{s.flags.length === 0 ? '-' : s.flags.map((f) => MOQ_FLAG_LABEL[f] ?? f).join(', ')}</td>
                  {editable ? (
                    <td>
                      {s.suggested_moq === null ? (
                        <span className="muted">-</span>
                      ) : (
                        <button type="button" className="btn btn-sm" disabled={pending} onClick={() => save(s.product_code, String(s.suggested_moq), 'suggested')}>
                          Pakai saran<span className="sr-only"> untuk {s.product_code}</span>
                        </button>
                      )}
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {error ? (
        <p role="alert" className="pp-msg pp-msg-error">
          <strong>Gagal:</strong> {error}
        </p>
      ) : null}
      {info ? (
        <p role="status" className="pp-msg pp-msg-ok">
          {info}
        </p>
      ) : null}
    </div>
  );
}
