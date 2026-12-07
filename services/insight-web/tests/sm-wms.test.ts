import { describe, expect, it } from 'vitest';
import { binTotals, fmtLeadMin, parseBinZones, waveOnTime, zoneLabel } from '@/lib/sm-wms';

// Turunan murni halaman Gudang (docs/04 §28.17.2). ClickHouse JSON mengirim UInt64 sebagai string.
describe('waveOnTime (WH-1)', () => {
  it('kosong -> pct null (kartu "Belum ada gelombang selesai", bukan 0%)', () => {
    expect(waveOnTime([])).toEqual({ judged: 0, onTime: 0, pct: null });
  });

  it('semua zona dinilai: tepat waktu bila tidak ada zona telat; telat bila ada satu zona telat', () => {
    const r = waveOnTime([
      { wave_id: 1, zones_n: '2', judged_n: '2', late_n: '0' },
      { wave_id: 2, zones_n: '3', judged_n: '3', late_n: '1' },
    ]);
    expect(r).toEqual({ judged: 2, onTime: 1, pct: 50 });
  });

  it('wave dengan zona masih terbuka tanpa zona telat TIDAK dihitung tepat waktu (belum selesai)', () => {
    const r = waveOnTime([{ wave_id: 3, zones_n: '3', judged_n: '1', late_n: '0' }]);
    expect(r).toEqual({ judged: 0, onTime: 0, pct: null });
  });

  it('wave dengan zona terbuka tetapi sudah ada zona telat -> pasti telat, masuk penyebut', () => {
    const r = waveOnTime([{ wave_id: 4, zones_n: '3', judged_n: '1', late_n: '1' }]);
    expect(r).toEqual({ judged: 1, onTime: 0, pct: 0 });
  });

  it('wave tanpa jadwal/penilaian (judged_n = 0) tidak masuk penyebut', () => {
    expect(waveOnTime([{ wave_id: 5, zones_n: 1, judged_n: 0, late_n: 0 }]).pct).toBeNull();
  });
});

describe('zoneLabel', () => {
  it('memakai nama bila ada; zona 0 tanpa nama = "Di luar zona"; id > 0 tanpa nama = "Zona #id"', () => {
    expect(zoneLabel(8, 'DRY')).toBe('DRY');
    expect(zoneLabel(0, '')).toBe('Di luar zona');
    expect(zoneLabel('0', null)).toBe('Di luar zona');
    expect(zoneLabel('12', undefined)).toBe('Zona #12');
  });
});

describe('fmtLeadMin', () => {
  it('menit, jam, hari; nilai tidak sah -> "-"', () => {
    expect(fmtLeadMin(0)).toBe('0 menit');
    expect(fmtLeadMin(45)).toBe('45 menit');
    expect(fmtLeadMin(60)).toBe('1 jam');
    expect(fmtLeadMin(125)).toBe('2 jam 5 menit');
    expect(fmtLeadMin(24 * 60)).toBe('1 hari');
    expect(fmtLeadMin(27 * 60)).toBe('1 hari 3 jam');
    expect(fmtLeadMin(-1)).toBe('-');
    expect(fmtLeadMin(Number.NaN)).toBe('-');
  });
});

describe('parseBinZones + binTotals (WH-4/WH-5)', () => {
  const zones = parseBinZones([
    { zone_location_id: '8', zone_label: 'DRY', bins_n: '10', empty_n: '2', full_n: '1', measured_n: '5', util_avg: 0.5, missing_bins: '3' },
    { zone_location_id: '9', zone_label: 'CHL', bins_n: '4', empty_n: '4', full_n: '0', measured_n: '0', util_avg: null, missing_bins: '0' },
    { zone_location_id: '10', zone_label: 'FRZ', bins_n: '6', empty_n: '0', full_n: '2', measured_n: '5', util_avg: 1, missing_bins: '0' },
  ]);

  it('utilisasi dikalikan 100; null tetap null (zona tanpa batas berat/kapasitas)', () => {
    expect(zones.map((z) => z.avgPct)).toEqual([50, null, 100]);
    expect(zones[0]).toMatchObject({ zoneId: 8, zone: 'DRY', bins: 10, empty: 2, full: 1, measured: 5, missingBins: 3 });
  });

  it('total: rata-rata tertimbang rak terukur; zona tanpa pengukuran tidak menarik rata-rata ke nol', () => {
    const t = binTotals(zones);
    expect(t).toMatchObject({ bins: 20, empty: 6, full: 3, missingBins: 3 });
    expect(t.avgPct).toBeCloseTo(75, 5); // (50*5 + 100*5) / 10
  });

  it('tanpa zona -> avgPct null', () => {
    expect(binTotals([])).toEqual({ bins: 0, empty: 0, full: 0, missingBins: 0, avgPct: null });
  });
});
