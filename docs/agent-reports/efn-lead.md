# Laporan efn-lead

Laporan kerja Lead Agent (konvensi CLAUDE.md "Tim agent"). Bagian "Status sesi" diperbarui oleh `/handoff` dan dibaca oleh `/lanjut`.

## Status sesi

**25 Nov 2026 malam — G66 + G69 dinyalakan di efn-prod (permintaan pemilik proyek; tanpa perubahan kode repo):**
- Keputusan pemilik proyek: G69 aktif walau beban ganda dengan backfill malam; G66 ke **ESB production** (company `EBP`, baca +
  rencana, tulis tetap terkunci L-250) = **risiko credential relay SEC-240 diterima**; intermediate CA efn-prod diterbitkan ulang
  (root lokal tetap, trust lama dipertahankan via `EFN_PKI_EXTRA_TRUST`); provisioning identitas ESB → Odoo ON.
- G69: `ESB_ENABLED`, `ESB_OMS_ENABLED`, `ESB_OMS_ALLOW_PRODUCTION` = true di `prod-local.overrides`; `ESB_ENTITIES` + `purchase_line`
  (wajib untuk `ESB_MARGIN_BRANDS`) + entitas harian G68. Probe OMS PB lolos; `esb-extract` healthy.
- G66: DB/role `efn_prodplan`, prodplan + sidecar, insight-web + odoo-rpc-gateway di-recreate; `/healthz` `/readyz` 200, mTLS negatif
  ditolak, `test-gateway.sh` TOTAL_FAIL=0. Belum diuji: login ESB sungguhan + provisioning.
- **Tindak lanjut:** (1) bug `efn_esb_identity` — data user teknis memakai `base.main_company`, gagal install bila company itu diarsipkan
  (kondisi efn-prod/production); di efn-prod diakali manual → perlu PR. (2) Backfill G68 tidak pernah menarik data (container
  `ESB_ENABLED=false`, username kosong, kini mati) → jalankan ulang dengan aturan L-111. (3) API key `efn_esb_provisioner` habis ±25 Des.
  (4) Go-live: hapus `ESB_OMS_ALLOW_PRODUCTION` dan tinjau ulang G66 ke ESB production.

**Folder kerja (21 Nov 2026):** hanya `E:\Projects\efn-platform` (semua development, satu branch) dan `E:\Projects\efn-platform-smd`
(rumah env `efn-prod` sesuai runbook multi-env-local §2: secret, CA, `.env`, override lokal; 28 container bind-mount dari sini; checkout
detached ke commit yang diuji, jangan dikembangkan, jangan dihapus). Worktree fitur lain dihapus (branch tetap ada). `main` lokal bisa
tertinggal: selalu branch dari `origin/main`.

**Selesai sesi ini (21 Nov 2026) — branch `fix/insight-review` (review pemilik proyek atas Insight, 11 poin):**
- `19c1fac` "Kembali ke Odoo" ke web client `/odoo` (sebelumnya memutar balik ke Insight).
- `0fcbd0d` view `efn_insight.v_esb_movement_daily` (rekonsiliasi kiriman semua kelompok barang, asal/tujuan) + `v_esb_coverage` (cakupan
  hari per entitas), row policy `efn_insight_scope`. Diterapkan ke efn-prod (`clickhouse-init` exit 0); sanity: FIN dari CK di movement =
  `ck_out` flow (25.105); user efn_insight tanpa scope ditolak.
- `50c83d4` insight-web: nav 3 grup lipat (Ringkasan / F&B / Supermarket, Forecast tanpa "segera"), filter langsung diterapkan + tanggal
  terbawa ke semua halaman, toolbar baru, cabang non-penjualan (HEAD OFFICE, gudang, damage) keluar dari filter/peringkat, kartu kiriman
  per asal, kolom Keterangan "kirim > produksi", banner cakupan + delta n/a, cari/saring tabel + kolom kategori, Keterangan status,
  legend chip, glosarium. Verifikasi: vitest 697 lulus, typecheck, lint (1 warning lama), build; 41 query katalog dijalankan ke
  ClickHouse efn-prod tanpa galat; render server-side 18 halaman dengan sesi uji eis2 (exec PB+SMD): `pt=PB` tidak memuat data SMD.
- `f96e501` esb-extract: slice sales mengisi `dim_esb_menu` dari baris penjualan (`/menu/browse` tidak memuat 664/740 kode terjual).
  Backfill dari `raw_doc` di efn-prod: +1.004 kode, kategori kosong 94% -> 0%. pytest + ruff 0.16.10 lulus.

**Temuan data (bukan bug tampilan):**
- Extractor ESB terjadwal tidak berjalan di efn-prod (overlay `docker-compose.esb.yml` tidak dipakai; env tanpa kredensial ESB; §1a
  runbook esb-extract butuh DPO/Legal untuk APP_ENV=production). Data masuk lewat pipeline DR sesi `efn-platform-d4`
  (`clickhouse-dr` -> `copy2prod.sh`). Per 21 Nov malam: sales 17–20 Nov selesai di dr; non-sales 1 tahun (production, delivery, transfer,
  payment, fin_sold 2025-11-17..2026-11-16) berjalan, top-up efn-prod ±04:00–06:00 WIB 22 Nov. Payment 17–18 Nov galat di ESB.
- Alur barang PB: CK mengirim FIN + WIP; bahan baku/kemasan/supplies dari gudang WHProd/Warehouse Palem (juga ke CK); KACS
  mendistribusikan bahan baku. FIN000028 diproduksi di CKWH Alam Sutera tetapi dikirim dari Central Kitchen.

**Sedang dikerjakan:** review keamanan `efn-security-reviewer` atas branch; lalu push + satu PR (user merge manual).

**22 Nov pagi — "Data tidak dapat dimuat":** log insight-web 07:58–08:00 WIB = ClickHouse code 159 (timeout 30 dtk profil
`insight_readonly`) + code 241 (memori > 2 GB per query) + antrean semaphore habis, terutama `exec_*`, `flow_*`, `list_categories`.
Penyebab: setelah top-up 1 tahun, view `v_esb_sales_branch_daily` / `v_esb_sales_daily` / `v_esb_flow_daily` menghitung `FINAL` +
filter checkpoint + `uniqExact` + JOIN atas seluruh fakta setiap query; Docker Desktop juga sempat tidak responsif (tekanan memori).
Mitigasi UI: layar memuat yang memblokir (README insight-web, belum di-commit, sudah ter-deploy di efn-prod). Perbaikan akar
(belum): tabel agregat harian (mis. `agg_esb_sales_branch_daily`, `agg_esb_flow_daily`) diisi saat ekstraksi/copy, view membaca agregat.

**Langkah berikutnya:**
1. ~~Top-up efn-prod dari sesi d4~~ **selesai 22 Nov 04:50 WIB**: `v_esb_coverage` PB 2025-11-17..2026-11-20 = 369 hari untuk
   sales/production/delivery/fin_sold, transfer 368 (1 Agt 2026 galat ESB), payment 350 (19 tanggal ditolak ESB permanen).
   Isi ulang `dim_esb_menu` dari `raw_doc`: +16 kode (2.317 -> 2.333); kategori kosong 0,1% baris / 0% net (1 tahun).
   Berikutnya dari d4: sales 2025-02-01..2025-11-16 lalu top-up kedua -> jalankan ulang SQL yang sama.
2. Uji browser oleh user (toolbar, popover tanggal, sidebar ciut, legend, popover istilah) — belum diuji di browser nyata.
3. ~~Rotasi `insight_scope_key` env efn-prod~~ **selesai 21 Nov 20:23 WIB** (fingerprint lama 8b1061dae150 -> baru 3d6e8c3f6b01;
   43/43 row policy `efn_insight_scope` memuat kunci baru; halaman memuat data; edge 9443 = 200). Kunci lama tidak berlaku lagi,
   jadi baris `query_log` lama tidak perlu dihapus. Perbaikan struktural SEC-IR-01 (komitmen hash, revisi ADR-041) belum.
4. Usulan infra: 14 sidecar TLS `network_mode: "service:<x>"` hanya `depends_on: [x]` -> recreate service utama membuat sidecar
   menempel ke netns container lama (gejala: Insight 502 Bad Gateway 21 Nov). Tambah `depends_on: {x: {condition: service_started,
   restart: true}}` atau selalu recreate sidecar bersama service utama.

**Blocker / pertanyaan untuk user:**
1. Menyalakan extractor ESB harian langsung di efn-prod butuh kredensial ESB di env itu + pemenuhan §1a (DPO, user API read-only, Legal).
2. (lama) Command global `~/.claude/commands/{handoff,lanjut,security-check}.md` menimpa versi project EFN.

**Gotcha:**
- Recreate `insight-web` (atau service lain ber-sidecar TLS) WAJIB diikuti `up -d --no-deps --force-recreate insight-web-tls`,
  kalau tidak edge mengembalikan 502 (sidecar memakai netns container lama).
- Container insight-web rootfs read-only: skrip uji lewat stdin (`node --input-type=module -`).
- `openssl rand -hex` di Git Bash Windows menulis CRLF: normalisasi (`tr -dc 0-9a-f`) sebelum menjadi file secret.
- ClickHouse: `FINAL` + `ARRAY JOIN` pada `raw_doc` gagal; alias agregat tidak boleh sama dengan kolom dalam yang dipakai di WHERE.
- Sesi uji eis2 butuh peran dasar `user` + persona, `wids` memuat 0 hanya untuk persona tingkat PT (lib/claims.ts scopeConsistent).
- gitleaks CI memindai semua branch; squash merge memunculkan fingerprint baru → inline `gitleaks:allow` untuk fixture.

**Kandidat keputusan:** struktur nav 3 grup + filter auto-apply (keputusan user 21 Nov, dicatat di `docs/design/insight-web.md`);
company_code `v_esb_movement_daily` = PT cabang asal (alternatif dua baris asal/tujuan masih terbuka, docs/04 §26.7).

### Riwayat
- 21 Nov 2026 — konsolidasi worktree; review Insight 11 poin (`fix/insight-review`).
- 20–21 Nov 2026 — adopsi Claude Standard Kit (#120), gitleaks main hijau (#129).
- 22 Nov 2026 — reset DB Odoo efn-prod tanpa demo Odoo; backfill SMD (demo + seed) dan PB (master be9f644e, histori
  b9d817dc + 90a82b7c dari sesi paralel, cutover 2026-11-17) dari data ClickHouse yang sudah ada, tanpa menarik API ESB.
  Brand lain tidak di-backfill (belum ada data tarikan). Runbook: `docs/runbooks/efn-prod-odoo-reset.md`. Backup pra-reset
  di `E:\Projects\efn-prod-backups\2026-11-22\`. Terbuka: filestore lama belum dihapus, writeback `map_esb_odoo` ke CH
  efn-prod belum, password persona SMD belum di-set, API key forecast kedaluwarsa ±27 Des 2026, kode menu PB yang tidak
  ada di master (pemblokir kunci reconcile).

## V-01 log kunjungan visitor anonim (23 Nov 2026)

- Keputusan pemilik proyek: kunjungan web+app dicatat tanpa banner (anonim), tampil di Insight; demo SMD + PB; kanal online
  PB diaktifkan di efn-prod lokal; Insight diisi data kunjungan DEMO. Amandemen ADR-047 §6b, docs/04 v21.4 (L-286..L-291).
- Branch `feat/visitor-log` (worktree `efn-platform-visitor`) + efn-mobile `feat/visitor-tracking` (apps/superapp). Belum
  di-push/PR.
- Verifikasi: jest BFF 1153 (fixture lintas service hijau dgn repo lengkap), vitest web 630, vitest insight 911, pytest ETL
  hijau + ruff, jest mobile 153 + tsc; DDL ClickHouse 24.8 idempoten (2x) + SQL agregat diuji di container sekali pakai.
- Review: QA (3 perbaikan kecil), security (0 High, SEC-V01-01 Medium diperbaiki: ID anonim `efn_vid` terpisah + server
  hanya mengakui consent versi teks aktif; SEC-V01-05 filter segmen dihapus). Sisa Low: SEC-V01-03 rotasi ID harian,
  -04 k-anon bisa dipalsukan, -06 pemberitahuan app/label store, -07 IPv6 /64.
- efn-prod: smd = merge lokal `b4a3a7c` (a03d89f + V-01). Migrasi PG 20, clickhouse-init, image `:e2e` baru (rollback
  `:pre-v01`), flag di `prod-local.overrides` (backup `.bak-20261123`): ONLINE_CHANNELS=SMD,PB, BEHAVIOR_TRACKING_ENABLED,
  BEHAVIOR_ANON_VISIT_ENABLED, ETL_ENABLE_BEHAVIOR, ETL_BEHAVIOR_AGG_INTERVAL_SECONDS=900. Kanal PB Odoo id 6 (298 menu = semua menu POS terjual sejak 1 Agu 2026,
  harga median ESB di pricelist demo, `stock_check=none`), user `efn_online_pb` + key 30 hari (rotasi manual ±23 Des).
- Data demo: `scripts/dev/seed_demo_visitors.py` (14 hari, `subject_key` `demo:`, consented=0). WAJIB cleanup 3 langkah
  (docstring skrip) sebelum gladi data nyata. Rekening transfer PB = PLACEHOLDER.
- Belum: APK app belum dibangun ulang; UI `/visitors` belum dilihat dengan login; segment-worker tidak dinyalakan (tidak
  ada data consented); DPO/Legal Q-SM48.
### G65 — migrasi ESB → Odoo PB: pembelian, harga beli supplier, HPP cutover, stok awal (24 Nov 2026)
- Keputusan user 24 Nov: semua yang mungkin termasuk histori pembelian; PB saja; gladi efn-prod; cutover uji
  2026-12-01; saldo awal = stok awal saja (TB & AR/AP tetap NOT_BUILT, Q-ESB21).
- Probe GET prod PB: pricelist & cogs-history kosong, inventory-valuation 401; sumber stok/HPP = baris `Beginning`
  `/report/stock-movement` (limit 100, filter branchCode); pembelian = purchase-recapitulation (limit 1000) + header PO
  (join purchaseNum); `currencyID` 1 = IDR → disimpan `currencySign`.
- Alur: fit-gap G65 (functional) + ADR-042 §0b & docs/04 §27.13 (architect) → W-A esb-extract, W-B scripts/migration,
  W-C Odoo (paralel) → QA (2 bug P2 satuan harga diperbaiki) + security (0 C/H/M, 4 Low ditutup) → putaran perbaikan.
- Verifikasi lead: ruff check/format 3 paket, pytest esb-extract & scripts/migration hijau, DDL ClickHouse 24.8 2×
  tanpa error, 39/39 test Odoo efn_legacy_history, check-odoo-deps 0 terlarang. check-encryption.sh belum (butuh
  docker compose di skrip; CI). Commit a2212b2, 6e37d19, 4d14116 di `feat/esb-migration-purchase-stock` (worktree
  efn-platform-esbmig), belum push/PR.
- Berikutnya (butuh OK user): deploy ke efn-prod (merge lokal smd, image esb-extract & Odoo, DDL 23-g65, -u
  efn_legacy_history), backfill purchase_line 24 bln (jendela 22:00–05:00 WIB), snapshot stock_opening tanggal hari
  ini untuk dry-run; impor nyata stok + geser cutover 17 Nov → 1 Des pada 1–2 Des.
- Terbuka: Q-ESB25..29, Q-G65-1..7, SEC-G65-04 (DPO), ADR-042 §0b Proposed.

#### G65 gladi efn-prod (24 Nov 2026, lanjutan)
- Keputusan user: tarik data ESB di luar jendela malam (izin beban Q-ESB7 untuk gladi ini); cutover gladi digeser
  17 Nov → 1 Des (override eksplisit `--allow-cutover-shift`, 5ac0ddc); cabang PB 39/40 (Makassar) tanpa kartu stok
  ESB → `--stock-empty-branch` (81aa4dc).
- Termuat nyata di efn-prod: 723 hari purchase_line, 884 `product.supplierinfo`, 11 HPP, histori pembelian 24 bulan
  (70.128 baris; reconcile 5e 1.695 irisan ok, 0 pemblokir). Perbaikan dari gladi: kode produk opsional di arsip
  (222 baris PO aset tetap/seragam tanpa kode, 4d27700).
- Latihan stok 17 Nov (dry-run) ditolak validator karena data: 5 gudang damage tanpa location_map (Q-ESB25), 534 baris
  satuan stok ESB ≠ UoM produk Odoo (EA 229, BOX 188, PACK 57, GR 55; butuh konversi per produk), 709 item cost
  `stock_opening` dengan uom kosong (perlu dicek), 1.235 saldo negatif (default tidak dimigrasi, Q-ESB27).
- Temuan lama (G43): `dim_esb_product.uom` kosong untuk semua produk PB → ekspor master penuh gagal PRODUCT_UOM;
  G65 diekspor per langkah (supplierinfo, cost, legacy_purchase_line) karena master PB sudah ada sejak 22 Nov.
## G66 — Production planning di atas ESB (24 Nov 2026, branch `feat/production-planning`)

**Lingkup:** ADR-051 (Proposed) + docs/04 §30; service baru `services/prodplan` (baca ESB, rencana di PostgreSQL, tulis
transfer/produksi ke ESB lewat allowlist + outbox); modul Produksi di insight-web; grup `pp_planner`/`pp_warehouse` di
`efn_insight`; overlay `docker-compose.prodplan.yml`; runbook `docs/runbooks/prodplan.md`; UAT `docs/qa/G66_UAT.md`.

**Terverifikasi (dijalankan lead):** ruff + pytest prodplan (lulus, 3 integrasi PG di-skip); insight-web lint/typecheck/
1.052 test/build/audit; Odoo `efn_role`+`efn_insight` 139 test; `check-encryption.sh` OK; stack terisolasi `efn-pp`
(postgres + prodplan + sidecar + insight-web) boot; E2E nyata ke ESB staging: PR → permintaan, ledakan BOM, kemasan utuh
+ usulan batch, usulan transfer antar lokasi/cabang, SoD, posting transfer & produksi (dokumen muncul di ESB), cancel
(dokumen terhapus), segarkan stok saat approved, pemulihan baris tersangkut; token `ppa1` TS↔Python; semua halaman
`/produksi` dirender nyata.

**Belum terverifikasi:** UI di browser sungguhan (klik, polling, a11y); login lewat Odoo SSO untuk peran PP; BOM
multi-level pada data nyata; mode costing `standard`; fase produksi setelah simple-transfer di-authorize manusia di ESB;
kirim ulang dokumen yang ditolak ESB (hanya unit test); ESB production (hanya GET); CI GitHub.

**Pelajaran:** ESB memakai ulang nomor dokumen yang dihapus; dokumen produksi via API langsung Authorized; authorize
simple-transfer via API tidak mengubah status; volume postgres baru di stack terisolasi perlu `chown 999:999`;
`check-encryption.sh` butuh `jq` (jalankan di container `docker:27-cli` + `gen-secrets.sh` + `.env` dari contoh).

**Menunggu pemilik proyek:** Q-PP1 (akun API non-admin), Q-PP2 (terima produksi tanpa tahap draft di ESB), Q-PP3 (mode
costing production), Q-PP6 (lokasi sumber transfer), Q-PP13, Q-PP14. Tulis ke ESB production terkunci di kode.

## G66b — Login per pengguna ESB untuk modul Produksi (25 Nov 2026, branch `feat/prodplan-esb-login`)

**Keputusan pemilik proyek 25 Nov:** Q-PP2 diterima; Q-PP1 diganti login per pengguna ke ESB (hanya ada akun admin);
login ESB diduplikasi ke Odoo; POST dari akun admin ke ESB production ditahan; Q-PP6 = izin cabang pengguna di ESB;
SSO sungguhan dan login Odoo lewat ESB ditunda. ADR-051 A1 (§8) + docs/04 §30.17 (termasuk .17 dan .18).

**Lingkup:** prodplan (sesi ESB di memori, `ppa2`, peran dari `/user/access`, cabang dari `/branch/list/user`, outbox
memakai token pemicu, `needs_login`, tanpa akun service), insight-web (`/produksi/masuk`, cookie `__Host-epp`),
modul Odoo baru `efn_esb_identity` (shadow user arsip), overlay `docker-compose.prodplan-odoo.yml`, migrasi `24-*`.

**Terverifikasi (dijalankan lead):** ruff + pytest prodplan; insight-web lint/typecheck/1.159 test/build; Odoo
`efn_core,efn_role,efn_insight,efn_esb_identity` 285 test 0 gagal; `check-encryption.sh` OK; migrasi `24-*` di
PostgreSQL nyata (volume baru); E2E nyata ke ESB staging lewat stack terisolasi `efn-pp`: login, peran, 20 cabang,
cabang asing ditolak, rencana, hitung, submit, `sod_violation`, logout, alur web lengkap, lockout per sumber; log
tanpa password/token/username.

**Belum terverifikasi:** approve/posting dua akun + `needs_login`/`resume-posting` (butuh akun staging kedua, Q-PP17);
provisioning ke Odoo nyata lewat gateway; isolasi cookie terhadap halaman Insight lain (unit test saja); browser
sungguhan; migrasi `24-*` di atas data lama; ESB production.

**Pelajaran:** ESB mengirim `flagActive` sebagai int 1 (bukan boolean) — semua login ditolak sampai diperbaiki, hanya
tertangkap oleh uji staging; `SessionStore` ber-`__len__` membuat `x or default` salah di test; Git Bash mengubah
`--addons-path=/mnt/...` (pakai `MSYS_NO_PATHCONV=1`) sehingga test Odoo "0 tests" palsu; sidecar ghostunnel harus
di-restart setelah prodplan di-restart.

**Menunggu pemilik proyek:** akun ESB staging kedua (Q-PP17); penerimaan risiko credential relay (SEC-240) sebelum
login ke ESB production; Q-PP3, Q-PP13..16, Q-ESBU1..6.

## G69 — ESB OMS: penjualan level struk untuk Insight (25 Nov 2026, branch `feat/esb-oms-sales`)

**Permintaan pemilik proyek:** manfaatkan API ESB OMS (akses akun PB baru dibuka) untuk dashboard, fokus PB: penjualan per
jam/kanal dan produksi vs penjualan; OMS lebih baru daripada laporan Core.

**Probe produksi baca-saja (25 Nov):** Basic auth dengan kredensial brand Core diterima di `https://esbcore.co.id/external/general/*`;
wajib `User-Agent` eksplisit (Cloudflare 1010); `sales-head` 20 struk/halaman dan halaman sesudah terakhir mengulang halaman
terakhir; rekonsiliasi satu cabang-hari vs `sales-branch-summary` selisih 0. Endpoint static token (`core-api.esb.co.id`:
material usage, member) 401 → Q-OMS1, di luar G69. Angka/nama cabang tidak ditulis di repo.

**Keputusan:**
- ADR-040 §6c (Proposed): `esb-extract` boleh POST-baca ke OMS lewat allowlist persis 5 path; klien Core tetap GET-only;
  `ESB_OMS_ENABLED=false` default dan hanya berlaku bila `ESB_ENABLED=true`. CLAUDE.md diperbarui.
- PDP/PCI: member (hanya `has_member`), kartu/akun/verifikasi/voucher, catatan, staf, `tableName` dibuang sebelum raw;
  `salesPayments[]` whitelist 9 kunci + denylist substring rekursif.
- **Pemilik proyek 25 Nov 2026:** efn-prod lokal = staging berdata produksi, direset saat go-live → OMS boleh aktif di
  efn-prod lewat `ESB_OMS_ALLOW_PRODUCTION=true` hanya di `prod-local.overrides` (tidak di-commit); repo/CI default `false`
  (check-encryption). Go-live: flag dihapus sampai Q-ESB1/Q-OMS2/Q-OMS3 + DPO (runbook esb-extract §10.1 butir 4).
- Insight `/fnb/store`: "Penjualan per jam & kanal" dengan pilihan "Hari ini (berjalan)" (`oms_day`) — data intraday tiap
  15 menit; `/flow`: "Sell-through per jam" per satu outlet, sampai kemarin (pasokan Core baru ada keesokan hari),
  pembanding = pasokan toko seperti halaman flow; produk dengan satuan resep non-EA tanpa persen.

**Verifikasi (lead, container):** esb-extract ruff + pytest lulus; insight-web lint (0 error), typecheck, vitest 1.153 lulus,
`next build` sukses; ClickHouse 24.8 sekali pakai: semua init SQL terpasang, 17 objek OMS di-query, uji end-to-end sintetis
(fixture → transform asli → insert → view): void dikecualikan, agregat jam/kanal/menu benar, recon 0%, tanpa PII di raw,
struk lewat tengah malam → jam 23. `docker compose config` overlay esb: env OMS default aman.

**Belum terverifikasi:** `check-encryption.sh` lokal (jq tidak ada di host; CI), query `foms_*` terhadap view nyata dengan row
policy, data OMS nyata (status final/void, `branchCode` OMS = Core, `packages[]`/`extras[]`, kunci menu → BOM, satuan resep),
uji kesegaran intraday (terjadwal 25 Nov ±11:30 WIB). Review: security boleh merge (4 Low ditutup/diterima), QA (6
ketidakcocokan dokumen/desain diperbaiki), UAT `docs/testing/UAT_G69_ESB_OMS.md`.

**Berikutnya:** merge → deploy ke efn-prod (clickhouse-init + esb-extract, flag override) → backfill PB jendela malam → UAT
pemilik bisnis; minta static token (Q-OMS1) dan izin beban intraday (Q-OMS2).

## G70 — Brand Oriental Kopi (`ok` / PT `OK`) + Insight Anomali Penjualan (4 Des 2026, branch `feat/g70-oriental-kopi-anomaly`)

**Permintaan pemilik proyek:** tarikan sales Oriental Kopi menunjukkan closing day (EOD) menumpuk dan barang retail terkena
service charge; minta Insight agar mudah dilihat + deteksi anomali (salah SC dll). Keputusan 4 Des: kode PT `OK` dengan
nama placeholder; anomali untuk semua brand ber-OMS (pb, imd, ok). Login ESB Core akun Oriental Kopi terverifikasi
(probe pemilik proyek) → brand normal Core + OMS. Angka/nama akun klien tidak ditulis di repo.

**Kontrak:** `docs/agent-reports/g70-contract.md` → docs/04 §34 (L-279..L-285, Q-OMS4..Q-OMS7), ADR-040 §6d, ADR-041 §3.8
(`MAX_CODES_V2` = 12).

**Hasil:** kode `OK` di semua lapisan (Odoo `efn_setup_company` 19.0.1.10.0 + pajak PB1/SC, efn_core, efn_insight token,
efn_esb_identity, efn_legacy_history, ETL, api-gateway, segment-worker, PG CHECK 19, deploy-validate, migrasi saldo
diblokir `IMD,CUP,OK`); esb-extract kolom baru SC/PB1/tanggal ESB + `ESB_OMS_RETAIL_CATEGORIES` + `oms-reparse`; DDL
`29-g70-esb-oms-anomaly.sql` (6 view, policy ESB 38); halaman `/anomalies` + 6 ekspor di balik `INSIGHT_G70_ENABLED`
(compose/deploy default `false`); insight-web `MAX_CODES_V1` = 7.

**Verifikasi (lead, container):** esb-extract ruff + pytest; harness ClickHouse G70 (CH 24.8, semua kasus + row policy BR);
validasi view terhadap tarikan nyata lokal (retail SC, tanggal bergeser, selisih ringkasan cocok dengan laporan Excel
pemilik proyek; data tidak disimpan); 7 query halaman `anom_*` dijalankan ke ClickHouse; insight-web vitest 1.399, lint
0 error, typecheck, build; api-gateway jest; ETL, migrasi (183), segment-worker (130) pytest; `docker compose config`;
gerbang dependency Odoo 0 terlarang; Odoo `--test-tags efn` (5 modul + dependensi) 402 test, 0 gagal.

**Review:** QA 5 temuan (segment-worker tanpa `OK`, alias SELECT menimpa filter WHERE, test basi, teks batas v1 — diperbaiki;
prodplan/esb_to_odoo tanpa `ok` = di luar lingkup, dicatat §34.6). Security: tidak memblokir (2 Low: beban view atas
seluruh histori, gerbang tanpa cek persona — dicatat §34.6, diputuskan sebelum flag production; 4 Info).

**Belum terverifikasi:** data nyata pb/imd setelah `oms-reparse`; beban query di efn-prod; UAT pemilik bisnis.

**Berikutnya:** merge → (dengan persetujuan) deploy efn-prod: build esb-extract + insight-web, Odoo `-u` (renew anon
volumes), clickhouse-init, secret `esb_core_password_ok`, `ESB_BRANDS`/`ESB_OMS_BRANDS` + `ok`, `oms-backfill ok
--from 2026-11-26`, `oms-reparse` pb/imd, flag ON di override lokal.

## G72 — MOQ & repackaging PB di Insight, mode pratinjau berlogin Insight (7 Des 2026)
Keputusan pemilik proyek 7 Des 2026: akses `/produksi*` pakai login Insight (peran PP Odoo), prodplan baca ESB lewat akun
service GET-only, tanpa POST (pratinjau); forecast pesanan toko = usulan + bisa diimpor jadi demand; atribut bahan
diimpor dari CSV analisis lokal lalu diedit; PB saja, CK 4 + CKWH 38. Kontrak ADR-051 §9 (A3, Proposed), docs/04 §30.18.
Dibangun: view CH `v_esb_store_order_forecast` (+ wrapper PT), migrasi PG 30, prodplan mode `insight` (`ppa3`, akun
service, 403 `preview_mode`, MOQ/atribut/saran repack, impor forecast, CLI `import-attributes`), halaman
`/produksi/forecast`, kemasan + tab MOQ, overlay compose + gerbang enkripsi, UAT `docs/qa/G72_UAT.md`.
Verifikasi (container): prodplan ruff+pytest hijau; integrasi migrasi 30 9 lulus; esb-extract pytest hijau; harness CH
cocok; insight-web lint 0 error, tsc, vitest 1524 lulus, build OK; compose config dev/prod × esb/insight/odoo OK;
check-encryption OK; shellcheck OK. Security: SEC-G72-01 (High) + 02 diperbaiki; 03..06 terbuka (Low/Info).
Belum: uji ESB staging/production nyata, browser, akun baca ESB khusus (Q-PPA3-1), lokasi CKWH 38 (Q-PPA3-2),
Q-PPA3-3..6. Production Order ESB (PO/MD/result) di luar G72.
