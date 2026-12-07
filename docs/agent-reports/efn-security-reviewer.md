
## 21 Nov 2026 — review pra-merge `fix/insight-review`

Laporan lengkap: `docs/reviews/SECURITY_REVIEW_2026-11-21_insight-review.md`. Rekomendasi: boleh di-merge (tidak ada Critical/High
dari perubahan branch).
- **SEC-IR-01 (High, pre-existing):** kunci scope (`insight_scope_key`, `text2sql_scope_key`, sig2 SM) ditanam literal di `USING` row
  policy (`clickhouse-init.sh`, `access/insight-sm-policy.sh`); galat `Unknown setting SQL_efn_*` dan `system.query_log.exception`
  menampilkannya. insight-web/text2sql tidak meneruskan teks galat. Tindak lanjut: rotasi kunci efn-prod lokal; default `''` untuk
  setting `SQL_efn_*` (tanpa galat); struktural: komitmen hash per PT (revisi ADR-041). Belum dikerjakan.
- **SEC-IR-02 (Low):** fallback PT default brand di `v_esb_movement_daily` -> **diperbaiki lead** (fail-closed `ob.company_code`, test
  `test_movement_company_code_fail_closed`).
- **SEC-IR-03 (Info):** dampak company_code = PT asal dicatat di docs/04 §26.7a.
- **SEC-IR-04 (Info):** `dim_esb_menu` dari baris penjualan: whitelist 8 kolom, tanpa PII.

## 22 Nov 2026 — review pra-merge `feat/insight-loading-screen` (703e6e0)

Laporan lengkap: `docs/reviews/SECURITY_REVIEW_2026-11-22_insight-loading-screen.md`. **Verdict: boleh merge** (tanpa Critical/High/
Medium). Perubahan murni UI klien; tidak ada inline `<style>`/`<script>` baru (hanya atribut `style` dari angka internal, sesuai
`style-src-attr`), tidak ada data sesi/PII/secret/log baru, `isInternalNavClick` tidak bernavigasi (tidak ada open redirect).
- **SEC-LS-01 (Low, PLAUSIBLE):** `lib/loading-store.ts:51-61` — `useBusy` tanpa batas aman; transisi RSC yang menggantung mengunci
  halaman tanpa batas (pulih hanya dengan reload). Saran: batas `SAFETY_MS` juga untuk `pendingCount` atau tombol "Muat ulang" setelah ±60 dtk.
- **SEC-LS-02 (Low, laten):** `components/LoadingOverlay.tsx:139-151` — listener capture di `document` jalan sebelum React, jadi
  `defaultPrevented` tidak melihat `preventDefault` dari `onClick` React; juga redirect ke URL sama -> kunci 90 dtk. Saat ini tidak ada
  `<a>` yang memanggil `preventDefault`. Saran: cek `defaultPrevented` setelah dispatch (`setTimeout 0`).
- **SEC-LS-03 (Info):** tombol Keluar (`Shell.tsx:70-74`) tidak terjangkau saat memuat; durasi terbatas, tab bisa ditutup. Diterima.
- **SEC-LS-04 (Info):** perangkap fokus dialog modal memang diniatkan; fokus tidak dikembalikan ke pemicu (belum diverifikasi di browser).
- Belum terverifikasi: perilaku di browser (CSP violation report, `inert`, fokus); `git diff` tidak dijalankan (file dibaca dari tree branch).

## 22 Nov 2026 — review pra-merge G52 persona F&B + sidebar (`feat/insight-nav-dual-menu`)

Laporan lengkap: `docs/reviews/SECURITY_REVIEW_2026-11-22_g52-insight-fnb-persona.md`. **Verdict: boleh merge dengan syarat
SEC-G52-01 diperbaiki** (wajib sebelum flag diaktifkan). Tidak ada Critical/High. Pencabutan PT penuh untuk kepala toko berlaku
tanpa flag; `brs` ditandatangani (HMAC + sig3); kelas PT/BR benar; tidak ada jalur eit2/eis2 PT penuh untuk store-only dari Odoo baru.
- **SEC-G52-01 (Medium):** `docker-compose.yml` tidak meneruskan `INSIGHT_FNB_PERSONA_ENABLED` (Odoo + insight-web) dan
  `INSIGHT_ACCEPT_EIT2` (insight-web); default `EFN_INSIGHT_TOKEN_VERSION` compose = 2. Akibatnya `INSIGHT_ACCEPT_EIT2=false` tidak
  berefek (jalur eit2/eis2 terbuka selamanya) dan G52 tidak bisa diaktifkan.
- **SEC-G52-02 (Low):** exec+store+marketing / exec+store+category|dc → T5 gagal → `ValueError` tak tertangkap → HTTP 500 (fail closed).
  Saran: T5' `store ∈ P ⇒ exec ∈ P ∨ P = {store}` dua sisi + tangkap ValueError.
- **SEC-G52-03 (Low):** residu rollout: eis2 pra-G52 PT penuh ≤ 2 jam / selama jeda deploy 1→2. Saran: rotasi `insight_session_key`
  setelah upgrade Odoo, lalu `INSIGHT_ACCEPT_EIT2=false`.
- **SEC-G52-04 (Low):** penutupan rute sesi ber-cabang di proxy berupa denylist; saran allowlist.
- **SEC-G52-05 (Info):** unik global `(esb_brand, esb_branch_id)` → oracle/penyerobotan pemetaan antar PT Bacha; data tetap fail closed.
- **SEC-G52-06 (Info):** SEC-IR-01 masih terbuka; `SQL_efn_brs` menambah pemicu galat saat versi campuran.
- Belum terverifikasi: test/harness tidak dijalankan; override compose lokal efn-prod tidak diperiksa; upgrade DB demo nyata.

## 2026-11-23 — Review feat/odoo-completion (G54/G55/G56/G61/G62)
0 Critical / 0 High / 1 Medium / 5 Low / 2 Info. Medium SEC-G54-01 (action_run/default_get wizard di luar RPC_ALLOWLIST) dan Low SEC-G54-02, SEC-G61-02 sudah diperbaiki efn-lead di branch yang sama. Laporan: `docs/reviews/SECURITY_REVIEW_2026-11-23_odoo-completion.md`.

## 2026-11-23 — Review port accounting G57–G60
0 Critical / 2 High / 5 Medium / 5 Low / 5 Info. High SEC-G60-01 (persetujuan payment bisa ditulis lewat RPC) dan SEC-G58-01 (status batch bisa dipalsukan), serta Medium SEC-G57-01/02/03, SEC-G58-02, SEC-G60-02 diperbaiki engineer + test regresi, diverifikasi efn-lead di container. Laporan: `docs/reviews/SECURITY_REVIEW_2026-11-23_accounting-port.md`.

## 2026-11-24 — Review G65 histori pembelian + stok awal ESB (`feat/esb-migration-purchase-stock`)
0 Critical / 0 High / 0 Medium / 4 Low / 4 Info. **Verdict: boleh merge.** Laporan: `docs/reviews/SECURITY_REVIEW_2026-11-24_g65-esb-purchase-stock.md`.
- **SEC-G65-01 (Low, PLAUSIBLE):** `purchaseDate` recap tidak dicek = hari slice (`transform_g65.py:131-153`); bila filter tanggal ESB diabaikan → duplikat lintas hari, supplierinfo/histori salah. Saran: cek pola `check_branch`.
- **SEC-G65-02 (Low, PLAUSIBLE):** slice `stock_opening` 0 baris tetap `done` + checkpoint (`extract_g65.py:75-97`) → stok outlet hilang tanpa peringatan. Saran: error / `STOCK_BRANCH_EMPTY` di validator.
- **SEC-G65-03 (Low):** `LOCATION_SUSPECT` production hanya di validator; laporan bertanda tangan tidak mengikat `APP_ENV` (`validate.py:445-448`, `bundle.py:409`, `importer.py:262-280`). Saran: ikat `production` di laporan atau cek ulang di `prepass_stock`. Wajib sebelum cutover production.
- **SEC-G65-04 (Low, PDP):** inventaris PDP belum mencakup `supplier_name` G65 (ClickHouse, raw_doc, `efn.legacy.purchase.line`, supplierinfo).
- Info: fallback PT default `company_for` untuk brand multi-PT; `snapshot` di luar jendela backfill; cakupan `zero_missing`; whitelist stock-movement.
- Belum terverifikasi: test tidak dijalankan; `git diff` tidak dijalankan (file dibaca dari tree worktree); perilaku server ESB untuk filter tanggal/`branchCode`.

## 2026-11-24 — Addendum G65b (delta 4d14116..81bca63)
0 Critical / 0 High / 0 Medium / 1 Low / 3 Info. Verdict: boleh merge. Low SEC-G65b-01 (PLAUSIBLE): `--stock-empty-branch`
tanpa verifikasi + tidak tampil di banner pengecualian — **ditutup lead** (banner `stock_empty_branches=...`, deklarasi
untuk cabang ber-snapshot ditolak). Info: SEC-G65b-02 `zero_ok` menerima harga negatif — **ditutup lead**
(`COST_NEGATIVE`); invariant karantina yang sudah ada (bukan child_of lot_stock_id) hanya dicek saat dibuat; fakta
operasional PB (branch_id 39/40) di docs publik, bukan PII. Laporan: docs/reviews/SECURITY_REVIEW_2026-11-24_g65-esb-purchase-stock.md (Addendum G65b).
## 2026-11-24 — Review G66 production planning ESB (`feat/production-planning`, worktree efn-platform-prodplan)
0 Critical / 1 High / 2 Medium / 4 Low / 2 Info. Laporan: `docs/reviews/SECURITY_REVIEW_2026-11-24_prodplan.md` (SEC-225..233; cek
tabrakan nomor dengan review esb-aggregates yang belum di-commit di worktree lain). **Verdict: boleh merge selama tulis production
terkunci** (L-250 terbukti tidak bisa dilewati lewat env/konfigurasi/redirect).
- **SEC-225 (High, P1):** `outbox.py:109` rekonsiliasi hanya membaca halaman pertama daftar ESB (produksi tanpa filter marker) →
  `not_found_after_timeout` palsu → resend menggandakan dokumen produksi. Wajib ditutup sebelum PR pembuka kunci.
- **SEC-226 (Medium):** resend tidak menolak baris yang sudah punya `esb_doc_number`; `_confirm` toleran membuat baris turun ke
  `failed` → dokumen lama yatim, tidak terhapus saat cancel.
- **SEC-227 (Medium):** SoD hanya pembuat/pengaju; penyunting demand/hitung/usulan bisa menyetujui.
- Low: SEC-228 grup PP belum sensitif di `efn_role`; SEC-229 peran PP tidak per PT; SEC-230 cancel destruktif oleh satu planner + race
  cancel/claim; SEC-231 qty BOM ≤ 0 lolos ke payload. Info: SEC-232 kunci `details` tidak cocok; SEC-233 hardening.
- Belum terverifikasi: perilaku nyata ESB (page size, filter `additionalInfo`, qty negatif), `gen-pki.sh`, komponen UI PP; test tidak dijalankan.

## 2026-11-25 — Review G66b login per pengguna ESB (`feat/prodplan-esb-login`, worktree efn-platform-pplogin)
0 Critical / 0 High / 1 Medium / 5 Low / 2 Info. Laporan: `docs/reviews/SECURITY_REVIEW_2026-11-25_prodplan-esb-login.md`
(SEC-234..241). **Verdict: boleh merge ke staging** selama `PROD_WRITE_UNLOCKED=False` dan provisioning Odoo OFF di production.
Kontrol utama terverifikasi: password tidak masuk log/PG/metrik/cookie/URL, `refreshToken` dibuang, nonce di `bh`, sid 256 bit
(hanya hash yang disimpan), cookie `__Host-epp` terpisah dari sesi Odoo, `ppa2` tanpa sid hanya untuk login/meta, tidak ada
jalur token pengguna A dipakai untuk aksi B, shadow user Odoo tidak bisa login.
- **SEC-234 (Medium):** lockout 5/15 menit per username tanpa memandang sumber (`session.py:271-307,508-517`) → orang dalam
  bisa mengunci planner/kepala gudang tertentu terus-menerus. Saran: lockout per (username, IP) + batas global longgar + alert.
- Low: SEC-235 import PR tanpa batas cabang sesi (PLAUSIBLE); SEC-236 sesi yatim memegang token (timeout 15 vs 30+30 dtk,
  `/expired` GET, login ulang); SEC-237 aktor = username lowercase (PLAUSIBLE); SEC-238 provisioning percaya penuh pada API
  key; SEC-239 masking username pendek.
- Info: SEC-240 risiko residual credential relay (untuk DPO/manajemen); SEC-241 hardening (`HttpResponse` repr, cancel tanpa
  cek cabang, memori limiter).
- Belum diperiksa: `components/pp/*` penuh, sisa `store.py`, `check-encryption.sh`, `gen-secrets.sh`, test; perilaku ESB
  (scoping cabang PR, case-sensitivity username, lockout/IP ESB, cakupan `/auth/logout`); alur dua orang hanya statis.
## 22 Nov 2026 — review pra-merge `feat/esb-daily-aggregates` (a57c1a1)

Laporan lengkap: `docs/reviews/SECURITY_REVIEW_2026-11-22_esb-aggregates.md`. **Verdict: boleh merge ke dev** (tanpa Critical/High);
SEC-AG-01 dan SEC-AG-02 wajib ditutup sebelum dipakai di efn-prod/pilot. Multi-company aman: `insight_reader` tanpa hak `efn_dwh`, tiga
wrapper tetap view DEFINER bernama sama di bawah row policy `efn_insight_scope` + pagar fail-closed; `agg_esb_*` hanya di-grant ke
`esb_writer` dan `efn_insight_definer`.
- **SEC-AG-01 (Medium):** `access/esb-access.sql:13,20,64-69` — `CREATE TABLE` per tabel + `allow_ddl=1` tidak membatasi engine/SETTINGS
  (`table_engines_require_grant` default false): esb_writer bisa membuat agg dengan `storage_policy='default'` (plaintext at rest) atau
  engine non-MergeTree (Buffer/Distributed = PLAUSIBLE). Saran: `table_engines_require_grant=true` + `GRANT TABLE ENGINE ON MergeTree`,
  constraint `merge_tree_storage_policy`, pagar init engine/policy; alternatif tanpa CREATE: `REPLACE PARTITION` dari build permanen.
- **SEC-AG-02 (Medium):** `efn_esb/aggregates.py:30,187-190,264-272` — umur build = `metadata_modification_time` (waktu CREATE); refresh
  > 2 jam dihapus refresh kedua, proses pertama lanjut INSERT ke build baru -> agregat ganda/campur di-EXCHANGE dengan `status=ok`.
  Saran: verifikasi UUID build sebelum INSERT/EXCHANGE; deteksi query aktif di `system.processes`.
- **SEC-AG-03 (Low):** `aggregates.py:285-293` — 0 baris / penyusutan drastis tetap di-EXCHANGE. Saran: pagar penyusutan + `--allow-shrink`.
- **SEC-AG-04 (Info):** `CH_DATABASE`/`CH_RAW_DATABASE` disisipkan tanpa validasi identifier (pola lama). Saran: regex di config.
- **SEC-AG-05 (Info):** DROP pada agg = bisa mengosongkan Insight (setara dampak INSERT yang ada); runbook §6a belum memuat langkah pulih.
- Belum terverifikasi: perilaku grant engine/disk dinamis di ClickHouse 24.8.14; durasi refresh nyata multi-tahun. Tidak ada yang dijalankan.

## 25 Nov 2026 — G67 "Margin bahan" (`feat/insight-margin-bahan`)

Laporan: `docs/reviews/SECURITY_REVIEW_2026-11-25_margin-bahan.md`. **Verdict: boleh merge ke dev** (tanpa Critical/High).
- **SEC-MB-01 (Medium) — ditutup di PR:** brand multi-PT ditolak job (`multi_company`), tidak lagi dilabel PT mayoritas.
- **SEC-MB-02 (Low) — sebagian:** hasil harga/kelompok kosong ditolak sebelum tulis. Sisa: INSERT gagal di tengah tetap bisa
  menampilkan versi campur sampai refresh berikutnya.
- **SEC-MB-03 (Low) — ditutup:** wrapper harga tanpa `receipt_qty`/`value`/`price`/`price_4m`.
- **SEC-MB-04 (Low, pra-ada):** persona `exec` dipakai bersama SM/F&B; peran `fnb_exec`/Finance = revisi `eit` (R-S16), terbuka.
- **SEC-MB-05 (Info):** `ESB_MARGIN_BRANDS` tanpa `purchase_line` menghentikan `run` saat start (disengaja, terdokumentasi).
- **SEC-MB-06 (Info) — ditutup:** fakta analisis klien dan nama sub-kategori nyata dihapus dari docs/04 §31.

## 26 Nov 2026 — Cadangan pembayaran OMS (`feat/esb-payment-oms-fallback`, 9a78f4b, worktree efn-platform-payfb)

Lingkup: `infra/clickhouse/init/27-esb-payment-oms-fallback.sql`, `access/insight-access.sql:135-139,158-162,211-215`,
`access/insight-esb-policy.sh` (tidak berubah), `efn_esb/oms_transform.py` (whitelist), `tests/test_oms.py:893-896`,
`insight-web/lib/queries.ts:480-495`, `app/(app)/payments/page.tsx:40,69,161-165`, docs/04 §33.5a.
**Verdict: boleh merge** (tanpa blocker/major; 0 Critical / 0 High / 0 Medium / 2 Low / 3 Info).

Kontrol yang terverifikasi benar:
- `fact_esb_oms_bill_payment` (init/26:99-121) tidak punya kolom kartu/rekening/kode verifikasi/member; elemen
  `salesPayments[]` di-whitelist (`oms_transform.py:47-50,122`) + denylist substring SEC-OMS-02. View cadangan hanya
  memproyeksikan tipe, metode, jumlah, nominal per cabang-hari; `sales_num`, `line_no`, `bank_name` tidak keluar dari view.
- Grant tabel hanya ke `efn_insight_definer` (HOST NONE, tidak bisa login); `insight_reader` tetap `REVOKE ALL ON efn_dwh.*`;
  tidak ada wrapper `efn_insight` yang membaca tabel langsung (dijaga test_oms.py:894-896). Metabase/mig/text2sql/forecast
  tidak mendapat akses (tidak ada grant wildcard `efn_dwh.*`).
- Row policy tidak dilewati: kedua wrapper tetap nama yang sama dengan policy `efn_insight_scope` — `v_esb_payment_daily` kelas
  PT, `v_esb_store_payment_daily` kelas BR (insight-esb-policy.sh:30,51); predikat dievaluasi di keluaran wrapper sehingga
  baris `oms` disaring sama dengan baris `core`. `company_code` dan `branch_id` OMS memakai pemetaan yang sama dengan Core
  (`company_for(branch_id)`, `branch_ids[code]`; `oms_transform.py:457-462`); cabang tak dikenal -> `branch_id=0` dibuang wrapper
  toko dan `company_code=''` ditolak predikat.
- Persona Toko: `v_esb_store_payment_daily` tetap tanpa `mdr`/`net`/`source`; kelas BR membatasi ke `brand:branch_id` di `brs`.
- `oms_days` dihitung dalam query yang sama (row policy + filter PT/BR yang sama, parameter terikat); teks catatan UI statis,
  tanggal di-escape React.

Temuan:
- **SEC-PF-01 (Low):** `init/27:54-61` — tarif estimasi MDR dihitung per `(brand, payment_method)` lintas semua PT. Untuk brand
  multi-PT (tercatat di SEC-G65 Info / SEC-MB-01) eksekutif PT B melihat `mdr`/`net` baris OMS yang diturunkan dari Σmdr/Σamount
  Core milik PT A. Kebocoran informasi kecil (rasio campuran, tidak bisa dibalik ke nominal PT A), tetapi melanggar prinsip
  isolasi PT dan membuat estimasi PT B salah bila kontrak MDR per PT berbeda. Saran: `GROUP BY brand, company_code,
  payment_method` dan join juga pada `company_code`. Risiko: isolasi multi-company (R-S multi-company, docs/04 §28.15.7).
- **SEC-PF-02 (Low, PLAUSIBLE):** `init/27:43-51` — subquery `IN`/`NOT IN` (`extract_checkpoint FINAL`, `fact_esb_oms_bill FINAL`,
  seluruh `v_esb_payment_daily`) dan subquery tarif tidak dibatasi rentang tanggal; filter tanggal wrapper belum tentu
  di-push ke subquery tersebut. Setiap query /payments dan beranda Toko (`fstore_payment_mix`) berpotensi memindai seluruh
  histori OMS dengan `FINAL`. Dampak: ketersediaan (batas 30 dtk, 24 query bersamaan berbagi satu user Insight). Saran: ukur
  `EXPLAIN`/durasi di efn-prod; bila lambat, batasi subquery ke jendela hari tanpa Core atau materialisasi ke tabel agregat.
- **SEC-PF-03 (Info):** pagar test hanya memeriksa `insight-access.sql`; wrapper di `insight-sm-access.sql` (atau berkas access
  baru) yang membaca `fact_esb_oms_bill_payment` tidak tertangkap padahal definer kini punya hak. Saran: perluas assert ke semua
  `infra/clickhouse/access/*.sql`.
- **SEC-PF-04 (Info):** `docs/reviews/SECURITY_REVIEW_2026-11-25_g69-esb-oms.md:19,199` masih menyatakan tabel ini tidak di-grant
  ke pembaca mana pun; tambahkan addendum yang merujuk §33.5a.
- **SEC-PF-05 (Info, integritas):** `mdr`/`net` estimasi bercampur dengan nilai Core di tabel metode/cabang (dan ekspor CSV —
  belum diverifikasi) tanpa penanda per baris; hanya catatan halaman. Risiko keputusan finansial/rekonsiliasi MDR. Saran:
  kolom/penanda "estimasi" di tabel dan ekspor. Catatan kecil: jendela tarif memakai `today()` (TZ server), bukan WIB.

Belum terverifikasi: `git show 9a78f4b` tidak dijalankan (tanpa shell; file dibaca dari tree worktree); test/CI tidak dijalankan;
performa nyata view di ClickHouse 24.8; isi ekspor CSV /payments.

## 4 Des 2026 — G66 amandemen A2 persetujuan satu orang khusus ESB staging (`feat/prodplan-staging-self-approve`)

**Verdict: boleh merge.** 0 blocker / 0 major / 3 minor / 3 info. Pengecualian SoD tidak bisa menyentuh data atau proses
production: dijaga tiga lapis independen (start proses, filter env rencana, CHECK DB). Setiap persetujuan yang memakai
pengecualian tercatat di `audit_event` yang append-only, dalam transaksi yang sama. Migrasi 25 aman untuk DB production yang sudah ada.

**(1) Bisakah pengecualian berlaku untuk production? Tidak.**
- Proses: `config.py:116-119` `check_self_approve` dipanggil di `preflight()` (`:128`, jalan juga saat `PRODPLAN_ENABLED=false`)
  dan di `Settings.from_env()` (`:313-314`). Keduanya membaca env yang sama (`os.environ`) lewat `validate_base_url` yang sama,
  jadi tidak ada beda jalur. `esb_env` hanya diturunkan dari allowlist dua URL persis (`:28-31`, `:100-106`); tidak ada env
  terpisah untuk "env" yang bisa diakali. Flag hanya `"true"` persis (`_flag`). `__main__.py:86-101`: kedua cek -> exit 2.
- Rencana: `service.py:326` mensyaratkan flag **dan** `plan["esb_env"] == "staging"`. Lapis tambahan yang sudah ada:
  `_visible` (`service.py:343-349`) membalas 404 untuk rencana yang `esb_env`-nya beda dengan proses. Jadi proses staging tidak
  pernah memuat baris production, dan proses production tidak bisa menyalakan flag.
- `esb_env` baris ditulis dari settings proses, bukan input klien. Jadi proses production tidak bisa membuat baris berlabel staging.
- DB: `25-...sql:36-39` `plan_sod_check_v2` tetap menjaga baris `esb_env='production'` persis seperti CHECK di 23.
- `plan_transfer` sejak awal tidak punya CHECK SoD di DB (tidak berubah). Untuk keputusan transfer, pengecualian hanya dijaga
  di aplikasi (dua lapis di atas). Ini memadai.

**(2) Auditabilitas: ya, di DB.** `service.py:937,958` (transfer approve/reject) dan `:971,984` (plan_approved) menambahkan
`self_approved: true` hanya bila `check_sod` mengembalikan True (`workflow.py:235-238`). Ini juga mencakup kasus kontributor,
bukan hanya pembuat/pengaju. Audit ditulis dalam transaksi yang sama dengan UPDATE. `audit_event` append-only untuk role
aplikasi (`23-prodplan-g66.sql:215`, REVOKE UPDATE/DELETE/TRUNCATE); purge hanya lewat fungsi setelah 1825 hari. Kekurangannya
ada di tampilan (lihat SEC-PPS-03).

**(3) Keamanan migrasi pada DB production yang sudah ada: aman.**
- `\connect efn_prodplan` aman karena 23 selalu membuat DB lebih dulu (`\gexec`), dengan urutan yang sama di initdb dan di loop `deploy.sh:740-747`.
- Pencarian constraint lewat `pg_get_constraintdef(...) LIKE '%approved_by_sub <> created_by_sub%'` cocok dengan bentuk
  keluaran PG (`((approved_by_sub <> created_by_sub) AND ...)`). v2 dikecualikan lewat nama. DROP dan ADD terjadi dalam satu
  `BEGIN/COMMIT`, jadi tidak ada jendela tanpa constraint. Baris lama memenuhi CHECK lama, sehingga otomatis memenuhi v2 yang
  lebih longgar; validasi ADD tidak bisa gagal. Migrasi idempoten: pada jalan ulang, loop kosong dan `IF NOT EXISTS` melewati ADD.
- Bila pola LIKE tidak cocok (format tak terduga), CHECK lama tetap ada. Akibatnya persetujuan satu orang di staging ditolak DB,
  jadi tetap fail-closed dan tidak berbahaya. Rollback kode ke versi lama dengan v2 terpasang juga aman, karena app lama tetap
  menegakkan SoD. Kunci ACCESS EXCLUSIVE berlangsung singkat (tabel kecil).

**Temuan**
- **SEC-PPS-01 (minor, defense-in-depth):** `scripts/check-encryption.sh:1072-1073` (daftar flag default `false` untuk render
  prod-prodplan / prod-prodplan-odoo / prod-stack) dan `:896-899` (cek format boolean) tidak memuat `PRODPLAN_STAGING_SELF_APPROVE`.
  Compose sudah memberi default `false` (`docker-compose.prodplan.yml:69`) dan runtime menolak URL production. Namun gerbang CI
  tidak akan menangkap regresi seperti default compose diubah ke `true` atau nilai non-boolean. Saran: tambahkan
  `prodplan:PRODPLAN_STAGING_SELF_APPROVE` ke loop default-false. Opsional, meniru pola `:839-845`: tolak render `prod*` dengan
  base URL staging + flag `true`, kecuali stack uji `efn-pps` memakai label non-prod.
- **SEC-PPS-02 (minor, observabilitas):** `__main__.py:115-116` mengekspor `WRITE_ENABLED` dan `INFO(esb_env, mfg_mode)`, tetapi
  tidak ada metrik maupun `log_event` saat start yang menyatakan pengecualian SoD aktif. Dengan begitu operator dan Grafana tidak
  bisa mendeteksi flag yang tertinggal menyala. Saran: `metrics.SELF_APPROVE.set(...)` atau label di `INFO`, plus log
  `prodplan_staging_self_approve_enabled` (WARNING) saat start.
- **SEC-PPS-03 (minor, akurasi klaim audit):** `components/pp/EnvBanner.tsx:30-31` ("setiap persetujuan seperti ini tercatat di
  Riwayat") dan ringkasan manajemen ADR-051 `:368-370` melebihkan kenyataan. `HistoryPanel` (`components/pp/PlanFlow.tsx:561-568`)
  hanya menampilkan nama pembuat/pengaju/penyetuju. Penanda `self_approved` dan keputusan transfer tidak tampil; detailnya hanya
  ada di `prodplan.audit_event` (perlu akses DB). Saran: tampilkan lencana "disetujui sendiri (uji staging)" dari audit, atau ubah
  teks menjadi "tercatat di log audit server".
- **SEC-PPS-04 (info):** sejak migrasi 25, baris staging di DB mana pun, termasuk stack yang flag-nya OFF, hanya dijaga SoD
  aplikasi, tidak lagi oleh CHECK. Ini dapat diterima karena production tetap dijaga DB, dan efn-prod (ESB production EBP) tidak
  bisa menyalakan flag. Perlu dicatat agar tidak ada yang mengandalkan CHECK DB untuk baris staging.
- **SEC-PPS-05 (info):** syarat buka kunci §30.17.12 ("uji dua akun") harus dijalankan dengan flag **OFF**. Bila flag ON, SoD tidak
  pernah menolak, sehingga uji itu tidak membuktikan apa-apa. Saran: tambahkan satu kalimat eksplisit di runbook prodplan §13
  dan di checklist PR pembuka kunci L-250.
- **SEC-PPS-06 (info):** `/v1/meta` hanya mengekspos `staging_self_approve` untuk sesi (`service.py:400-424`), bukan untuk
  pemanggil anonim. Ini benar. `sodSubject()` (`lib/prodplan-format.ts:202-209`) hanya meniadakan petunjuk di UI; keputusan tetap
  di server.

**Kontrol yang sudah benar:** flag fail-closed (`true` persis, default `false` di compose); cek di preflight dan di from_env;
tidak ada konstanta kode yang membuka pengecualian untuk production; `PROD_WRITE_UNLOCKED=False` tidak tersentuh; filter env di
`_visible`; audit append-only dalam transaksi yang sama; CHECK DB production tidak berubah; tidak ada secret, PII, atau log baru.

**Belum terverifikasi:** `git diff` tidak dijalankan (reviewer tanpa shell; file dibaca dari tree worktree). Runbook §13, path
filter CI, dan `prodplan-types.ts` hanya dicek sekilas. Test tidak dijalankan ulang oleh reviewer (mengandalkan laporan lead:
pytest 436 lulus termasuk integrasi PG 16 migrasi 23-25). Kecocokan pola LIKE dengan `pg_get_constraintdef` diverifikasi secara
penalaran, dan dikonfirmasi tidak langsung oleh test integrasi tersebut.
