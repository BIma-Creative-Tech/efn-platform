# ADR-053: EFN Guest 360 — konsol customer behaviour (profil, nilai, kebiasaan, preferensi) di atas backend bersama

- **Status:** Proposed — belum disetujui klien. Keputusan pemilik proyek 16 Des 2026 (§3.0) dicatat sebagai **diputuskan**;
  rincian teknis tetap Proposed. Boleh dibangun mulai G76 mengikuti rekomendasi ini dengan semua flag **default OFF**
  (§3.9); **production OFF** sampai DPO menyetujui dasar pemrosesan profiling, teks consent `personalization`, DPIA
  tambahan, dan retensi (Q-GU1..Q-GU4).
- **Tanggal:** 2026-12-16 (Gelombang 74 — ADR & kontrak)
- **Pemutus:** pemilik proyek (lingkup, pilot), DPO/Legal (profiling, consent, retensi, data member ESB), Marketing
  (kosakata tag, kampanye ulang tahun/win-back), Ops F&B (kepala toko, kartu tamu), Finance (anggaran voucher, CLV), IT +
  Security (akses konsol)
- **Referensi review:** R-L01 (UU PDP), R-L13 (profiling/tracking), R-B17 (spam & anggaran promo), R-S03 (permukaan
  internet), R-S18 (kunci Insight), R-T06 (angka dipakai keputusan); usulan baru **R-L15**, **R-L16**, **R-S28**,
  **R-T25** (§5); Q-GU1..Q-GU14 (§6, juga `docs/04` §37.12)
- **Terkait:** ADR-020 + K25-05/K25-11 (`loyalty-service`, `MembershipProvider`, tier di internal), ADR-029 (member opak),
  ADR-036 (PII Odoo terenkripsi), ADR-022 (TLS verify-full, AES-GCM), ADR-024 (kredensial per service), ADR-003 (ETL 15
  menit, tanpa tulis API → ClickHouse), ADR-040 §6c (OMS: member dibuang), ADR-041 (SSO Odoo Insight), ADR-047 (consent
  `tracking`, segmen → kampanye disetujui marketing), ADR-011 (WhatsApp Cloud API resmi), **bukan** ADR-044 (WA tidak
  resmi tidak dipakai di sini), K25-10 (MGM), ADR-054 (EFN Reserve v2), `docs/04` §37

> **Ringkasan manajemen.** EFN Guest 360 adalah aplikasi web terpisah (alamat sendiri) untuk tim marketing dan kepala
> toko: satu kartu per pelanggan berisi nama panggilan, rentang umur, ulang tahun (tanggal + bulan), total belanja, rata-rata
> belanja, menu favorit, outlet dan jam kunjungan favorit, preferensi ("less sugar", "oat milk", "tanpa bawang"), tier dan
> poin, serta skor "risiko berhenti datang". Datanya **tidak membuat database pelanggan baru**: identitas tetap di akun
> member EFN, transaksi dari Odoo dan ESB, angka dihitung di gudang data. Profil hanya dibangun untuk member yang
> **menyetujui personalisasi**. Biaya v1 ±11–14 minggu-engineer (±Rp55–126 jt pada tarif asumsi ADR-036), Rp0 lisensi;
> personalisasi lanjutan ±4–6 minggu-engineer tambahan. Mati di production sampai DPO menyetujui.

## 1. Konteks

### 1.1 Kebutuhan (pemilik proyek, 16 Des 2026)
Platform terpisah untuk "customer behaviour": mencatat nama, rentang umur, ulang tahun, makanan favorit, riwayat belanja,
produk dengan belanja tertinggi, dan ide lain, untuk **personalisasi pelanggan EFN**. Cakupan fitur dari diskusi lead:

| Kelompok | Butir |
|---|---|
| Profil | nama (panggilan), rentang umur (bukan tanggal lahir lengkap untuk analisis), ulang tahun (tanggal + bulan), outlet/brand tempat mendaftar |
| Nilai | total belanja, rata-rata nilai struk, produk dengan belanja tertinggi, CLV, tier, poin |
| Kebiasaan | frekuensi, recency, outlet favorit, daypart, kanal (dine-in/takeaway/online/QR), ukuran rombongan |
| Preferensi | menu & kustomisasi, tempat duduk, metode bayar, diet **sebagai preferensi** |
| Lain | afinitas lintas brand, tanggal spesial, respons promo, NPS/komplain, tingkat no-show (dari ADR-054), referral MGM, skor RFM/churn/next-best-offer, auto-tag, catatan staf sebagai **tag terstruktur** |
| Use case | ucapan + voucher ulang tahun, win-back, kartu VIP di tablet host (ADR-054), rekomendasi menu |

### 1.2 Pertentangan dengan dokumen/prinsip yang berlaku
| Sumber | Bunyi | Pertentangan / konsekuensi |
|---|---|---|
| `docs/04` §15.2, L-86 | "**Tanpa** HP/email/partner pelanggan (ADR-029, R-L01)" di `efn.table.booking`; "HP/nama lengkap tidak masuk Odoo" | Guest 360 butuh nama & preferensi → disimpan di **BFF/platform** (tempat identitas member sudah ada), bukan `res.partner`/Odoo. L-86 tetap berlaku. |
| ADR-040 §6c butir 5, `docs/04` §33.6 | "`memberID`, `memberCode`, `memberName` … Identitas member → hanya `has_member UInt8`"; "field identitas member … **dibuang sebelum** `efn_esb.raw_doc`" | Keputusan 16 Des: riwayat belanja dari **ESB dan Odoo**. ESB OMS **memang** membawa identitas member per struk, tetapi saat ini dibuang. Lihat §2.2 dan §3.4 — rekomendasi **tidak** membuka redaksi di v1. |
| ADR-040 §3.1 butir 7 | "customer/member ESB **tidak ditarik** di G41" | Sama dengan di atas; endpoint member ESB (`core-api.esb.co.id`) juga 401 dengan kredensial brand (Q-OMS1). |
| ADR-003 / `CLAUDE.md` | "Tidak ada tulis langsung API → ClickHouse" | Profil & skor dihitung ETL dari replica PG + mart ESB; hasil pencocokan struk kembali ke BFF lewat RabbitMQ, bukan tulis API → ClickHouse (§3.5). |
| ADR-041 §3 butir 1 | Insight "**read-only**, profil data" tanpa data pelanggan | Guest 360 menampilkan data pelanggan ber-nama → **tidak** digabung ke `insight-web` (§2.1). |
| ADR-047 §3.1 | consent `tracking` = syarat membangun segmen dari perilaku web | Guest 360 memakai **transaksi**, bukan perilaku web → purpose consent baru `personalization` (§3.3); `tracking` tetap terpisah. |
| UU PDP Pasal 4 (data spesifik: data kesehatan) — penafsiran architect, nomor pasal **belum diverifikasi Legal untuk konteks ini** | Alergi/riwayat medis = data kesehatan | Keputusan 16 Des butir 5: **hanya preferensi**, tanpa label medis. Risiko sisa inferensi → R-L15, Q-GU3. |
| Dokumen bisnis asli (`efn_*.md`) | CRM di Odoo (partner) | Tidak dipakai sebagai acuan teknis (`CLAUDE.md` sumber kebenaran butir 5). |

### 1.3 Fakta sistem saat ini (diverifikasi dari repo 16 Des 2026)
1. Identitas member: `platform.member (id uuid, member_hash, member_ref_enc)`; JWT `sub` = UUID (ADR-029, `docs/04` §8.2).
2. Penautan transaksi Odoo POS ke member sudah ada: earn dipanggil untuk **setiap** order ber-member, dicatat di
   `platform.loyalty_pos_earn` (order_ref ↔ member_hash) (`docs/04` §9). Online: `online_order.member_id`; QR meja:
   `fnb_table_session.member_id` (dilepas 30 hari, §14). Order POS tanpa member (tamu) **tidak** dapat ditautkan.
3. PB, BCF, OK bertransaksi di **ESB** sampai cutover (ADR-042, pilot migrasi PB); OK baru company placeholder (G70).
4. ESB OMS `sales-head` membawa `memberID`/`memberCode`/`memberName` per struk; dibuang menjadi `has_member`
   (`docs/04` §33.6). **Isi `memberCode` (nomor HP? kode kartu ESB?) belum terverifikasi** — tidak boleh diprobe dengan
   data nyata tanpa izin DPO (Q-GU5).
5. Odoo CE 19: `appointment` tidak ada di CE (404 di `odoo/odoo` 19.0, diverifikasi 16 Des 2026); CRM/marketing
   automation Enterprise tidak dipakai (ADR-031). OCA `partner-contact` 19.0 punya `partner_contact_birthdate` dan
   `partner_contact_age_range` (diverifikasi 16 Des 2026) — **referensi desain saja**, tidak dipakai karena profil tidak
   disimpan di `res.partner`.

## 2. Opsi yang dipertimbangkan

### 2.1 Bentuk aplikasi & autentikasi staf
| # | Opsi | Kelebihan | Kekurangan | Biaya / waktu (perkiraan architect) |
|---|---|---|---|---|
| **A** | **App Next.js sendiri `guest360-web`** di host sendiri, **memakai ulang mekanisme SSO Odoo ADR-041** (token sekali pakai lewat POST form) tetapi dengan **prefix token, kunci HMAC, cookie, dan user ClickHouse sendiri** | URL terpisah (keputusan 16 Des); blast radius terpisah dari Insight (Insight tidak pernah memegang PII); tanpa IdP baru; pola kode sudah teruji | App + image + secret baru; satu modul Odoo kecil penerbit token | **±3–4 minggu-engineer** frontend + ±0,5 Odoo + ±0,5 devsecops |
| B | Halaman baru di `insight-web` (host & sesi Insight) | Paling murah (−±1,5 minggu) | Melanggar ADR-041 "tanpa data pelanggan"; URL tidak terpisah; satu kebocoran sesi Insight membuka PII | **Ditolak** |
| C | `insight-web` yang sama dilayani di host kedua (Traefik host rule) | URL terpisah, satu codebase | Satu proses memegang kunci Insight + akses PII; pemisahan hanya kosmetik | Ditolak (−±1 minggu dari A, risiko R-S28 naik) |
| D | IdP baru (Keycloak/OIDC) untuk Insight + Guest 360 | Standar, MFA terpusat | Komponen baru, migrasi Insight; ADR-041 menyebut OIDC = opsi masa depan | ±3–5 minggu tambahan — **ditunda** |
| E | UI di backend Odoo (`efn_guest360` views) | Tanpa app baru | Odoo memegang profil ber-nama → bertentangan L-86/ADR-029; UI analitik lemah | Ditolak |

### 2.2 Sumber riwayat belanja ESB (sebelum cutover) — pencocokan struk → member
| # | Opsi | Kelebihan | Kekurangan | Biaya / waktu |
|---|---|---|---|---|
| **1** | **Klaim struk oleh member** (pull, berbasis consent): member memasukkan/memindai nomor struk ESB + outlet + tanggal + total di Reserve/Super-App; ETL mencocokkan ke `fact_esb_oms_bill` (struk final, total sama); hasil kembali ke BFF lewat RabbitMQ | **Tanpa mengubah redaksi ADR-040**; hanya struk yang diakui pemiliknya; nol data member ESB | Cakupan kecil (tergantung kemauan member); butuh UX klaim; struk pihak lain bisa diklaim bila nomor diketahui → batas & aturan unik | **±1,5–2 minggu-engineer** (BFF 0,5–1, ETL 0,5–1, UI 0,5) |
| 2 | **Pseudonim member ESB di esb-extract**: `esb_member_key = HMAC(esb_member_pepper, brand ‖ memberCode)` disimpan di `fact_esb_oms_bill`, nama dibuang; penautan ke member EFN hanya saat member membuktikan nomor HP lewat OTP **dan** `memberCode` terbukti = nomor HP | Riwayat ESB terisi otomatis (termasuk histori 36 bulan raw) | Mengubah ADR-040 §6c (amandemen + review security); hak data ESB (Q-ESB9) dan dasar pemrosesan data member lama (DPO); isi `memberCode` belum diketahui; esb-extract memegang pepper baru | ±1,5–2 minggu-engineer + review; **diblokir** Q-GU5/Q-GU6/Q-ESB9 |
| 3 | esb-extract menghitung `member_hash` EFN langsung dari nomor HP | Join langsung | esb-extract memegang turunan `otp_pepper` (melanggar least privilege, ADR-024); semua member ESB tertaut tanpa consent EFN | **Ditolak** |
| 4 | Simpan `memberCode`/`memberName` apa adanya | Paling lengkap | Melanggar minimisasi; PII mentah di ClickHouse | **Ditolak** |
| 5 | Hanya Odoo (tanpa ESB) | Paling sederhana | Riwayat kosong sampai cutover tiap brand; OK belum punya jadwal cutover | Rp0 tambahan, nilai bisnis rendah sebelum cutover |

### 2.3 Tempat data profil & skor
| # | Opsi | Catatan | Keputusan |
|---|---|---|---|
| **a** | Atribut yang dinyatakan member/staf (nama panggilan, ultah, rentang umur, preferensi, tag) di **PG `efn_platform` skema `guest`** (milik BFF/loyalty); skor & agregat transaksi di **ClickHouse** (ETL), dikunci `guest_key` pseudonim | Satu tempat identitas (keputusan 16 Des butir 1); PII tidak pernah ke ClickHouse | **Dipilih** |
| b | Semua di ClickHouse | ClickHouse bukan sumber kebenaran (ADR-003); nama tidak boleh ke DWH | Ditolak |
| c | DB baru `efn_guest` (service terpisah) | Melanggar "tidak ada database profil kedua" | Ditolak |
| d | `res.partner` Odoo + field CRM | Bertentangan L-86/ADR-029; partner member kasir sudah terenkripsi (ADR-036) tapi bukan tempat profil | Ditolak |

## 3. Keputusan (direkomendasikan)

### 3.0 Keputusan pemilik proyek 16 Des 2026 (diputuskan, dicatat)
1. Dua aplikasi **terpisah di URL** (frontend/host sendiri) dengan **backend bersama**: identitas member, consent PDP,
   loyalty, BFF, dan Odoo sebagai sumber kebenaran. **Tidak ada database profil pelanggan kedua.**
   EFN Reserve = portal booking pelanggan + tablet host toko (ADR-054); **EFN Guest 360 = konsol CRM customer behaviour
   untuk marketing & kepala toko (ADR ini).**
2. Pilot: **OK (Oriental Kopi), PB, BCF**.
3. Deposit/DP booking opsional per outlet, default OFF, lewat jalur pembayaran yang ada (ADR-054).
4. Sumber riwayat belanja: **ESB dan Odoo** (ESB sebelum cutover, Odoo POS setelahnya).
5. Alergi/diet: **hanya preferensi**, tanpa label medis/riwayat kesehatan → tidak memproses data pribadi spesifik.

### 3.1 Bentuk aplikasi (opsi 2.1-A)
- App baru **`services/guest360-web`** (Next.js 15, TypeScript strict, pola `insight-web`). Host:

| Env | Host | Catatan |
|---|---|---|
| dev / stg / efn-prod lokal | `guest.efn.local` (port per env mengikuti pola K25-06, mis. `:9443` di efn-prod) | Sertifikat dari CA internal per env |
| production | `guest.<domain>` | Domain belum ada (18-29); **default hanya lewat WireGuard** (pola `erp.`), bukan internet publik — Q-GU7 |

- **SSO**: modul Odoo baru **`efn_guest360`** (menu "Guest 360") menerbitkan token sekali pakai **`egt1`** (HMAC
  `guest360_sso_hmac`, ≤ 60 dtk, `jti`, POST form — sama mekanisme ADR-041 §3.1) berisi `uid`, `cids`/`codes` (PT),
  `brs` (cabang untuk persona toko), `roles` ⊆ {`g360_marketing`, `g360_store`, `g360_admin`}. Sesi cookie **`egs1`**
  (host-only, `Secure; HttpOnly; SameSite=Strict`, kunci `guest360_session_key`, **2 jam**). Kunci berbeda dari
  `eit*`/`eis*` Insight dan dari `ppa1`.
- Persona (grup Odoo baru di `efn_guest360`, **sensitif**, tidak ikut sinkron jabatan — pola SEC-193):
  `g360_marketing` (lintas outlet dalam PT, segmen & kampanye, tanpa ekspor PII), `g360_store` (kepala toko: hanya tamu
  yang **bertransaksi/booking di cabangnya** dalam 90 hari terakhir atau ber-booking hari ini), `g360_admin` (kosakata
  tag/preferensi, ambang skor; tanpa melihat profil).

### 3.2 Arsitektur data
```mermaid
flowchart LR
  subgraph Klien
    RW[reserve-web / Super-App]
    G3[guest360-web]
    POS[Odoo POS / tablet host]
  end
  subgraph Inti
    BFF[BFF / loyalty-service<br/>PG efn_platform: member, consent, guest.*]
    ODOO[Odoo CE 19<br/>efn_guest360: kosakata, persona, SSO<br/>efn_table_booking]
    MQ[(RabbitMQ)]
  end
  subgraph efn-data
    ETL[ETL 15 menit]
    CH[(ClickHouse efn_dwh<br/>dim_guest, fact_guest_txn, agg_guest_*)]
    ESBX[esb-extract<br/>OMS struk tanpa member]
  end
  RW -- profil & preferensi, klaim struk --> BFF
  POS -- earn / kartu tamu --> BFF
  G3 -- metrik (row policy egs1) --> CH
  G3 -- profil PII via mTLS + asersi g3a1 --> BFF
  ODOO -- egt1 SSO --> G3
  BFF -. replica .-> ETL
  ODOO -. replica .-> ETL
  ESBX --> CH
  ETL --> CH
  ETL -- guest.receipt.matched --> MQ --> BFF
```

- **`guest_key`** = `HMAC-SHA256(guest_subject_pepper, member_id)`, dihitung **BFF** saat member masuk program
  (consent `personalization`) dan disimpan di `guest.subject`. ETL **tidak** memegang pepper: ETL membaca
  `guest.subject (member_id, guest_key)` dari replica. Berbeda dari `member_hash` (ledger) dan `subject_key` (ADR-047)
  agar mart Guest 360 tidak bisa digabung langsung dengan mart loyalty/perilaku tanpa BFF.
- PII (nama panggilan, ultah) **hanya di PG** (`display_name_enc` AES-GCM key ring BFF, ADR-022); ClickHouse hanya
  `guest_key`, `age_range`, `birth_month` (bukan hari), kode outlet daftar, tier.
- guest360-web membaca metrik dari ClickHouse lewat user `efn_guest360` + view `efn_guest.v_*` dengan row policy
  `efn_guest_scope` bertanda tangan (pola `efn_insight_scope`, kunci beda), dan membaca kartu PII dari BFF
  `/internal/v1/guest360/*` (mTLS client `guest360-web` + asersi aktor `g3a1` HMAC `guest360_actor_hmac`, pola `ppa1`).
  BFF menegakkan cakupan ulang dan mencatat **setiap** pembacaan profil di `guest.access_log`.

### 3.3 Consent & minimisasi
1. Purpose consent baru **`personalization`** ("Gunakan riwayat belanja dan preferensi saya untuk rekomendasi, ucapan
   ulang tahun, dan pelayanan yang dipersonalisasi"; teks final Legal), append-only + versi teks, default **tidak**
   diberikan. Tanpa consent: tidak ada baris `guest.subject`, tidak ada profil/skor, kartu tamu hanya menampilkan data
   booking (ADR-054).
2. Kirim pesan (ucapan, voucher, win-back) tetap butuh consent **`marketing`** (kanal WhatsApp Cloud API resmi template
   *marketing*, push, email ADR-048). **WA tidak resmi (ADR-044) tidak dipakai** untuk Guest 360.
3. Atribut: `age_range` ∈ {`17-24`,`25-34`,`35-44`,`45-54`,`55+`} (dinyatakan member; usia minimum 17 = keputusan
   Q-P3); ultah = **bulan + hari** (tanpa tahun); nama = **panggilan** ≤ 40 karakter (difilter aturan SEC-168).
4. **Preferensi diet = kosakata tertutup** yang dikelola `g360_admin` di Odoo (mis. `pref.no_onion`, `pref.less_sugar`,
   `pref.oat_milk`, `pref.no_pork_menu`), dilabel "preferensi", **tanpa** kata "alergi", tingkat keparahan, atau teks
   bebas. Validasi: kode kosakata yang mengandung istilah medis ditolak (`allergy|alergi|medis|diabet|hipertensi|…`,
   daftar final DPO). Risiko inferensi tetap → R-L15.
5. **Catatan staf = tag terstruktur** dari kosakata per PT (mis. `tag.prefers_window`, `tag.celebrates_often`,
   `tag.vip_corporate`); tanpa teks bebas, tanpa tag yang menilai pribadi (kosakata ditinjau DPO, Q-GU8). Tag staf
   kedaluwarsa default 365 hari.
6. Member dapat melihat, mengubah, dan menghapus profil & preferensinya (DSAR, `GET /v1/me/data` mencakup `guest.*`),
   mencabut `personalization` (profil dihapus, skor ClickHouse dihapus lewat erasure `guest_key`), dan menolak
   keputusan otomatis (skor churn/NBO hanya **usulan** ke marketing, tidak pernah menolak layanan).

### 3.4 Sumber riwayat belanja & pencocokan member (keputusan 16 Des butir 4)
| Sumber | Periode | Cara tautan ke member | Status |
|---|---|---|---|
| Odoo POS | setelah cutover brand | `loyalty_pos_earn.order_ref` ↔ `member_hash` → `member.id` → `guest_key` | v1 |
| Odoo POS — identifikasi QR member | setelah cutover | Kasir memindai **QR member** Super-App (token sekali pakai 60 dtk, `purpose=member_identify`) → member terpasang di order → earn → jalur di atas. Redeem tetap OTP. | v1 (opsional per PT, Q-GU9) |
| Online / QR meja | sekarang | `online_order.member_id`, `fnb_table_session.member_id` (selama belum dilepas) | v1 |
| ESB OMS | sebelum cutover | **Klaim struk** (opsi 2.2-1): member mengirim `{brand, branch_code, sales_date, sales_num, grand_total}`; ETL mencocokkan ke struk final; satu struk hanya bisa diklaim satu member (klaim kedua → `conflict`, tidak menimpa); batas 10 klaim/hari/member, jendela 90 hari | v1 |
| ESB OMS — pseudonim member | sebelum cutover, termasuk histori | Opsi 2.2-2, **di belakang flag** `ESB_OMS_MEMBER_PSEUDONYM_ENABLED=false`, **terkunci di production di kode** (pola ADR-051) sampai DPO + Q-ESB9 + verifikasi isi `memberCode` | **Tidak dibangun** sampai Q-GU5/Q-GU6 dijawab |
| Booking (ADR-054) | sekarang | `platform.table_booking.member_id` | v1 (no-show rate, ukuran rombongan) |

**Konflik ADR-040 §6c dibahas eksplisit:** v1 **tidak** mengubah daftar redaksi §33.6. Bila DPO menyetujui opsi 2.2-2,
dibuat **amandemen ADR-040 §6e** terpisah (kolom `esb_member_key` saja; `memberName` tetap dibuang; pepper hanya di
esb-extract dan BFF verifikasi; penautan hanya atas permintaan member yang lolos OTP).

### 3.5 Perhitungan (ETL → ClickHouse), tanpa tulis API → ClickHouse
- ETL 15 menit membaca replica `efn_platform` (`guest.subject`, `guest.profile` kolom non-PII, `loyalty_pos_earn`,
  `online_order`, `table_booking`, `guest.receipt_claim`, `guest.feedback`), replica Odoo (POS), dan mart ESB.
- Mart: `dim_guest`, `fact_guest_txn` (+ `_line`), `agg_guest_profile_daily` (RFM, CLV 12 bulan, avg ticket, outlet &
  daypart favorit, top 5 produk, afinitas lintas brand, no-show rate, NPS terakhir, respons promo). Rinci `docs/04` §37.6.
- Skor v1 = **aturan transparan** (kuintil RFM per PT, churn = recency > 2× median interval kunjungan pribadi, NBO =
  produk terlaris di segmen yang belum pernah dibeli member, diet-preferensi difilter). Model ML = fase berikut, di
  `efn-data`, tetap di luar jalur transaksi (ADR-010).
- Hasil klaim struk dikirim **ETL → RabbitMQ `guest.receipt.matched`** (publisher `efn-etl`, pola
  `privacy.erasure.completed`) → BFF memperbarui `guest.receipt_claim.status`. Tidak ada komponen yang menulis ke
  ClickHouse selain ETL/esb-extract.

### 3.6 Use case v1 dan v2
| Use case | Mekanisme | Gelombang |
|---|---|---|
| Kartu tamu di tablet host | Odoo → BFF `/v1/pos/guest/card` (ADR-054 §3.6) | G76 |
| Pencarian tamu (marketing) | HP lengkap → `member_hash` (pencarian sebagian tidak didukung, pola L-36-3) | G76 |
| Ucapan + voucher ulang tahun | Kampanye berulang yang **disetujui marketing sekali per PT** (mekanisme ADR-047 §3.4: proposal → approve → claim BFF), voucher `loyalty.program` CE, WA Cloud API template marketing | G77 |
| Win-back | Segmen churn → proposal kampanye (ADR-047), cap frekuensi | G77 |
| Rekomendasi menu (NBO) | Ditampilkan di kartu & Super-App "Mungkin kamu suka" | G77 |
| Survei pasca-kunjungan / NPS | ADR-054 §3.8 → `guest.feedback` | G77 |

### 3.7 Afinitas lintas brand & multi-company
Profil satu per member (lintas PT, sesuai satu akun EFN). **Persona `g360_store` dan `g360_marketing` hanya melihat
metrik PT dalam `codes` token**; afinitas lintas brand ditampilkan sebagai jumlah brand dan daftar kode brand saja, tanpa
nilai belanja PT lain, kecuali `codes` mencakup PT itu (Holding). Pengendali data per PT vs Holding = Q-AD1-5 (sudah
terbuka) → Q-GU10.

### 3.8 Keamanan
- Tidak ada ekspor CSV berisi PII dari konsol; ekspor hanya agregat. Segmen ke kampanye lewat `guest_key` (BFF yang
  me-resolve penerima).
- Rate limit pembacaan profil per staf (default 120/jam, `g360_store` 60/jam) + alert lonjakan (R-S28).
- `guest.access_log` (aktor uid Odoo, persona, `guest_key`, alasan otomatis: `booking_today|search|segment_view`),
  retensi 400 hari; ditinjau bulanan oleh DPO (Q-GU4).
- mTLS verify-full semua hop (ADR-022); kredensial sendiri: user ClickHouse `efn_guest360`, client cert
  `guest360-web`, secret `guest360_sso_hmac`, `guest360_session_key`, `guest360_actor_hmac`,
  `guest_subject_pepper`, `efn_guest_scope_key` (ADR-024).

### 3.9 Flag (semua default OFF; production hanya lewat `EFN_ALLOW_FEATURE_ON`, pola SEC-175)
`GUEST360_ENABLED` (BFF internal API + kartu tamu), `GUEST360_WEB_ENABLED` (app), `ETL_ENABLE_GUEST360`,
`GUEST360_RECEIPT_CLAIM_ENABLED`, `GUEST360_MEMBER_QR_ENABLED`, `GUEST360_CAMPAIGN_ENABLED` (ultah/win-back),
`GUEST360_NBO_ENABLED`, `ESB_OMS_MEMBER_PSEUDONYM_ENABLED` (esb-extract; production terkunci di kode).
`GUEST360_COMPANIES` default `PB,BCF,OK` (pilot, keputusan 16 Des butir 2).

## 4. Konsekuensi

### 4.1 Positif
- URL terpisah tanpa IdP atau database profil baru; Insight tetap bebas data pelanggan.
- PII terkumpul di satu tempat (PG BFF) yang sudah punya enkripsi kolom, DSAR, erasure, dan audit.
- Redaksi ESB tidak dilonggarkan di v1; riwayat ESB tetap bisa masuk lewat klaim berbasis consent.

### 4.2 Negatif / utang teknis yang diterima
- **Riwayat sebelum cutover tipis**: hanya struk yang diklaim member + transaksi online/QR. Nilai CLV/RFM untuk PB/BCF/OK
  akan bias rendah sampai cutover (R-T25) — wajib diberi label "cakupan data" di setiap kartu.
- Order POS tamu (tanpa member) tidak pernah masuk profil; kualitas profil bergantung adopsi QR/OTP di kasir.
- App, secret, dan user ClickHouse baru (beban devsecops ±1 minggu).
- Skor berbasis aturan kurang akurat dibanding model, tetapi dapat dijelaskan ke DPO dan marketing.

### 4.3 Dampak ke dokumen lain
- `docs/04` §37 (kontrak baru), §15/§36 (kartu tamu ADR-054), §8 (purpose consent `personalization`), §33.6 (tidak
  berubah di v1; catatan silang).
- `docs/compliance/PDP_DATA_INVENTORY.md` v24 (§2.8.17, retensi), `PDP_CONSENT.md` §8 (draf purpose baru),
  `DPIA_DRAFT.md` §14 (draf profiling P19/P20, DR-29..DR-33, D-18..D-21).
- ADR-040: amandemen §6e hanya bila Q-GU5/Q-GU6 disetujui. ADR-041: tidak berubah (Guest 360 di luar Insight).
- `docs/01`: R-L15, R-L16, R-S28, R-T25 masuk register §4 dan Q-GU di §5.16 (16 Des 2026). `PDP_CONSENT.md` §8 dan
  `DPIA_DRAFT.md` §14 berisi draf purpose `personalization` dan profiling (16 Des 2026), menunggu Legal/DPO.

## 5. Risiko terkait
| ID | Risiko | Mitigasi |
|---|---|---|
| **R-L15** (register `docs/01` §4, 16 Des) | Profiling untuk personalisasi tanpa dasar sah yang memadai; preferensi diet ("tanpa kacang") ditafsirkan sebagai data kesehatan | Consent `personalization` terpisah; kosakata tertutup tanpa istilah medis; DPIA; hak keberatan; Q-GU1..Q-GU3 |
| **R-L16** (register `docs/01` §4, 16 Des) | Re-identifikasi data member ESB lama tanpa hak data/consent (bila opsi 2.2-2 dibuka) | v1 tidak membuka; amandemen ADR-040 terpisah + DPO + Q-ESB9; penautan hanya atas permintaan member ber-OTP |
| **R-S28** (register `docs/01` §4, 16 Des) | Konsol berisi daftar pelanggan bernilai tinggi menjadi target eksfiltrasi/penyalahgunaan staf | WG-only, persona sempit, tanpa ekspor PII, rate limit + audit + alert, sesi 2 jam, 2FA Odoo wajib untuk grup g360 |
| **R-T25** (register `docs/01` §4, 16 Des) | Profil bias karena sumber campuran (ESB klaim vs Odoo penuh) → keputusan marketing salah | Label cakupan data per kartu; metrik dihitung per sumber; tinjauan setelah cutover tiap brand |
| R-B17 | Spam/anggaran voucher ultah & win-back | Approval marketing, cap frekuensi & anggaran (ADR-047) |
| R-L01 | UU PDP umum | Minimisasi, enkripsi, retensi, DSAR |

## 6. Pertanyaan terbuka (dijawab klien)
| ID | Pertanyaan | Pemutus | Default sampai dijawab | Memblokir |
|---|---|---|---|---|
| Q-GU1 | Dasar pemrosesan profil personalisasi = consent `personalization` terpisah (rekomendasi) atau bagian syarat program loyalty? | DPO | Consent terpisah | Production |
| Q-GU2 | Teks consent `personalization` + pemberitahuan privasi | Legal | — | Production |
| Q-GU3 | Daftar istilah terlarang di kosakata preferensi; apakah "tanpa kacang"/"tanpa gluten" boleh sebagai preferensi | DPO | Ditolak sampai dijawab (hanya rasa/susu/gula/bahan non-alergen umum) | Kosakata awal |
| Q-GU4 | Retensi profil, skor, `access_log`, klaim struk (usulan §37.11) + siapa meninjau log akses | DPO | Usulan berlaku | Production |
| Q-GU5 | Boleh EFN memproses identitas member ESB (pseudonim) untuk riwayat pra-cutover? Siapa pengendali data member ESB? | DPO + Legal + IT klien | Tidak | Opsi 2.2-2 |
| Q-GU6 | Apa isi `memberCode` ESB (nomor HP/kode kartu)? Boleh diverifikasi dengan **satu** struk uji milik staf (bukan data pelanggan)? | IT klien / vendor ESB | Tidak diprobe | Opsi 2.2-2 |
| Q-GU7 | Konsol Guest 360 hanya lewat WireGuard (rekomendasi) atau internet + 2FA? | IT + Security | WG-only | Production |
| Q-GU8 | Kosakata tag staf awal per brand (PB, BCF, OK) | Marketing + Ops F&B + DPO | Kosong | G76 UAT |
| Q-GU9 | QR member di kasir dipakai untuk identifikasi earn (tanpa OTP)? | Finance + Ops | Mati | `GUEST360_MEMBER_QR_ENABLED` |
| Q-GU10 | Pengendali data profil: per PT atau Holding (terkait Q-AD1-5) | Legal | Holding sebagai pengendali akun EFN, PT sebagai penerima | DPIA |
| Q-GU11 | Persona yang boleh melihat nilai belanja lintas PT | Pemilik proyek | Hanya Holding | — |
| Q-GU12 | Nilai & anggaran voucher ulang tahun per brand; boleh tanpa minimum belanja? | Finance + Marketing | Mati | G77 |
| Q-GU13 | Definisi CLV yang dipakai Finance (margin vs omzet; 12 bulan) | Finance | Omzet bersih 12 bulan, berlabel "estimasi" | Tampilan CLV |
| Q-GU14 | Klaim struk ESB memberi poin? (rekomendasi: tidak di v1 — hanya riwayat) | Finance | Tidak | — |

## 7. Kapan ditinjau ulang
- Setelah cutover ESB → Odoo tiap brand pilot (cakupan data berubah; klaim struk bisa dimatikan per brand).
- Bila DPO menjawab Q-GU5/Q-GU6 (amandemen ADR-040 §6e).
- Bila login staf dipindah ke IdP/OIDC (ADR-041 opsi masa depan) atau konsol diminta dari internet.
- Bila skor ML dibutuhkan (ADR baru, di `efn-data`).
- Bila pengguna aktif konsol > 50 orang atau pembacaan profil > 10.000/hari (tinjau rate limit & audit).
