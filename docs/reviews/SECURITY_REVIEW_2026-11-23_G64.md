# Security & Compliance Review — Gelombang G64 (WMS SMD, gudang Insight, Insight Admin)

- **Tanggal:** 23 Nov 2026
- **Reviewer:** efn-security-reviewer (read-only; kode tidak diubah)
- **Cakupan:** worktree `E:\Projects\efn-platform-wms`, branch `feat/smd-wms` vs `origin/main` 63c3905. Acuan: ADR-052
  (Proposed), docs/04 §28.17, CLAUDE.md, risk register docs/01 §4.3–4.4.
- **Metode:** baca kode + konfigurasi, verifikasi silang dua sisi (Odoo ↔ insight-web ↔ ClickHouse). **Tidak ada test
  yang dijalankan** (reviewer tanpa runtime). Semua klaim runtime di bawah = hasil baca kode.

## Ringkasan eksekutif

Tidak ada temuan Critical atau High. Kontrol inti Insight Admin sudah benar: token admin tidak bisa dipalsukan atau
diturunkan ke eit2, kill switch fail closed dan mencabut sesi seketika di insight-web, dan di production flag ini
digerbang izin Superadmin. RPC aplikasi scan WMS bersih: tanpa sudo, dibatasi company aktif, ada grup, ada allowlist
SEC-58, dan tidak ada XSS. Ada enam temuan Medium/Low. Yang terpenting: admin di `efn-prod` berjalan tanpa 2FA, dan
inventaris PDP belum diperbarui untuk data gudang per gelombang. **Merge boleh lanjut.** Admin di production tetap
terblokir sampai SEC-G64-01 dan SEC-G64-05 ditutup (sesuai syarat Q-INS-A2).

## Tabel temuan

| ID | Severity | Ringkas | File:baris | Risiko | Blocker |
|---|---|---|---|---|---|
| SEC-G64-01 | Medium | Admin Insight aktif di efn-prod tanpa 2FA; tidak ada gerbang 2FA di kode | `efn_insight/controllers/main.py:257`; `docs/runbooks/insight-admin.md:274-284` | R-S27, R-S10 | Production: ya. efn-prod: keputusan pemilik |
| SEC-G64-02 | Low | SoD hitung stok hanya berbasis grup: penghitung = penyetuju bisa; blind count bisa dilewati lewat baca quant CE | `efn_wms/models/stock_quant.py:62-84, 138, 164-175`; `efn_wms/security/efn_wms_security.xml:19` | R-F (fraud stok) | Tidak |
| SEC-G64-03 | Low | Kode log `/sso` = `admin_disabled`, sedangkan kontrak + runbook darurat mencari `bad_claims` | `insight-web/lib/token.ts:199`; `docs/runbooks/insight-admin.md:33, 238-239`; docs/04 §28.17.3 e | R-S27 (respons insiden) | Disarankan sebelum merge (dokumen) |
| SEC-G64-04 | Low | Batas pemegang admin (default 2) hanya ada di skrip runbook; jalur UI dan self-grant `group_erp_manager` tidak dibatasi | `docs/runbooks/insight-admin.md:128-166`; `efn_role/security/ir.model.access.csv` | R-S27, R-S10 | Tidak |
| SEC-G64-05 | Low | Lead time per wave bisa dijadikan metrik per picker (wave ↔ `user_id` 1:1 di Odoo); inventaris PDP belum memuat G64 | `insight-web/lib/queries-sm.ts:442-457`; `app/(sm)/warehouse/page.tsx:151`; `docs/compliance/` (tanpa entri G64) | R-L01 | Production admin/WMS mart: ya (syarat ADR) |
| SEC-G64-06 | Low | `efn_delivery_date`/`efn_cutoff_at` bisa ditulis Inventory User (lewat write atau context RPC) sehingga wave bisa dirilis cron lebih awal | `efn_wms/models/stock_move.py:21-43`; `stock_picking_batch.py:39-60` | R-T (integritas operasi) | Tidak |
| SEC-G64-07 | Info | Catatan kecil (lihat detail) | — | — | Tidak |

## Kontrol yang sudah benar (untuk manajemen)

**Insight Admin**
- **Pemalsuan/downgrade token tertutup.** `admin` hanya diterima di eit3. `parseRolesV2` / `validate_claims_v2` memakai
  `ROLES` lama (`claims.ts:115-126`, `insight_token.py:304`), dan v1 `parseRoles` hanya user/all_brands. Vektor N21 (H
  diberi prefix eit2) ditolak karena jumlah kunci dan domain roles. HMAC dihitung atas payload yang diterima.
- **T5'/T9 identik di dua sisi.** `insight_token.py:431-450` ↔ `claims.ts:228-244`. Relaksasi T5 hanya berlaku bila ada
  `admin`, dan T9 mewajibkan bentuk penuh (`ESB_CODES ⊆ codes`, `brs=[]`, `cats=[]`, persona penuh atau kosong).
  Non-admin tidak mendapat jalur baru. `cidsMatchRole` admin sama seperti all_brands.
- **Kill switch fail closed di dua sisi.** Kedua sisi mensyaratkan string persis `"true"` (`main.py:93-95`,
  `config.ts:88`), dan bawaan parameter `acceptAdmin` adalah `false` di `token.ts`, `session.ts`, `gate.ts`, dan
  `sso-handler.ts`. Semua jalur sesi lewat `authenticate()`: `proxy.ts:63-71` dan `lib/auth.ts:14` (route API ikut).
  Sesi `eis3` ber-admin ditolak seketika saat flag mati (`session.ts:183`), lalu cookie dihapus (`proxy.ts:76`).
- **Gerbang hanya di controller.** Hook `_efn_insight_sm_scope(admin=True)` privat (SEC-58) dan hanya dipanggil dari
  `main.py:219` setelah syarat `A` terpenuhi (flag + grup + v3). Sudo di hook hanya untuk membaca daftar company/warehouse
  SM (pola all_brands), tanpa data bisnis.
- **Grup admin minimal.** Grup hanya meng-imply `group_insight_user`. Grup ini masuk `SENSITIVE_GROUP_XMLIDS` (tidak ikut
  sinkron jabatan) dan `CRITICAL_GROUP_XMLIDS` (alert `EfnAuditCriticalAccessChange`). Audit pembukaan tanpa nama/login
  (`main.py:390-415`). Batas `wids ≤ 200` / payload ≤ 3000 → `scope_too_large`, tanpa pemotongan.
- **Deploy.** `INSIGHT_ADMIN_ENABLED` divalidasi boolean, masuk `EFN_RELEASE_CONFIG_VARS`, dan masuk
  `EFN_GATED_FEATURES` (`deploy-validate.sh:26, 81, 412`), sehingga production butuh `EFN_ALLOW_FEATURE_ON` dari
  Superadmin. Compose default `false` (`docker-compose.yml:1002, 1854`). Tidak ada secret baru.
- **Runbook** mencakup urutan deploy fail closed, aktor shell = superuser (wajib tiket), cache `has_group`, pencabutan,
  mematikan darurat, review bulanan, dan celah 2FA secara jujur.

**WMS scan RPC**
- Semua RPC `efn_scan_*` memanggil `check_group` lebih dulu dan masuk allowlist `efn_core/tests/test_rpc_surface.py:641-687`.
  Review dan apply hitung stok mensyaratkan `stock.group_stock_manager`.
- Tidak ada `sudo()` di jalur data bisnis. Satu-satunya sudo membaca `ir.config_parameter` (`scan_common.py:93`); sudo
  lain ada di cron rilis wave privat. Setiap pencarian difilter `company_id = env.company.id` di atas record rule CE.
  Id milik PT lain menghasilkan `not_found` / `unknown` netral, sehingga tidak ada enumerasi.
- Validasi input konsisten: `to_int` (int32 positif, tolak bool), `to_qty` (finite, ≤ 1e9), `to_text` (dipotong),
  batas `MAX_LINES=500` / barcode 128 / lot 64, allowlist `mode`/`kind`/`backorder`, dan deteksi konflik `write_date`.
- Pesan galat berkode `efn_wms:<kode>` tanpa traceback/SQL. Catatan operator di chatter berupa string biasa (Odoo
  meng-escape body non-Markup). Model baru `efn.wms.reason` punya `company_id`, rule multi-company, ACL baca untuk
  operator, dan tulis hanya untuk manager.
- **OWL `efn_wms_scan`:** tanpa `t-raw`/`markup`/`innerHTML`. Kamera hanya lewat `scanBarcode` CE atas klik user. Tidak
  ada data operasional di `localStorage` dan tidak ada secret. Menu terbatas grup operator, dan hak sebenarnya dicek server.

**ETL/ClickHouse**
- Grant `efn_etl` Odoo per kolom dan bersyarat `\if` (`odoo-readonly-grants.sql:619-680`). Tanpa kolom pelaku:
  `user_id`, `partner_id`, `origin`, `note`, `lot_name`, `create_uid`, dan `write_uid` tidak di-grant. SQL ETL
  berparameter, dan kode PT divalidasi `company_filter`.
- Dua view baru berkelas W dengan persona `dc,exec`. Jumlah policy dicek = 35 (fail closed, `insight-sm-policy.sh:56-57,
  115`). View DEFINER memakai grant per objek tanpa wildcard (`insight-sm-access.sql:85-91, 254-264`). `etl_writer`
  hanya mendapat `SELECT, INSERT` pada lima tabel.
- Query `/warehouse` memakai `${SCOPE}` + row policy dan gerbang `smRouteDenial` (dc/exec) di proxy + halaman.
- **Enkripsi:** G64 tidak menambah koneksi baru. ETL memakai koneksi Odoo/ClickHouse yang ada (TLS verify-full), dan
  insight-web memakai klien ClickHouse yang ada.
- **Secret di test:** `vectors_g64.json` memakai kunci sintetis `"ab"*32`, pola yang sama dengan vektor G42/G52.
  **Dapat diterima**: kunci runtime dibangkitkan acak (`scripts/secrets.list:76-77` `hex32`) dan disajikan dari
  `/run/secrets`. Saran pengaman tambahan ada di SEC-G64-07.

---

## Detail temuan

### SEC-G64-01 — Medium — Insight Admin di efn-prod tanpa 2FA; tidak ada gerbang 2FA di kode
**Lokasi:** `services/odoo/addons/efn_insight/controllers/main.py:257` (syarat `A` hanya flag + grup + v3);
`docs/runbooks/insight-admin.md:274-284` (2FA efn-prod mati; status per env §1 menetapkan efn-prod `true`).

**Skenario:** password satu akun pemegang admin bocor (phishing, dipakai ulang di tempat lain, atau terlihat orang
lain). Penyerang yang berada di jaringan WireGuard staf (atau orang dalam) login ke `erp.` lalu membuka
`/efn/insight/open`. Ia langsung mendapat seluruh margin/HPP/GMROI semua PT F&B + SMD tanpa faktor kedua. Tidak ada
alert khusus pembukaan admin (runbook §9), jadi deteksi bergantung pada review bulanan. Runbook menyebut kondisi ini
"diterima hanya untuk gladi lokal dengan data demo". **PLAUSIBLE:** efn-prod juga memuat data ESB nyata (mart ESB PB
aktif untuk forecast), jadi asumsi "data demo" mungkin tidak berlaku. Hal ini perlu dikonfirmasi pemilik proyek.

**Rekomendasi:**
1. Di kode, tambahkan syarat ke-4 pada `A`: user wajib punya TOTP aktif. Di CE 19 kandidat field-nya
   `res.users.totp_enabled` dari `auth_totp` (**belum terverifikasi**, docs/04 §28.17.6). Bila syarat ini tidak terpenuhi,
   kembali ke cakupan non-admin dan catat log `insight_admin_no_2fa uid=…`. Gerbang ini bisa diaktifkan lewat env
   `INSIGHT_ADMIN_REQUIRE_2FA` (production wajib `true`, divalidasi `deploy-validate.sh`).
2. Sampai SMTP/TOTP tersedia: pemilik proyek memutuskan secara tertulis apakah `INSIGHT_ADMIN_ENABLED=true` di efn-prod
   tetap dipertahankan, dengan data nyata di dalamnya. Alternatifnya, nyalakan TOTP per user secara manual untuk
   pemegang admin (TOTP via aplikasi authenticator tidak butuh SMTP; yang butuh SMTP hanya kebijakan undangan/email).
3. Tambahkan alert Loki ringan `roles=admin` di luar jam kerja atau dari uid baru (bukan per pembukaan).

**Risiko:** R-S27 (usulan), R-S10. **Blocker production:** ya (sudah menjadi syarat Q-INS-A5; flag digerbang
`EFN_ALLOW_FEATURE_ON`).

### SEC-G64-02 — Low — SoD hitung stok hanya berbasis grup; blind count bisa dilewati
**Lokasi:** `efn_wms/models/stock_quant.py:62-84` (blind count hanya menyembunyikan qty di respons RPC),
`:138` (`user_id` penghitung disimpan), `:164-175` (apply tanpa cek penghitung ≠ penyetuju);
`efn_wms/security/efn_wms_security.xml:19` (operator meng-imply `stock.group_stock_user`).

**Skenario:**
(a) User yang memegang `stock.group_stock_manager` sekaligus WMS Operator menghitung bin (`efn_scan_count_submit`)
lalu langsung menerapkan hitungannya sendiri (`efn_scan_count_apply`). Tidak ada orang kedua, sehingga selisih stok
(mis. pencurian) bisa "diputihkan".
(b) Operator biasa membaca qty sistem lewat RPC CE standar, mis.
`stock.quant.search_read([('location_id','=',X)], ['quantity'])` (hak `stock_user`). Ia lalu mengisi hitungan yang
sama persis dengan sistem, sehingga tujuan blind count (Q-SM57) gagal.
Dokumen desain menyebut "SoD", padahal implementasinya hanya pembatasan grup.

**Rekomendasi:** di `efn_scan_count_apply`, tolak bila `quants.filtered(lambda q: q.user_id == env.user)` (kode
`efn_wms:sod_self_apply`), atau wajibkan alasan + catat di chatter bila kebijakan mengizinkan. Dokumentasikan di README
bahwa blind count adalah kontrol UX, bukan batas keamanan, selama operator memegang `stock_user`. Alternatif yang lebih
kuat: satu SoD rule `efn_role` "WMS Operator ⟂ Stock Manager" dalam mode report_only.

**Risiko:** fraud stok (usulan R-F, belum ada ID di register). **Blocker:** tidak.

### SEC-G64-03 — Low — Kode log kill switch tidak cocok dengan kontrak dan runbook darurat
**Lokasi:** `services/insight-web/lib/token.ts:199` mengembalikan `code: 'admin_disabled'`, dan `sso-handler.ts:132`
me-log kode ini. Kontrak docs/04 §28.17.3 e dan vektor N23 menyebut `bad_claims`. Runbook
`docs/runbooks/insight-admin.md:33` dan `:238-239` menyuruh operator memverifikasi lewat
`$DC logs insight-web | grep bad_claims`.

**Skenario:** saat insiden (akun admin diduga diambil alih), operator mematikan flag lalu menjalankan grep
`bad_claims`. Hasilnya kosong, padahal penolakan terjadi dengan kode `admin_disabled`. Operator bisa salah menyimpulkan
bahwa kill switch belum berlaku dan mengambil langkah yang lebih merusak, atau sebaliknya melewatkan percobaan login
berulang. Respons HTTP tetap 401 generik, jadi tidak ada kebocoran.

**Rekomendasi:** pertahankan kode `admin_disabled` karena lebih informatif. Perbarui docs/04 §28.17.3 e, N23 di
`vectors_g64.json`, dan runbook §1 + §6 agar memakai `admin_disabled`. Tambahkan assertion kode log di
`tests/sso-handler-flow.test.ts`.

**Risiko:** R-S27 (respons insiden). **Blocker:** disarankan diperbaiki sebelum merge (perubahan dokumen saja).

### SEC-G64-04 — Low — Batas pemegang admin hanya di skrip runbook; self-grant tidak dibatasi
**Lokasi:** `docs/runbooks/insight-admin.md:128-166` (`MAX_HOLDERS = 2` hanya di skrip shell; §4 justru menyarankan UI
sebagai jalur utama, `:132-137`). ACL `efn.role` dan `res.users.group_ids` dikuasai `base.group_erp_manager`.

**Skenario:** admin hak akses (`group_erp_manager`) membuka Settings → Users → akunnya sendiri lalu memilih privilege
"Insight Admin — akses penuh". Batas 2 pemegang tidak berlaku, dan tidak ada orang kedua yang menyetujui. Alert critical
memang terbit, tetapi penutupannya "merujuk tiket" yang bisa dibuat oleh orang yang sama. Akibatnya orang dalam
mendapat seluruh data biaya lintas PT. Ini bukan eskalasi baru (erp_manager sudah bisa memberi diri sendiri
`all_brands`/persona), tetapi cakupannya sekarang lebih luas: semua PT SM tanpa `company_ids`.

**Rekomendasi:** tambahkan constraint server di `efn_insight` (`res.users` write/create dan `res.groups` write): tolak
bila pemegang aktif `group_insight_admin` melebihi parameter `efn_insight.admin_max_holders` (default 2; parameter
sistem hanya `group_system`). Tolak juga pemberian ke diri sendiri (`env.uid in users_added`) kecuali oleh
`base.group_system`. Pola ini sudah ada di efn_role untuk ADMIN_GROUP_XMLIDS (`efn_role_line.py:94`).

**Risiko:** R-S27, R-S10. **Blocker:** tidak (mitigasi deteksi sudah ada).

### SEC-G64-05 — Low — Metrik per wave bisa menjadi metrik per karyawan; inventaris PDP belum diperbarui
**Lokasi:** `services/insight-web/lib/queries-sm.ts:442-457` (`wave_id`, `deadline`, `done_n` per wave);
`app/(sm)/warehouse/page.tsx:151` (menampilkan `#wave_id`); `fact_sm_wms_picking` menyimpan `lead_time_min`/`on_time`
per wave. Wave CE dipegang satu picker (`stock.picking.batch.user_id`, diisi `efn_scan_pick_claim`,
`stock_picking_batch.py:190-202`). `docs/compliance/` tidak memuat entri G64/WMS (grep kosong).

**Skenario:** user persona dc yang juga punya akses Odoo Inventory mencocokkan `#wave_id` dari Insight dengan form
wave di Odoo yang menampilkan pemegangnya. Dengan begitu ia bisa menyusun ranking ketepatan waktu atau lead time per
picker, padahal L-297 menjanjikan "tanpa data per orang". Data mart sendiri tidak memuat identitas (bagus). Namun
menurut UU PDP, data yang bisa dikaitkan dengan orang tertentu lewat informasi tambahan tetap termasuk data pribadi,
dan pemantauan kinerja karyawan butuh dasar pemrosesan + pemberitahuan.

**Rekomendasi:**
1. Perbarui `docs/compliance/PDP_DATA_INVENTORY.md`: catat mart gudang (data pseudonim karyawan lewat wave), tujuan
   (operasional gudang), retensi (TTL 3 tahun di DDL), penerima (persona dc/exec/admin), dan dasar pemrosesan. Ini juga
   syarat produksi admin (runbook §1, Q-INS-A2).
2. Opsional: tampilkan wave di Insight sebagai agregat zona × hari saja, atau sembunyikan `wave_id` di tabel
   "Gelombang terbuka" bagi persona exec. Tambahkan juga catatan kebijakan "bukan alat penilaian individu" di halaman.

**Risiko:** R-L01. **Blocker:** syarat production (bukan merge).

### SEC-G64-06 — Low — Tanggal kirim/cut-off di `stock.move` bisa ditulis Inventory User
**Lokasi:** `efn_wms/models/stock_move.py:21-32` (`readonly=True` hanya berlaku di UI), `:34-43` (nilai diambil dari
context `efn_wms_delivery_date`/`efn_wms_cutoff_at` milik pemanggil); `stock_picking_batch.py:39-60` (cron sudo
merilis wave draft bila **ada** move dengan `efn_cutoff_at <= now`).

**Skenario:** user dengan `stock.group_stock_user` (termasuk setiap WMS Operator) memanggil
`stock.move.write([id], {'efn_cutoff_at': '2020-01-01 00:00:00'})` pada satu move di wave draft. Cara lain: membuat
move lewat RPC dengan `context={'efn_wms_cutoff_at': '2020-01-01 00:00:00', 'efn_wms_delivery_date': ...}`. Dalam
≤ 5 menit cron merilis wave sebelum cut-off sebenarnya. Order outlet yang masuk sesudahnya pindah ke wave baru, sehingga
pengiriman terpecah atau tertunda. Mengubah `efn_delivery_date` juga bisa mencampur wave lintas tanggal. Dampaknya hanya
integritas operasional (tanpa kebocoran data), dan pelakunya harus user internal.

**Rekomendasi:** hanya terima nilai context bila penanda server di `cr.cache` terpasang (pola efn_role
`cache_flag`, `role_policy.py:76-91`), dipasang di `efn_replenishment_proposal._efn_create_supply_document`. Tolak
`write` kedua field dari luar penanda itu, kecuali untuk `stock.group_stock_manager`. Tambahkan test negatif.

**Risiko:** R-T (integritas, usulan). **Blocker:** tidak.

### SEC-G64-07 — Info
- **Kunci vektor uji:** `"ab"*32` di `vectors_g64.json` dapat diterima. Saran (pola lintas gelombang, bukan khusus G64):
  `load_key` (Odoo) dan `config.ts` (insight-web) menolak kunci yang merupakan pengulangan satu pola 2 karakter, agar
  kunci uji yang tersalin ke secret production gagal start.
- **Komentar `stock_quant.py:8`** menyebut CE 19 `action_apply_inventory` tidak memeriksa grup manager. Menurut ingatan
  reviewer, CE `_apply_inventory` memeriksa `stock.group_stock_manager` (**PLAUSIBLE**, perlu verifikasi di source
  19.0). Bagaimanapun cek di RPC tetap benar. Perbaiki komentar bila keliru agar tidak menyesatkan review berikutnya.
- **`validate_blocked`** (`stock_picking.py:296`, `stock_picking_batch.py:449`) meneruskan ≤ 500 karakter pesan
  `UserError` CE ke klien. Pesan itu sudah terlihat oleh user yang sama di UI CE, jadi tidak ada kebocoran lintas PT.
  Biarkan.
- **`efn.wms.reason` global** (`company_id` kosong) bisa dibuat stock manager PT mana pun dan tampil di semua PT. Risiko
  rendah karena hanya label alasan. Pertimbangkan membatasi record global ke `base.group_system`.
- **Flag dua sisi tidak sinkron** (Odoo `true`, insight-web `false`): pemegang admin tidak bisa membuka Insight sama
  sekali karena tidak ada fallback ke cakupan non-admin. Ini fail closed dan sudah sesuai runbook §6, hanya catatan
  ketersediaan.
- `.github/workflows/deploy.yml` belum memetakan `vars.INSIGHT_ADMIN_ENABLED` (runbook §9), sehingga staging/production
  tetap `false`. Ini fail closed.

## Daftar blocker

| Gerbang | Blocker | Catatan |
|---|---|---|
| **Merge PR G64** | Tidak ada (Critical/High = 0) | Disarankan menutup SEC-G64-03 (dokumen) sebelum merge. Runtime test belum dijalankan reviewer, jadi CI wajib hijau (Odoo `efn`, Vitest insight-web, harness ClickHouse G47/G52 kasus positif admin). |
| **Deploy efn-prod (gladi)** | Keputusan tertulis pemilik proyek atas SEC-G64-01 (admin tanpa 2FA dengan data ESB nyata) | Alternatif: TOTP manual untuk pemegang admin sebelum flag dinyalakan. |
| **Production `INSIGHT_ADMIN_ENABLED=true`** | SEC-G64-01 (gerbang 2FA), SEC-G64-05 (inventaris PDP), Q-INS-A1/A2/A5 dijawab | Teknis sudah digerbang `EFN_GATED_FEATURES` + `EFN_ALLOW_FEATURE_ON`. |
| **Production `ETL_ENABLE_SM_WMS=true`** | SEC-G64-05 butir 1 (inventaris PDP) | Grant dan row policy sudah benar. |

## Belum terverifikasi
- Semua perilaku runtime (Odoo HttpCase, Vitest, harness ClickHouse 24.8), termasuk kecocokan byte vektor H/I/J/sig2/sig3
  di dua sisi (nilai sudah terisi di `vectors_g64.json`, tetapi tidak dihitung ulang reviewer).
- Nama field TOTP CE 19 untuk rekomendasi SEC-G64-01.
- Apakah efn-prod saat ini benar-benar memuat data ESB produksi (SEC-G64-01 PLAUSIBLE).
