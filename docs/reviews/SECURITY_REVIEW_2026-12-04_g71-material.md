# Security Review — G71 "Bahan & produksi CK" (`feat/insight-bahan`, belum di-commit) — 4 Des 2026

Reviewer: efn-security-reviewer (read-only). Worktree: `E:\Projects\efn-platform-bahan`.
Lingkup: `infra/clickhouse/init/30-g71-esb-material.sql`, `infra/clickhouse/access/{esb-access.sql,insight-access.sql,insight-esb-policy.sh}`,
`infra/clickhouse/clickhouse-init.sh`, `infra/compose/{docker-compose.yml,docker-compose.esb.yml}`, `scripts/{deploy.sh,lib/deploy-validate.sh}`,
`services/esb-extract/efn_esb/{material,config,runner,__main__}.py`, `tests/{test_material,test_insight_access,test_insight_fnb_access}.py`,
`services/insight-web/{proxy.ts,app/(app)/bahan/page.tsx,app/api/bahan/daily/route.ts,app/bahan-belum-aktif/page.tsx}`,
`services/insight-web/lib/{bahan-access,bahan-page,bahan,queries,config,page-filters,sm-personas}.ts`, `tests/bahan*.test.ts`.
Konteks yang ikut dibaca: `init/25-g68-esb-pl-waste-fillrate.sql` (view `v_esb_item_journal_line`), `efn_esb/margin.py` (`render`,
`COMPANY_SQL`), `lib/{csv,claims,fnb-personas}.ts`, `app/api/export/[name]/route.ts`, review G67 (`SECURITY_REVIEW_2026-11-25_margin-bahan.md`).
Kontrak: docs/04 §35 (L-286..L-291). ADR-040, ADR-041 (Proposed), ADR-022. Risiko: R-S16, R-S17, R-L12, docs/04 §7.3.

## Ringkasan eksekutif

Tidak ada temuan Critical, High, atau Medium. Pola G67/G68 diikuti dengan benar. esb_writer hanya mendapat `SELECT, INSERT` pada 4 tabel baru.
Grant `SELECT` pada view `v_esb_item_journal_line` tidak memperluas jangkauan data. Tabel dibuat admin dengan `MergeTree` +
`storage_policy='encrypted'` dan dijaga pagar init fail-closed. Wrapper DEFINER kelas PT masuk row policy (+4, `ESB_POLICY_EXPECTED=36`). Kolom
Rupiah tidak pernah di-SELECT untuk peran non-exec, baik di halaman maupun di route CSV. Semua SQL memakai templat konstan dengan parameter.
Flag default mati dan masuk daftar fitur ber-izin production. Sisa risiko: pembatasan kolom Rupiah hanya ditegakkan di lapisan aplikasi
(Low), dan route CSV baru belum punya test (Low).
**Verdict: BOLEH MERGE.** SEC-MAT-02 (test route CSV) sebaiknya ditutup di PR ini. SEC-MAT-01 menjadi backlog sebelum peran non-exec lain
diberi akses ke data ber-Rupiah.

## Tabel temuan

| ID | Severity | Lokasi | Ringkas | Risiko |
|---|---|---|---|---|
| SEC-MAT-01 | Low | `infra/clickhouse/access/insight-access.sql:271-290`; `lib/bahan-access.ts:33`; `lib/bahan.ts:60-80` | Wrapper `efn_insight.v_esb_mat_*` membuka `th_value`/`waste_value`/`value` ke `insight_reader`, yang dipakai bersama oleh exec dan peran PP. L-288 hanya ditegakkan oleh pilihan query di insight-web; ClickHouse tidak bisa membedakan peran | L-288, L-260, R-L12 |
| SEC-MAT-02 | Low | `app/api/bahan/daily/route.ts:29-69`; `tests/` (tidak ada test untuk route ini) | Route CSV baru (gerbang + pemilihan kolom Rupiah + kuota + audit) belum diuji, padahal `export/[name]` punya `export-route.test.ts` | L-288, SEC-189/194 |
| SEC-MAT-03 | Info | `efn_esb/material.py:569-582`; `app/(app)/bahan/page.tsx:126,345` | Kelas ABC (dihitung dari `th_value`) tampil ke peran PP, sehingga urutan relatif nilai bahan terungkap (bukan angka Rupiah) | L-288 (sesuai desain §35.5/L-290) |
| SEC-MAT-04 | Info | `lib/bahan-access.ts:6-7,36-44` | `/bahan` tidak ikut flag `INSIGHT_FNB_PERSONA_ENABLED`, berbeda dengan `/margin-bahan`. Begitu `INSIGHT_MATERIAL_ENABLED=true`, exec langsung melihat Rupiah walau rollout persona F&B belum disetujui | gating rollout |
| SEC-MAT-05 | Info (pra-ada) | `lib/bahan-access.ts:33,42`; `lib/claims.ts:210-240` | Warisan SEC-MB-04: peran `exec` satu himpunan untuk SM dan F&B. Exec SMD yang juga punya kode ESB lolos `/bahan` dengan Rupiah | R-S16 |
| SEC-MAT-06 | Info | `docs/04_SERVICE_CONTRACTS.md:7906-7907,7995`; `services/esb-extract/README.md:323-326` | Repo memuat kesimpulan analisis klien (rasio ±1,0, cabang PB CK 4/CKWH 38). Tidak ada angka transaksi; ID cabang sudah ada di ADR-051 | L-262/L-264 |

## Detail

### SEC-MAT-01 (Low) — Pembatasan Rupiah untuk peran PP hanya di lapisan aplikasi

**Lokasi:** `insight-access.sql:271-290`: keempat wrapper memuat `th_value`, `waste_value`, dan `value`. `insight-esb-policy.sh:60-63`: row policy
kelas PT hanya memeriksa `company_code` + sig3 (cids|codes|brs) dan tidak memuat peran. `lib/bahan.ts:60-80` memilih query `_val` atau
non-`_val` berdasarkan `roles.includes('exec')`.

**Skenario:** ada bug di insight-web, misalnya regresi `bahanQueryNames`, loader generik baru yang memakai `mat_item_val`, atau query baru
yang men-SELECT `*`. Sesi `pp_warehouse` (sig3 sah untuk PT PB) lalu menjalankan query itu, dan ClickHouse mengembalikan HPP teoretis +
nilai waste karena tidak ada kontrol kedua. Kebocoran tetap dalam batas PT yang sah, tetapi melanggar L-288 (harga = data komersial
sensitif). Pada G67 risiko ini lebih kecil karena seluruh halaman exec-only (SEC-MB-03). Di G71, untuk pertama kalinya peran non-exec
membaca view yang sama dengan exec.

**Mitigasi yang sudah ada (terverifikasi):** test `tests/bahan.test.ts:56-88` menolak query `mat_*` non-`_val` yang memuat kolom Rupiah dan
mewajibkan padanan non-Rupiah. Halaman dan route CSV hanya memakai `bahanQueryNames(canValue)`. `TABLE_LOADERS`/`export/[name]` tidak
memuat query `mat_*` (grep `mat_|bahan` di `table-defs.ts`/`loaders.ts` = 0).

**Rekomendasi (backlog, bukan penghalang merge):** opsi pertama, wrapper tanpa Rupiah (`efn_insight.v_esb_mat_*_qty`) untuk non-exec plus
wrapper `_val` dengan predikat tambahan `has(splitByChar(',', getSetting('SQL_efn_roles')), 'exec')`, dengan peran ikut ditandatangani (sig4).
Opsi kedua, user ClickHouse terpisah untuk exec. Bila tidak dibangun, catat sebagai risiko yang diterima di docs/04 §35.5.

### SEC-MAT-02 (Low) — Route CSV `/api/bahan/daily` tanpa test

**Lokasi:** `app/api/bahan/daily/route.ts:29-69`. Route `/api/*` dikecualikan dari matcher proxy (`proxy.ts:115`), jadi gerbang di route ini
satu-satunya lapis kontrol. Logikanya sudah benar (terverifikasi): urutan auth → `bahanRouteDenial` (flag 404, eis<3 401, lainnya 403) →
kuota ekspor per `sub` (429 + audit) → `bahanQueryNames(canValue)` → respons hanya status saat galat (`ref` di log, tanpa detail) →
`toCsv` dengan perlindungan formula injection → audit `export` tanpa nama/token.

**Skenario regresi:** refactor yang menghapus pemanggilan `bahanRouteDenial` atau mengganti `names.daily` dengan `mat_daily_val` tetap lolos
CI karena tidak ada test. Akibatnya pengguna Insight mana pun yang ber-kode ESB bisa mengunduh pivot ber-Rupiah lewat URL langsung.

**Rekomendasi:** tambahkan `tests/bahan-route.test.ts` dengan pola `export-route.test.ts`, yang menguji: flag off → 404; marketing / sesi
ber-cabang → 403; `pp_planner` → 200 dengan header CSV tanpa kolom "Nilai teoretis" dan query yang dijalankan `mat_daily`; exec → kolom
Rupiah ada; kuota keenam → 429; galat loader → 500 tanpa badan.

### SEC-MAT-03 (Info) — Kelas ABC mengungkap urutan nilai ke peran PP

ABC dihitung dari `th_value` kumulatif (`material.py:569-582`) dan ditampilkan di tab ABC-XYZ untuk semua peran. Peran PP bisa mengetahui
bahan mana yang termasuk 80 % nilai teratas, tetapi tidak bisa mengetahui harga atau HPP. Kontrak §35.5 dan L-290 memang menetapkan begitu.
Pemilihan urutan pivot non-exec berdasarkan qty, bukan nilai (`lib/bahan.ts:421-427`), sudah tepat. Tidak ada tindakan selain dicatat
sebagai risiko yang diterima.

### SEC-MAT-04 (Info) — `/bahan` tidak ikut flag rollout persona F&B

`/margin-bahan` (G67) hanya terbuka bila `INSIGHT_FNB_PERSONA_ENABLED=true` (`fnb-personas.ts:99-111`). `/bahan` sengaja tidak memakai flag
itu (komentar `bahan-access.ts:6-7`, test `bahan-routing.test.ts:58`). Hal ini sesuai kontrak §35.5 ("saklar sendiri"). Konsekuensinya,
izin produksi untuk `INSIGHT_MATERIAL_ENABLED` sekaligus menjadi izin Rupiah bagi exec. Rekomendasi: sebutkan eksplisit di catatan
persetujuan flag (runbook §6c / daftar EFN_GATED_FEATURES).

### SEC-MAT-05 (Info, pra-ada) — Peran `exec` SM/F&B tunggal

Sama dengan SEC-MB-04 (G67, masih terbuka): `bahanCanSeeValue` = `roles.includes('exec')` tanpa membedakan exec Supermarket dan exec F&B.
Temuan ini tidak diperburuk oleh G71 dan ikut ditutup bila SEC-MB-04 ditutup (persona per domain di token).

### SEC-MAT-06 (Info) — Kesimpulan analisis klien di repo

Kontrak dan README memuat ringkasan validasi ("rasio ±1,0 setelah normalisasi", "PB CK 4 + CKWH 38"). Tidak ada nilai Rupiah, qty, nama
bahan nyata, atau nama orang/supplier. ID cabang sudah tercantum di ADR-051. Dapat diterima, setara dengan SEC-MB-06. Bila repo dibuat
publik, pertimbangkan untuk menyamarkan ID cabang.

## Kontrol yang sudah benar (terverifikasi)

1. **Least privilege esb_writer:** `esb-access.sql:109-113` hanya berisi `SELECT, INSERT` pada 4 tabel mart (tanpa CREATE/DROP/ALTER/TRUNCATE;
   diuji `test_material.py:833-837`). `GRANT SELECT ON efn_dwh.v_esb_item_journal_line`: view tanpa `SQL SECURITY` (default INVOKER di 24.8,
   tidak ada override `default_normal_view_sql_security` di `infra/`) yang hanya membaca `fact_esb_item_journal_line` + `efn_esb.extract_checkpoint`.
   Keduanya sudah di-grant ke esb_writer (`:33,69`), jadi **tidak menambah jangkauan data**. Test `test_material.py:638` memastikan semua
   objek yang dibaca templat sudah di-grant.
2. **Definer Insight:** `insight-access.sql:121-128` berisi `SELECT` saja (4 view + 4 tabel, penutupan rujukan). Tidak ada grant G71 ke
   metabase_reader/text2sql/forecast/mig/segment: grep `mat_|ck_product` di `access/` hanya menemukan esb_writer + efn_insight_definer, dan
   `test_material.py:860-868` menguji hal ini. Role konsumen lain di-`REVOKE ALL ON efn_dwh.*`.
3. **Row policy:** 4 view kelas PT ditambahkan ke `insight-esb-policy.sh:60-63`, menghasilkan 25 PT + 11 BR = 36 =
   `ESB_POLICY_EXPECTED` (`clickhouse-init.sh:484`), dikunci di dua test. Kelas PT menolak sesi ber-cabang. Pagar "view efn_insight tanpa
   policy → REVOKE + exit 1" (`:494-502`) mencakup view baru.
4. **Enkripsi at rest:** keempat tabel `ENGINE = MergeTree ... SETTINGS storage_policy = 'encrypted'`. `MATERIAL_TABLES` masuk pagar
   SEC-AG-01 (`clickhouse-init.sh:512-524`): engine/policy menyimpang menyebabkan hak esb_writer dicabut dan init gagal (fail-closed).
5. **Konsistensi versi:** keempat view memakai jangkar `max(_version)` dari `mart_esb_mat_item` yang ditulis terakhir (`material.py:162-167`,
   `30-g71:146-178`). Pelajaran SEC-MB-02 (G67) sudah diterapkan.
6. **Multi-PT ditolak:** `pick_company` → `MaterialError("multi_company")` (`material.py:659-664`). Pelajaran SEC-MB-01 diterapkan.
7. **Injeksi:** semua templat SQL konstan. Yang disisipkan hanya `$mart`/`$raw` lewat `margin.render` (regex `_DB_RE`). Nilai (brand,
   cabang CK, tanggal, status) dikirim sebagai parameter bertipe. Brand divalidasi `_BRAND_RE` + `KNOWN_BRANDS`. Query Insight `mat_*` hanya
   memakai `{pt:Array(String)}`/`{branch:Array(String)}` (`queries.ts:77-78,146`) yang divalidasi `parseFilters` terhadap kode sesi.
8. **L-288 di semua jalur:** halaman (`bahan-page.ts:33`) dan route CSV (`route.ts:45-46`) menentukan `canValue` di server lalu memilih query.
   Pemetaan baris juga me-null-kan nilai untuk non-exec (`lib/bahan.ts:213-373`). Kolom, KPI, grafik bulanan, dan sort default Rupiah
   hanya dirender untuk exec (`page.tsx:98-167,276,316,332`). `mat_issue_count`/`mat_branches` tanpa Rupiah.
9. **Gerbang akses dua lapis:** proxy (`proxy.ts:101-103`) dan halaman (`bahan-page.ts:28-30`) menjalankan urutan flag → eis3 → kode ESB →
   tanpa cabang → exec/PP. `/bahan-belum-aktif` publik tanpa data. `isBahanPath` tidak mencocokkan `/bahanx`/`/bahan-belum-aktif`.
10. **CSV:** perlindungan formula injection (`csv.ts:7,16`), `Cache-Control: no-store`, `nosniff`, CSP API, nama file dari tipe `Date`
    ClickHouse (tidak bisa disuntik), kuota bersama SEC-189, dan audit SEC-194.
11. **PDP:** mart tanpa nama supplier/orang (hanya kode/nama produk/bahan, cabang, qty). Log job hanya berisi nama refresh, status, jumlah
    baris, dan label galat (`material.py:1090-1105,1129-1130`). Fixture test sintetis ("Bahan Satu", RM-1). TTL 14 hari terdokumentasi.
12. **Deploy:** `INSIGHT_MATERIAL_ENABLED` default `false` (compose `:1854`, `deploy.sh:419`), divalidasi `^(true|false)$`, dan masuk
    `EFN_GATED_FEATURES` (`deploy-validate.sh:80`) seperti G68. Hanya string `"true"` persis yang mengaktifkan (`config.ts:123`, diuji).
    `ESB_MATERIAL_BRANDS` default kosong (fitur mati). Brand tanpa CK ditolak saat start. Job tidak memanggil ESB, hanya ClickHouse.

## Belum diverifikasi

- Tidak ada eksekusi: test (pytest/vitest), `clickhouse-init.sh`, dan perilaku grant/row policy di ClickHouse 24.8 nyata hanya ditelaah dari
  kode. Gladi efn-prod (runbook §6c) wajib memastikan esb_writer menerima `ACCESS_DENIED` untuk CREATE/DROP pada tabel G71 dan `insight_reader`
  tidak bisa membaca `efn_dwh.mart_esb_mat_*` langsung.
