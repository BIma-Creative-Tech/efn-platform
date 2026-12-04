# Security review G70: Oriental Kopi (`ok`/`OK`) + Anomali Penjualan (2026-12-04)

Reviewer: efn-security-reviewer (read-only). Worktree `E:\Projects\efn-platform-g70`, branch
`feat/g70-oriental-kopi-anomaly` (belum di-commit).
Acuan: `docs/agent-reports/g70-contract.md`, docs/04 §34, ADR-040 §6d, ADR-041 §3.8 (Proposed), dan review sebelumnya
(G52 §28.15.7, G69 SEC-OMS-01..09, SEC-180, SEC-189, SEC-191).

Keterbatasan: review ini hanya membaca kode. Shell tidak tersedia, jadi `git diff`, pytest, vitest, harness ClickHouse,
dan `check-encryption.sh` tidak dijalankan. Daftar file diambil dari pencarian `G70|g70|ok|OK` di worktree. Isi
`secrets/` dan file `.env*` tidak dibaca. Selama review berlangsung beberapa file masih diubah agent lain (komentar
`claims.ts:81` dan README insight-web berubah di tengah review). Temuan di bawah memakai kondisi terakhir yang terbaca.

## Ringkasan eksekutif

- **Hasil: 0 Critical, 0 High, 0 Medium, 2 Low, 4 Info. Verdict: boleh merge (tidak memblokir).** Kedua flag
  (`INSIGHT_G70_ENABLED`, `ESB_OMS_ENABLED`) default `false` dan termasuk `EFN_GATED_FEATURES`, jadi production tetap
  mati sampai ada persetujuan.
- **Isolasi data tetap utuh.** Keenam view anomali dibungkus `efn_insight` dengan row policy kelas BR (sig3 +
  `company_code ∈ codes` + `brand:branch_id ∈ brs`). Jumlah policy dikunci di 38 dan init gagal tertutup bila ada view
  tanpa policy. Kepala toko hanya melihat cabangnya, dan PT tidak bisa melihat PT lain.
- **Token dan cookie aman.** `MAX_CODES_V2` (12) dan `MAX_CODES_V1` (7) sama di Odoo dan insight-web. Ukuran tetap
  dibatasi regex 3000 karakter (cookie < 4096 byte). `_BRS_RE`, `BRS_ITEM_RE`, dan regex row policy menerima `ok`
  secara konsisten. Jalur downgrade (eis1/eis2) tidak bisa membuka `/anomalies` atau ekspor `anom-*` karena keduanya
  mensyaratkan `v >= 3`.
- **Temuan Low:** (01) view anomali menghitung seluruh histori sebelum filter, sehingga satu pengguna bisa membebani
  ClickHouse; (02) `/anomalies` tidak dibatasi persona, sementara kontrak menyebut "eksekutif + Finance + kepala toko".

## Tabel temuan

| ID | Severity | Lokasi | Ringkas | Risiko |
|---|---|---|---|---|
| SEC-G70-01 | Low (PLAUSIBLE) | `infra/clickhouse/init/29-g70-esb-oms-anomaly.sql:49-67, 209-247, 251-292` | View anomali (FINAL + `IN` checkpoint, `range()` hingga 100.001 elemen per grup) dihitung atas seluruh histori OMS sebelum filter tanggal halaman. Dua query per muat halaman, bisa dipicu sesi mana pun yang ber-kode ESB | ketersediaan Insight/ClickHouse (R-S, SEC-189) |
| SEC-G70-02 | Low | `services/insight-web/lib/g70-access.ts:31-37`; `proxy.ts:101-103`; `lib/sm-personas.ts:152-153` | Akses `/anomalies` + ekspor `anom-*` hanya mensyaratkan flag + eis3 + kode ESB, tanpa persona. Persona `marketing` ikut melihat detail struk semua cabang PT. Sesi ber-cabang bisa membuka rute walau `INSIGHT_FNB_PERSONA_ENABLED=false` (menu disembunyikan, rute tidak) | need-to-know, R-L01 |
| SEC-G70-03 | Info | `services/esb-extract/efn_esb/oms_runner.py:569-632`; `__main__.py:305-308` | `oms-reparse` tidak punya kunci terhadap loop OMS / `oms-backfill`. Raw yang lebih lama bisa ditulis dengan `_version` lebih baru, sehingga mart tampil basi sampai koreksi berikutnya. Larangan hanya ada di docstring | integritas data |
| SEC-G70-04 | Info | `oms_runner.py:614` (`branch_ids.get(code, 0)`) | Saat reparse, cabang yang belum ada di `dim_esb_branch` mendapat `branch_id=0` dan PT default brand (pola SEC-OMS-05). Gagal tertutup untuk sesi BR, terlihat oleh sesi PT | ADR-001 |
| SEC-G70-05 | Info | `services/prodplan/efn_prodplan/config.py:30-32`; `infra/postgres/init/23-prodplan-g66.sql` | `prodplan` (tulis ke ESB) dan CHECK-nya tidak memuat `ok` dan gagal tertutup. Benar secara keamanan, tetapi belum tercatat sebagai batasan di docs/04 §34 | dokumentasi |
| SEC-G70-06 | Info | `services/odoo/addons/efn_setup_company/migrations/19.0.1.10.0/post-migrate.py:60-61` | `base.user_admin` otomatis mendapat company OK (pola IMD/CUP). Wajar untuk superadmin, catat saja di inventaris akses | least privilege |

## Detail

### SEC-G70-01 (Low, PLAUSIBLE): view anomali dihitung atas seluruh histori

**Lokasi:** `29-g70-esb-oms-anomaly.sql:49-67` (`v_esb_oms_anom_bill`: `fact_esb_oms_bill FINAL` + `IN (SELECT ... extract_checkpoint FINAL)` hanya dengan filter `sales_date < hari ini`), `:209-247` (`bill_seq_gap`: `groupUniqArray` + `range(lo, least(hi, lo+100000))` per cabang×hari×seq_date), `:251-292` (`v_esb_oms_anomaly_daily` = UNION ALL dari 5 view, masing-masing GROUP BY).

**Skenario:** halaman `/anomalies` menjalankan `anom_summary` dan `anom_branch_day`. Keduanya membaca
`v_esb_oms_anomaly_daily` dengan filter `day BETWEEN`. Filter ini tidak dijamin turun melewati UNION ALL, GROUP BY, dan
`any()` ke fakta, terutama untuk `date_shift`, yang memakai `business_date` hasil hitungan. Setiap muat halaman (atau
ekspor, maks 5 per 10 menit) dari sesi mana pun, termasuk kepala toko yang row policy-nya diterapkan setelah agregasi,
bisa memindai semua slice OMS semua brand. Satu pengguna yang me-refresh berulang bisa menahan slot query Insight
hingga `max_execution_time=30`.

**Mitigasi yang sudah ada:** `max_execution_time=30` (`lib/ch-params.ts:64`), semafor/pool query, rate limit ekspor,
`range` dibatasi 100.001, seq ≤ 9 digit. QA G70.4 butir 2 juga sudah menandai beban memori ini belum diukur.

**Rekomendasi:** (a) ukur `EXPLAIN PIPELINE` / `system.query_log` (memory, read_rows) untuk `anom_summary` pada data
efn-prod sebelum flag dinyalakan; (b) pasang `max_memory_usage` dan `max_rows_to_read` di profil `insight_reader` bila
belum ada; (c) bila mahal, ubah `v_esb_oms_anomaly_daily` menjadi tabel agregat yang diisi esb-extract per slice (pola
SEC-AG/G67 `agg_*`), atau tambahkan batas bawah tanggal (mis. 400 hari) di `v_esb_oms_anom_bill`.

### SEC-G70-02 (Low): akses `/anomalies` tanpa gerbang persona

**Lokasi:** `lib/g70-access.ts:31-37` (`g70RouteDenial`: flag → `v<3` → kode ESB), `app/api/export/[name]/route.ts:47-52`,
`lib/fnb-personas.ts:99-106` (`/anomalies` tidak ada di daftar persona/blokir cabang).

**Skenario:** pengguna Odoo dengan persona `marketing` (atau `exec` SMD yang juga memegang kode ESB) membuka
`/anomalies` dan mengekspor `anom-date-shift` / `anom-payment-gap`. Hasilnya nomor struk, jam masuk/keluar, total, dan
pembayaran per struk untuk semua cabang PT. Ini sejalan dengan halaman ESB tingkat PT lain (mis. `/payments`), tetapi
lebih rinci (level struk). Kontrak K-G70-3 menyebut "eksekutif/Finance" dan "kepala toko". Selain itu, sesi ber-cabang
bisa membuka rute ketika `INSIGHT_FNB_PERSONA_ENABLED=false`. Menu disembunyikan (`sm-personas.ts:153`), tetapi data
tetap dibatasi row policy ke cabangnya, jadi tidak ada kebocoran lintas cabang.

**Tidak ada kebocoran lintas PT atau lintas cabang.** Temuan ini hanya soal need-to-know di dalam PT.

**Rekomendasi:** putuskan secara tertulis di docs/04 §34 apakah "Finance" = sesi tanpa persona (role `user`). Bila ya,
tolak sesi yang hanya memegang `marketing`/`category`/`dc` (`tidak-berwenang`) di `g70RouteDenial` dan di ekspor. Untuk
sesi ber-cabang, samakan dengan menu: tolak bila `fnbEnabled` mati. Tambahkan test vektor di `g70-routing.test.ts`.

### SEC-G70-03 (Info): `oms-reparse` tanpa kunci terhadap loop

`run_oms_reparse` membaca `raw_doc FINAL` lalu menulis mart + checkpoint dengan `version_now()`. Bila loop OMS menarik
ulang hari yang sama di antara baca dan tulis, versi reparse (data lebih lama) menang sampai koreksi H-1/H-7
berikutnya. Ini hanya berdampak pada integritas tampilan dan dijalankan operator secara manual. **Saran:** tolak
`oms-reparse` untuk hari dalam `ESB_OMS_CORRECTION_DAYS` dari hari ini, atau ambil lock (`extract_run` berjalan untuk
brand yang sama) sebelum mulai.

### SEC-G70-04 (Info): `branch_id=0` saat reparse

Sama dengan SEC-OMS-05: cabang tanpa entri `dim_esb_branch` jatuh ke PT default brand. Untuk brand multi-PT (bacha
BCF/BCR) hal ini bisa salah atribusi PT. Untuk `ok` (satu PT) tidak berdampak. Sesi BR gagal tertutup (`ok:0` ditolak
regex). **Saran:** di reparse, lewati slice dengan cabang tak dikenal (error `branch_unknown`) seperti `raw_missing`.

### SEC-G70-05 (Info): prodplan tidak mengenal `ok`

`KNOWN_BRANDS`/`BRAND_COMPANY` prodplan dan CHECK PG G66 tanpa `ok`, sehingga planning Oriental Kopi tidak mungkin
dijalankan (gagal tertutup, benar untuk tulis ke ESB). Catat di docs/04 §34 "di luar lingkup" agar tidak "diperbaiki"
tanpa review ADR-051.

### SEC-G70-06 (Info): admin mendapat company OK

Post-migrate menambahkan company OK ke `base.user_admin`, sama dengan IMD/CUP. Tidak ada user lain yang disentuh.

## Area yang diperiksa tanpa temuan (kontrol yang sudah benar)

1. **Row policy:** 6 wrapper `efn_insight.v_esb_oms_anom_*` + `v_esb_oms_anomaly_daily` kelas BR
   (`insight-esb-policy.sh:60-65`). Predikat `company_code != ''`, regex `codes/cids/brs` (memuat `ok`), sig3, dan
   `brand:branch_id ∈ brs`. `ESB_POLICY_EXPECTED=38` dan pemeriksaan "view efn_insight tanpa policy → init gagal"
   (`clickhouse-init.sh:484-494`). Pembantu `v_esb_oms_anom_bill` dan `dim_esb_oms_retail_category` hanya di-grant ke
   definer, tidak di-wrap. Tidak ada role lain (metabase/text2sql/forecast/segment) yang mendapat grant baru.
   `REVOKE ALL ON efn_dwh.*` untuk reader tetap berlaku.
2. **summary_gap kelas BR tanpa data Core:** kolom `core_payment_amount`/`diff_core_pct` (alasan `recon_daily` kelas
   PT) tidak ikut (`29-…sql:165-182`, `insight-access.sql:349-352`), dan dijaga test.
3. **Atribusi PT `ok`:** `DEFAULT_COMPANY ok→OK`, `ALLOWED_COMPANY_CODES` + OK, `BRAND_COMPANY_CODES["ok"]={"OK"}`, dan
   constraint `efn.insight.esb.branch._check_brand_company` + controller (`main.py:149-152`) mencegah cabang `ok`
   ditautkan ke PT lain. Test identitas ESB memastikan cabang PB tidak membuka PT untuk akun `ok`.
4. **Token:** `insight_token.py:47,64,77-94` dan `claims.ts:14,79,109,194,197` identik. Payload tetap dibatasi
   `MAX_PAYLOAD_B64=3000` + regex token/sesi `{16,3000}`, sehingga cookie < 4096 byte. eit1 Odoo tetap subset
   `ESB_CODES` (7) = `MAX_CODES_V1`.
5. **Ekspor saat flag mati:** `route.ts:48-49` mengembalikan 403 sebelum query bila `!g70Enabled` atau `v<3`. Tabel
   non-anom tetap menolak sesi ber-cabang (`:52`). Filter cabang dipotong ke `brs` (`:55-56`), dengan row policy sebagai
   lapis ketiga. CSV menetralkan formula (`lib/csv.ts:7,16`). Rate limit SEC-189 dan audit log SEC-194 berlaku.
   Param `kind` divalidasi allowlist (`anomaly-vm.ts:11,123-126`).
6. **SQL injection:** semua query `anom_*` memakai parameter bertipe ClickHouse (`{from:Date}`, `{pt:Array(String)}`,
   `{branch:Array(String)}`). `${PT}/${BR}/${DAY_RANGE}` adalah konstanta. Parser `ESB_OMS_RETAIL_CATEGORIES` gagal
   tertutup (brand ∈ `KNOWN_BRANDS`, tanpa duplikat, `^[A-Z0-9 &/._-]{1,64}$`), lalu nilainya masuk lewat insert
   berparameter, bukan string SQL. Test negatif mencakup `'`, huruf kecil, dan panjang 65. `oms-reparse` memakai
   `{brand:String}/{start:Date}` dan rentang divalidasi (`validate_backfill_range`, hari ini ditolak) sebelum I/O.
7. **Secret (SEC-180):** `ESB_PASSWORD_OK_FILE=/run/secrets/esb_core_password_ok` (`docker-compose.esb.yml:74,153,287`),
   `scripts/secrets.list` `host:disabled`, nilai `disabled` ditolak saat start bila brand aktif, `ESB_USER_OK` default
   kosong di compose dan dijaga `^ESB_USER_OK=$` di `.env.example` (test). Tidak ditemukan username ESB di repo.
   `repr(cfg)` tidak memuat password (test).
8. **PII:** kolom baru hanya angka/tanggal (`esb_sales_date`, `other_tax_*`, `vat_pct`). Reparse membaca `raw_doc` yang
   sudah di-strip (G69). `has_member` diambil dari mart, bukan diturunkan ulang. Tidak ada kolom pelanggan/telepon baru.
   Test DDL melarang `raw_doc`/`member`/`SELECT *` di file 29.
9. **Angka klien:** fixture dan harness memakai data sintetis ("Kaos Sintetis", `user-sintetis`). Pencarian pola nominal
   Rp di laporan agent, docs/04, test, dan README tidak menemukan angka Oriental Kopi. Tarif SC/PB1 OK bertanda
   PLACEHOLDER.
10. **TLS/least privilege:** `esb_writer` mendapat `SELECT, INSERT` saja pada `dim_esb_oms_retail_category`. Tabel baru
    `storage_policy='encrypted'`. Container esb-extract tetap `read_only`, `cap_drop: ALL`, CH 8443 + CA internal.
    `INSIGHT_G70_ENABLED` masuk `EFN_GATED_FEATURES` + validator `^(true|false)$` (`deploy-validate.sh:26,80,410`).
11. **Migrasi:** OK diblokir untuk saldo/histori (`importer.py:120`). CHECK PG diperluas di `19-platform-g44.sql:46`
    dengan pagar anti-penyempitan yang sudah ada.

## Verdict

**Tidak memblokir merge.** SEC-G70-01 sebaiknya diukur sebelum `INSIGHT_G70_ENABLED=true` di efn-prod. SEC-G70-02
butuh keputusan akses tertulis (efn-lead/pemilik proyek) sebelum flag dinyalakan di production. Info 03-06 boleh
ditangani di gelombang berikutnya.
