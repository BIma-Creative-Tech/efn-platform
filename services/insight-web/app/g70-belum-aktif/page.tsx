import type { Metadata } from 'next';
import { InfoPage } from '@/components/InfoPage';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Segera hadir' };

/** INSIGHT_G70_ENABLED != "true" (docs/04 §34): Anomali Penjualan belum diaktifkan. Tanpa data. */
export default function G70NotEnabledPage() {
  return (
    <InfoPage title="Halaman ini segera hadir" showOdooLink>
      Halaman Anomali Penjualan belum diaktifkan. Hubungi administrator bila Anda memerlukannya.
    </InfoPage>
  );
}
