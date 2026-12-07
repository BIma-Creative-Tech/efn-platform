# Spesifikasi UX `efn_wms_scan` — aplikasi scan gudang SMD

**Status:** draf v1 (23 Nov 2026), menunggu referensi Levi's (Q-SM58). ADR: ADR-052 (*Proposed*). Fit-gap: `docs/fit-gap/G64_SMD_WMS.md` §6, §9. Backend: `services/odoo/addons/efn_wms` (W-06, W-07, W-10).
**Pembaca:** engineer OWL (`efn_wms_scan`) dan engineer Odoo (`efn_wms`). Dokumen ini tanpa kode.

## 0. Prinsip dan batas

- Client action OWL internal Odoo CE 19, pengguna grup `efn_wms.group_wms_operator` (supervisor: `group_wms_supervisor`). Perangkat: handheld/tablet Android, scanner keyboard-wedge atau kamera (service `barcode` Odoo). Lebar 360–800 px, orientasi portrait diutamakan, landscape tetap terpakai.
- **Scan-first.** Scan adalah input utama; ketik/tempel adalah cadangan (kolom input selalu ada, tidak disembunyikan). Satu layar = satu tugas = satu instruksi.
- **Bukan tema brand.** Ini alat internal Odoo, bukan Super-App: R-T14 tidak berlaku. Token di §2 berdiri sendiri (prefiks `--wms-`), tidak memakai `lib/brands.ts`. Semua warna lewat CSS custom property agar mudah diganti setelah referensi Levi's tiba.
- **Hanya online.** Tidak ada antrean offline. Saat koneksi putus: banner merah tetap di atas, semua aksi tulis dinonaktifkan, scan tidak diproses (jangan menumpuk di memori). Tidak ada data operasional di localStorage.
- Semua keputusan bisnis (lot FEFO, bin sah, aturan assortment) ada di server. Klien hanya menampilkan hasil dan alasan.
- Tidak ada sudo di jalur operator. Setiap RPC memakai hak user (SoD: apply cycle count hanya `stock.group_stock_manager`).

## 1. Kerangka layar bersama

Urutan dari atas ke bawah (satu kolom, tanpa scroll horizontal):

1. **Bar status** (tinggi 48 px): tombol Kembali (48x48), judul tugas, nama gudang/PT, indikator koneksi (ikon + teks "Online"/"Terputus", bukan warna saja).
2. **Banner galat/offline** (bila ada): `role="alert"`, tidak otomatis hilang untuk offline; galat scan hilang pada scan berikutnya atau setelah 6 detik, tetapi tetap tercatat di "Riwayat scan" (gulir tarik-atas).
3. **Instruksi** (satu baris besar, 24 px bold, maks 2 baris): contoh "Scan lokasi DRY-A-01-02". Target scan ditampilkan sebagai chip monospace besar (nilai yang harus dipindai), sehingga operator dapat membandingkan dengan label rak.
4. **Kartu konteks** (produk, lot, ED, qty target/terscan, progres "3 dari 12").
5. **Kolom scan** (tinggi 56 px): fokus otomatis, `inputmode="none"` bila wedge aktif agar keyboard layar tidak muncul; tombol "Ketik manual" membuka `inputmode="text"`. Tombol kamera (56x56).
6. **Area aksi bawah** (menempel, jangkauan jempol): tombol utama lebar penuh 64 px (mis. "Konfirmasi"), tombol sekunder 56 px ("Lewati", "Laporkan masalah"). Safe-area inset dihormati.

Satu tangan: semua kontrol yang dipakai berulang berada di 60% bawah layar. Aksi destruktif/jarang (batal tugas, laporkan) ada di menu bar status, bukan di area jempol.

### 1.1 Umpan balik (warna + ikon + teks + suara + getar)

| Peristiwa | Visual | Suara | Getar | Teks |
|---|---|---|---|---|
| OK (scan benar) | Layar kilat hijau 300 ms, ikon centang besar, kartu bertanda hijau | 1 nada pendek tinggi (880 Hz, 120 ms) | 1x 80 ms | "Lokasi cocok" / "Produk cocok" |
| Selesai langkah/tugas | Panel hijau penuh + ikon | 2 nada naik | 2x 80 ms | "Selesai. Lanjut ke ..." |
| Galat (scan salah) | Kilat merah 500 ms, ikon silang, kartu bergetar (animasi digantikan outline tebal bila `prefers-reduced-motion`) | 1 nada rendah panjang (220 Hz, 400 ms) | 1x 400 ms | Pesan di §3 |
| Peringatan (perlu keputusan) | Banner kuning-oranye + ikon segitiga | 2 nada pendek rendah | 2x 150 ms | Pesan + pilihan |

Aturan: **warna tidak pernah satu-satunya pembawa makna** (selalu ikon + teks). Suara dan getar punya sakelar di menu bar status (disimpan di server pada preferensi user, bukan localStorage berisi data kerja), default nyala. Suara hanya lewat WebAudio buatan (tanpa file audio eksternal; CSP `media-src` tidak perlu). `navigator.vibrate` dibungkus pengecekan dukungan; bila tak ada, suara + visual tetap cukup. Visual galat harus bertahan minimal 3 detik di banner walau suara terlewat (lingkungan gudang bising).

## 2. Token visual (kontras dihitung, rumus WCAG 2.x relative luminance)

| Token | Nilai | Dipakai untuk | Pasangan | Rasio |
|---|---|---|---|---|
| `--wms-bg` | `#FFFFFF` | latar | `--wms-text` | 17,7:1 |
| `--wms-text` | `#111827` | teks utama | `--wms-bg` | 17,7:1 |
| `--wms-ok` | `#166534` | tombol/kartu OK | teks putih di atasnya | 7,13:1 |
| `--wms-error` | `#B91C1C` | galat | teks putih di atasnya | 6,47:1 |
| `--wms-warn` | `#B45309` | peringatan (garis tepi 6 px + ikon; teks tetap `--wms-text`) | `--wms-bg` (komponen UI) | 5,02:1 |
| `--wms-primary` | `#1D4ED8` | tombol utama, fokus | teks putih di atasnya | 6,70:1 |

Nilai dihitung manual dengan rumus luminance relatif (sRGB, gamma 2,4); **verifikasi ulang dengan alat sebelum merge** karena penulis tidak menjalankan skrip. Indikator fokus: outline 4 px `--wms-primary` + offset 2 px (3:1 terhadap `--wms-bg` terpenuhi, 6,70:1). Tipografi: font stack sistem Android (`system-ui`, Roboto), tanpa font eksternal; angka qty memakai `font-variant-numeric: tabular-nums`; kode lokasi/GTIN/lot monospace. Ukuran minimum: isi 16 px, label 14 px, instruksi 24 px, qty 40 px. Radius 12 px kartu/tombol. Tema satu saja (terang, kontras tinggi) untuk keterbacaan di gudang; mode gelap ditunda.

## 3. Pesan galat (Bahasa Indonesia, nada langsung dan menyuruh tindakan)

Prinsip: sebut apa yang terjadi + apa yang harus dilakukan; tanpa kode internal ke operator (kode tetap di "Detail" yang bisa dibuka supervisor).

| Kode klien | Pesan |
|---|---|
| `unknown` (hasil `efn_scan_resolve`) | "Barcode tidak dikenal. Pindai ulang atau ketik kodenya." |
| Lokasi salah | "Salah lokasi. Anda memindai <kode>, yang diminta <target>." |
| Produk salah | "Produk salah. Diminta <nama>, terpindai <nama lain>." |
| Lot bukan FEFO | "Lot ini bukan yang paling cepat kedaluwarsa. Ambil lot <lot> (ED <tgl>)." |
| Lot kedaluwarsa/di bawah sisa umur minimum | "Lot <lot> tidak boleh dikirim: ED <tgl> terlalu dekat. Pilih lot lain atau laporkan ke supervisor." |
| Qty melebihi | "Jumlah melebihi sisa (<n>). Kurangi atau pilih Kelebihan." |
| Qty nol/kosong | "Isi jumlah lebih dari 0." |
| Bin tidak sah untuk putaway | "Bin <kode> tidak bisa dipakai (penuh, beda zona, atau berisi produk lain). Pilih bin lain atau pakai saran." |
| Lokasi PT/gudang lain | "Lokasi ini bukan milik gudang Anda." (netral, sama dengan `unknown`, tidak membocorkan data PT lain) |
| Tanpa hak | "Anda tidak punya hak untuk langkah ini. Hubungi supervisor." |
| Dokumen sudah dikerjakan | "Dokumen ini sudah selesai atau dipegang <nama>. Muat ulang daftar." |
| Konflik versi (data berubah) | "Data berubah sejak layar dibuka. Layar dimuat ulang; ulangi langkah terakhir." |
| Offline | "Tidak ada koneksi. Pindai dan simpan dinonaktifkan sampai tersambung kembali." |
| Server galat | "Gagal memproses. Coba lagi. Bila terulang, laporkan ke supervisor." |
| Sesi habis | "Sesi berakhir. Masuk kembali; pekerjaan yang sudah dikonfirmasi tetap tersimpan." |

### 3.1 Penolakan assortment (alasan `_efn_assortment_allowed`, docs/04 §3761)

Ditampilkan sebagai **panel penolakan** (ikon silang, `role="alert"`, tidak otomatis hilang, harus ditekan "Mengerti" 56 px). Judul tetap: "Produk ini tidak boleh dikirim/diterima di <outlet>". Baris alasan:

| Kode | Teks untuk operator | Tindakan |
|---|---|---|
| `denied` | "Produk ini dilarang untuk <outlet>." | Jangan dikirim. Pisahkan, "Laporkan ke supervisor". |
| `not_listed` | "Produk belum terdaftar di assortment <outlet>." | Jangan dikirim. Hubungi merchandising. |
| `missing_capability:<code>` | "<outlet> belum punya kemampuan yang dibutuhkan: <label capability>." (mis. "ruang pendingin", "izin alkohol") | Jangan dikirim. |
| `dsd_only` | "Produk ini dipasok langsung oleh pemasok (DSD), bukan lewat DC." | Jangan di-pick dari DC. |
| `supplier_region` | "Pemasok produk ini tidak diizinkan untuk wilayah <outlet>." | Jangan diterima/dikirim. |

Aturan: tidak ada tombol override di layar operator (selaras `blocked` tanpa override di test `efn_assortment`). Hanya "Tandai bermasalah" (membuat catatan di dokumen untuk supervisor). Label capability harus datang dari server (nama bacaan), bukan kode mentah.

## 4. Layar dan mesin status

Notasi: `[Status]` --peristiwa--> `[Status]`. Setiap layar punya status umum: `Memuat`, `Kosong`, `Galat` (muat gagal: tombol "Coba lagi"), `Offline`. Aksi tulis memakai status `Menyimpan` (tombol utama dinonaktifkan + spinner + teks "Menyimpan..."; cegah submit ganda: idempotency lewat token klien per langkah bila RPC mendukung).

### 4.1 Home (daftar tugas per peran)

Anatomi: sapaan singkat + gudang aktif; grid kartu tugas satu kolom (<600 px) atau dua kolom (>=600 px); tiap kartu min 96 px tinggi: ikon, nama tugas, penghitung (angka besar + label "menunggu"), panah. Kartu tanpa hak disembunyikan (bukan dinonaktifkan), supervisor melihat tambahan "Rilis wave" (di luar lingkup v1, tautan ke backend Odoo).

| Kartu | Penghitung |
|---|---|
| Terima Barang (Receive) | jumlah picking `incoming` siap/assigned |
| Simpan ke Rak (Putaway) | jumlah baris move line menunggu simpan |
| Ambil Barang (Wave Pick) | wave `in_progress` per zona + yang saya pegang |
| Staging | jumlah baris diambil belum masuk lane |
| Hitung Stok (Cycle Count) | jumlah bin jatuh tempo |

Status: `[Memuat]` -> `[Siap]`/`[Kosong: "Tidak ada tugas. Tarik untuk muat ulang."]`/`[Galat]`. Muat ulang otomatis tiap 60 detik saat layar terlihat + tarik-untuk-segarkan + tombol segarkan (alternatif tanpa gestur). Penghitung diumumkan lewat `aria-label` ("Terima Barang, 4 menunggu"). Scan di Home: scan barcode dokumen (PO/picking/wave) langsung membuka tugas yang sesuai (pintasan; bila tidak dikenal tampilkan pesan `unknown`).

### 4.2 Receive

Alur: pilih dokumen -> scan produk/lot -> qty -> ulang -> selesai.

Status:
1. `[PilihDokumen]` daftar picking `incoming` `assigned` (PO/ref pemasok, jumlah baris, tanggal) + kolom scan untuk barcode dokumen/PO. Scan dokumen -> `[Item]`.
2. `[Item]` instruksi: "Scan produk (atau barcode GS1 pada kemasan)". Scan -> `efn_scan_resolve`:
   - `gs1`/`product`/`lot` dengan produk di dokumen -> `[Qty]`. GS1 mengisi lot, ED, dan qty bila ada (30/37/310x): ditampilkan sebagai terisi, bisa diubah.
   - produk tidak ada di dokumen -> galat "Produk tidak ada di dokumen ini" + pilihan "Terima sebagai kelebihan" hanya bila kebijakan server mengizinkan, selain itu tolak.
   - assortment ditolak -> panel §3.1.
3. `[Lot]` hanya bila produk ber-tracking dan lot belum terbaca: instruksi "Scan lot/ED pada kemasan" atau isian manual lot + ED (tanggal dengan input date asli). Lot wajib untuk produk ber-lot; ED wajib untuk produk ber-ED.
4. `[Qty]` stepper besar: tombol "-" dan "+" 64x64, angka 40 px yang juga dapat diketik (`inputmode="decimal"`), pintasan cepat "+1/+5/+10", default = sisa pada baris (atau qty GS1). Tombol utama "Konfirmasi (scan produk lagi)". **Konfirmasi lewat scan:** memindai produk/lot yang sama lagi menambah +1 (mode "hitung dengan scan") agar tak perlu mengetuk.
5. Kurang/lebih: bila qty < diminta -> `[Kurang]` dialog "Terima <n> dari <m>?" pilihan: "Tutup, sisanya backorder" (default sesuai keputusan Q-SM53 bila berlaku) / "Tunggu sisanya". Bila qty > diminta -> `[Lebih]` dialog "Kelebihan <n>. Terima kelebihan?" hanya bila server mengizinkan toleransi, dengan alasan wajib; bila tidak, "Maksimal diterima: <sisa>".
6. `[Item]` berulang sampai semua baris `picked`, lalu `[Ringkasan]`: daftar baris, selisih ditandai ikon + teks; tombol "Selesaikan penerimaan" -> RPC validasi -> hasil wizard CE (backorder/konfirmasi ED) diadaptasi menjadi dua pilihan sederhana -> `[Selesai]`.

Galat khusus: ED lewat sisa umur minimum (cek `efn_expiry_monitor`) -> peringatan "ED terlalu dekat" + pilihan "Tolak lot" / "Terima dan tandai karantina" sesuai server.

### 4.3 Putaway

Status:
1. `[Daftar]` baris menunggu simpan (picking storage Input -> Stock) dikelompokkan per dokumen; scan produk/LPN langsung memilih baris (hasil `package`/`product`/`lot`).
2. `[ScanBarang]` "Scan barang yang akan disimpan" -> cocok -> `[ScanBin]`.
3. `[ScanBin]` instruksi besar: "Simpan di <bin saran>" dengan chip kode bin, zona, dan petunjuk jalan. Scan bin saran -> OK -> `[Qty]` bila parsial atau langsung `[Menyimpan]`.
4. Scan bin berbeda -> `[Override]`: server memvalidasi (di bawah Stock, bisa dipakai). Bila sah, panel kuning "Bin berbeda dari saran (<saran>). Pilih alasan" dengan daftar alasan dari server (mis. Saran penuh, Rak rusak, Lebih dekat, Lainnya + catatan) -> "Konfirmasi" 64 px. Bila tidak sah -> galat bin tidak sah (§3), tetap di `[ScanBin]`.
5. `[Menyimpan]` -> `[Berhasil]` (kilat hijau, "Tersimpan di <bin>") -> baris berikutnya atau `[Selesai]`.

Qty: default seluruh sisa baris; "Pisah" membuka stepper untuk menyimpan sebagian ke bin ini dan sisanya nanti (baris tetap terbuka dengan sisa).

### 4.4 Wave Pick (per zona)

Status:
1. `[PilihWave]` wave `in_progress` per zona (kode zona, tanggal kirim "Kirim YYYY-MM-DD", jumlah baris/qty, dipegang oleh). "Ambil wave" menetapkan `user_id`; wave yang dipegang orang lain ditampilkan non-aktif dengan nama pemegang (bukan disembunyikan).
2. `[ScanLokasi]` langkah berikutnya menurut `efn_pick_sequence` lalu nama. Instruksi: "Scan lokasi DRY-A-01-02". Kartu konteks: "Langkah 7 dari 42", produk, lot FEFO (ED ditampilkan besar dan berlabel "ED 12 Jan 2027"), qty target total di bin (agregasi lintas outlet; rincian per outlet bisa dibuka). Scan lokasi benar -> `[ScanProduk]`; salah -> galat "Salah lokasi", tetap.
3. `[ScanProduk]` "Scan produk <nama>" (GS1 diterima: lot dan ED dibandingkan). Hasil:
   - lot = lot yang diwajibkan FEFO -> `[Qty]`;
   - lot lain yang tersedia di bin dan lolos W-14 -> panel kuning "Lot berbeda dari FEFO. Pakai lot ini?" hanya bila server mengizinkan penggantian (mengembalikan lot pengganti sah) dengan tombol "Ya, ganti lot" / "Batal"; bila tidak, galat "Lot bukan FEFO";
   - produk berbeda -> galat "Produk salah".
4. `[Qty]` stepper (maks = target; tidak bisa melewati target); mode hitung-dengan-scan seperti Receive; tombol "Konfirmasi ambil" 64 px. Qty = target -> `[Berhasil]` -> langkah berikutnya.
5. `[Kurang]` (short pick): qty < target -> dialog "Ambil <n> dari <m>. Alasan kekurangan" daftar alasan dari server (Stok tidak ada, Rusak, Kedaluwarsa, Tidak ketemu, Lainnya + catatan). Hasil: sisa menjadi backorder ke wave berikutnya sebagai default (`create_backorder='always'`, PLACEHOLDER Q-SM53; untuk fresh bisa dibatalkan setelah keputusan klien: UI membaca perilaku dari server, tidak mengeraskan). Alasan dicatat di wave (`mail.message`). Pesan konfirmasi: "Kekurangan <k> dicatat. Sisa akan diproses di wave berikutnya." (atau "dibatalkan" sesuai server).
6. `[Lewati]` (menu, butuh alasan; baris kembali ke akhir rute) dan `[Selesai]`: ringkasan zona, qty diambil vs target, jumlah short, lalu arahkan ke "Staging".

Layar menampilkan satu lokasi satu produk satu lot per langkah; tidak ada daftar panjang yang harus digulir untuk mengambil keputusan. Tombol "Daftar langkah" (sekunder) membuka seluruh rute untuk pengawasan.

### 4.5 Staging

Status:
1. `[Daftar]` item hasil pick yang belum di lane, dikelompokkan per outlet (kode outlet, lane `STG-SMD0N`, jumlah baris). Pemilihan boleh dengan scan produk atau memilih outlet.
2. `[ScanBarang]` "Scan barang" -> sistem menentukan outlet tujuan (kartu besar berwarna per outlet **dengan label teks besar** "SMD03", jangan hanya warna) -> `[ScanLane]`.
3. `[ScanLane]` instruksi "Taruh di lane STG-SMD03, lalu scan lane". Lane benar -> OK, baris `picked` + lokasi tujuan lane; lane salah -> galat khusus: "Lane salah. Barang ini untuk SMD03 (STG-SMD03), terpindai STG-SMD01." Getar panjang.
4. Qty: default seluruh qty baris; stepper untuk parsial (hitung-dengan-scan berlaku).
5. `[Selesai]` ringkasan per outlet (lengkap/ada short). Tombol "Tutup wave" hanya tampil untuk peran yang berwenang dan bila seluruh baris selesai; sebelum itu tampil daftar yang belum.

### 4.6 Cycle Count

Status:
1. `[Daftar]` bin jatuh tempo per zona (frekuensi `cyclic_inventory_frequency`), urut `efn_pick_sequence`, dengan hari keterlambatan ("Terlambat 3 hari" teks + ikon).
2. `[ScanBin]` "Scan bin DRY-A-01-02" -> `[Hitung]`.
3. `[Hitung]` **blind count (default, Q-SM57)**: qty sistem tidak ditampilkan. Instruksi "Scan setiap produk dan hitung isinya". Per produk/lot: scan -> stepper -> "Tambah ke hitungan"; mode hitung-dengan-scan (+1 per scan). Daftar hitungan sementara di bawah (swipe tidak wajib: tombol hapus 44 px per baris). Bin kosong: tombol "Bin kosong (0)" dengan konfirmasi. Produk/lot tak dikenal pada bin -> mengizinkan "Produk di luar daftar" bila scan valid.
4. `[Ringkasan]` "Kirim hitungan": operator **tidak** melihat selisih (blind); setelah kirim: "Hitungan terkirim ke supervisor." Bila server mengizinkan, selisih besar memicu "Hitung ulang bin ini?" tanpa membuka angka sistem.
5. Apply selisih bukan di app operator. Supervisor dengan `stock.group_stock_manager` melihat layar tambahan "Tinjau selisih" (daftar bin, sistem vs hitung, tombol "Terapkan" dengan konfirmasi) di v1.1; v1 cukup mengarahkan ke Odoo. Tanpa hak: tombol tidak muncul (tour test).

## 5. Aksesibilitas (WCAG 2.2 AA)

- **Target sentuh:** minimum 48x48 CSS px untuk semua kontrol (AA mensyaratkan 24; sasaran proyek 44; ukuran spesifikasi 48-64 untuk tangan bersarung), jarak antar target >= 8 px. Stepper dan tombol utama 64 px.
- **Kontras:** teks >= 4,5:1, teks besar dan komponen UI/fokus >= 3:1 (tabel §2 jauh melampaui). Informasi tidak hanya lewat warna: selalu ikon + teks (OK/galat/peringatan, status koneksi, warna outlet).
- **Fokus keyboard (wedge = papan ketik):** kolom scan selalu menerima fokus; setelah setiap hasil, fokus kembali ke kolom scan kecuali dialog terbuka (fokus masuk ke dialog, terkurung, dikembalikan saat ditutup). Fokus terlihat (outline 4 px), tidak tertutup area aksi menempel (`scroll-padding-bottom` >= tinggi area aksi). Urutan Tab = urutan visual. Enter pada kolom scan = kirim kode. Awalan/akhiran scanner (Enter/Tab) diperlakukan sebagai akhir kode; jangan memicu klik tombol tanpa disengaja: tombol utama tidak boleh menjadi default form.
- **Pembaca layar (TalkBack):** instruksi di wilayah `aria-live="polite"` yang berganti per langkah, galat di `role="alert"` (assertive), sukses `role="status"`. Kartu tugas = tautan/tombol dengan nama aksesibel lengkap + penghitung. Stepper: `role="spinbutton"` dengan `aria-valuenow/min/max` dan label "Jumlah <produk>"; tombol +/- berlabel "Tambah satu"/"Kurangi satu". Ikon dekoratif `aria-hidden`. Judul layar `h1` diumumkan saat berpindah (fokus ke `h1` pada pergantian layar bila kolom scan tidak otomatis fokus; kompromi: kolom scan fokus + `aria-live` membaca judul).
- **Label form:** setiap input punya `<label>` terlihat (bukan hanya placeholder); error dikaitkan `aria-describedby`; input wajib `aria-required` + penanda teks "(wajib)".
- **Tanpa bergantung gestur:** tarik-untuk-segarkan punya tombol; swipe tidak dipakai (WCAG 2.5.1, 2.5.7 untuk drag: tidak ada drag-and-drop).
- **Gerak:** hormati `prefers-reduced-motion` (tanpa getar animasi; kilat diganti outline). Tidak ada kedipan >3x/detik.
- **Zoom/reflow:** layout reflow sampai 320 px lebar dan zoom teks 200% tanpa kehilangan fungsi; `meta viewport` tidak mengunci zoom.
- **Waktu:** banner galat tidak hilang sendiri bila berisi tindakan; tidak ada timeout sesi yang mengagetkan (peringatan 2 menit sebelum).
- **Bahasa:** `lang="id"`; angka format Indonesia (koma desimal), tanggal "12 Jan 2027" (bukan hanya angka).

## 6. Kebutuhan backend (RPC di luar `efn_scan_resolve`)

Semua dengan hak user, `env.company` terbatas, grup WMS Operator (kecuali dinyatakan), tanpa sudo, galat berbentuk `UserError` dengan kode `efn_wms:<kode>` agar klien memilih pesan §3. Respons berisi `version`/`write_date` untuk deteksi konflik. Catatan: README `efn_wms` menyebut `type` bisa `gs1`; spesifikasi tugas menyebut empat tipe. Klien harus menangani `gs1` (gabungan product+lot+ED+qty) selain `location|package|product|lot|unknown`.

| RPC (usulan nama) | Masukan | Keluaran minimum |
|---|---|---|
| `efn_scan_home` | - | per tugas: `{task, count, hint}` dan hak (`can_receive`, `can_putaway`, `can_pick`, `can_stage`, `can_count`, `is_supervisor`), nama gudang/PT aktif |
| `efn_scan_receive_list` | `limit`, `offset`, filter ref | picking: `id`, `name`, `partner`, `origin/PO`, `scheduled_date`, `line_count`, `state` |
| `efn_scan_receive_open` | `picking_id` atau barcode dokumen | baris: `move_id`, produk (+`tracking`, `use_expiration_date`), demand, qty selesai, lot terisi |
| `efn_scan_receive_set` | `picking_id`, `move_id`, `product_id`, `lot_name`, `expiration_date`, `quantity`, `mode` (set/add) | baris terbarui + `warnings` (ED dekat, kelebihan, assortment) ATAU `{error: assortment, reason, label}` |
| `efn_scan_receive_validate` | `picking_id`, `backorder` (`create`/`none`) , `accept_overage` | hasil adaptasi wizard backorder/expiry: `{done, pending_choice:{kind, options}}` |
| `efn_scan_putaway_list` | filter dokumen/zona | baris: `move_line_id`, produk, lot, qty, `suggested_location` (hasil putaway CE) + `zone`, `picking` |
| `efn_scan_putaway_confirm` | `move_line_id`, `location_id`, `quantity`, `reason_code`, `note` | `{ok}` atau galat bin tidak sah (cek `child_of` Stock + `_check_can_be_used`); `override_required` bila beda dari saran |
| `efn_scan_override_reasons` | `kind` (putaway/short_pick/skip/count/receive_over) | daftar alasan `{code, label, needs_note}` (sumber: data, bukan hardcode klien) |
| `efn_scan_pick_waves` | `zone` opsional | wave: `id`, `name`, `zone`, `delivery_date`, `cutoff_at`, `line_count`, `qty`, `user` |
| `efn_scan_pick_claim` | `batch_id` | wave + `claimed_by`; galat bila dipegang orang lain |
| `efn_scan_pick_next` | `batch_id` | langkah berikutnya sesuai `efn_pick_sequence`: `{step_id, location{id,name,barcode,seq}, product, lot (FEFO), expiration_date, qty_target, per_outlet[], index, total}` atau `{done:true, summary}` |
| `efn_scan_pick_confirm` | `batch_id`, `step_id`, `location_id`, `product_id`, `lot_id/lot_name`, `quantity`, `short_reason_code`, `note`, `lot_override` | `{ok, backorder: 'created'/'cancelled'/'none'}`; galat lot bukan FEFO / lot ditolak W-14; mengembalikan `alternative_lot` bila server mengizinkan penggantian |
| `efn_scan_pick_skip` | `batch_id`, `step_id`, `reason_code` | langkah dipindah ke akhir |
| `efn_scan_stage_list` | `batch_id` | per outlet: `outlet`, `lane{id,name,barcode}`, `lines` (belum di lane) |
| `efn_scan_stage_confirm` | `batch_id`, `move_line_ids`/`product+lot`, `lane_id`, `quantity` | `{ok}` atau galat "lane salah" dengan `expected_lane`; tandai `picked` |
| `efn_scan_stage_close` | `batch_id` | validasi wave (hanya bila semua selesai; hak sesuai server) |
| `efn_scan_count_list` | `zone` opsional | bin jatuh tempo: `location`, `due_days`, `zone` (tanpa qty sistem untuk blind) |
| `efn_scan_count_submit` | `location_id`, `lines[{product_id, lot, qty}]`, `empty` | `{ok, recount_needed}` (tanpa angka sistem untuk operator); menulis `inventory_quantity` + `inventory_quantity_set`, **tidak** apply |
| `efn_scan_count_review` / `efn_scan_count_apply` (v1.1, supervisor) | `location_id` | selisih sistem vs hitung; apply hanya `stock.group_stock_manager` |
| `efn_scan_resolve` (ada) | `barcode` | perlu tambahan opsional: `context` (task, expected) agar `unknown` vs "salah konteks" dibedakan (usulan; fit-gap W-10 menyebut `context`) |
| `efn_scan_assortment_label` (atau dalam respons di atas) | `product_id`, `warehouse_id` | `{allowed, reason, label}` dengan label capability bacaan |

Pengembalian umum yang diminta klien: `server_time` untuk sinkron ED/cut-off, `config` (perilaku backorder Q-SM53, apakah override lot/over-receipt diizinkan, blind count), sehingga UI tidak menebak kebijakan.

## 7. Yang perlu diverifikasi/diuji (belum dijalankan)

- Audit di TalkBack dan di perangkat nyata (model belum diketahui, Q-SM55); perilaku wedge (awalan/akhiran, FNC1 -> GS) dan kamera.
- Keterbacaan di bawah cahaya gudang/chiller (sarung tangan, layar basah/dingin) untuk target 48-64 px.
- Rasio kontras §2 dihitung manual; hitung ulang dengan alat.
- Uji HttpCase tour (G64 §9): receive -> putaway -> pick (short) -> staging -> validate; cycle count tanpa hak apply.

## 8. Penyesuaian setelah referensi Levi's diterima (Q-SM58)

Pemetaan agar adaptasi murah (semua perubahan berada di token, teks, urutan langkah per layar, bukan arsitektur):

| Aspek referensi | Cek | Titik penyesuaian |
|---|---|---|
| Daftar tugas awal (grid vs daftar, penghitung) | Apakah Levi's memakai menu angka/daftar? | §4.1: tata letak kartu, urutan, penghitung |
| Istilah (mis. "GR/GI", "Put-away", "Picking") | Samakan dengan istilah yang operator kenal | Kamus label di satu berkas terjemah (ID), bukan hardcode |
| Urutan konfirmasi (scan lokasi dulu atau produk dulu; scan "check digit") | Ubah urutan state | §4.3-4.6: transisi `ScanLokasi`/`ScanProduk`; flag `confirm_by_scan` |
| Konfirmasi qty (ketik angka vs stepper vs hitung dengan scan) | Pilih default | §4.2/4.4: stepper default atau keypad numerik besar |
| Umpan balik (suara, warna, layar penuh) | Samakan pola | §1.1 + token §2 (warna dan nada) |
| Lot/ED di layar | Tampilkan di mana | kartu konteks |
| Short pick/alasan | Daftar alasan Levi's | `efn_scan_override_reasons` (data, bukan kode) |
| Nama/kode lokasi dan zona | Sesuai konvensi `ZONA-LORONG-BAY-LEVEL` | tidak mengubah `efn_pick_sequence` |
| Pintasan fungsi tombol fisik handheld (F1-F4, trigger) | Petakan | pendengar `keydown` terpusat; tombol layar tetap tersedia (a11y) |
| Tema/gelap | Samakan atau pertahankan | token `--wms-*` |

Tidak diubah oleh referensi: aturan bisnis server, hak akses, pembatasan online-only, persyaratan aksesibilitas §5, dan penolakan assortment tanpa override.

Pertanyaan yang perlu dijawab pemilik: (1) screenshot Levi's, terutama layar daftar tugas, konfirmasi lokasi, dan layar qty (Q-SM58); (2) model perangkat dan pengaturan wedge (Q-SM55); (3) blind count dan apply (Q-SM57); (4) short pick backorder vs batal untuk fresh (Q-SM53); (5) apakah over-receipt diizinkan dan batasnya; (6) apakah operator boleh mengganti lot FEFO di bin (W-14).
