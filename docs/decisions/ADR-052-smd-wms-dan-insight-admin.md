# ADR-052: WMS supermarket SMD, dashboard gudang Insight, dan Insight Admin akses penuh

- **Status:** Proposed — belum disetujui klien. Arah §3.1–§3.3 = keputusan pemilik proyek 23 Nov 2026 (G64); rincian
  teknis Proposed sampai fit-gap WMS (`docs/fit-gap/G64_SMD_WMS.md`) selesai dan review security G64 lulus. Semua bagian
  baru mati secara default (`ETL_ENABLE_SM_WMS=false`, `INSIGHT_ADMIN_ENABLED=false`).
- **Tanggal:** 2026-11-23 (Gelombang 64)
- **Pemutus:** pemilik proyek (lingkup WMS, pemegang admin), Ops DC SMD (zona/bin, jadwal kirim), Security (klaim admin,
  kill switch), Legal/DPO (tanpa data per orang, log audit admin)
- **Referensi review:** R-S10 (insider), R-S18 (kunci SSO bocor), R-S22 (cakupan Insight bocor), R-T06, R-T22, R-L01,
  usulan **R-S27** (§5); SEC-193 (grup sensitif), SEC-G47-01 / SEC-G51-01 (kombinasi persona `store`), SEC-G52-02
  (`persona_conflict`)
- **Terkait:** ADR-031 (tanpa modul pihak ketiga), ADR-041 §3.3–§3.6 (Insight, token `eit3`), ADR-045 (DC satu PT,
  `efn_assortment`), ADR-049 (kode milik pemilik proyek), ADR-003 (ETL 15 menit), `docs/04` §28.13–§28.17

> **Ringkasan manajemen.** (1) Gudang DC supermarket SMD mendapat WMS yang lebih kuat: zona dan rak (bin), penempatan
> barang otomatis, pengambilan barang bergelombang per jadwal kirim dan zona, serta aplikasi pindai sendiri; rinciannya
> menyusul dari fit-gap. (2) Insight mendapat halaman **Gudang** untuk DC, Direksi, dan admin (kinerja gelombang, isi
> rak), tanpa data per karyawan. (3) Grup baru **"Insight Admin — akses penuh"** membuka semua brand, semua toko/DC SMD,
> semua halaman, dan data biaya, untuk akun yang ditunjuk manual dan diaudit. Admin tidak butuh perubahan database
> analitik; biayanya ±2,5–4,5 hari-engineer. Yang perlu diputuskan klien: siapa boleh menetapkan admin dan apakah admin
> boleh menyala di production (Q-INS-A1..A6).

## 1. Konteks

### 1.1 Kebutuhan (pemilik proyek, 23 Nov 2026)
1. WMS kuat untuk supermarket SMD.
2. Dashboard gudang di Insight.
3. Admin Insight dengan **akses penuh**: semua kode brand F&B, SMD (semua PT SMD, semua warehouse termasuk warehouse 0
   tingkat PT), semua halaman (F&B, persona F&B G52, persona SM store/dc/category/exec/marketing, forecast, distribusi,
   gudang), dan data biaya.

### 1.2 Pertentangan dengan kontrak yang berlaku
| Sumber | Bunyi | Pertentangan |
|---|---|---|
| `docs/04` §28.15.5 T5 | "`store ∈ P` ⇒ `P ⊆ {exec, store}` (L-245)" | Admin harus memegang `store` bersama `category`, `dc`, `marketing`. Token admin akan ditolak `bad_claims`, dan Odoo menampilkan `persona_conflict` (SEC-G52-02). |
| `docs/04` §28.14.13 L-234 / §28.15.4 butir 1 | "`STORE_COVERING_PERSONAS = {exec}` … `store` hanya diterbitkan bersama persona PT bila `exec` ikut" | Tidak menghalangi admin karena `exec` selalu ikut. Satu-satunya penghalang adalah T5. |
| `docs/04` §28.13.11 (Q-INS-S9) | "Rute `/store`, … hanya bila persona yang sama ada di `roles` … exec membuka halaman persona lain: default **tidak**" | Admin harus bisa membuka semua halaman persona. |
| `docs/04` §28.13.3 butir 2 | "SMC = company di tabel relasi user … Grup `all_brands` **tidak** memberi SMC" | Admin harus mendapat semua PT SMD walau tidak ada di `company_ids`-nya. |
| `docs/04` §26.2 / ADR-041 §3 butir 3 | Grup semua brand = enam kode ESB, tanpa persona | Admin = semua brand **ditambah** persona dan SMD. |
| Odoo CE 19 | Tidak ada konsep "admin aplikasi eksternal". `base.group_system` adalah admin ERP, bukan hak data Insight. | Memakai `base.group_system` sebagai admin Insight mencampur hak konfigurasi ERP dengan hak baca data biaya lintas PT. |

## 2. Opsi yang dipertimbangkan

### 2.1 WMS SMD (§3.1)
Opsi rinci (CE standar vs gap `efn_*`) ditulis efn-odoo-functional di `docs/fit-gap/G64_SMD_WMS.md`. ADR ini hanya
mengunci arah pemilik proyek. Biaya menyusul dari fit-gap.

### 2.2 Mart gudang Insight (§3.2)
| # | Opsi | Kelebihan | Kekurangan | Biaya |
|---|---|---|---|---|
| **M1** | **Agregat per wave × zona × hari** (`fact_sm_wms_picking`) + view isi bin dari `fact_stock_snapshot` yang ada | Tanpa data per orang (UU PDP); volume kecil; pola mart SM G47 | Tidak bisa menilai produktivitas per picker | ±3–4 hari data + ±3–4 hari web (draf) |
| M2 | Fakta per baris pick dengan `user_id` | Produktivitas per orang | Data kinerja karyawan = data pribadi; butuh DPIA, retensi, dan dasar hukum; rawan disalahgunakan untuk penilaian | +±3 hari + review DPO — **ditolak** |
| M3 | Laporan bawaan Odoo saja | Rp0 | Tidak ada di Insight; tidak memenuhi permintaan | 0 |

### 2.3 Representasi admin di token (§3.3)
| # | Opsi | Kelebihan | Kekurangan | Biaya / waktu |
|---|---|---|---|---|
| A1 | Persona baru `admin` di `PERSONAS` (dua sisi); `roles = [admin, user]`; semua gerbang halaman diberi pengecualian admin | Satu penanda tegas | `SQL_efn_personas` ikut memuat `admin`, sehingga regex dan allowlist 33 policy SM + `sm_persona_array` wajib diubah dan semua ClickHouse env di-init ulang. Pengecualian juga harus disisipkan di setiap `roles.includes(persona)` (±15 lokasi); satu yang terlewat = halaman tertutup bagi admin | ±4–6 hari + review policy |
| A2 | Klaim baru `adm: true` → token `eit4`/`eis4` (15/11 kunci) | Format paling eksplisit | Versi token baru, flag rollout `INSIGHT_ACCEPT_EIT3`, vektor baru, migrasi sesi; pola deploy G52 diulang | ±5–7 hari |
| **A3** | **Base role ketiga `admin`** (sejajar `user`/`all_brands`) **+ kelima persona ditulis eksplisit** di `roles`; aturan bentuk T9 + pengecualian T5 hanya untuk `admin` | Tanpa perubahan ClickHouse (`admin` bukan persona, jadi `SQL_efn_personas` tetap kelima persona); tanpa kunci klaim baru (tetap `eit3`/`eis3`, `v=3`); panjang `roles` maks 6 tidak berubah; gerbang halaman lolos dengan sendirinya karena persona ada | Validator v3 dua sisi berubah (T5', T9); insight-web lama menolak token admin (fail closed, jadi deploy insight-web dulu) | **±2,5–4,5 hari** |
| A4 | Admin = user biasa dengan semua grup persona + `all_brands` | Tanpa kode | Ditolak T5 (`persona_conflict`); `all_brands` tidak memberi SMD; tidak bisa dibedakan dari salah konfigurasi | 0, tidak berfungsi |
| A5 | Pakai `base.group_system` sebagai admin Insight | Tanpa grup baru | Mencampur hak konfigurasi ERP dengan hak data; semua Superadmin otomatis membaca seluruh biaya | Ditolak |

## 3. Keputusan (direkomendasikan)

### 3.1 WMS SMD — detail menyusul dari fit-gap `docs/fit-gap/G64_SMD_WMS.md`
Keputusan pemilik proyek 23 Nov 2026 (L-292..L-296) yang mengikat fit-gap:
1. **Satu DC `SMDDC`** dengan **zona dan bin** (lokasi internal bertingkat CE `stock.location`).
2. **Putaway otomatis** lewat **storage category** CE (`stock.storage.category` + `stock.putaway.rule`).
   [V source 19.0, 23 Nov 2026: model `stock.storage.category` dengan `max_weight`, `capacity_ids`, `allow_new_product`,
   `location_ids`; `stock.storage.category.capacity` dengan `product_id`/`package_type_id` + `quantity`.]
3. **Wave per jadwal kirim + zona** memakai **`stock_picking_batch` CE** (`stock.picking.batch.is_wave`). [V source 19.0:
   modul `stock_picking_batch` LGPL-3, depends `stock`, tidak auto-install; field `is_wave`, `state` draft/in_progress/
   done/cancel, `picking_type_id`, `scheduled_date`, `company_id`, `user_id`.]
4. **Restriksi produk** memakai ulang `efn_assortment` (ADR-045), tanpa mekanisme kedua.
5. **Aplikasi pindai kustom `efn_wms_scan`**. UX mengacu ke aplikasi gudang "Levi's" milik pemilik proyek **sebagai
   referensi tampilan saja**, tanpa menyalin kode. Bila kemudian ada kode yang mau di-port, berlaku syarat ADR-049
   (provenance di README).

Status: placeholder. Opsi, gap, biaya, dan pertanyaan Q-SM48..Q-SM60 ditulis di fit-gap. Kontrak di `docs/04` §28.17.1.

### 3.2 Mart gudang Insight (opsi M1)
- `efn_dwh.fact_sm_wms_picking` = **agregat per wave × zona × hari**, tanpa kolom pelaku (`user_id` batch/picking tidak
  dibaca ETL). Isi bin = view di atas `fact_stock_snapshot` yang sudah ada (punya `location_id`), ditambah dimensi
  lokasi/storage category baru.
- Flag `ETL_ENABLE_SM_WMS` default `false` (butuh `ETL_ENABLE_SM=true` dan `stock_picking_batch` terpasang).
- Halaman `/warehouse` untuk persona `dc`, `exec`, dan admin (admin selalu membawa `dc`+`exec` bila ada SMD, §3.3).
  Dua view baru kelas W (`dc, exec`) menaikkan **jumlah policy SM 33 → 35**. Kenaikan ini milik WMS, bukan admin.
- Kontrak kolom: `docs/04` §28.17.2, **draf** sampai difinalkan efn-data-ai-engineer.

### 3.3 Insight Admin — akses penuh (opsi A3)
1. **Grup** `efn_insight.group_insight_admin` ("Insight Admin — akses penuh"), privilege sendiri
   `efn_insight.res_groups_privilege_insight_admin`, `implied_ids` = **hanya** `group_insight_user`. Grup ini tidak
   meng-imply `all_brands` atau persona, agar kill switch mati = user jatuh ke cakupan `company_ids` biasa (fail
   closed).
2. **Sensitif**: masuk `efn_role` `SENSITIVE_GROUP_XMLIDS` (tidak pernah ikut sinkron jabatan, SEC-193) dan
   `efn_audit` `CRITICAL_GROUP_XMLIDS` (pemberian/pencabutan dicatat sebagai *critical grant*). Penetapan manual oleh
   admin user; ke akun pemilik proyek dilakukan **di runtime efn-prod lewat runbook**, tanpa username asli di repo.
3. **Klaim**: base role `admin` (`ROLES_V3 = {admin, all_brands, user}`, tepat satu) + persona eksplisit:
   - bagian ESB = enam kode ESB tetap + id semua company berkode ESB (semantik `all_brands`), `brs = []`;
   - persona F&B `{exec, marketing, store}` bila `INSIGHT_FNB_PERSONA_ENABLED`;
   - bagian SM bila `INSIGHT_SM_ENABLED`: **semua** company aktif `efn_brand_code ∈ SM_CODES` (tanpa melihat
     `company_ids`), `wids = {0} ∪` semua warehouse aktifnya, persona = kelima persona, `cats = []`.
   Contoh: `roles = ["admin","category","dc","exec","marketing","store"]`.
4. **Aturan token v3 berubah hanya untuk admin**: T5 → T5' (`store ∈ P ∧ admin ∉ roles ⇒ P ⊆ {exec, store}`); T9 baru
   mewajibkan bentuk penuh (`ESB_CODES ⊆ codes`, `brs = []`, `cats = []`, `SM ≠ ∅ ⇒ P = PERSONAS`,
   `SM = ∅ ⇒ P ∈ {∅, {exec, marketing, store}}`), sehingga token admin "setengah" ditolak. L-234/L-245 tidak perlu
   pengecualian (`exec` selalu ikut). Q-INS-S9 tidak diubah: admin lolos karena memegang setiap persona, bukan karena
   pengecualian gerbang. Exec biasa tetap tidak bisa membuka halaman persona lain.
5. **ClickHouse tidak berubah untuk admin**: `SQL_efn_personas` = kelima persona (`admin` bukan persona), `wids` penuh,
   `brs = ''`, sehingga semua view lolos dengan policy yang ada. Jumlah policy tetap (ESB 15, SM 33 sebelum WMS).
6. **Kill switch dua sisi** `INSIGHT_ADMIN_ENABLED` (string persis `true`, default `false`). Odoo mati → grup admin
   diabaikan. insight-web mati → token/sesi ber-`admin` ditolak, sehingga semua sesi admin langsung berakhir tanpa
   menunggu 2 jam (L-217).
7. **Rollback token** (`EFN_INSIGHT_TOKEN_VERSION=1|2`): `admin` tidak diterbitkan, user dievaluasi dengan grup lain
   miliknya (fail closed).

Rinci byte-level, daftar file/konstanta, test, dan runbook: `docs/04` §28.17.3.

```mermaid
flowchart TD
  A[GET /efn/insight/open] --> B{grup admin<br/>dan INSIGHT_ADMIN_ENABLED<br/>dan token v3?}
  B -- tidak --> N[alur v3 biasa §28.15.4]
  B -- ya --> E["ESB: 6 kode + semua cids ESB, brs kosong"]
  E --> F{INSIGHT_FNB_PERSONA_ENABLED?}
  F -- ya --> F1[+ exec, marketing, store]
  F -- tidak --> S
  F1 --> S{INSIGHT_SM_ENABLED<br/>dan ada PT SM aktif?}
  S -- ya --> S1[+ semua PT SM, wids = 0 + semua warehouse,<br/>persona = kelima persona]
  S -- tidak --> T
  S1 --> T["roles = admin + persona; validasi T1-T9<br/>wids maks 200, payload maks 3000"]
  T --> K["eit3 + audit ir.logging roles=admin,..."]
```

## 4. Konsekuensi

### 4.1 Positif
- Pemilik proyek dan Direksi Holding yang ditunjuk melihat seluruh grup dari satu sesi, tanpa akun ganda (menjawab
  sebagian Q-INS-F1 untuk kasus admin).
- Tidak ada kunci, database, policy ClickHouse, atau versi token baru. Kill switch di insight-web mencabut sesi admin
  seketika.
- Gudang DC mendapat metrik gelombang tanpa memantau karyawan perorangan.

### 4.2 Negatif / utang teknis yang diterima
- Satu akun admin yang diambil alih = seluruh data biaya lintas PT terbuka (usulan R-S27). 2FA efn-prod saat ini mati
  (menunggu SMTP), jadi admin di production menunggu Q-INS-A2/A5.
- Validator v3 punya cabang khusus admin (T5', T9), menambah permukaan uji.
- Admin di halaman `/store` melihat semua outlet (perilaku sama dengan pemegang exec + store).
- `stock_picking_batch` menjadi dependency baru `efn_setup_supermarket`/`efn_wms_*` (modul CE standar, bukan pihak
  ketiga).

### 4.3 Dampak ke dokumen lain
- `docs/04` §28.17 (baru), meralat §28.15.5 T5 khusus admin dan §28.13.3 butir 2 (SMC) khusus admin.
- ADR-041: tidak diubah teksnya. §3.6 tetap berlaku; ADR ini menambah base role. Tinjau ulang bersama.
- `docs/compliance/PDP_DATA_INVENTORY.md`: log audit pembukaan admin (sama dengan entri Insight, retensi Q-INS3). Belum
  diperbarui.
- `docs/01`: usulan R-S27 belum ditambahkan (tugas lead).

## 5. Risiko terkait
| ID | Ringkas | Mitigasi |
|---|---|---|
| **R-S27 (usulan)** | Akun admin Insight diambil alih atau disalahgunakan → seluruh data penjualan/biaya F&B + SMD terbaca | Grup sensitif + critical grant; maks pemegang (Q-INS-A1); kill switch dua sisi; sesi 2 jam; audit `roles=admin` per pembukaan; review akses bulanan (Q-INS-A4); 2FA (Q-INS-A5) |
| R-S18 (lanjutan) | Kunci SSO bocor → token admin palsu | Sama seperti `all_brands` hari ini (rotasi, kunci hanya dua service); T9 tidak menambah kunci |
| R-S22 (lanjutan) | Cabang admin di validator salah, sehingga non-admin lolos T5 | T5' hanya bila `admin ∈ roles`, dan T9 mewajibkan bentuk penuh; vektor negatif N15–N21 dua sisi |
| R-S10 | Insider | Audit + review berkala; admin tidak memberi hak tindakan di Odoo |
| R-L01 | Data pribadi karyawan gudang | Mart tanpa `user_id`; tidak ada metrik per picker |
| R-T22 | Metrik gelombang/isi bin disalahartikan | Definisi tertulis di view; kesegaran per kartu |

## 6. Pertanyaan terbuka (dijawab klien)
- **Q-INS-A1** Siapa boleh menetapkan grup admin, dan berapa pemegang maksimum? Default: admin user
  (`base.group_erp_manager`) seperti grup sensitif lain, maks **2** akun, dicek di review akses.
- **Q-INS-A2** Admin boleh menyala di production? Default: **OFF** sampai review security G64 + DPO (inventaris PDP)
  lulus; ON di `efn-prod` gladi lokal.
- **Q-INS-A3** Admin melihat agregat perilaku pengunjung & kampanye (persona marketing SM, k-anonim)? Default: ya, selama
  flag tracking/kampanye mengizinkan (L-180).
- **Q-INS-A4** Frekuensi review keanggotaan admin? Default: bulanan, lewat laporan review akses `efn_role`.
- **Q-INS-A5** Wajib 2FA Odoo bagi pemegang admin sebelum token diterbitkan? Default: wajib di production setelah 2FA
  efn-prod dinyalakan kembali (butuh SMTP). Mekanisme cek field TOTP CE 19 **belum terverifikasi**.
- **Q-INS-A6** Sesi admin lebih pendek dari 2 jam? Default: tetap 2 jam (L-217); pencabutan darurat lewat kill switch
  insight-web.
- Q-SM48..Q-SM60: milik fit-gap WMS.

## 7. Kapan ditinjau ulang
- Fit-gap `G64_SMD_WMS.md` selesai (isi §3.1 dan §28.17.1).
- Klien meminta persona berbeda per PT (Q-INS-F1) atau token per domain. Saat itu base role admin dipertimbangkan ulang
  bersama format token baru.
- PT supermarket kedua masuk `SM_CODES`, atau jumlah warehouse SM > 150 (batas `wids` 200).
- 2FA efn-prod menyala (Q-INS-A5) atau admin diminta di production.
- Paling lambat **31 Mar 2027** (bersama ADR-041).
