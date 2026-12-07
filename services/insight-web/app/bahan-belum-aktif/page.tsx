import type { Metadata } from 'next';
import { InfoPage } from '@/components/InfoPage';

export const dynamic = 'force-dynamic';
export const metadata: Metadata = { title: 'Segera hadir' };

/** INSIGHT_MATERIAL_ENABLED != "true" (docs/04 §35.5): halaman Bahan & produksi CK belum diaktifkan. Tanpa data. */
export default function BahanNotEnabledPage() {
  return (
    <InfoPage title="Halaman ini segera hadir" showOdooLink>
      Halaman Bahan &amp; produksi CK belum diaktifkan. Hubungi administrator bila Anda memerlukannya.
    </InfoPage>
  );
}
