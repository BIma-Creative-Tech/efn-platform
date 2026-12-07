# Security review G72: mode pratinjau `insight`, MOQ pesanan, forecast toko (7 Des 2026)

- **Reviewer:** efn-security-reviewer (read-only, kode/konfigurasi saja; tidak ada test yang dijalankan)
- **Lingkup:** worktree `efn-platform-g72`, branch `feat/g72-moq-preview` (belum di-commit) vs `origin/main` 379235e.
  `services/prodplan/efn_prodplan/{config,actor,api,service,jobs,store,service_account,attributes,moq,__main__}.py`,
  `infra/postgres/init/30-prodplan-g72.sql`, `infra/clickhouse/init/30-g72-store-order-forecast.sql`,
  `infra/clickhouse/access/{insight-access.sql,insight-esb-policy.sh}`, `infra/compose/docker-compose.prodplan.yml`,
  `services/insight-web/{proxy.ts,lib/prodplan-*.ts,lib/pp-page.ts,lib/queries.ts,app/api/prodplan/**,app/(pp)/**}`.
- **Acuan:** ADR-051 §9 (amandemen A3, Proposed), docs/04 §30.18, risk register R-S17, R-S23, R-T24, R-O10.

## Ringkasan eksekutif

Kontrol keamanan inti mode `insight` sudah benar. Asersi `ppa3` diverifikasi ketat dan dipisah dari `ppa2` lewat awalan HMAC.
Jalur login ESB mati di mode ini, dan mode yang tidak dikenal gagal tertutup di kedua sisi. Klien akun service hanya bisa GET,
worker outbox tidak dijalankan, dan kunci tulis production (L-250) tidak tersentuh. SoD tetap dua orang berbeda (uid Odoo),
row policy ClickHouse kelas PT terpasang, dan query memakai parameter terikat. **Satu bug menghalangi merge (SEC-G72-01):**
atribut `Service._preview` (bool) menimpa method `_preview()`. Akibatnya `post-preview` dan `post` selalu gagal 500 di
**kedua** mode, termasuk mode `esb` yang sudah berjalan (regresi G66). Bug ini gagal tertutup, tidak membocorkan data.
Temuan lain: Medium (beban ESB dari endpoint sinkron) serta Low/Info.

**Verdict merge: BELUM boleh merge.** Perbaiki SEC-G72-01 dan tambahkan test yang memanggil `Service.post_preview` /
`Service.post`. SEC-G72-02 boleh menyusul sebelum mode `insight` dinyalakan di efn-prod.

## Tabel temuan

| ID | Severity | Lokasi | Ringkasan | Risiko |
|---|---|---|---|---|
| SEC-G72-01 | **High** (regresi, gagal tertutup) | `services/prodplan/efn_prodplan/service.py:453` vs `:1464`, `:1485`, `:1547` | `self._preview = <bool>` di `__init__` menimpa method `_preview(tx, plan, phase)`. `post_preview` dan `post` gagal `TypeError: 'bool' object is not callable` (dibalas 500 `internal`) di mode `esb` maupun `insight`. Posting G66 di mode `esb` putus total | ketersediaan G66, R-O (regresi) |
| SEC-G72-02 | Medium | `service.py:80`, `:802-885`, `:887-941`; `__main__.py:151-158` vs `:263`; `api.py:297` | `GET /v1/moq-suggestions` sinkron, sampai 300 panggilan ESB per request (+ `/product` ≤40 halaman), tanpa rate limit di prodplan untuk GET. Token bucket dipakai bersama per brand dengan job. Di mode `esb`, `budget_clients` tidak dipasang sehingga **tanpa batas panggilan**. Satu pengguna PP bisa menghabiskan kuota ESB akun service (sementara akun admin) | R-O10, R-S17 |
| SEC-G72-03 | Low | `lib/prodplan-guard.ts:64-90`, `service_account.py:263-273` | Mode `insight`: peran PP dan kode PT berasal dari klaim sesi `eis3` yang dicetak saat login. Peran yang dicabut di Odoo tetap berlaku sampai sesi Insight kedaluwarsa. Tidak ada revalidasi seperti login ESB di mode `esb` | R-S18, need-to-know |
| SEC-G72-04 | Low | `jobs.py:557-568`, `__main__.py:137-148` | Job yang tersisa di antrean dari mode `esb` (pemicu aktor `kind='esb'`) tetap dijalankan dengan akun service setelah pindah ke mode `insight`. `_check_auth_mode` hanya ada di jalur API, `JobRunner` tidak mengeceknya. Dampak kecil (hanya baca, hasil ke rencana itu) | §30.18.4 batas mode |
| SEC-G72-05 | Info | `service.py:259-261`, `prodplan-actions.ts:284` | `requester_branch_id` baris forecast hanya dicek bilangan bulat positif, tidak dicek terhadap cabang brand. Nilai disimpan di `plan_demand.forecast_lines` (jsonb) sebagai informasi | integritas data |
| SEC-G72-06 | Info | `service_account.py:226-228`, `ADR-051 §9` | Aktor mode `insight` mendapat semua cabang CK ∪ `PRODPLAN_SOURCE_LOCATIONS` brand, terlepas dari penugasan cabang pengguna di Odoo. Sesi ber-cabang ditolak (`ppAccessDenial`). Ini sesuai desain A3, tetapi perlu dicatat sebagai keterbatasan (R-T24) | R-T24 |

## Detail

### SEC-G72-01 (High): `Service._preview` menimpa method `_preview()`

**Lokasi.** `service.py:453` `self._preview = getattr(settings, "auth_mode", "esb") == "insight"`; method
`def _preview(self, tx, plan, phase)` di `:1464`; pemanggil `:1485` (`post_preview`) dan `:1547` (`post`).

**Skenario.** Di Python, atribut instance menang atas method kelas (fungsi = non-data descriptor). Setelah `__init__`,
`self._preview` bernilai `False`/`True`, sehingga:
- `GET /v1/plans/{id}/post-preview?phase=transfers` (rencana `approved`) memicu `TypeError`. `api._run` menangkapnya
  dan membalas 500 `internal`. Halaman rencana disetujui tidak bisa menampilkan pratinjau dokumen.
- `POST /v1/plans/{id}/post` di mode `esb` (write aktif, staging) lolos semua cek lalu gagal di `:1547`, transaksi
  di-rollback, dan dibalas 500. **Tidak ada dokumen yang bisa diposting ke ESB.** Ini regresi fitur G66 yang sudah live di
  efn-prod (mode `esb`).

Dampak keamanan langsung tidak ada: kegagalan terjadi sebelum INSERT outbox, jadi gagal tertutup. Namun ini menghalangi
merge. Bug lolos karena tidak ada test yang memanggil `Service.post_preview` / `Service.post` (`tests/test_api.py:312` hanya
memakai service palsu).

**Rekomendasi.** Ganti nama salah satunya, misalnya atribut `self._preview_mode` (semua pemakaian di `:473`, `:477`,
`:486`, `:497`, `:602`, `:627`, `:629`) atau method `_build_post_preview`. Tambahkan test unit `Service` dengan DB palsu
untuk `post_preview` (kedua mode) dan `post` (mode `esb`, digest cocok → outbox dibuat; mode `insight` → 403
`preview_mode`). Jalankan `mypy` di CI: `mypy` menolak assignment ke nama method (`Cannot assign to a method`).

### SEC-G72-02 (Medium): endpoint ESB sinkron tanpa batas beban yang memadai

**Lokasi.** `service.py:80` `SYNC_MAX_CALLS = 300`; `moq_suggestions` `:802-885` (`client.get_all("/product", …,
max_pages=40)` + `fetch_boms` per kode, cache `_CachedReader` hanya per request); `demand_forecast` `:897-909`.
Mode `insight` memasang `budget_clients` (`__main__.py:157`). Mode `esb` **tidak** memasangnya (`__main__.py:263`),
sehingga `_budget_client` jatuh ke `_client(actor)` tanpa `max_calls` (`service.py:462-468`). `api.RateLimiter` hanya
berlaku untuk non-GET (`api.py:297`). Insight-web mengizinkan 150 GET/menit per pengguna (`user-limits.ts:25`).

**Skenario.** Pengguna PP sah memanggil `GET /api/prodplan/moq-suggestions?brand=pb&codes=<50 kode>` berulang atau
paralel. Setiap request dapat memakai sampai 300 panggilan ESB (mode `insight`) atau tanpa batas (mode `esb`). Semuanya
melewati token bucket brand 2/detik (`ServiceClients._buckets`), yang juga dipakai job hitung. Thread `ThreadingHTTPServer`
menumpuk tanpa batas. Akibatnya job hitung semua planner tertahan, dan ESB bisa membatasi atau mengunci akun service
(saat ini akun admin, R-S17). Seluruh mode pratinjau berhenti.

**Rekomendasi.**
1. Mode `esb`: pasang `budget_clients=lambda actor, n: clients.for_actor_capped(actor, n)` (atau beri `max_calls` di
   `for_actor`) agar batas 300 berlaku di kedua mode sesuai §30.18.7.
2. Batasi konkurensi endpoint sinkron di prodplan, misalnya semaphore global 2 dan per aktor 1. Bila penuh, balas 429
   `rate_limited`.
3. Cache `parse_master_uom(/product)` per scope dengan TTL (pola `BomCatalog`) agar tidak membaca 40 halaman per request.
4. Turunkan batas GET insight-web khusus `moq-suggestions` (misalnya 10/menit per `sub`).

### SEC-G72-03 (Low): peran PP mode `insight` tidak direvalidasi sampai sesi Insight habis

**Lokasi.** `prodplan-guard.ts:64-90` (`ppAccessDenial(auth.session)` dari cookie `eis3`), `prodplan-insight.ts:27-35`,
`service_account.py:263-273` (prodplan percaya klaim `roles`/`codes` dari `ppa3`).

**Skenario.** Superadmin mencabut grup `pp_warehouse` dari pengguna X di Odoo. X masih memegang sesi `eis3` dengan klaim
lama, sehingga X masih bisa approve rencana sampai sesi kedaluwarsa. Di mode `esb`, peran dihitung ulang setiap login ESB.

**Rekomendasi.** Dokumentasikan di docs/04 §30.18.2 bahwa pencabutan peran berlaku setelah sesi Insight habis, dan sebutkan
TTL-nya. Bila TTL eis3 lebih dari 8 jam, pertimbangkan cek ringan peran saat aksi `approve`/`decide_transfer` (lookup uid
lewat gateway Odoo) atau perpendek TTL untuk sesi yang memiliki peran PP.

### SEC-G72-04 (Low): job sisa mode `esb` dijalankan akun service di mode `insight`

**Lokasi.** `jobs.py:557-568`; `job_client` mode `insight` (`__main__.py:137-148`) tidak memeriksa `kind` aktor
`requested_by_sub`.

**Skenario.** Planner memicu `calculate` di mode `esb`. Operator lalu restart ke mode `insight` sebelum job diklaim. Job
dijalankan dengan akun service (admin) atas rencana milik aktor ESB. Rencana itu sendiri tidak bisa dimutasi lagi lewat
API (409 `plan_auth_mode_mismatch`). Hanya baca, tidak ada tulis ESB.

**Rekomendasi.** Di mode `insight`, `job_client` mengembalikan `None` (→ `needs_login`/gagal) bila aktor pemicu bukan
`kind='odoo'`. Alternatifnya, gagalkan job non-terminal sisa mode lain saat start, seperti peringatan
`prodplan_preview_outbox_leftover`.

### SEC-G72-05 (Info): `requester_branch_id` forecast tidak divalidasi terhadap cabang brand

Nilai hanya dipakai sebagai rincian tampilan di `forecast_lines`. Sarannya, saring ke cabang yang dikenal (dim cabang
via nama cache akun service) atau tandai sebagai "tidak terverifikasi" di UI.

### SEC-G72-06 (Info): cakupan cabang mode `insight` = semua cabang CK + sumber brand

Sesuai desain A3 (akun service tidak menyaring per pengguna). Catat di README prodplan sebagai keterbatasan R-T24: semua
pengguna PP PB tanpa `brs` melihat seluruh rencana CK PB.

## Kontrol yang sudah benar (diverifikasi di kode)

**(a) Autentikasi mode `insight`**
- `ppa3` diverifikasi dengan urutan regex → HMAC `compare_digest` → tepat 11 kunci urut tanpa duplikat → `aud` → TTL 60
  dtk + skew 30 → ikatan method+path(+query) → hash body → `jti` sekali pakai (cache 120 dtk, gagal tertutup saat penuh)
  → klaim (`codes` ⊆ ESB_CODES urut unik, `roles` ⊆ PP_ROLES, `sub` ≥ 1, nama tanpa karakter kontrol)
  (`actor.py:189-290`). Awalan pesan HMAC `ppa3.` berbeda dari `ppa2.`, jadi tidak ada kebingungan lintas versi.
- Prodplan mode `insight` hanya menerima `ppa3`, `/v1/session*` → 404, tanpa sesi memori (`api.py:227-284`). Mode
  `esb` hanya menerima `ppa2`. Bila mode insight-web dan prodplan berbeda, hasilnya 401, gagal tertutup.
- Insight-web: `PRODPLAN_AUTH_MODE` selain `esb`/`insight` membuat `ppEnabled=false` (`config.ts:124-131`).
  `/produksi/masuk` → 404 di proxy dan di halaman (`assertEsbLoginMode`). `/api/prodplan/{login,logout,expired}` → 404.
- Gerbang `ppAccessDenial` mensyaratkan `v ≥ 3`, peran PP, kode ESB, dan `brs` kosong. Pengguna Odoo tanpa peran PP dan
  sesi ber-cabang ditolak di proxy, halaman, dan route API. PT di luar `codes` → 403 di prodplan (`InsightIdentity.resolve`).
- Mutasi: same-origin ketat + `Content-Type: application/json` + batas laju per `sub`. Header `X-EFN-Actor` tidak pernah
  dilog.

**(b) Kunci tulis ESB**
- `check_preview_mode`: mode tak dikenal, `WRITE_ENABLED=true`, `PROVISION_ENABLED=true`, atau brand selain `pb` →
  exit 2, juga di `preflight` saat flag mati (`config.py:129-166`).
- `ServiceEsbClient` memaksa `allow_write=False`. `_require_token`/`login` dilempar, sehingga `post_doc`/`delete_doc` gagal
  `EsbForbiddenCall` sebelum socket. Klien login terpisah hanya untuk `POST /auth/login` (`service_account.py:127-188`;
  `esb.py:188-226`).
- Mode `insight` tidak menjalankan thread outbox, sesi, maupun provisioning (`__main__.py:89-93`, `:112-190`).
  `post`/`resend`/`resume_posting` dan `cancel` yang butuh DELETE → 403 `preview_mode` (`service.py:475-479`).
- `PROD_WRITE_UNLOCKED = False` dan `check_write_lock` tidak berubah.

**(c) Secret akun service**
- Password hanya dari file (`/run/secrets/prodplan_esb_read_password_pb`), dibaca ulang setiap login, dan tidak disimpan
  di `Settings` (`ReadAccount` hanya path). Placeholder ditolak saat start.
- Token hanya di memori (`__repr__` disamarkan), login malas, jeda 60 dtk setelah gagal, satu kali login ulang saat 401.
  `companyCode` tidak cocok → token dibuang. Log hanya `esb_brand` + `result`.
- Compose: secret hanya di-mount ke `prodplan`, `read_only`, `cap_drop: ALL`, core dump 0.

**(d) SoD dan identitas**
- Aktor `kind='odoo'` unik per `(esb_env, esb_brand, odoo_uid)`. CHECK `actor_kind_identity_v1` mengecualikan
  `username_norm` dan `odoo_uid` secara timbal balik.
- `check_sod` membandingkan `actor.sub` dengan pembuat, pengaju, dan kontributor. `demand_forecast_saved` masuk
  `CONTENT_ACTIONS`.
- `_check_auth_mode` menolak mutasi rencana lintas mode (409 `plan_auth_mode_mismatch`) di semua jalur `_plan_for_update`.

**(e) Validasi input**
- Kode MOQ: regex `^[A-Za-z0-9._/-]{1,40}$` setelah `unquote` strict. `%252F` tetap ditolak karena `%` tidak lolos regex.
- Forecast 1..500 baris, qty > 0 dan ≤ 1e6 dengan maksimal 3 desimal, tanggal T..T+7 WIB, kunci unik.
- moq-suggestions 1..50 kode. Atribut pack-rule memakai daftar tetap, dan nama kolom SQL berasal dari dict konstan, bukan
  input.
- Galat selalu `ApiError` generik, dan pesan insight-web berasal dari tabel sendiri.

**(f) ClickHouse**
- View `efn_insight.v_esb_store_order_forecast` memakai `SQL SECURITY DEFINER`, row policy kelas PT
  (`insight-esb-policy.sh:48`), `ESB_POLICY_EXPECTED=39` dikunci di init + test. `efn_insight_definer` hanya mendapat
  `GRANT SELECT` pada view. Query `sof_*` memakai parameter terikat (`{pt:Array(String)}`, `{supplier:…}`, `{from:Date}`)
  dengan `LIMIT` literal. Pemasok/toko dari URL divalidasi ⊆ opsi hasil query. Tidak ada data orang di view.

**(g) PostgreSQL**
- Migrasi idempoten dalam `BEGIN … COMMIT`, `SET LOCAL ROLE efn_prodplan_owner`, `GRANT` hanya DML pada `order_moq`, CHECK
  domain lengkap. Perubahan MOQ dan impor atribut tercatat di `audit_event`.

**(h) CLI `import-attributes`**
- Stdout berisi JSON hitungan saja. Stderr berisi pesan tetap (tanpa isi baris). Batas 1 MiB / 5000 baris. Baris manual
  tidak ditimpa tanpa `--force`.

**(i) PDP**
- Tidak ada nomor HP, email, atau data pelanggan. Data pribadi baru hanya uid Odoo + nama tampilan (≤ 64) di `actor` /
  audit, sesuai pola §30.10. Log API hanya mencatat `sub` numerik.

## Belum terverifikasi

- Test tidak dijalankan (review statis). SEC-G72-01 disimpulkan dari semantik Python dan dapat dibuktikan dengan satu test
  unit.
- TTL sesi `eis3` (untuk SEC-G72-03) tidak diperiksa di review ini.
- Perilaku rate limit/lockout di sisi ESB untuk akun service tidak diketahui (SEC-G72-02, PLAUSIBLE untuk penguncian
  akun).

## Tindak lanjut (efn-lead, 7 Des 2026)
- **SEC-G72-01 — DIPERBAIKI.** Flag mode diganti nama `self._insight` (efn-qa-engineer); test regresi
  `test_preview_service.py::test_mode_flag_does_not_shadow_preview_method` (esb + insight). pytest prodplan hijau.
- **SEC-G72-02 — DIPERBAIKI sebagian.** Batas `SYNC_MAX_CALLS=300` kini berlaku juga di mode `esb`
  (`EsbClients.for_actor_budget` dipasang sebagai `budget_clients` di `__main__.py`); test
  `test_session.py::test_budget_client_caps_sync_calls_in_esb_mode`. Semaphore konkurensi dan cache master UoM belum
  (risiko diterima untuk pratinjau: satu brand, pengguna PP sedikit, token bucket 2 req/dtk per brand tetap berlaku).
- SEC-G72-03..06 — terbuka (Low/Info), dicatat sebagai keterbatasan di ADR-051 §9 / README prodplan.
