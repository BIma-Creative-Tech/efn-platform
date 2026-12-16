# ADR-054: EFN Reserve v2 — portal booking meja terpisah di URL sendiri + tablet host, di atas `efn_table_booking`

- **Status:** Proposed — belum disetujui klien. Keputusan pemilik proyek 16 Des 2026 (§3.0) dicatat sebagai
  **diputuskan**; rincian teknis tetap Proposed. Boleh dibangun mulai G75 dengan semua flag **default OFF** (§3.11);
  production menunggu syarat §3.12.
- **Tanggal:** 2026-12-16 (Gelombang 74 — ADR & kontrak)
- **Pemutus:** pemilik proyek (lingkup, pilot), Ops F&B PB/BCF/OK (kebijakan no-show, denah, jam), Finance + Tax
  (deposit, poin booking, perlakuan akuntansi deposit hangus), Legal/DPO (syarat reservasi, pengingat WhatsApp, survei),
  IT klien (tablet host, WireGuard), Marketing (acara bertiket)
- **Referensi review:** R-S03 (permukaan internet), R-S04 (enumeration/spam), R-S09 (pembayaran), R-L01 (PDP), R-L05
  (vendor payment), R-B02 (biaya WhatsApp), R-T10 (antrean); usulan baru **R-B18**, **R-O17** (§5); Q-BK1..Q-BK7
  (`docs/04` §15.10) + **Q-BK8..Q-BK22** (§6, juga `docs/04` §36.13)
- **Terkait:** ADR-013 (booking custom, `pos_appointment` Enterprise), ADR-032 (QR ponsel), ADR-034 (BFF + `/json/2`
  terfilter), ADR-016/026 + K25-07 (pembayaran wajib lunas, `docs/04` §17), ADR-011 (WhatsApp Cloud API resmi — **bukan**
  ADR-044), ADR-020 + K25-05/K25-11 (poin di `loyalty-service`), K25-10 (MGM tidak berubah), ADR-029 (member opak),
  ADR-022/024, ADR-023 (akses Odoo via WireGuard), ADR-003 (analitik lewat ETL), ADR-053 (Guest 360), `docs/04` §15, §36

> **Ringkasan manajemen.** EFN Reserve adalah situs pemesanan meja dengan alamat sendiri untuk pelanggan Oriental Kopi,
> Paris Baguette, dan Bacha Coffee, ditambah layar "host" di tablet toko. Pelanggan memilih outlet, jam, dan jumlah
> orang; bisa menulis permintaan khusus (misalnya ulang tahun — toko bisa menawarkan kue), menerima pengingat WhatsApp
> H-1 dan 2 jam sebelumnya, mengubah atau membatalkan sendiri, ikut daftar tunggu, dan check-in dengan QR. Toko melihat
> denah meja yang sama dengan kasir, siapa yang datang hari ini, dan (bila pelanggan setuju) kartu tamu dari Guest 360.
> Deposit hanya dinyalakan per outlet bila diperlukan. Biaya inti ±9–11 minggu-engineer (±Rp45–99 jt pada tarif asumsi
> ADR-036), Rp0 lisensi; deposit + acara bertiket ±5–7 minggu-engineer tambahan. Oriental Kopi butuh data outlet, jam,
> dan denah meja di Odoo sebelum bisa ikut.

## 1. Konteks

### 1.1 Kebutuhan (pemilik proyek, 16 Des 2026)
"Booking table management digunakan untuk platform customer melakukan book order di setiap store EFN" + fitur tambahan
dari kompetitor. Fitur Reserve v2 yang disepakati lead: permintaan khusus (ulang tahun → upsell kue), poin setelah booking
terpenuhi, deposit opsional + kebijakan no-show, pengingat H-1 & 2 jam lewat WhatsApp Cloud API resmi,
reschedule/batal mandiri, waitlist + antrean virtual walk-in, denah meja & tablet host memakai meja POS `pos_restaurant`,
profil tamu saat booking masuk, survei pasca-kunjungan, acara bertiket (tasting/kelas), booking grup/private room,
check-in QR, analitik no-show/okupansi di Insight. Distribusi Google/Grab = **fase berikut, bukan sekarang**.

### 1.2 Pertentangan dengan dokumen/prinsip yang berlaku
| Sumber | Bunyi | Pertentangan / konsekuensi |
|---|---|---|
| `docs/04` §15.5 | "`BOOKING_COMPANIES=PB,BCF`"; tabel `company_code CHECK (PB,BCF)`; validator event BFF `company_code === 'PB' \|\| 'BCF'` (`booking.model.ts:155`) | Pilot 16 Des menambah **OK** → migrasi CHECK, validator, `check-encryption.sh`, overlay & secret baru (§3.2). |
| `docs/04` §15.5 | "`GET /v1/booking/outlets` … (outlet kanal katalog ∩ `BOOKING_COMPANIES`)"; L-87 satu sumber outlet | OK **tidak punya kanal online** (`docs/04` §34.1 "Tanpa: Kanal online, QR meja, reservasi") → booking tidak boleh bergantung pada kanal katalog (§3.2). |
| `docs/04` §15.8 | "tanpa deposit pada pilot (Q-BK1)" | Keputusan 16 Des: deposit **opsional per outlet, default OFF** (§3.5). |
| `docs/04` §15.7 | `/reservasi` di superapp-web (`app.`, PB, Bacha) | Keputusan 16 Des: **URL terpisah** → tenant/host `reserve.` (§3.1); halaman lama dialihkan. |
| `docs/04` §15.2 | "Satu reservasi = satu meja (gabung meja ditunda)" (L-85) | Booking grup/private room butuh banyak meja/area (§3.9). |
| `docs/04` §15.2, L-86 | "**Tanpa** HP/email/partner pelanggan" di Odoo | Tetap berlaku; kartu tamu diambil Odoo dari BFF per booking hari ini, tidak disimpan di Odoo (§3.6). |
| ADR-044 | Baileys untuk promo & notify-me | Pengingat booking = **transaksional** → **WhatsApp Cloud API resmi** (ADR-011), bukan ADR-044. |
| K25-07 | "Setiap pesanan online wajib lunas sebelum diproses" | Booking **tanpa** deposit bukan pesanan (tidak ada barang); deposit, pre-order kue, dan tiket acara **wajib lunas** lewat §17 (§3.5, §3.10). |
| ADR-013 / fakta CE 19 | `pos_appointment`/`appointment` Enterprise | Diverifikasi ulang 16 Des 2026: `addons/appointment` tidak ada di `odoo/odoo` 19.0 (404). `efn_table_booking` tetap jalurnya. |

### 1.3 Fakta CE 19 yang dipakai (diverifikasi dari `github.com/odoo/odoo` branch 19.0, 16 Des 2026)
| Kebutuhan | Modul CE 19 | Status verifikasi |
|---|---|---|
| Denah & meja | `pos_restaurant` (LGPL-3, depends `point_of_sale`) — `restaurant.floor`/`restaurant.table` | Manifest diverifikasi; nama model dari kode repo EFN (`docs/04` §15.1) |
| Acara bertiket | `event` (LGPL-3; models `event_ticket`, `event_slot`, `event_registration`, `event_question`), `event_sale` (depends `event_product`, `sale_management`, auto_install), `pos_event` (depends `point_of_sale`, `event_product`, auto_install) | Manifest + daftar model diverifikasi; perilaku `event_slot` untuk kelas berulang **belum terverifikasi** |
| Survei | `survey` (LGPL-3) | Manifest diverifikasi; **tidak dipakai** (survei disimpan di BFF, §3.8) |
| Appointment | `appointment` | Tidak ada di CE 19 (Enterprise) |

Referensi desain (bukan dependency, ADR-031): Cybrosys `table_reservation_on_website` (sudah dirujuk §15.1; status
19.0 **belum terverifikasi**). OCA: tidak ditemukan repo reservasi restoran 19.0 — **belum terverifikasi** (tidak dicari
mendalam).

### 1.4 Fakta data pilot (repo + memori kerja, 16 Des 2026)
- **PB**: efn-prod lokal punya data demo 27 POS kafe PB, 1 lantai/outlet, 10 meja (PR #155) — **demo**, bukan denah
  nyata. **BCF**: konfigurasi POS restoran di Odoo **belum terverifikasi**.
- **OK**: hanya `res.company` placeholder (`efn_setup_company.company_ok`, G70); **diduga belum ada** `stock.warehouse`,
  `pos.config` restoran, `restaurant.floor`/`table`, `resource.calendar`, `efn.online.channel/outlet`,
  `efn.booking.settings` — belum terverifikasi di DB, wajib dicek efn-odoo-functional.
- `efn.online.outlet` mewajibkan `channel_id` **dan** `warehouse_id` (`efn_online_channel.py:1415,1420`) → booking OK
  lewat model outlet online saat ini memaksa membuat kanal + gudang.
- Semua brand pilot masih bertransaksi di **ESB** sampai cutover: tablet host di Odoo dipakai untuk booking & denah,
  bukan untuk billing, sampai cutover.

## 2. Opsi yang dipertimbangkan

### 2.1 Frontend pelanggan (URL terpisah)
| # | Opsi | Kelebihan | Kekurangan | Biaya / waktu |
|---|---|---|---|---|
| **A** | **Tenant baru `reserve` di `superapp-web`** di host sendiri (`reserve.efn.local` / `reserve.<domain>`), pola tenant `supermarket` (PR #147) | URL terpisah; reuse login OTP, ALTCHA, Route Handler `/api/booking/**`, komponen; cookie host-only per host | Satu codebase/image dengan Super-App (rilis bersama) | **±2–2,5 minggu-engineer** frontend |
| B | App Next.js baru `reserve-web` | Siklus rilis sendiri | Duplikasi login/OTP/ALTCHA/cookie; image + sertifikat baru | ±4–5 minggu-engineer (+±2–2,5 dari A) |
| C | Tetap `/reservasi` di `app.` | Rp0 | Tidak memenuhi keputusan 16 Des (URL terpisah) | Ditolak |

### 2.2 Tablet host toko
| # | Opsi | Kelebihan | Kekurangan | Biaya / waktu |
|---|---|---|---|---|
| **A** | **Layar "Host" di Odoo** (`efn_table_booking`): tampilan OWL di backend + tombol di layar lantai POS restoran; denah = `restaurant.floor`/`restaurant.table` yang sama dengan kasir; akses lewat WireGuard (ADR-023) | Satu sumber meja; staf sudah login Odoo; tanpa permukaan internet baru | Butuh tablet sebagai peer WG + user Odoo; sebelum cutover kasir tetap di ESB | **±2–2,5 minggu-engineer** Odoo |
| B | Halaman host di `reserve.` untuk staf (internet) | Tanpa WG | Fungsi staf di internet + auth staf baru (R-S03); meja harus direplikasi | Ditolak |
| C | App tablet native | UX terbaik | Repo/app baru; tetap butuh API staf | ±5–7 minggu — ditunda |

### 2.3 Sumber daftar outlet booking (agar OK tidak butuh kanal katalog)
| # | Opsi | Catatan | Keputusan |
|---|---|---|---|
| **a** | **RPC baru `efn_booking_outlets`** membaca `efn.booking.settings` aktif per company (kode outlet, nama publik, zona waktu, fitur) | Booking lepas dari katalog; `efn.booking.settings` mendapat `outlet_code`/`public_name` sendiri, `outlet_id` (online) jadi opsional | **Dipilih** |
| b | Kanal online OK "booking-only" (katalog kosong) + gudang dummy | Tanpa ubah model; tetapi gudang palsu mencemari stok & migrasi G43 | Ditolak |
| c | Daftar outlet di env BFF | Konfigurasi di luar Odoo (sumber kebenaran) | Ditolak |

### 2.4 Deposit
| # | Opsi | Kelebihan | Kekurangan | Biaya / waktu |
|---|---|---|---|---|
| **A** | **Payment intent `purpose=booking_deposit`** di jalur §17 (gateway mock/Xendit test, VA/e-wallet, `bank_transfer` + Verifikator); booking `awaiting_deposit` → `requested/confirmed` saat `paid`; dipakai sebagai pembayaran di POS atau dikembalikan sesuai kebijakan | Satu jalur pembayaran, webhook HMAC + idempotensi sudah ada; patuh K25-07 | Akuntansi deposit (uang muka, hangus) butuh Finance; sebelum cutover POS di ESB → pemakaian deposit di kasir manual | **±3–4 minggu-engineer** (BFF 1,5–2, Odoo 1–1,5, frontend 0,5) |
| B | Kartu "hold" (otorisasi tanpa capture) | No-show fee tanpa menyimpan uang | Butuh fitur vendor gateway (belum dipilih, ADR-016); tidak untuk VA/transfer | Ditunda |
| C | Tanpa deposit, hanya kebijakan no-show (blokir sementara) | Rp0 | Tidak memenuhi keputusan 16 Des bila outlet butuh DP | Tetap tersedia sebagai default |

## 3. Keputusan (direkomendasikan)

### 3.0 Keputusan pemilik proyek 16 Des 2026 (diputuskan, dicatat)
1. Dua aplikasi **terpisah di URL** (frontend/host sendiri) dengan **backend bersama**: identitas member, consent PDP,
   loyalty, BFF, Odoo sebagai sumber kebenaran; **tidak ada database profil pelanggan kedua**.
   **EFN Reserve = portal booking meja untuk pelanggan + tablet host toko (ADR ini)**; EFN Guest 360 = konsol CRM
   (ADR-053).
2. Pilot: **OK (Oriental Kopi), PB, BCF**.
3. Deposit/DP booking **opsional per outlet, default OFF**, lewat jalur pembayaran yang ada (`docs/04` §17, K25-07).
4. Sumber riwayat belanja: ESB dan Odoo (dipakai Guest 360; Reserve hanya menyumbang data booking).
5. Alergi/diet hanya preferensi (berlaku untuk "permintaan khusus" booking: kode preferensi, bukan label medis).

### 3.1 Host & komponen
| Komponen | dev / stg / efn-prod lokal | production |
|---|---|---|
| Portal pelanggan (tenant `reserve` di `superapp-web`) | `reserve.efn.local` | `reserve.<domain>` (domain menunggu 18-29) |
| BFF publik | `api.efn.local` (tetap) | `api.<domain>` |
| Tablet host | Odoo `erp.efn.local` lewat WireGuard | sama (ADR-023) |
| Analitik no-show/okupansi | Insight `insight.efn.local` (halaman `/reservasi`, persona store/exec) | sama |

`/reservasi` di `app.` dan brand dialihkan (308) ke `reserve.` dengan `?brand=`; QR check-in & tautan WA mengarah ke
`reserve.`.

### 3.2 Penambahan OK (Oriental Kopi) ke pilot
| Lapisan | Yang ditambah | Status |
|---|---|---|
| Odoo master (efn-odoo-functional) | per outlet OK: `resource.calendar` jam buka, `pos.config` mode restoran **hanya untuk denah** (tidak dibuka sesi penjualan sebelum cutover), `restaurant.floor` + `restaurant.table` (kursi nyata), `efn.booking.settings` (outlet_code, nama publik) | **Belum ada** — butuh data dari Ops OK (Q-BK8) |
| Odoo model (efn-odoo-engineer) | `efn.booking.settings`: `outlet_code` + `public_name` + `company_id` sendiri; `outlet_id` (online) **opsional**; RPC `efn_booking_outlets`; `pos_config_id` tetap wajib (sumber meja) | Kontrak §36.3 |
| User teknis | `efn_booking_ok` (Internal User, grup `group_booking_bff` saja, satu company OK) | Manual, pola runbook |
| Secret & overlay | `odoo_api_key_booking_ok` (`host:disabled`), `ODOO_API_KEY_BOOKING_OK_FILE`, `docker-compose.online-booking-ok.yml`, kode skrip rotasi `BOOKING-OK` | devsecops |
| BFF | `BOOKING_COMPANIES` nilai yang diizinkan {PB, BCF, **OK**} (default tetap `PB,BCF`); validator event `booking.model.ts`; migrasi CHECK `platform.table_booking.company_code` | bff-engineer |
| Guard repo | `check-encryption.sh` (izinkan secret booking `ok`), `deploy-validate`, test lapisan kode PT | devsecops |
| Runbook | `docs/runbooks/odoo-booking-api-key.md` baris `BOOKING-OK` | architect/devsecops (belum diubah) |

### 3.3 Siklus booking v2
```mermaid
stateDiagram-v2
  [*] --> awaiting_deposit: deposit outlet ON
  [*] --> requested: deposit OFF
  awaiting_deposit --> requested: deposit paid (confirm_mode=staff)
  awaiting_deposit --> confirmed: deposit paid (confirm_mode=auto)
  awaiting_deposit --> cancelled: timeout / batal
  requested --> confirmed
  confirmed --> confirmed: reschedule (slot baru)
  confirmed --> checked_in: QR check-in / host
  checked_in --> seated
  confirmed --> seated
  seated --> done
  requested --> cancelled
  confirmed --> cancelled
  confirmed --> no_show: staf, setelah grace
  done --> [*]
```
State baru: `awaiting_deposit`, `checked_in`. State lama tidak berubah artinya. Reschedule = ubah `start_at` di bawah
kunci settings yang sama (bukan batal + buat), `seq` naik, deposit ikut pindah.

### 3.4 Fitur v2 per gelombang
| Fitur | Inti teknis | Gelombang |
|---|---|---|
| Portal `reserve.` + OK | §3.1, §3.2 | G75 |
| Permintaan khusus | `occasion` (`birthday`/`anniversary`/`business`/`date`/`none`) + `preference_codes` (≤ 5, kosakata Guest 360) + `note` lama; occasion `birthday` → tampil penawaran kue (pre-order slot `efn_online_slot`, wajib lunas K25-07) bila outlet punya kanal online | G75 (upsell kue: hanya outlet berkanal online) |
| Reschedule/batal mandiri | RPC `efn_booking_reschedule`; batas `reschedule_min_minutes` per outlet | G75 |
| Pengingat H-1 & 2 jam | Scheduler BFF → `notify.push` template `booking_reminder_d1`/`booking_reminder_2h` → WhatsApp Cloud API template **utility**; tidak butuh consent marketing (Q-BK13 DPO) | G75 |
| Waitlist (slot penuh) + antrean virtual walk-in | Model `efn.booking.waitlist`; QR antre di toko → halaman status tanpa login (nomor antre, tanpa PII); login opsional untuk notifikasi WA | G75 |
| Tablet host + denah | §2.2-A; daftar hari ini, assign/pindah meja, check-in, seated, no-show | G75 |
| Check-in QR | Token `bci1` per booking (HMAC, berlaku `start_at −30 mnt … +grace`) di halaman booking; dipindai tablet host atau QR meja toko | G75 |
| Poin setelah booking terpenuhi | `booking.fulfilled` → `loyalty.earn.requested` `source=table_booking` (bonus flat per PT, nilai Finance) | G75 (flag OFF, nilai 0 sampai Finance) |
| Kartu tamu saat booking masuk | §3.6 (butuh ADR-053) | G76 |
| Survei pasca-kunjungan / NPS | §3.8 | G77 |
| Deposit + kebijakan no-show | §3.5 | G77 |
| Booking grup/private room | §3.9 | G77 |
| Acara bertiket | §3.10 | G77 |
| Analitik no-show/okupansi | ETL → `fact_booking`, `agg_table_occupancy_hourly` → Insight `/reservasi` | G76 |
| Distribusi Google/Grab | — | Fase berikut (ADR baru) |

### 3.5 Deposit & kebijakan no-show (opsi 2.4-A, default OFF)
- `efn.booking.settings`: `deposit_mode` (`off` default | `per_pax` | `per_booking`), `deposit_amount` (IDR), `deposit_min_party`
  (deposit hanya bila rombongan ≥ N), `deposit_timeout_minutes` (default 30), `refund_cutoff_hours` (default 24),
  `no_show_grace_minutes` (default 15), `no_show_block_threshold` (default 2 dalam 90 hari, 0 = mati).
- BFF: `payment_intent.purpose` + `booking_deposit`; `company_code = EFN` sebagai agen penagih + porsi PT outlet
  (ADR-019 A1) — **Finance konfirmasi** (Q-BK10). Webhook §17 → booking `awaiting_deposit → requested/confirmed` dalam
  transaksi yang sama (pola §10.6).
- Hasil akhir deposit: `done` → **dipakai** di kasir (setelah cutover: metode bayar POS "Deposit reservasi"; sebelum
  cutover: SOP manual di ESB + laporan rekonsiliasi), batal sebelum `refund_cutoff_hours` → **refund** ke metode asal
  (jalur refund §10/§17), `no_show` atau batal terlambat → **hangus** (pendapatan lain-lain PT; akun configurable).
  Pemblokiran no-show: member melewati ambang → booking online butuh deposit/ditolak 30 hari (configurable).
- Mati saat Odoo/BFF tidak tersedia (tidak ada booking baru); tidak menyentuh POS offline.

### 3.6 Kartu tamu di tablet host (integrasi ADR-053)
Odoo (layar Host) → BFF `POST /v1/pos/guest/card` (service key Odoo→BFF yang ada + HMAC body, pola §15.5) dengan
`platform_booking_ref` booking **hari ini di outlet itu** saja. BFF mengembalikan kartu **minimal** hanya bila member
ber-consent `personalization`; selain itu hanya `guest_label` + jumlah kunjungan booking sebelumnya. Kartu tidak
disimpan Odoo (cache memori layar ≤ akhir hari), tidak dicetak, tidak di-log isinya.

### 3.7 Pengingat & notifikasi (WhatsApp Cloud API resmi)
Template utility baru: `booking_reminder_d1`, `booking_reminder_2h`, `booking_rescheduled`, `waitlist_ready`,
`booking_deposit_request`, `booking_survey` (survei = template **marketing**? → Q-BK14). Idempotency key
`notify:booking:<booking_id>:<kind>`; dikirim hanya bila status masih `confirmed`/`requested` saat dikirim. Template Meta
belum disetujui → console sender di dev (pola §15.5).

### 3.8 Survei pasca-kunjungan
2 jam setelah `done`: tautan sekali pakai ke `reserve./survei/<token>` (NPS 0–10 + ≤ 3 kode alasan dari kosakata, tanpa
teks bebas di v1). Disimpan BFF `guest.feedback` (dipakai Guest 360). Komplain berat → kode `complaint_*` membuat tugas
untuk kepala toko di Odoo (tanpa PII, hanya `platform_booking_ref`).

### 3.9 Booking grup / private room
- `restaurant.table` mendapat tanda `efn_bookable_area` (area private room = kumpulan meja); booking grup menyimpan
  `table_ids` (Many2many) dengan cek bentrok per meja di bawah kunci yang sama. `max_party` online tetap (default 8);
  di atasnya = **permintaan** (`state=requested`, selalu staf) + deposit wajib bila outlet mengaktifkan.
- Meralat L-85 sebagian (satu reservasi = satu meja) → L-310.

### 3.10 Acara bertiket (tasting/kelas)
`event` + `event.event.ticket` CE (+ `pos_event` untuk jual di kasir setelah cutover). Penjualan online lewat kanal
online yang ada (produk tiket = `event_product`; **wajib lunas** K25-07); registrasi Odoo memakai partner generik +
`platform_booking_ref`, **tanpa** nama/HP peserta di `event.registration` (enkripsi ADR-036 belum mencakup model
`event.registration` — **belum terverifikasi**; jangan isi field PII-nya). Kehadiran lewat check-in QR yang sama.
Fit-gap `event_slot` untuk kelas berulang = efn-odoo-functional sebelum kode.

### 3.11 Flag (semua default OFF; production hanya lewat `EFN_ALLOW_FEATURE_ON`)
`RESERVE_WEB_ENABLED` (tenant host `reserve.`), `BOOKING_ENABLED` (lama), `BOOKING_V2_ENABLED` (reschedule, occasion,
check-in, host), `BOOKING_REMINDER_ENABLED`, `BOOKING_WAITLIST_ENABLED`, `BOOKING_BONUS_POINTS_ENABLED`,
`BOOKING_DEPOSIT_ENABLED` (global; per outlet tetap `deposit_mode`), `BOOKING_SURVEY_ENABLED`, `BOOKING_EVENTS_ENABLED`,
`BOOKING_GUEST_CARD_ENABLED` (butuh `GUEST360_ENABLED`). `BOOKING_COMPANIES` default **tetap `PB,BCF`**; `OK` hanya
setelah §3.2 lengkap.

### 3.12 Syarat production
Data master per outlet (Q-BK8), teks syarat reservasi & kebijakan no-show/deposit (Q-BK6, Q-BK9 Legal), template WA
disetujui Meta (Q-BK7), vendor payment (ADR-016) untuk deposit, tablet host = peer WG + user Odoo per perangkat (pola
ADR-033), review security G75, inventaris PDP v24 disetujui DPO.

## 4. Konsekuensi

### 4.1 Positif
- URL terpisah tanpa duplikasi login; satu sumber meja (POS) untuk kasir dan host; deposit memakai jalur pembayaran
  yang sudah diaudit.
- Booking tidak lagi bergantung pada kanal katalog → brand tanpa toko online (OK) bisa ikut.
- Data booking memperkaya Guest 360 (no-show rate, ukuran rombongan, occasion) tanpa PII baru di Odoo.

### 4.2 Negatif / utang teknis yang diterima
- Sebelum cutover, deposit yang "dipakai" di kasir ESB = langkah manual + rekonsiliasi (R-B18).
- Denah Odoo harus dijaga sama dengan meja nyata walau billing masih ESB (R-O17).
- Tenant `reserve` ikut siklus rilis `superapp-web`.
- `efn_table_booking` naik versi mayor (state baru, Many2many meja) → migrasi data booking lama + test regresi.

### 4.3 Dampak ke dokumen lain
`docs/04` §36 (baru, path gateway #33..#38) + catatan di §15; runbook `odoo-booking-api-key.md` (baris `BOOKING-OK`
bertanda belum dibangun G75); `docs/design/superapp-concept.md` §3 (catatan tenant reserve); PDP inventaris v24; DPIA
§14 (P20); `docs/01` R-B18, R-O17 (register §4) + Q-BK di §5.16; `docs/10` §A.14 (G74–G77).

## 5. Risiko terkait
| ID | Risiko | Mitigasi |
|---|---|---|
| **R-B18** (register `docs/01` §4, 16 Des) | Sengketa deposit/no-show (pelanggan menolak hangus, refund lambat, deposit tidak terpakai di ESB) merusak reputasi & rekonsiliasi | Default OFF; teks kebijakan Legal sebelum bayar; refund otomatis sebelum cutoff; laporan rekonsiliasi deposit harian per PT |
| **R-O17** (register `docs/01` §4, 16 Des) | Overbooking/bentrok: denah Odoo tidak sama dengan meja nyata, walk-in tidak tercatat, kasir ESB tidak melihat booking | Host tablet = satu-satunya alat penempatan; `hold_minutes` + waitlist; kapasitas online dibatasi `online_capacity_pct` per outlet (default 70 %) |
| R-S04 | Spam booking/enumerasi ketersediaan | OTP login, batas aktif per member, rate limit + cache availability, ALTCHA di waitlist tanpa login |
| R-B02 | Biaya template WA | Pengingat hanya untuk booking aktif; 2 pesan maksimum per booking + 1 survei |
| R-L01 | PDP | Tanpa PII di Odoo; kartu tamu minimal; retensi §36.12 |
| R-S09 / R-L05 | Pembayaran deposit | Jalur §17 (HMAC, idempotensi, replay window), vendor wajib DPA Indonesia |

## 6. Pertanyaan terbuka (dijawab klien)
| ID | Pertanyaan | Pemutus | Default sampai dijawab | Memblokir |
|---|---|---|---|---|
| ~~Q-BK1~~ | Deposit/no-show fee | — | **Dijawab 16 Des**: opsional per outlet, default OFF | — |
| Q-BK8 | Data per outlet OK (dan BCF): daftar outlet, jam buka, denah & kursi per meja, outlet mana yang menerima booking | Ops OK/BCF | OK tidak aktif | OK di pilot |
| Q-BK9 | Kebijakan no-show: grace (15 mnt), ambang blokir (2/90 hari), lama blokir (30 hari) | Ops F&B + Legal | Angka usulan, blokir mati | Production |
| Q-BK10 | Deposit: diterima Holding sebagai agen penagih (ADR-019 A1) atau langsung rekening PT? Akun uang muka & pendapatan hangus per PT | Finance + Tax | Holding agen penagih | Deposit |
| Q-BK11 | Pemakaian deposit di kasir ESB sebelum cutover: SOP manual diterima? | Ops + Finance | Deposit hanya outlet yang sudah cutover | Deposit pra-cutover |
| Q-BK12 | Nilai poin bonus booking terpenuhi per PT (0 = mati) dan apakah ikut MGM | Finance | 0, tidak ikut MGM | Bonus poin |
| Q-BK13 | Pengingat WA booking = pesan transaksional (tanpa consent marketing)? | DPO | Ya (utility) | Pengingat |
| Q-BK14 | Survei pasca-kunjungan = transaksional atau marketing? | DPO | Marketing (butuh consent) | Survei |
| Q-BK15 | Antrean virtual walk-in tanpa login (nomor saja) diterima Ops? | Ops F&B | Ya | Waitlist |
| Q-BK16 | `max_party` online & ambang booking grup per brand; private room di outlet mana | Ops F&B | 8; tanpa private room | Grup |
| Q-BK17 | Persentase kapasitas yang boleh dipesan online (sisa untuk walk-in) | Ops F&B | 70 % | Production |
| Q-BK18 | Upsell kue ulang tahun: produk, lead time, outlet mana; OK/BCF punya kanal online? | Ops + Marketing | Hanya PB | Upsell |
| Q-BK19 | Acara bertiket: siapa pemilik (Marketing/Ops), kapasitas, kebijakan refund tiket | Marketing + Finance | Mati | Acara |
| Q-BK20 | Tablet host: jumlah & model per outlet, siapa pemegang akun (pola ADR-033) | IT klien + Ops | 1 per outlet, supervisor | G75 UAT |
| Q-BK21 | Nama produk/brand "EFN Reserve" final & domain | Pemilik proyek + Marketing | "EFN Reserve", `reserve.<domain>` | Domain |
| Q-BK22 | Distribusi Google Reserve/Grab: kapan dievaluasi | Pemilik proyek | Setelah pilot 3 bulan | — |

Q-BK2..Q-BK7 (`docs/04` §15.10) tetap terbuka.

## 7. Kapan ditinjau ulang
- Setelah cutover ESB → Odoo brand pilot (deposit di kasir otomatis; kartu tamu di layar POS kasir).
- Bila distribusi Google/Grab diminta (ADR baru: API publik partner, sinkron ketersediaan).
- Bila volume booking > 500/hari/PT atau availability menjadi beban Odoo (cache/precompute slot).
- Bila tablet host dibutuhkan di luar WireGuard (tinjau ADR-023/035).
