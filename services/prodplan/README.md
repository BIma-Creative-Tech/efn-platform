# prodplan — Production planning CK di atas ESB (G66)

**Kontrak:** `docs/04_SERVICE_CONTRACTS.md` §30 (+ **§30.17 login per pengguna ESB**, menang atas §30.2–§30.16) ·
**ADR:** ADR-051 (**Proposed** — belum disetujui klien; amandemen A1 §8) ·
**Skema DB:** `infra/postgres/init/23-prodplan-g66.sql` + `24-prodplan-esb-login.sql` (satu-satunya sumber DDL).

## Identitas (§30.17, amandemen A1)
- Tidak ada akun service ESB. Pengguna masuk dengan username + password ESB miliknya (`POST /v1/session`, dipanggil
  insight-web); prodplan memanggil `POST /auth/login` sekali, menyimpan token akses **hanya di memori** (`session.py`,
  `sha256(sid) -> Session`, TTL = klaim `exp` JWT, maks 3 sesi/aktor, 200 total), membuang `refreshToken`.
- Asersi `ppa2` (`actor.py`) hanya membawa `sid`; peran (`GET /user/access` → `access.py`), cabang
  (`GET /branch/list/user`), dan akses dokumen dihitung saat login. Body login persis `{username, password, n, c}`; `c` = kunci klien buram dari
  insight-web (HMAC IP). Lockout 5 gagal/15 menit per (username, `c`) + rem global 30 gagal/60 menit per username
  (SEC-234); limiter dibatasi 10.000 kunci + disapu tiap 60 dtk.
- Job/outbox memakai token sesi hidup aktor pemicu (`run_as_sub`); tanpa token → `needs_login` + `resume-posting`.
- Aktor = `prodplan.actor.id` (akun ESB); SoD = dua akun ESB berbeda.
- Provisioning identitas ke Odoo (`provision.py`) di belakang `PRODPLAN_ODOO_PROVISION_ENABLED=false`, non-blocking.
- Env baru: `PRODPLAN_ESB_COMPANY_CODES` (wajib, `pb=<companyCode ESB>`), `PRODPLAN_ESB_ROLE_PLANNER`,
  `PRODPLAN_ESB_ROLE_WAREHOUSE`, `PRODPLAN_ESB_DOC_ACCESS`, `PRODPLAN_ODOO_*`. Dihapus: `PRODPLAN_ESB_USER_<BRAND>`,
  `PRODPLAN_ESB_PASSWORD_<BRAND>_FILE`, `PRODPLAN_SOURCE_LOCATIONS`.

## Mode pratinjau (A3, G72)
`PRODPLAN_AUTH_MODE=insight` (default `esb` = perilaku di atas): identitas dari sesi Insight lewat asersi `ppa3` (uid
Odoo + peran PP), ESB dibaca dengan akun service per brand (`PRODPLAN_ESB_READ_USER_PB` +
`/run/secrets/prodplan_esb_read_password_pb`, klien `allow_write=False`), tanpa tulis apa pun ke ESB (posting 403
`preview_mode`, worker outbox tidak jalan, start ditolak bila `PRODPLAN_WRITE_ENABLED=true`). G72 menambah MOQ per produk
pesanan, atribut bahan + saran repack, permintaan dari forecast pesanan toko, dan CLI `import-attributes`. Kontrak:
`docs/04` §30.18; ADR-051 §9 (Proposed); skema `infra/postgres/init/30-prodplan-g72.sql`. **Dibangun G72 (prodplan, insight-web, view
ClickHouse §30.18.5, overlay + gerbang enkripsi); teruji di container, belum di ESB nyata.**
- Env mode `insight`: `PRODPLAN_AUTH_MODE`, `PRODPLAN_ESB_READ_USER_PB` (wajib),
  `PRODPLAN_ESB_READ_PASSWORD_PB_FILE` (default `/run/secrets/prodplan_esb_read_password_pb`),
  `PRODPLAN_SOURCE_LOCATIONS` (opsional, format §30.3). Mode `esb` mengabaikan ketiganya (log `ignored_preview_env`).
- Cek start: `preview_write_conflict`, `preview_provision_conflict`, `preview_brand_not_allowed` (hanya `pb`), `secret_*`.
- CLI: `python -m efn_prodplan import-attributes --brand pb [--force] [--dry-run] <csv|->` (stdout hitungan saja).

## Tujuan
Planner CK PB menyusun rencana produksi: permintaan (impor PR + manual) → ledakan BOM multi-level → kebutuhan bahan
(kemasan utuh + usulan batch tambahan) → usulan transfer → persetujuan kepala gudang (SoD) → posting dokumen transfer
dan produksi ke ESB lewat outbox. Rencana disimpan di PostgreSQL `efn_prodplan` (sumber kebenaran), bukan ClickHouse.

## Menjalankan
- `python -m efn_prodplan serve` — satu proses: API `127.0.0.1:8080` (di belakang ghostunnel `prodplan-tls` :8443) +
  thread worker job + worker outbox + purge harian 02:00 WIB.
- `python -m efn_prodplan check-config` — validasi env/secret tanpa ESB/PG (exit 2 bila tidak valid).
- `PRODPLAN_ENABLED` bukan `true` → `/healthz` 200, `/readyz` 200 `disabled`, `/v1/*` 503, tanpa ESB/PG; proses tidak exit.
- Test: `pip install -r requirements-dev.txt && ruff check . && pytest` (integrasi PG: set `PRODPLAN_TEST_DSN`).

## Modul
| Modul | Isi |
|---|---|
| `config.py` | env §30.3 fail-closed; `PROD_WRITE_UNLOCKED = False` (L-250) |
| `esb.py` | klien ESB: allowlist §30.4 sebelum socket, dua base URL, TLS certifi, tanpa redirect/proxy, token bucket, tulis tanpa retry (`EsbNotSent` vs `EsbSentUnknown`), nomor dokumen di-URL-encode |
| `calc.py` | perhitungan murni §30.5 (Decimal) |
| `actor.py` | verifikasi `X-EFN-Actor` `ppa2` §30.17.7 (`ppa1` ditolak) dan `ppa3` §30.18.2 (mode `insight`) |
| `moq.py` | murni §30.18.6: `suggest_moq` (lcm pack/kebutuhan per unit), `repack_advice`, paket per permintaan |
| `service_account.py` | mode `insight`: token akun service per brand (`allow_write=False`, login ulang sekali, jeda 60 dtk), identitas Odoo → aktor |
| `attributes.py` | parser CSV murni + upsert `pack_rule` untuk CLI `import-attributes` §30.18.8 |
| `session.py` / `access.py` | sesi memori + login/lockout + pemetaan izin ESB → peran/cabang/akses dokumen |
| `provision.py` | provisioning identitas ESB ke Odoo (mTLS, antrean memori, flag default mati) |
| `workflow.py` | mesin status rencana, SoD, gerbang posting, galat API |
| `payloads.py` | body ESB kedua mode + marker `pp:<12hex>` |
| `outbox.py` | worker outbox §30.9 (rekonsiliasi GET, tanpa POST ulang otomatis) |
| `jobs.py` | job `pr_import`/`calculate`, katalog BOM (header `/product/bom/{bomID}`, cache 15 menit) |
| `service.py` / `api.py` | endpoint §30.8 (stdlib `ThreadingHTTPServer`, tanpa framework) + `GET /v1/boms` |
| `store.py` | psycopg 3, TLS verify-full CA internal, purge §30.10 (audit lewat fungsi SECURITY DEFINER) |

## Risiko yang dimitigasi
R-S23 (tulis ke environment salah: allowlist host+path, kunci kode production, `allow_write` per klien), R-O15 (dokumen
produksi langsung Authorized: SoD dua orang, digest pratinjau, `PRODPLAN_POST_MAX_DOCS`, DELETE terurut), R-T23 (stok
basi: umur snapshot saat submit/posting), R-O10 (beban ESB: token bucket 2 req/dtk, `PRODPLAN_JOB_MAX_CALLS`), R-S17
(akun admin: password terpisah dari esb-extract), R-S18 (kunci `prodplan_assert_key` terpisah dari kunci sesi Insight).

## Belum / keterbatasan
- Belum diuji end-to-end ke staging ESB maupun PostgreSQL nyata (test unit memakai ESB/store palsu).
- Bentuk respons ESB yang belum terbukti: field nomor PR di list (`purchaseRequestNum` diasumsikan), arti `subtitution`
  di BOM detail (baris bernilai 1 dianggap bahan pengganti dan dilewati), `uomName` di `GET /product`, mode `standard`
  (Q-PP3). `GET /product/branch-stock` diizinkan tetapi belum dipakai (stok sumber dibaca lewat BOM detail per lokasi).
- Indeks BOM = satu GET header per BOM Assembly aktif (di-cache 15 menit) — panggilan awal bisa ratusan.
- Replika tunggal (cache `jti` + rate limit + sesi ESB di memori; restart = semua pengguna login ulang, L-260).
- §30.17 belum diuji ke ESB staging: bentuk `/user/access` dan `/branch/list/user` dari uji lead (fixture disamarkan);
  body `/json/2` provisioning Odoo belum terverifikasi; akun ESB kedua untuk uji SoD belum ada (Q-PP17).
- §30.18 (G72): `ppa3` byte-exact dengan insight-web hanya dicek lewat vektor bersama (test_ppa3.py <-> prodplan-token-v3.test.ts;
  tidak ada uji lintas-proses HTTP); akun baca ESB khusus
  belum ada; location CKWH 38 (Q-PPA3-2) belum diketahui — cabang 38 diberi `limitations` `preview_doc_kind_unverified`;
  test integrasi migrasi 30 hanya jalan dengan `PRODPLAN_TEST_ADMIN_DSN` + `PRODPLAN_TEST_THROWAWAY=1`.
