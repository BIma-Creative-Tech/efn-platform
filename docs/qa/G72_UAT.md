# UAT G72 — Production Order mode pratinjau (login Insight, MOQ, kemasan, forecast pesanan toko)

Untuk: **Planner CK** (peran `pp_planner`) dan **Kepala gudang** (peran `pp_warehouse`). Kontrak: `docs/04_SERVICE_CONTRACTS.md` §30.18
(amandemen A3), ADR-051 §9 (Proposed). Format mengikuti `docs/qa/G66_UAT.md` (kotak centang; Given/When/Then).

> **Status verifikasi.** Skenario ini ditulis dari pembacaan kode; belum pernah dijalankan di browser. Catat setiap selisih di kolom
> "Hasil". Semua nama produk, kode, dan angka di bawah SINTETIS; ganti dengan data staging, lalu hitung ulang angka yang diharapkan
> dengan rumus yang sama.
>
> **Ruang lingkup mode pratinjau.** Pengguna masuk lewat Insight (cookie sesi Insight), BUKAN login ESB. prodplan membaca ESB dengan akun
> service (GET saja). **Tidak ada dokumen yang dikirim ke ESB.** Posting, kirim ulang, lanjutkan posting, dan pembatalan yang butuh
> penghapusan di ESB selalu ditolak (403 `preview_mode`).

## 0. Prasyarat (disiapkan administrator)

- [ ] prodplan berjalan dengan `PRODPLAN_AUTH_MODE=insight`; Insight dengan `INSIGHT_PP_AUTH_MODE=insight` (nilai harus sama; selisih ->
      halaman Produksi menampilkan pesan konfigurasi, bukan halaman). `PRODPLAN_WRITE_ENABLED=false`. Lingkungan ESB = staging.
- [ ] Dua akun Insight: **Planner A** (grup Odoo planner Produksi + akses PT PB) dan **Kepala gudang B** (grup gudang + akses PT PB);
      satu akun **C** tanpa peran Produksi; satu akun **D** peran Produksi tetapi PT lain (bukan PB).
- [ ] `PRODPLAN_SOURCE_LOCATIONS` terisi (mis. cabang CK-1 -> lokasi gudang 8; cabang toko-12 -> lokasi 21 dan 22) agar usulan transfer
      bisa berasal dari lebih dari satu lokasi.
- [ ] Data uji sintetis di ESB staging: produk jadi **KOPI-SUSU** (BOM Assembly: 50 ml susu + 15 g kopi per porsi), **ROTI-A** (BOM
      Assembly), produk **TANPA-BOM** (tanpa BOM Assembly), bahan **SUSU** (ML) dan **KOPI** (GR).
- [ ] Forecast pesanan toko tersedia untuk besok sampai H+7 (dari modul forecast Insight) untuk KOPI-SUSU dan ROTI-A, minimal dua toko.

## 1. Akses dan banner

- [ ] **Planner A masuk.** Given sesi Insight A; When membuka `/produksi`; Then halaman tampil, banner "Mode pratinjau — tidak ada dokumen yang
      dikirim ke ESB" tampil di SEMUA halaman `/produksi*`; tidak ada halaman login ESB; tombol **Buat rencana** ada.
- [ ] **Kepala gudang B.** Given sesi B; When membuka `/produksi`; Then daftar tampil tanpa **Buat rencana**; halaman Kemasan & MOQ hanya baca.
- [ ] **Negatif: tanpa peran.** Given sesi C; When membuka `/produksi`; Then ditolak (halaman akses ditolak), tidak ada data rencana.
- [ ] **Negatif: PT lain.** Given sesi D; When membuka `/produksi` dan mencoba `/produksi/{id}` rencana PB milik A; Then rencana tidak
      terlihat (404/"tidak ditemukan"), bukan 403 yang membocorkan keberadaan.
- [ ] **Negatif: salah konfigurasi mode.** Given Insight `esb` tetapi prodplan `insight` (atau sebaliknya); When membuka `/produksi`; Then
      pesan konfigurasi `auth_mode` tidak cocok tampil; tidak ada panggilan data.

## 2. Kemasan utuh: atribut bahan dan saran repack

- [ ] **A mengisi atribut.** Given tab "Kemasan utuh" untuk brand pb; When A menyimpan aturan `SUSU`: satuan ML, isi kemasan 1000, umur setelah
      dibuka 72 jam, umur tertutup 180 hari, suhu Chiller, pemakaian harian per toko 600; Then tersimpan; kolom Sumber = "Manual"; kolom
      Saran tampil.
- [ ] **Saran "pakai utuh".** Given pemakaian harian 600 ML/toko dan umur dibuka 72 jam (1000 ml habis dalam ±1,7 hari < 3 hari); Then Saran =
      **Pakai utuh**, alasan "Habis terpakai sebelum umur setelah dibuka berakhir".
- [ ] **Saran "repack".** When A mengubah pemakaian harian menjadi 200 ML (1000 ml habis dalam 5 hari > 3 hari); Then Saran = **Repack**, alasan
      "Tidak habis sebelum umur setelah dibuka berakhir", kantong disarankan **500 ML** (200 x 72/24 = 600 ML dibulatkan KE BAWAH ke ukuran kantong
      terdekat 500).
- [ ] **Kemasan curah.** Given bahan `TEPUNG` satuan KG, isi kemasan 25; Then Saran = **Repack**, alasan "Kemasan curah (repack di gudang)"
      walau pemakaian harian kosong.
- [ ] **Kantong terlalu kecil.** Given bahan satuan GR, isi 1000, pemakaian harian 5, umur dibuka 24 jam (5 g/hari < kantong terkecil
      10 g); Then Saran Repack dengan alasan tambahan "Ukuran kantong terlalu kecil untuk dibuat" dan TANPA ukuran kantong.
- [ ] **Data kurang.** Given pemakaian harian kosong dan kemasan < 5 kg; Then Saran = **Belum diketahui** ("Data pemakaian harian atau umur
      setelah dibuka belum lengkap").
- [ ] **Override planner.** Given Saran Repack; When A memilih "Keputusan planner: Pakai utuh"; Then Saran = Pakai utuh, alasan "Keputusan
      planner".
- [ ] **Kosongkan atribut.** When A mengosongkan suhu lalu menyimpan; Then suhu kosong (bukan nilai lama); atribut yang tidak disentuh tetap.
- [ ] **Negatif 422.** When A mengisi suhu "hangat", umur tertutup 0 atau 4000, atau pemakaian harian negatif; Then ditolak dengan pesan
      "Isian tidak valid" dan nama kolom; data lama utuh.
- [ ] **Negatif konflik.** Given dua tab A membuka aturan yang sama; When keduanya menyimpan; Then simpanan kedua ditolak "data sudah diubah
      orang lain".
- [ ] **Negatif peran.** When B (gudang) mencoba menyimpan lewat permintaan langsung; Then 403.

## 3. Tab MOQ produk dan saran MOQ

- [ ] **Saran MOQ.** Given aturan kemasan SUSU 500 ML dan KOPI 150 GR; When A memasukkan kode `KOPI-SUSU` di "Saran MOQ"; Then saran **10 porsi**
      (1 kemasan susu = 10 porsi x 50 ml; 1 kemasan kopi = 10 porsi x 15 g), bahan pembatas SUSU dan KOPI, belum diatur (MOQ saat ini kosong).
- [ ] **Terima saran.** When A menyimpan MOQ 10 dengan sumber "saran"; Then daftar MOQ menampilkan 10, sumber "suggested", nama A, waktu.
- [ ] **MOQ manual.** When A mengganti MOQ `ROTI-A` menjadi 24 (manual); Then tersimpan, sumber manual.
- [ ] **Hapus MOQ.** When A mengosongkan MOQ `ROTI-A` dan menyimpan; Then baris hilang dari daftar (hapus, bukan nol); menghapus kode yang
      tidak punya MOQ juga sukses (idempoten).
- [ ] **Tanda saran.** Given `TANPA-BOM`; Then saran kosong dengan tanda "Tidak punya BOM Assembly". Given bahan tanpa aturan kemasan; Then tanda
      "Belum ada aturan kemasan untuk bahannya".
- [ ] **Batas atas.** Given kebutuhan kelipatan sangat besar (> 50); Then saran dibatasi 50 dan ditandai dibatasi (capped).
- [ ] **Negatif nilai.** When MOQ 0, 1001, 2,5, atau teks; Then ditolak sebelum/di server (422); data lama utuh.
- [ ] **Negatif kode.** When kode memuat `..` atau karakter di luar huruf, angka, `. _ / -`; Then ditolak. Kode memuat `/` (mis. `A/B`) sah dan
      tersimpan sebagai `A/B`.
- [ ] **Negatif jumlah kode.** When 51 kode sekaligus pada saran; Then ditolak ("maksimal 50 kode").
- [ ] **Negatif peran.** B hanya melihat daftar MOQ; PUT langsung oleh B -> 403.

## 4. Alur rencana lengkap (pratinjau)

Latar: Planner A membuat rencana PB untuk besok di CK-1.

- [ ] **Buat rencana.** When A memilih brand pb, cabang CK-1, lokasi produksi, tanggal besok; Then rencana berstatus **draf**, nomor `PP-PB-...`.
- [ ] **Impor forecast.** Given draf; When A membuka "Impor dari forecast pesanan toko" (hanya tampil di mode pratinjau, draf, planner) dan
      mengimpor forecast besok: KOPI-SUSU toko-12 = 7 porsi, toko-13 = 6 porsi, ROTI-A toko-12 = 30; Then respons ringkas: produk 2, baris 3.
      Tab Permintaan: KOPI-SUSU = **13** dibulatkan ke atas ke MOQ 10 -> **20**, sumber "Forecast pesanan toko", Paket = **2**; ROTI-A = 30 dengan
      MOQ 24 -> 48, Paket 2. `calc_status` = kedaluwarsa (stale).
- [ ] **Baris ditolak.** When forecast juga memuat `TANPA-BOM` dan kode asing `ZZZ`; Then keduanya tercantum "produk tidak diimpor" dengan alasan
      ("tidak punya BOM Assembly" / "tidak dikenal"), baris lain tetap masuk.
- [ ] **Semua ditolak (negatif).** When forecast hanya memuat kode tanpa BOM; Then pesan "Tidak ada baris forecast yang bisa diimpor"; rencana tak
      berubah.
- [ ] **Impor ulang idempoten.** When A mengimpor lagi dengan angka berbeda; Then baris forecast LAMA diganti seluruhnya (tidak dobel); baris manual
      dan usulan batch tidak tersentuh.
- [ ] **Tanggal di luar jendela (negatif).** When baris `forecast_date` kemarin atau H+8; Then seluruh impor ditolak (422), rencana tak berubah.
- [ ] **Baris ganda (negatif).** When dua baris (produk, toko, tanggal) sama; Then ditolak "baris forecast ganda".
- [ ] **Bukan kelipatan MOQ.** When A menambah baris manual ROTI-A = 30 (dua baris sumber berbeda tidak dilebur); Then baris manual bertanda
      "Bukan kelipatan MOQ" (30 / 24 = 1,25 paket); peringatan, TIDAK memblokir.
- [ ] **Hitung.** When A menekan **Hitung kebutuhan**; Then proses berjalan lalu `calc_status` = segar; tab Kebutuhan berisi bahan dengan
      kemasan ("N kemasan x 500 ML"), sisa kemasan, kekurangan; baris produksi mengikuti BOM bertingkat.
- [ ] **Usulan transfer multi-lokasi.** Given kebutuhan SUSU melebihi stok lokasi produksi; Then tab Transfer berisi usulan dari lebih dari satu
      lokasi sumber (mis. lokasi 21 dan 22 pada cabang toko-12 dan lokasi 8 CK-1) dengan nama cabang/lokasi; tiap usulan berstatus "diusulkan".
- [ ] **Ajukan.** When A **Ajukan**; Then status "diajukan"; A tidak bisa menyetujui rencana sendiri (SoD).
- [ ] **Putusan transfer.** When B menyetujui semua usulan transfer (atau menolak satu dengan alasan wajib); Then status per usulan terisi (siapa/kapan).
- [ ] **Setujui.** When B **Setujui** (hanya bila SEMUA usulan transfer sudah diputuskan; kalau belum -> pesan jelas); Then status "disetujui".
      Negatif: bila B juga pernah mengubah isi rencana (mis. impor/ubah permintaan) -> ditolak (SoD konten).
- [ ] **Pratinjau posting.** When membuka tab Posting; Then **pratinjau dokumen** tampil (transfer + produksi, dampak stok, digest); tombol
      **Posting**, **Kirim ulang**, **Lanjutkan posting** TIDAK tampil; tidak ada baris outbox.
- [ ] **Negatif: POST /post lewat API (403).** When klien mengirim langsung `POST /api/prodplan/plan-post` (atau permintaan prodplan `.../post`)
      atas rencana disetujui; Then **403 `preview_mode`**; status rencana tetap "disetujui"; tidak ada dokumen dan tidak ada panggilan tulis ke ESB
      (periksa log akun service: hanya GET). Sama untuk `outbox-resend` dan `plan-resume-posting`.
- [ ] **Batal.** When A membatalkan rencana (alasan wajib) pada draf/diajukan/disetujui; Then status "dibatalkan". Negatif: tidak ada skenario batal
      yang butuh penghapusan ESB di mode ini (tidak ada dokumen terkirim).

## 5. Batas mode dan data lintas mode

- [ ] **Rencana buatan mode ESB.** Given rencana lama dibuat saat prodplan mode `esb` (login ESB); When A (mode pratinjau) membukanya; Then boleh
      DIBACA, tetapi setiap perubahan (ubah permintaan, hitung, ajukan, impor forecast) ditolak 409 "dibuat dengan cara masuk yang berbeda"; tombol
      aksi disembunyikan/dinonaktifkan; A diarahkan membuat rencana baru.
- [ ] **Sebaliknya.** Given rencana buatan pratinjau; When prodplan dijalankan lagi di mode `esb`; Then perubahan ditolak 409 yang sama.
- [ ] **Konflik versi.** Given dua tab membuka rencana yang sama; When keduanya mengubah; Then yang kedua ditolak "sudah diubah orang lain".

## 6. Gangguan dan keamanan

- [ ] **ESB mati.** Given akun service tidak dapat menghubungi ESB; When A menjalankan saran MOQ atau impor forecast; Then pesan "ESB tidak dapat
      dihubungi" (502), tanpa detail internal; halaman lain tetap terbuka.
- [ ] **Batas panggilan.** When saran MOQ menyentuh banyak BOM bertingkat melebihi 300 panggilan; Then pesan "Pemeriksaan melebihi batas panggilan ke
      ESB. Pilih lebih sedikit produk"; tidak ada hasil sebagian.
- [ ] **Sesi Insight habis.** When sesi Insight kedaluwarsa di tengah pengisian; Then diarahkan ke login Insight, tanpa kehilangan data rencana
      yang sudah tersimpan.
- [ ] **Aksi diulang cepat.** When A menekan Ajukan dua kali; Then satu perubahan status (yang kedua 409 atau diabaikan), tidak ada dobel catatan.
- [ ] **Tanpa kebocoran.** Periksa tab Network/respons: tidak ada token, kunci, atau header `X-EFN-Actor` yang terlihat di browser; log tidak memuat
      nama lengkap/nomor HP.

## 7. Selisih yang mungkin muncul (diketahui dari review kode)

- Tidak ada "Rekap kebutuhan bahan harian" terpisah: satu rencana = satu tanggal produksi, jadi tab Kebutuhan sudah merupakan konsolidasi harian.
- Contoh angka pada bagian 2 untuk "Saran repack" bergantung pada pembulatan kantong terdekat (10, 25, 50, 100, 150, 200, 250, 500, 1000, 2000);
  nilai ambang 5 kg/5 L dan MOQ maksimum 50 adalah default yang menunggu Q-PPA3-4.
