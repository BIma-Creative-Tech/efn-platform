# Laporan Agent: efn-architect — Paket Kerja Fase 0 "Fondasi & Keputusan"

- **Tanggal:** 2026-10-05
- **Lingkup tulis:** hanya `docs/`. Tidak ada kode aplikasi yang diubah.

## Ringkasan (untuk manajemen)
21 ADR sekarang tersedia (semua **Proposed**), plus koreksi FSD, audit modul Odoo CE 19 yang diverifikasi langsung ke GitHub, dan template TCO 3 tahun. Tujuh keputusan perlu ditandatangani dalam 2 minggu agar Fase 1 tidak terblokir. Dua keputusan (MGM dan keranjang lintas PT) butuh konsultan pajak/legal eksternal dan harus dimulai sekarang walaupun baru dipakai di bulan ke-6 sampai ke-8.

## File yang dibuat / diubah

| File | Keterangan |
|---|---|
| `docs/decisions/ADR-002` … `ADR-016` | D-01..D-16 (D-09 → ADR-001 yang sudah ada; ADR-009 dipakai untuk D-08) |
| `docs/decisions/ADR-017-otp-saat-pos-offline.md` | §3.2, opsi (a) |
| `docs/decisions/ADR-018-kitting-manufacture-bom.md` | §3.1 |
| `docs/decisions/ADR-019-unified-cart-merchant-of-record.md` | §3.3 — holding sebagai agen penagih, penjual tetap per PT |
| `docs/decisions/ADR-020-loyalty-ledger-platform-postgresql.md` | ledger tunggal di PG platform (docs/04 §3.4) |
| `docs/decisions/ADR-021-baseline-odoo-ce19-vs-18.md` | **Tambahan** (di luar permintaan): R-T04 meminta keputusan versi di minggu 1, dan audit menemukan OCA/pos 19.0 hanya punya 4 modul |
| `docs/decisions/README.md` | Indeks, pemilik keputusan (PO/Finance/Legal/IT), urutan tanda tangan 3 gelombang |
| `docs/05_FSD_CORRECTIONS.md` | K-01..K-07 (Asli → Masalah → Mermaid → Dampak kode) |
| `docs/06_ODOO_CE19_MODULE_AUDIT.md` | 27 kebutuhan, status terverifikasi/indikasi/belum |
| `docs/07_TCO_TEMPLATE.md` | TCO 3 tahun, ±Rp6,07–12,23 M (asumsi) |
| `docs/02_TARGET_ARCHITECTURE.md` (**diedit**) | (1) referensi `ADR-004` untuk OTP offline → `ADR-017`; (2) §3.2 worker tidak lagi `POST loyalty earn` ke Odoo, melainkan `loyalty.earn.requested` → ledger BFF (konsisten dengan docs/04 & ADR-020); (3) §3.4 label "Merchant of Record" → "agen penagih, penjual tetap tiap PT" (ADR-019) |

## Keputusan yang butuh tanda tangan klien (paling mendesak)
1. **ADR-001** satu DB multi-company — PO + Finance + IT.
2. **ADR-021** baseline Odoo 19 (gate PoC 2 minggu) — IT.
3. **ADR-018** kitting Manufacture BoM (R-T01, skor 20) — PO + Ops CK + Finance.
4. **ADR-017** OTP offline opsi (a) (R-T02, skor 20) — PO + Ops Outlet + Finance.
5. **ADR-004** 4 node + lokasi data Indonesia — IT + Finance + DPO.
6. **ADR-005** re-phasing 12 bulan — Direksi + Finance.
7. **ADR-013** KDS custom, booking ditunda — PO + Ops F&B.
Mulai sekarang (lead time eksternal): **ADR-019** (opini pajak PB1/PPN & agen penagih) dan **ADR-009** (simulasi Finance + legal sign-off MGM).

## Temuan teknis penting untuk agent lain
- **`scripts/fetch-oca.sh` tidak lengkap:** `mis_builder` 19.0 bergantung pada `report_xlsx` (OCA/reporting-engine) dan `date_range` (OCA/server-ux) yang tidak diambil → instalasi `mis_builder` akan gagal. → efn-odoo-engineer / efn-devsecops-engineer.
- `services/odoo/oca/README.md` keliru: `stock_picking_batch` adalah modul **CE**, bukan OCA; OCA/l10n-indonesia branch 19.0 **kosong**.
- KDS (`pos_preparation_display`) dan booking (`pos_appointment`) **404 di CE 19.0** dan tidak ada di OCA → `efn_pos_kds` custom.
- `purchase_sale_stock_inter_company` tidak ada di OCA/multi-company 19.0 → sinkron picking inter-company harus diuji di PoC.
- `payment_xendit` ada di CE 19.0; `payment_midtrans` tidak.
- `l10n_id_efaktur_coretax` dan `l10n_id/models/qris_transaction.py` ada di CE 19.0.
- Usulan tambahan skema ledger (ADR-020): kolom `company_code` dan `expires_at` — perlu diputuskan sebelum `infra/postgres/init/02-platform-loyalty.sql` final (efn-bff-engineer).

## Yang belum terverifikasi
- Status **Enterprise** (KDS, booking, inter-company rules, konsolidasi, IoT) hanya **indikasi** — repo `odoo/enterprise` privat.
- Tidak ada instalasi nyata: POS offline 19.0, koneksi printer dapur tanpa IoT, sinkron stok inter-company OCA, template pajak `l10n_id` (PB1), alur QRIS, FEFO di POS, customer display, timbangan.
- Fitur split settlement Xendit untuk multi-PT (ADR-016/019) — klaim vendor, belum dicek kontrak.
- Tarif WhatsApp dari **sumber sekunder** (BSP: Qontak, Gupshup), bukan halaman resmi Meta.
- Semua angka biaya infra, SDM, payment fee, GPU di TCO = asumsi; validasi dengan vendor/HR.
- Sintaks Mermaid tidak dirender/diuji (tidak ada tooling di mesin ini).

---

# Gelombang 3 — Enkripsi, akses Odoo, least privilege, model tim agent, UU PDP (2026-10-05)

Bekerja di bawah `efn-lead`. Batas file dipatuhi: `docs/decisions/**`, `docs/02`, `docs/03` (§2.1 arsitektur keamanan saja), `docs/compliance/**`, `docs/09`, laporan ini. `docs/04` **tidak** diubah (usulan di bawah).

## Ringkasan (untuk manajemen)
Instruksi "enkripsi di setiap transaksi data" kini punya keputusan lengkap (ADR-022): CA internal sederhana tanpa server tambahan, TLS terverifikasi di setiap hop, enkripsi nomor HP/IP di aplikasi, disk server, foto, backup, dan gudang data. Odoo ditutup dari internet dan hanya dapat diakses lewat WireGuard dengan 2FA (ADR-023). Setiap aplikasi mendapat akun sendiri (ADR-024). Dokumen UU PDP (inventaris data, hak subjek data, consent, respons kebocoran 72 jam) siap direview DPO/Legal. Biaya lisensi Rp0; biaya utama = tenaga ±4–5 minggu lintas agent dan router WireGuard per outlet.

## File dibuat / diubah
| File | Keterangan |
|---|---|
| `docs/decisions/ADR-022-enkripsi-in-transit-at-rest.md` (baru) | Ditandai instruksi klien wajib. 15 hop + 7 penyimpanan; PKI A1 (root offline, intermediate per env dengan nameConstraints, leaf 90 hari via `deploy.sh`) vs step-ca vs Vault; ghostunnel; AES-GCM vs pgcrypto vs TDE; matriks kunci & rotasi; dampak performa/biaya; tabel **Pengecualian terdaftar** (kosong) + kriteria |
| `docs/decisions/ADR-023-akses-odoo-via-wireguard.md` (baru) | Entrypoint Traefik `wg-https`; router outlet (B1) + klien laptop (B2); ACME DNS-01 untuk host internal; subnet outlet terisolasi; 2FA `auth_totp.policy=employee_required`; perilaku offline; dampak ke ADR-017 |
| `docs/decisions/ADR-024-least-privilege-kredensial-per-service.md` (baru) | Ringkas; melengkapi user ClickHouse & user teknis Odoo + API key |
| `docs/decisions/ADR-025-model-operasi-tim-agent.md` (baru) | Lead + spesialis + functional-first + kontrak dulu |
| `docs/09_AGENT_OPERATING_MODEL.md` (baru) | Mermaid alur lead → functional → engineer → QA → security; batas file per agent; DoD per gelombang; cara interaksi user (`claude --agent efn-lead`) |
| `docs/compliance/PDP_DATA_INVENTORY.md` (baru) | Data per tabel/kolom/bucket/queue/log/pihak ketiga, dasar pemrosesan, retensi usulan, status enkripsi |
| `docs/compliance/PDP_DSAR_DESIGN.md` (baru) | Akses/koreksi/hapus akun & poin, SLA, endpoint BFF usulan, tabel `dsar_request`, alur tombstone lintas store |
| `docs/compliance/PDP_CONSENT.md` (baru) | Consent lokasi & marketing, tabel `platform.consent` append-only, endpoint, perilaku "buang koordinat tanpa consent" |
| `docs/compliance/PDP_BREACH_RESPONSE.md` (baru) | Peran (IC, DPO, Legal…), linimasa 72 jam, penilaian wajib-lapor, template subjek & lembaga; teknis ditautkan ke `docs/runbooks/` |
| `docs/02_TARGET_ARCHITECTURE.md` (diedit) | Catatan revisi v2; context diagram (WireGuard); §3.1 member dari partner (SEC-07); §3.2 event v2 tanpa HP mentah; §5 ditulis ulang: diagram zona TLS/WireGuard, tabel zona, kredensial per service, event v2 |
| `docs/03_DEVSECOPS_PIPELINE.md` (diedit) | §2.1 baru "Arsitektur keamanan runtime" + gate pipeline usulan; daftar secret tidak disentuh |
| `docs/decisions/README.md` (diedit) | Indeks 022–025, Gelombang 1-S (keamanan) dalam urutan tanda tangan |
| `docs/decisions/ADR-004-...md` (diedit, 1 kalimat) | Alasan WAL-G vs pgBackRest diperbarui (MinIO kini HTTPS; WAL-G tetap dipilih) — permintaan devsecops |

## Keputusan yang butuh tanda tangan klien
1. **ADR-022** (instruksi klien, wajib): opsi PKI A1; pemegang brankas kunci (Q-E1); syarat pengadaan VPS: AES-NI + dukungan LUKS unlock jarak jauh (Q-E2); PII Odoo tidak dienkripsi per kolom (Q-E3); cakupan mTLS (Q-E4).
2. **ADR-023**: anggaran router WireGuard per outlet (±Rp1,5–3 jt, indikatif), siapa memasang (Q-W2), jumlah outlet (Q-W1), internet/4G outlet (Q-55), user Odoo eksternal (Q-W3).
3. **ADR-024**: pemegang kredensial break-glass.
4. **ADR-025**: apakah perubahan kontrak butuh persetujuan manusia sebelum gelombang.
5. **UU PDP (DPO + Legal + Finance)**: penetapan DPO (Q-P1), retensi 10 tahun dokumen transaksi & ledger (Q-P2), batas usia (Q-P3), transfer lintas negara Meta/Cloudflare + DPIA Price Hunter (Q-P4), poin hangus saat hapus akun, masa tenggang 7 hari & SLA 14 hari.

## Usulan perubahan kontrak `docs/04` (untuk lead)
1. **§7.2 key ring PII**: ganti secret tunggal `pii_encryption_key` dengan `pii_encryption_keys` (baris `ver:base64`, versi aktif = tertinggi) atau tambah env `PII_ACTIVE_KEY_VERSION`; byte versi ciphertext = versi kunci. Tanpa ini rotasi kunci PII tidak bisa tanpa downtime.
2. **§7.3 ClickHouse**: tambah user `efn_etl` (INSERT `efn_dwh`), `efn_text2sql` (SELECT view whitelist, `readonly=2`), `efn_metabase` (SELECT view), `efn_exporter`; secret per user. Tambah secret `member_hash_pepper` (turunan, untuk ETL — SEC-16) dan `minio_kms_key`, `clickhouse_disk_key`.
3. **§7.1 PKI**: jelaskan rantai root offline → intermediate per env → leaf 90 hari; `efn_ca_crt` = bundle root+intermediate; entrypoint Traefik `wg-https` + sertifikat ACME DNS-01 untuk host yang diakses manusia via WireGuard (`erp.`, `ops.`, `bi.`); app di balik ghostunnel wajib bind `127.0.0.1`; exporter metrik via `web.config.file` (mTLS).
4. **§4 event baru** `privacy.erasure.requested` / `privacy.erasure.completed` (payload di `PDP_DSAR_DESIGN.md` §6) — perlu keputusan bagaimana Odoo menemukan partner (hitung `member_hash` di Odoo vs BFF mengirim `partner_id`).
5. **§3 endpoint baru**: `/v1/me/data`, `/v1/me/reauth`, `PATCH /v1/me`, `/v1/me/phone-change`, `DELETE /v1/me`, `/v1/me/delete/cancel`, `/v1/me/requests`, `/v1/me/consents[/:purpose]`, `/internal/v1/dsar/*`; §3.3 Market Scout: koordinat dibuang tanpa consent aktif + dibulatkan 4 desimal di server.
6. **§5 tabel baru**: `platform.consent` (append-only, grant INSERT/SELECT saja) dan `platform.dsar_request`.
7. **§1 (pertimbangan)**: JWT `sub` = nomor HP berarti cookie & token membawa PII; usulkan `sub` = id member opak (UUID) dengan pemetaan di tabel member terenkripsi. Bukan blocker, tapi lebih murah diubah sekarang.
8. Kecil: kunci rate-limit Redis `otp:login:ip:<ip>` membawa IP mentah — pertimbangkan hash IP (pseudonim, TTL pendek sudah membatasi).
9. Header `docs/04` masih bertuliskan "(v1)" padahal berisi bagian v2.

## Temuan untuk agent lain
- **devsecops**: isi tabel "Pengecualian terdaftar" ADR-022 bila ada hop tanpa TLS (kandidat yang perlu dicek: cAdvisor → ghostunnel; exporter tanpa exporter-toolkit; healthcheck internal); runbook usulan `pki-issue-rotate.md`, `luks-unlock.md`, `pii-key-rotation.md`, `wireguard-peer-onboarding.md`, `outlet-tunnel-down.md`, `security-incident.md`; lifecycle MinIO 365 hari `market-scout`; alert `EfnOutletTunnelDown`; middleware `internal-only` tanpa `ipStrategy.depth` untuk entrypoint WireGuard.
- **efn-odoo-functional**: `auth_totp` + `auth_totp_mail` dengan `auth_totp.policy = employee_required` di `efn_setup_*`; konfirmasi alur buka sesi POS oleh user ber-2FA + pergantian kasir via PIN `pos_hr`; nilai field standar untuk opt-out marketing (mailing blacklist) sebelum ada kode consent di POS.
- **efn-bff-engineer**: key ring PII, job purge retensi (`otp_audit` 90 h, `outbox` 7 h, `processed_message` 30 h, anonimisasi `price_hunter_report` 12 bln), endpoint DSAR/consent setelah kontrak diperbarui.
- **efn-data-ai-engineer**: kolom `TTL` 24 bulan untuk pseudonim di ClickHouse; encrypted disk untuk `competitor_prices`/`loyalty_events`; consumer `privacy.erasure.requested`.

## Terverifikasi / belum terverifikasi
- **Terverifikasi (sumber primer, branch 19.0):** `addons/auth_totp` (LGPL-3, auto_install, 2FA memblokir RPC password → perlu API key) dan `addons/auth_totp_mail/models/res_config_settings.py` (`auth_totp_policy` → `ir.config_parameter` `auth_totp.policy`, nilai `employee_required`/`all_required`). Modul `auth_totp_mail_enforce` **tidak ada** di 19.0 (sudah digabung).
- **Belum terverifikasi:** nomor pasal UU PDP (5–13, 20, 46, 53, 56) dan tenggat 3×24 jam untuk hak akses — wajib dicek Legal; harga router & layanan zero-trust (indikatif); overhead performa (perkiraan, belum diukur); dukungan LUKS/AES-NI vendor VPS; perilaku POS 19 saat tunnel putus di tengah sesi (asumsi sama dengan offline biasa — uji di PoC); nama/struktur field Odoo di inventaris PDP (menunggu fit-gap); Mermaid tidak dirender.

---

# Gelombang 5 — Keputusan klien 6 Okt 2026: kustodi, WireGuard open source, payment, pajak, PDP (2026-10-06)

Bekerja di bawah `efn-lead`. Batas file dipatuhi: `docs/decisions/**`, `docs/compliance/**`, `docs/02`, `docs/07`, laporan ini. `docs/04` **tidak** diubah (usulan di bawah).

## Ringkasan (untuk manajemen)
Keputusan klien dicatat apa adanya: kunci hanya dipegang Superadmin dan mTLS sesuai rekomendasi (ADR-022, ditandai "Diputuskan klien 6 Okt 2026"; sisanya tetap Proposed). WireGuard sudah open source — biaya Rp1,5–3 jt sebelumnya adalah router; kini default **Rp0** (aplikasi WireGuard resmi di perangkat kasir) untuk outlet ≤ 3 perangkat dan **±Rp0,4–0,9 jt** (router OpenWrt) untuk outlet besar. Payment gateway dibuat netral vendor (ADR-026); pajak PB1 per kota & harga include/exclude diatur di Odoo, bukan di kode (ADR-027). Kebijakan UU PDP belum diputuskan klien; dokumen kepatuhan memakai default usulan dan kini selaras dengan kontrak.

## File dibuat / diubah
| File | Keterangan |
|---|---|
| `docs/decisions/ADR-022-enkripsi-in-transit-at-rest.md` (diedit) | Status: kustodi = Superadmin & mTLS = rekomendasi "Diputuskan klien 6 Okt 2026"; root CA dipegang peran Superadmin; bagian baru **Kustodi kunci**: risiko bus factor (R-K1..K3) + mitigasi **rekomendasi** (≥ 2 orang Superadmin, salinan offline tersegel di 2 lokasi, Shamir 2-dari-3 untuk root CA & kunci PII, prosedur pewarisan, uji pemulihan 2×/tahun, break-glass); Q-E1/Q-E4 ditandai terjawab, turunan Q-E1a/b/c |
| `docs/decisions/ADR-023-akses-odoo-via-wireguard.md` (ditulis ulang) | Opsi B-a klien resmi di perangkat (Rp0), B-b OpenWrt (Rp0 router lama / ±Rp0,4–0,9 jt baru), B-c Raspberry Pi/mini-PC (±Rp1,2–3,5 jt), pembanding MikroTik; manajemen peer D1 `wg`+`gen-peer.sh` (default) vs Headscale (BSD-3) vs NetBird (BSD-3 + AGPLv3 server); trade-off per perangkat (Android POS, KDS, kiosk, printer ePOS, EDC); tabel biaya per skenario outlet; kontrol Always-on VPN; split DNS; Q-W4/Q-W5 baru |
| `docs/decisions/ADR-026-payment-gateway-agnostic.md` (baru) | Abstraksi `PaymentGateway`, adapter mock/xendit/midtrans (nonaktif), POS QRIS via BFF + `efn_gateway`, tanpa data kartu, kriteria vendor berbobot (fee, split multi-PT, QRIS dinamis, sandbox, SLA, lokasi data, rekonsiliasi), dampak ADR-016/019 |
| `docs/decisions/ADR-027-pajak-configurable-pb1-per-kota.md` (baru) | Pajak per kota + fiscal position per outlet (`pos.config.default_fiscal_position_id`), `price_include_override`, `iface_tax_included`; tanpa tarif di kode; peran konsultan pajak; Super-App menampilkan pajak hasil Odoo via BFF |
| `docs/decisions/ADR-028-captcha-altcha-self-hosted.md` (baru) | ALTCHA (MIT, terverifikasi) vs Turnstile/reCAPTCHA/hCaptcha — alasan PDP |
| `docs/decisions/ADR-029-identitas-member-opak.md` (baru) | JWT `sub` = UUID `platform.member.id` |
| `docs/decisions/ADR-016-...md`, `ADR-019-...md` (diedit, header) | ADR-016: vendor ditunda, Xendit = kandidat; ADR-019: tautan ADR-026/027 |
| `docs/decisions/README.md` (diedit) | Pembaruan 6 Okt, indeks 026–029, **urutan tanda tangan yang tersisa** |
| `docs/compliance/PDP_DATA_INVENTORY.md` (ditulis ulang v2) | Tabel `member`, `consent` (member_id), `dsar_request`, `payment_intent`, `res.partner.efn_member_hash`, Redis (SEC-24, ALTCHA), retensi default §8.4 bertanda "menunggu DPO", GitHub = bukan data pelanggan; Q-P6..P8 |
| `docs/compliance/PDP_DSAR_DESIGN.md` (ditulis ulang v2) | Endpoint kontrak vs usulan, tabel kontrak, alur: platform → Odoo pull (`/v1/pos/privacy/erasures`) → ClickHouse via ETL + `privacy.erasure.completed`; retensi default |
| `docs/compliance/PDP_CONSENT.md` (diedit) | Catatan penyelarasan: kontrak §8.4 menang (purpose `location`/`marketing`, `member_id`, `version`) |
| `docs/compliance/PDP_TRANSFER_LINTAS_NEGARA.md` (baru) | Pemroses Meta, Cloudflare (dekripsi TLS di edge), payment (kelak), GitHub (kode saja), data mengalir, opsi mitigasi (Local Storage WA, DNS-only CF, DPA), default sementara, Q-T1..T6 |
| `docs/02_TARGET_ARCHITECTURE.md` (diedit) | Catatan revisi v3; label gateway "vendor belum ditentukan"; zona outlet: klien WG / OpenWrt |
| `docs/07_TCO_TEMPLATE.md` (diedit) | §3 J baru: biaya konektivitas WireGuard per opsi + contoh 20 outlet (Rp3,2–7,2 jt vs Rp30–60 jt asumsi lama); §E vendor belum ditentukan |

## Keputusan yang masih terbuka untuk klien
1. **ADR-022**: jumlah orang Superadmin (rekomendasi ≥ 2), Shamir 2-dari-3 & pemegang share ketiga, lokasi salinan offline kedua (Q-E1a/b/c); PKI A1; Q-E2; Q-E3.
2. **ADR-023**: pola per outlet (B-a/B-b) — butuh jumlah perangkat yang membuka Odoo per outlet (Q-W1), model Android POS (Q-W4), model router yang ada (Q-55).
3. **ADR-026/016**: siapa & kapan penawaran vendor; QRIS POS lewat gateway atau QRIS statis/EDC bank (Q-PG2).
4. **ADR-027**: daftar kota + tarif (konsultan pajak), include/exclude per brand (Q-22), take-away & service charge.
5. **UU PDP (belum diputuskan)**: DPO, retensi (Q-P1..P8), transfer lintas negara (Q-T1..T6).

## Usulan perubahan kontrak `docs/04` (untuk lead)
1. §8.2: `member.member_ref_enc` NOT NULL bertentangan dengan anonimisasi §8.4 → NULLABLE bila `deleted_at IS NOT NULL`.
2. §8.4: definisikan nilai `dsar_request.status` & `type`; tambah kolom `reason`; retensi `dsar_request` (usulan 5 tahun).
3. §8.4: tombstone `member_hash` di ledger/report setelah hapus akun — keputusan DPO (Q-P6).
4. §8.4 retensi foto 90 hari ≠ implementasi `minio-init.sh` 365 hari → tugas devsecops.
5. Endpoint usulan belum di kontrak: `PATCH /v1/me`, `POST /v1/me/phone-change`, `/internal/v1/dsar/*`.
6. ADR-027: endpoint BFF katalog/quote yang mengembalikan harga, label pajak, dan pajak hasil hitung Odoo (Super-App tidak menghitung pajak).
7. §8.4 consent: pertimbangkan `text_sha256`.
8. §7.4: tegaskan dua pola outlet (klien di perangkat `/32` vs router `/29`) dan blok `/json/2` (SEC-22).

## Temuan untuk agent lain
- **devsecops**: runbook `key-custody.md` memuat rekomendasi Shamir/salinan tersegel/pewarisan (bila disetujui); `wireguard-peer-onboarding.md` untuk B-a (Android Always-on VPN, Windows service) & B-b (OpenWrt); `gen-peer.sh --pubkey`; DNS klien `10.88.0.1` vs `hosts`; lifecycle foto 90 hari.
- **efn-odoo-functional**: `docs/08` F-02 tambah pajak per kota + fiscal position per outlet (+ varian take-away); F-21 menjadi Custom (`efn_gateway`) karena qris.online tidak dipakai default; PoC penyesuaian harga include→exclude di POS 19.
- **efn-bff-engineer**: adapter payment, ALTCHA, member UUID, DSAR (lihat kontrak §8).

## Terverifikasi / belum terverifikasi
- **Terverifikasi (sumber primer, 6 Okt 2026):** Headscale = BSD-3-Clause (LICENSE) dan ruang lingkup "single tailnet … personal use, or a small open-source organisation" (README); NetBird = BSD-3-Clause kecuali `management/`, `signal/`, `relay/` = AGPLv3 (README); wireguard-android = Apache-2.0 (COPYING); ALTCHA = MIT (repo); Odoo 19.0: `account.tax.price_include_override`, `original_tax_ids`, `fiscal_position_ids`; `account.fiscal.position` (`auto_apply`, `country_id`, `state_ids`, `zip_from/to`, `tax_ids`, tidak ada model `account.fiscal.position.tax`); `pos.config.default_fiscal_position_id`, `fiscal_position_ids`, `iface_tax_included`.
- **Belum terverifikasi:** semua harga perangkat (indikatif — validasi vendor); `wireguard.com` tidak dapat diakses dari lingkungan ini (daftar platform klien dari pengetahuan umum); dukungan OpenWrt untuk router outlet; Always-on VPN di Android POS bermerek; WA Cloud API Local Storage Indonesia (hanya sumber sekunder BSP); Cloudflare Data Localization Suite untuk Indonesia; tarif PBJT/PB1 per Perda; penyesuaian harga include→exclude di POS 19; nomor pasal UU PDP; Mermaid tidak dirender.

# Gelombang 8 — Sumber image & masa depan object storage (2026-10-06)

Pemicu: devsecops G7.3 no. 1 (image `minio/minio` & `minio/mc` hilang dari Docker Hub, Quay wajib login; build sementara dari tag source `RELEASE.2025-10-15T17-29-55Z`).

## Ringkasan (untuk manajemen)
MinIO community resmi ditinggalkan vendornya (repo diarsipkan April 2026). Build kami saat ini masih mengandung beberapa celah keamanan **High** yang hanya ditambal di produk berbayar MinIO. Rekomendasi: pakai **SILO**, fork komunitas yang aktif dan sudah menambal celah tersebut, tetap kami bangun dan tandatangani sendiri (±2–3 hari, Rp0). Tambahkan filter pengaman di depan storage (±2–3 hari) dan uji coba **SeaweedFS** 5 hari sebagai jalur keluar. Butuh tanda tangan IT + Security sebelum staging publik.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-030-sumber-image-object-storage.md` | **Baru** (Proposed): kronologi status MinIO, tabel CVE yang tidak ditambal, 8 kandidat (status quo, SILO, SeaweedFS, Garage, Ceph RGW, Versity, AIStor, RustFS) × 10 kebutuhan, biaya/waktu, rekomendasi jangka pendek & menengah, pemicu tinjauan, daftar sumber & klaim belum terverifikasi |
| `docs/decisions/README.md` | Indeks ADR-030, catatan gelombang 8, urutan tanda tangan 4a |

## Keputusan yang butuh tanda tangan klien
- **ADR-030 Q-OS1** terima fork komunitas tanpa SLA (SILO) untuk Fase 0–1; **Q-OS2** anggaran PoC SeaweedFS 5 hari; **Q-OS3** object lock `pg-backup` → COMPLIANCE 15 hari selama SN-2026-015 belum difix (tidak bisa dibatalkan siapa pun); **Q-OS4** filestore Odoo tetap di disk lokal Fase 0–1; **Q-OS5** target backup off-site yang mendukung object lock.

## Temuan teknis penting untuk agent lain
- **devsecops (mendesak):** build `RELEASE.2025-10-15` rentan CVE-2026-41145 & -40344 (tulis objek tanpa secret, cukup access key ID), CVE-2026-34204 (rusak metadata SSE → objek backup tak terbaca), CVE-2026-39414 (DoS S3 Select), dan SN-2026-015 (principal mana pun bisa menghapus retensi GOVERNANCE `pg-backup`; belum difix di mana pun). Tindakan: (1) ganti sumber build ke `github.com/pgsty/silo` tag `RELEASE.2026-09-16T00-00-00Z` + `pgsty/mc` (cek versi Go di `go.mod`, kemungkinan > 1.24); (2) filter L7 di depan storage (daftar header/aksi di ADR-030 Keputusan 2); (3) access key acak sebagai secret; (4) uji upgrade in-place volume dev lama.
- **QA:** checklist kesesuaian di ADR-030 Keputusan 1 dipakai untuk SILO dan PoC SeaweedFS; tambah uji negatif: `PUT ?retention` + `x-amz-bypass-governance-retention` oleh efn-bff harus ditolak.
- **bff / data-ai:** jangan memakai admin API MinIO dari aplikasi; tetap S3 API standar. Perlu dicek apakah minio-js 8.x / minio-py 7.2.x mengirim `STREAMING-UNSIGNED-PAYLOAD-TRAILER` (menentukan filter L7).
- **lead:** usulan risiko baru **R-S13** (komponen inti ditinggalkan/berganti lisensi upstream) untuk `docs/01`; `docs/04 §7.3` perlu catatan access key = secret.
- **efn-odoo-functional:** bila filestore kelak ke object storage, fit-gap OCA `fs_attachment_s3`/`fs_storage` (ada di OCA/storage 19.0).

## Terverifikasi / belum terverifikasi
- **Terverifikasi (sumber primer, 6 Okt 2026):** `minio/minio` archived (`pushed_at 2026-04-24`), README "no longer maintained / source code only", tag terakhir `RELEASE.2025-10-15T17-29-55Z`; advisory GHSA untuk CVE-2026-41145/40344/34204/39414/42600/33322/33419 dengan fix hanya di AIStor; `minio/mc` archived 14 Jul 2026; `minio-js` aktif (Apache-2.0); `pgsty/silo` aktif, AGPL-3.0, rilis 2026-09-16, rename 2026-08-06; SILO Security Chronicle mencatat fix CVE di atas (2026-04-17 / 2026-06-18) dan SN-2026-015 belum difix; Garage: tanpa versioning/object lock/SSE/bucket policy, TLS S3 via reverse proxy; SeaweedFS (Apache-2.0, 4.48) mendokumentasikan SSE-S3/KMS/C, object lock, lifecycle tanpa transition, bucket policy; Ceph RGW SSE-S3 hanya via Vault; Versity v1.8.0 Apache-2.0; RustFS 1.0.0 (16 Sep 2026); AIStor Free = proprietary, standalone, tanpa hak modifikasi/redistribusi; OCA/storage 19.0 memuat `fs_attachment_s3`, `fs_storage`.
- **Belum terverifikasi:** SN-2026-015 berlaku di upstream (klaim SILO); kompatibilitas drop-in & upgrade in-place SILO; versi Go build SILO; perilaku header trailer di SDK/WAL-G; fitur SeaweedFS/Versity di stack EFN; tanggal pasti hilangnya Docker Hub/Quay anonim (sekunder + runtime); harga AIStor Enterprise; isi penuh lisensi AIStor Free; jumlah maintainer aktif SILO (disimpulkan dari daftar kontributor).

# Gelombang 10 — Tanpa dependency modul Odoo pihak ketiga (2026-10-06)

Pemicu: instruksi klien 6 Okt 2026 — *"pengembangan ini tidak ingin memiliki ketergantungan dengan OCA, tambahkan satu reference lagi dari Cybrosys, modul gap akan dikembangkan sendiri menyesuaikan kebutuhan, perlakukan vendor sebagai reference."*

## Ringkasan (untuk manajemen)
Odoo kini hanya berisi modul standar Community 19 dan modul buatan EFN (`efn_*`). OCA dan Cybrosys menjadi contoh desain, tidak dipasang dan kodenya tidak disalin. Akibatnya audit log, inter-company, dan laporan keuangan/konsolidasi harus dibangun sendiri atau dipindah ke Metabase: **±10–16 minggu-engineer (±Rp50–145 jt)**, Fase 1 berisiko mundur 2–4 minggu tanpa engineer tambahan. Keuntungannya: tidak ada lagi patch darurat atas kode pihak lain (seperti bug audit log OCA di Odoo 19), build tidak mengambil kode dari internet, dan lisensi seragam LGPL-3.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-031-tanpa-dependency-modul-odoo-pihak-ketiga.md` | **Baru** — status "Diputuskan klien 6 Okt 2026" (prinsip), rincian Proposed. Konteks + 6 bukti risiko, 4 opsi, alur fit-gap baru (Mermaid), panduan lisensi & clean implementation (boleh/dilarang, proses dua peran, format bagian "Referensi" README, konsekuensi bila kode AGPL/LGPL/OPL-1 tersalin), 11 kebutuhan eks-OCA dengan estimasi, biaya/jadwal, dampak ke kode per agent, Q-V1..Q-V6, usulan R-T13 |
| `docs/decisions/ADR-015-penamaan-modul-efn-oca-first.md` | Header: *superseded-in-part* oleh ADR-031; penamaan `efn_*` tetap |
| `docs/decisions/ADR-021-baseline-odoo-ce19-vs-18.md` | Catatan: alasan "modul OCA kunci 19.0" gugur, keputusan CE 19 tetap; gate PoC tanpa OCA |
| `docs/06_ODOO_CE19_MODULE_AUDIT.md` | Ditulis ulang: kolom "Referensi (OCA / Cybrosys) — tidak dipasang", +3 baris (ekspor XLSX, laporan POS, filestore), §2 katalog referensi terverifikasi (pengganti daftar `fetch-oca.sh`), §3 backlog direvisi |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | Catatan "Diperbarui ADR-031" di D-10, D-15, §3.4, §3.6, R-T04, R-L08, R-S10, tabel stack (2 baris) |
| `LICENSES.md` | OCA dihapus dari komponen yang di-deploy; `efn_*` = LGPL-3; bagian kebijakan referensi (OCA/Cybrosys/OPL-1); MinIO → SILO |
| `docs/decisions/README.md` | Catatan gelombang 10, indeks ADR-031, status ADR-015, urutan tanda tangan 4b |

## Keputusan yang butuh tanda tangan klien
- **Q-V2** lisensi semua `efn_*` = LGPL-3. **Q-V4** anggaran ±Rp50–145 jt + pilihan: Fase 1 mundur 2–4 minggu **atau** 1 Odoo engineer kontrak 2 bulan. **Q-V3 (Finance)** laporan keuangan per PT: (a) pivot + ekspor XLSX + Metabase (1 minggu) atau (b) `efn_account_reports` di Odoo (4–6 minggu). **Q-V1** boleh memasang modul referensi di sandbox studi terisolasi (default: tidak). **Q-V5** larangan hanya untuk addon Odoo, bukan pustaka Python/JS (rekomendasi). **Q-V6** vendor referensi selain OCA/Cybrosys.

## Temuan untuk agent lain (lewat efn-lead)
- **efn-odoo-functional:** revisi `docs/08` (kategori O dihapus → S/E/C; F-03, F-16, F-17, F-19, F-01, F-04, F-07, F-10) dan spesifikasi `efn_audit` + `efn_intercompany` di §4 dengan bagian Referensi; prinsip di header `docs/08` masih "CE → OCA → custom".
- **efn-odoo-engineer:** `efn_audit` menggantikan `efn_setup_audit` + `patches.py`; ganti rujukan `auditlog.log` di `efn_privacy` (model + test) dan `efn_pos_otp_gate/tests/test_partner_phone_lock.py`; README `efn_kitting`, `efn_setup_mrp`, `efn_setup_security` masih merujuk OCA.
- **efn-devsecops-engineer:** hapus `scripts/fetch-oca.sh`, `services/odoo/oca/`, langkah fetch + pengecualian `efn_setup_audit` di `.github/workflows/ci.yml` (baris ±209–240), cek `addons_path` di Dockerfile/`odoo.conf.tpl`; tambah gerbang CI daftar-putih `depends` (CE 19 + `efn_*`); evaluasi alat cek kemiripan kode lintas-repo.
- **efn-data-ai-engineer:** mart konsolidasi GL per company + eliminasi inter-company (menggantikan `mis_builder`).
- **lead:** dokumen yang masih menyebut OCA sebagai komponen dan belum diedit gelombang ini: `docs/02` (diagram "Inter-company OCA", alur CK), `docs/07` baris "Rp0 CE/OCA" (+ tambahan SDM), ADR-001/010/013/018, `docs/05`, `docs/09`, `docs/testing/*`. Usulan risiko **R-T13** (kapasitas & retensi Odoo engineer) untuk register.

## Terverifikasi / belum terverifikasi
- **Terverifikasi (sumber primer, 6 Okt 2026):** CybroAddons: branch 8.0–20.0 + `saas-19.4`, default 19.0, push 2026-10-05, lisensi repo `null`; manifest 19.0: `pos_kitchen_screen_odoo` 19.0.1.0.0 LGPL-3, `user_audit` 19.0.1.0.0 LGPL-3, `inter_company_synchronization` 19.0.1.0.0 AGPL-3 (README: SO/PO saja), `advanced_loyalty_management` 19.0.1.0.0 LGPL-3, `base_accounting_kit` 19.0.3.3.1 LGPL-3, `dynamic_accounts_report` 19.0.1.1.2 LGPL-3, `base_account_budget` 19.0.1.0.2 LGPL-3, `cybrosys_support_client` 19.0.1.0.1 LGPL-3, `pos_book_order` 19.0.1.0.0 AGPL-3, `pos_auto_lot_selection` 19.0.1.0.1 AGPL-3, `pos_automated_manufacturing` 19.0.1.0.0 LGPL-3, `advanced_pos_reports` 19.0.1.0.1 LGPL-3, `pos_analysis_report` 19.0.1.0.0 LGPL-3, `advanced_excel_reports` 19.0.1.0.0 LGPL-3, `excel_report_designer` 19.0.1.0.0 AGPL-3, `odoo_queue_manager` 19.0.1.0.0 AGPL-3 (antrean pelanggan); 404 di 19.0: `kitchen_screen`, `pos_restaurant_table_booking`, `account_reports_xlsx`. apps.odoo.com: `account_reports_xlsx` 19.0 OPL-1 USD 22,40; `pos_kitchen_screen_odoo` LGPL-3 versi 15–19. OCA 19.0: `auditlog` 19.0.2.0.0 AGPL-3 (belum naik versi), `account_financial_report` 19.0.0.0.26 AGPL-3, `queue_job` 19.0.2.1.5 LGPL-3. CE 19.0: `web/controllers/export.py` `ExcelExport` + `/web/export/xlsx`.
- **Belum terverifikasi (G10):** daftar lengkap modul CybroAddons 19.0 (tree API terpotong); padanan Cybrosys untuk QC intake, multi-company share, inter-company invoice, booking meja; cakupan old/new value `user_audit`; panggilan jaringan `cybrosys_support_client`; lisensi OCA/pos 19.0, `base_multi_company`, `product_multi_company`, OCA/storage; apakah bug ORM auditlog sudah diperbaiki di commit 19.0 tanpa menaikkan versi; semua estimasi minggu-engineer (asumsi arsitek, perlu validasi Odoo engineer senior, Q-53); alat cek kemiripan kode; Mermaid tidak dirender.

# Gelombang 12 — Dokumentasi kepatuhan (sisa SEC-11/SEC-40), runbook insiden, status ADR (2026-10-06)

Basis: `d61faf0`, review r4 (SEC-11 partial, SEC-38 open, SEC-40 partial), `docs/04` v3.8, laporan Gelombang 8–11.

## Ringkasan (untuk manajemen)
Dokumen kepatuhan kini mengikuti kondisi sistem yang sebenarnya: daftar data pribadi (RoPA) mencatat log audit Odoo, cache tanpa nomor HP, dan penyimpanan baru. Ada runbook insiden keamanan yang menghubungkan alarm otomatis dengan langkah penanganan dan kewajiban lapor 3×24 jam UU PDP. Ringkasan satu halaman untuk manajemen tersedia di `docs/STATUS_MANAJEMEN.md`. Keputusan terpenting yang masih terbuka: penunjukan DPO, jumlah Superadmin, persetujuan SILO, dan anggaran modul buatan sendiri.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v3**: kolom dasar pemrosesan + akses per item; `member` (baris dihapus saat erasure), `consent` (ip_enc NULL, baris yatim), `dsar_request` (CHECK hash aktif), tombstone acak, `payment_intent` (data pribadi tidak langsung), retensi aktual dari `app-config.ts` (outbox/processed **14/14 h**, v2 salah 7/30), Redis key HMAC + challenge login terenkripsi (SEC-24 ditutup), `efn.audit.log` (masking, 730/min 365, log kontrol tanpa batas, grup auditor lintas PT), sink Loki 400 h, salinan audit ClickHouse (sedang dibangun), bukti smoke log bebas HP, SILO/s3-gateway, WAL-G 14 full. Q-P9..Q-P11 baru |
| `docs/runbooks/security-incident.md` | **Baru**: peran, alur Mermaid, sumber deteksi (alert nyata dari `alert-rules.yml` + `loki-rules`), severity S1–S3, containment per vektor (tautan runbook yang ada), forensik (Loki, sink, `efn.audit.log`, ClickHouse, PITR), notifikasi PDP, celah jujur |
| `docs/compliance/PDP_BREACH_RESPONSE.md` | Tautan ke runbook baru |
| `docs/decisions/ADR-022-…md` | Status implementasi; **E12 dipersempit** (bukan ditutup penuh, lihat bawah); tabel hop baru T9a/T9b s3-gateway, T12a Loki→Alertmanager mTLS, T12b sink audit, S3a root acak, S8 salinan audit |
| `docs/decisions/ADR-030-…md` | Bagian "Status implementasi" (SILO, s3-gateway, SEC-41 terkonfirmasi lalu fixed, access key/root acak, sisa) |
| `docs/decisions/README.md` | Catatan G12; tabel gabungan **keputusan klien terbuka** (Q-P*, Q-E*, Q-OS*, Q-V*, Q-W*, Q-T*, Q-3/4/6/8/22/49, Q-K1 kasir buat pelanggan) dengan default & yang diblokir |
| `docs/02_TARGET_ARCHITECTURE.md` | v4: diagram konteks/layer/zona dengan s3-gateway + SILO (network `objstore`), `efn_intercompany`/`efn_audit` menggantikan OCA, §5.5 baru (alur audit + sink + ClickHouse), catatan kredensial |
| `docs/STATUS_MANAJEMEN.md` | **Baru**: ringkasan satu halaman non-teknis |

## Temuan saat menulis (koreksi atas brief)
- **E12 tidak tertutup penuh**: ocr-worker `/metrics` masih mTLS tanpa allowlist CN (`services/ai-ocr-worker/efn_ocr/metrics.py:7-9`). E12 dipersempit ke satu endpoint, penutupan ±0,5 hari devsecops (sidecar ghostunnel `--allow-cn=prometheus`).
- **Alert burst 403 s3-gateway belum ada**: runbook memakai query LogQL manual. Usulan alert `EfnS3GatewayDeniedBurst` untuk devsecops (label service Promtail perlu dicek).
- Konflik desain salinan audit ClickHouse append-only vs erasure PII → Q-P9 (usulan: hanya baris non-pribadi, atau DELETE terkontrol yang dicatat).
- `consent`/`dsar_request` belum punya job retensi (tidak mendesak; retensi 5 th).

## Usulan perubahan `docs/04` (milik lead)
1. §8.4 retensi: tambah `outbox`/`processed_message` 14 h (kode), log audit Odoo 730 h (min 365, hard-coded), stream Loki `efn_audit_sink` 400 h, Loki umum 30 h, WAL-G 14 full.
2. §8.5 matriks mTLS: baris loki → alertmanager (sudah di §8.15, pindahkan ke matriks) dan catatan ocr-worker `/metrics` tanpa allowlist CN (E12 sisa).
3. §8.11 baris tombstone `sha256("erased:"||request_id)` sudah usang → beri coret/rujuk §8.13 agar tidak dibaca sebagai kontrak.
4. §8.8 "auditlog milik partner" → `efn.audit.log` (`_efn_audit_purge_records`).
5. Kontrak salinan audit ClickHouse (nama tabel, user tanpa ALTER/DELETE, `row_hash`, rekonsiliasi) setelah data-AI selesai.
6. Prefix Redis lengkap (`otp:stepup-used:*`, `dsar:receipt-ip:*`, `altcha:ip:*`) + aturan "IP di key wajib HMAC".
7. Usulan runbook index: tambah `security-incident.md` di `docs/runbooks/README.md` (di luar batas file saya).

## Keputusan yang butuh tanda tangan klien
Lihat `docs/decisions/README.md` bagian baru. Baru di gelombang ini: **Q-P9** retensi log audit, **Q-P10** anggota Auditor Data Pribadi Lintas PT, **Q-P11** akun dorman / HP daur ulang (SEC-38), **Q-K1** kasir boleh membuat pelanggan.

## Terverifikasi / belum terverifikasi
- **Terverifikasi (membaca kode/konfigurasi repo):** prefix Redis & `redisKeyHash` (`auth.service.ts`, `dsar.service.ts`, `dsar-receipt.service.ts`), field `m` terenkripsi (`otp.service.ts:64-66`), retensi BFF (`app-config.ts:671-691`, `retention.service.ts`), erasure menghapus `member` + `consent.ip_enc` NULL (`erasure.service.ts:127,180,188`), `RETAIN_FULL=14`, ILM 90 h (`minio-init.sh`), Loki 720h/9600h, daftar alert (`alert-rules.yml`, `loki-rules/efn-audit-sink.yml`), ocr-worker metrics tanpa CN allowlist.
- **Dari laporan agent (tidak saya jalankan):** smoke 108/108, log bebas HP, SEC-41 runtime, sink audit nyata, upgrade in-place SILO.
- **Belum terverifikasi:** kode salinan audit ClickHouse (data-AI); label Promtail untuk s3-gateway di query LogQL; nomor pasal UU PDP; semua hal staging/produksi (LUKS, `log_parameter_max_length`, efn-deploy di host); Mermaid tidak dirender.

# Gelombang 14 — Inventaris PDP v4 (data G13/G13c), keputusan pilot, status manajemen (2026-10-07)

Basis: `0e8a1ff`, review r7 (syarat GO no. 5, SEC-65 & SEC-11 Partial), `docs/04` §9 v4.0–4.3, laporan agent G13/13b/13c. Hanya dokumen; tidak ada kode diubah, tidak ada commit.

## Ringkasan (untuk manajemen)
Daftar data pribadi kini mencakup semua data fitur poin di kasir, sehingga syarat GO pilot no. 5 terpenuhi. Indeks keputusan memuat 7 syarat GO beserta pemiliknya dan 10 pertanyaan pilot. Ringkasan manajemen diperbarui ke status Fase 1. Penghambat utama pilot adalah server staging dan batas poin dari Finance. Ada satu temuan baru yang harus diputuskan **sebelum impor saldo poin lama** (Q-P13).

## File diubah
| File | Perubahan |
|---|---|
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v4**: §2.1a (`loyalty_reservation` 30 h, `loyalty_pos_earn` 400 h, `erasure_suppression` tag HMAC 90 h + risiko uji keanggotaan, entri ledger `pos_*`/`migration_opening`, endpoint migrasi), §2.2a (`efn.pos.otp.challenge.purpose`, `efn.pos.loyalty.reservation` 400 h, `efn.pos.loyalty.outbox` tanpa payload/tanpa GC, `efn.audit.log` kontrol akses SEC-49), §2.4 (`fact_pos_payment`, stok, price index, `fact_gl_line` tanpa partner/tanpa TTL, salinan audit ter-redaksi + `row_hash`, TTL 10 th), §2.6 (stream Loki `efn_loyalty`, `efn_audit_anchor`, `host-journal` 400 h; Metabase), kolom Erasure, matriks retensi, Q-P12..Q-P14 |
| `docs/decisions/README.md` | Catatan G14; tabel **Syarat GO pilot loyalty** (G-1..G-7, pemilik, status); keputusan terbuka: Q-13 + P-1..P-10, Q-P12..Q-P14; Q-P9 diperbarui |
| `docs/STATUS_MANAJEMEN.md` | Ditulis ulang untuk Fase 1: apa yang jalan, status 7 syarat GO, risiko, 8 kebutuhan dari manajemen, biaya |

## Temuan saat menulis (untuk lead)
1. **(usulan Low, R-L01) `source_ref` migrasi = id sistem lama** (template `06_saldo_poin_awal_bff.csv`). Nilai ini masuk ke `loyalty_ledger.source_ref` + `idempotency_key`. Erasure tidak menyentuhnya, dan `efn_bff` memang tidak punya UPDATE pada kolom itu. ETL menyalinnya ke ClickHouse `loyalty_events`, lalu nilai yang sama juga dicatat di Loki `EFN_LOYALTY_MIGRATION` (400 h). Akibatnya, bila sistem lama masih menyimpan pemetaan id ↔ HP, jaminan SEC-31 "tidak dapat ditautkan" gugur untuk member hasil migrasi.
   - Usulan: validator E-25 + README template mewajibkan `source_ref` opak (HMAC dengan kunci batch yang dimusnahkan setelah rekonsiliasi). Biaya ±0,5 hari.
   - Harus diputuskan sebelum impor pertama, karena ledger tidak bisa diubah (Q-P13).
   - Diteruskan ke security-reviewer untuk diklasifikasi.
2. **Outbox Odoo `efn.pos.loyalty.outbox` tanpa retensi** (tidak ada `@api.autovacuum`). Usulan: hapus baris selesai setelah 400 h (Q-P14), ±0,5 hari odoo-engineer.
3. **Metabase menyimpan kredensial koneksi ClickHouse tanpa enkripsi aplikasi** selama `MB_ENCRYPTION_SECRET_KEY` belum diset (SEC-64 Open). Saat ini hanya terlindung LUKS/WAL-G.
4. Komentar `erasure.service.ts:179` rusak (dua komentar tergabung) dan menyebut reservasi "berisi member_ref_enc". Ini bertentangan dengan skema `05-*.sql`. Perlu dirapikan oleh bff-engineer (kosmetik).
5. Template migrasi menulis `source = migration` / `migration:<source_ref>`, sedangkan kode memakai `migration_opening`. README template perlu disamakan (functional).
6. Salinan audit ClickHouse ternyata sudah me-redaksi nilai pribadi (`audit.py` `line_copy_row`/`is_log_personal`). Konflik Q-P9(c) dari v3 tertutup secara desain. Residu: uid karyawan disimpan 10 th, dan `line_hash` atas nilai berentropi rendah bisa dikonfirmasi lewat tebakan.

## Keputusan yang butuh tanda tangan klien (baru/diperbarui)
- **Q-13** batas poin & parameter: Finance (syarat GO G-2).
- **P-1..P-10**: toko pilot, Q-27 peran kasir, PPN poin, sumber migrasi, dan seterusnya.
- **Q-P13** `source_ref` opak: DPO + Finance, sebelum impor saldo.
- **Q-P12** retensi `erasure_suppression`.
- **Q-P14** retensi outbox Odoo & Metabase.
- Daftar nama Superadmin (G-3).
- Supervisor peninjau harian & on-call (G-4).

## Terverifikasi / belum terverifikasi
- **Terverifikasi dengan membaca repo:**
  - skema `05/06-*.sql` (kolom, grant, retensi);
  - `app-config.ts:781,896,919,923` (default 90/24 jam/30/400);
  - `erasure.service.ts:166-181,242-252`;
  - `erasure-suppression.ts`;
  - `loyalty-anomaly.ts` (field tanpa PII);
  - model Odoo `efn.pos.loyalty.reservation` (autovacuum 400/min 30) dan `outbox` (tanpa GC, payload tidak disimpan), ACL `ir.model.access.csv`;
  - `efn.pos.otp.challenge.purpose` (30 h);
  - `loki.yml` (4 stream 9600h);
  - `03-gl-audit.sql` (tanpa `partner_id`), `04-fase1-marts.sql`, `clickhouse-init.sh` (TTL 5 th / audit 10 th / GL tanpa TTL), `metabase-access.sql`;
  - `services/etl/efn_etl/audit.py` (redaksi);
  - `jobs.py:123` (`source_ref` disalin).
- **Dari laporan agent (tidak saya jalankan):** smoke 153/153, erasure G13c (d), uji 497 Metabase, log bebas HP.
- **Belum terverifikasi:**
  - retensi riwayat query Metabase OSS v0.52.4;
  - job retensi reservasi/earn di runtime;
  - `host-journal` di host nyata;
  - nomor pasal UU PDP;
  - apakah sistem lama klien memakai id yang dapat dipetakan ke HP (bergantung P-9).

# Gelombang 15 — Inventaris PDP v5 (F&B/KDS, recon, near-miss), ADR-032/033, syarat GO KDS (2026-10-09)

Basis: `39f6074`, review r8 (SEC-72, SEC-74, SEC-75, SEC-77, SEC-79, syarat GO KDS 1–8), laporan G14/G15 odoo-engineer, devsecops, data-AI, odoo-functional, `docs/08` §7. Hanya dokumen; tidak ada kode diubah, tidak ada commit.

## Ringkasan (untuk manajemen)
Daftar data pribadi kini mencakup layar dapur dan hasil pencocokan poin. Keduanya tanpa identitas pelanggan; satu-satunya celah adalah catatan dapur yang diketik bebas oleh kasir, dan celah ini ditangani dengan SOP. Near-miss log dev (nomor fiktif) dicatat di register baru. Dua keputusan baru menunggu klien: QR order dari ponsel (ADR-032, rekomendasi kiosk dulu) dan model akun tablet dapur (ADR-033, rekomendasi akun internal tersandbox untuk pilot). Indeks keputusan memuat 8 syarat GO KDS beserta statusnya.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v5**: ringkasan v5; §1 kategori operasional dapur / akun perangkat / hasil rekonsiliasi; §2.2b baru (`efn.kds.ticket(.line)` 90 h tanpa PII/harga + risiko `internal_note`/`note` teks bebas, `efn.kds.station`, akun perangkat tersandbox, `pos.session.efn_kds_listener_user_ids`, flag `pos.order`, kunci self-order); §2.4 `loyalty_recon_run/finding` (400 h, sampel id numerik) + kolom sink/jangkar `audit_recon_run`; §2.6 redaksi G15 + uji CI, koreksi klaim "0 baris HP", `EFN_KDS_TICKET_FAILED`, `etl_recon`, `mac` sink sudah di-wire; §2.7 tablet KDS & kiosk; §3 matriks; **Q-P15, Q-P16**; §5; **§6 register near-miss** (NM-2026-01 = SEC-72) |
| `docs/decisions/ADR-032-qr-order-dari-ponsel.md` | **Baru, Proposed**: A kiosk (pilot) / B Super-App + BFF E-27 (draf kontrak API + RPC + queue `fnb.order.status_changed`) / C `pos_self_order` mobile ditolak (ADR-023) / D Wi-Fi tamu ditolak; Q-QR1..Q-QR5 |
| `docs/decisions/ADR-033-akun-perangkat-kds.md` | **Baru, Proposed**: A user internal + allowlist + sandbox `ir.rule` (pilot) / B user share (spike sebelum outlet ke-2) / C token URL ditolak / D akun bersama ditolak; Q-KD1..Q-KD4 |
| `docs/decisions/README.md` | Catatan G15; indeks ADR-032/033 (total 33); urutan tanda tangan 4c; **Syarat GO pilot KDS K-1..K-8** + status G15; keputusan terbuka P-11..P-18, Q-QR, Q-KD, Q-P15/16; G-6 → selesai (`ci.yml:317` = 20) |
| `docs/STATUS_MANAJEMEN.md` | Ditulis ulang per 9 Okt: Fase 1 + Fase 2 (KDS siap pilot bersyarat), tabel 8 syarat, risiko, kebutuhan manajemen, biaya |

## Temuan saat menulis (untuk lead)
1. **Catatan dapur = data kesehatan potensial.** Catatan seperti "alergi kacang" yang dikaitkan dengan orang dapat tergolong data spesifik (kesehatan). Mitigasi saat ini hanya SOP. Masking teknis memakai `audit_policy.mask_free_text` (±0,5–1 hari odoo-engineer) tidak menangkap nama orang; tercatat di Q-P15.
2. **Tidak ada stream Loki `efn_kds`.** `EFN_KDS_TICKET_FAILED` masuk stream umum 30 h dan rule alert belum ada. Inventaris mencatat keadaan sebenarnya (devsecops G16).
3. **ETL tiket KDS → ClickHouse belum ada.** Bila dibuat, `internal_note`/`note` tidak boleh disalin (dicatat di §2.2b).
4. **Q23 asli docs/01** ("siapa yang menutup bill QRIS di meja") berbeda dari Q-23 versi `docs/08` P-17. ADR-032 memakai versi P-17 dan menyebut perbedaannya.
5. `pos.session.efn_kds_listener_user_ids` (uid kasir) tidak dipurge dan ikut umur `pos.session`. Dampaknya kecil (data karyawan, akses manager); dicatat di inventaris.
6. Status syarat K-1..K-8 diambil dari laporan agent G15 dan **belum** di-review ulang security (r9).

## Keputusan yang butuh tanda tangan klien
- **ADR-032 / Q-QR1 (= Q-23, P-17)**: kiosk vs ponsel; Q-QR2..5 bila ponsel.
- **ADR-033 / Q-KD1, Q-KD3**: akun tablet internal tersandbox untuk pilot; pemegang 2FA. Q-KD2/Q-KD4.
- **P-11..P-18**: outlet F&B, stasiun & target menit (Q-19), PB1/SC (P-16), perangkat & printer (Q-24).
- **Q-P15** retensi tiket KDS + SOP catatan; **Q-P16** near-miss (klasifikasi, hapus baris dev, pemilik register).
- Yang lama tetap terbuka: Q-13, Q-P1, Q-P12..Q-P14, server staging.

## Terverifikasi / belum terverifikasi
- **Terverifikasi dengan membaca repo:**
  - `efn_kds_ticket.py` (field, `DEFAULT_RETENTION_DAYS=90`, autovacuum berdasarkan `sent_at`, `NOTE_MAX=500`);
  - `ir.model.access.csv` KDS;
  - `pos_config.py` (`efn_kds_listener_user_ids` ber-`groups` manager);
  - manifest `efn_pos_kds` 19.0.1.1.0 / `efn_setup_pos` 19.0.1.5.0;
  - `05-loyalty-recon.sql` (TTL 400 h, kolom), `metabase-access.sql`, `etl-access.sql`;
  - `promtail.yml` (`etl_recon`, tidak ada `efn_kds`);
  - `ci.yml` (`EFN_TOUR_MIN_TESTS: "20"`, job `promtail-redaction` di `ci-gate`);
  - tidak ada referensi KDS di `efn_privacy`/ETL.
- **Sumber primer:** `odoo/odoo@19.0` `addons/auth_totp_mail/models/res_config_settings.py` → `auth_totp.policy` ∈ {`employee_required`, `all_required`} (dipakai di ADR-033 opsi B).
- **Dari laporan agent (tidak saya jalankan):** 337 unit / tour 20/20, uji runtime sandbox, dry-run & CI redaksi, siklus ETL recon, hitungan near-miss.
- **Belum terverifikasi:**
  - layar KDS untuk user share di 19.0;
  - kiosk 19.0 meminta nama/HP dan menulis `last_order_preparation_change`;
  - upgrade `-u` dari DB lama;
  - harga kiosk/tablet dan estimasi Rupiah E-27 (turunan tarif ADR-031);
  - nomor pasal UU PDP (Pasal 46 dikutip dari r8);
  - Mermaid tidak dirender.

# Gelombang 17 — Kontrak v5.0 Fase 3 (penjualan online Super-App), ADR-034, revisi ADR-019 (2026-10-09)

## Ringkasan (untuk manajemen)
Kontrak penjualan online ditulis lengkap di `docs/04 §10`. Pilot: PT Retail, ambil di 1 toko, bayar sekali lewat QRIS (provider masih `mock`). Odoo tetap sumber harga, pajak, stok, dan faktur, dan tetap tidak terbuka ke internet: BFF hanya memanggil 10 fungsi khusus Odoo lewat jalur internal yang menolak semua fungsi lain. Pekerjaan dibagi ke 5 agent dengan batas file yang jelas. Perkiraan ±6–7 minggu kalender bila paralel (Odoo E-28 ±4–5 minggu adalah jalur kritis). Belum ada keputusan klien atas Q-ON1..Q-ON13; semua angka PLACEHOLDER dan configurable.

## File dibuat / diubah
| File | Isi |
|---|---|
| `docs/04_SERVICE_CONTRACTS.md` | Judul → v5.0; **§10 baru** (10.1 prinsip & default pilot, 10.2 identitas, 10.3 API pelanggan: katalog/stok/gambar, cart Redis, quote, checkout `Idempotency-Key` + `accept_total`, status/daftar/batal, kode ambil, peta error K-ON5; 10.4 transport json2 + `odoo-rpc-gateway` + 10 metode + **delta E-28** §10.4.4; 10.5 event Odoo → BFF K-ON1 (service key + HMAC + replay + `seq`); 10.6 saga: state order & bagian (Mermaid), sequence, kunci idempotensi K-ON3, timeout/bayar terlambat/rekonsiliasi, kompensasi & refund per bagian; 10.7 payment `purpose`/porsi K-ON4/`refund()`; 10.8 tabel BFF + retensi + DSAR; 10.9 queue; 10.10 kredensial; 10.11 metrik & alert; 10.12 keamanan; 10.13 env; 10.14 ditunda/belum terverifikasi; **10.15 Paket kerja G17**). §1–§9 hanya ditambah rujukan (akhir §7.3, §8.3). |
| `docs/decisions/ADR-034-kanal-online-bff-json2-terfilter.md` | **Baru, Proposed**: kanal (website_sale / BFF+E-28 / ORM generik / portal), transport (xmlrpc-jsonrpc / json2 / controller custom), katalog (proxy / pull / push); keputusan B + json2 + pull; konsekuensi, biaya, usulan R-T15 |
| `docs/decisions/ADR-019-unified-cart-merchant-of-record.md` | Catatan revisi 9 Okt: A1 default pilot, A2 `account_payment_interco` PoC setelah opini pajak, C bila gateway split; desain wajib 5–8 (porsi, refund per bagian, Q-ON2, Q-ON9). Status tetap Proposed |
| `docs/decisions/README.md` | Catatan G17, indeks ADR-034 (total 34), urutan tanda tangan 8/8a, **tabel Q-ON1..Q-ON13** + pertanyaan IT (masa key) & Finance (poin online) |
| `docs/02_TARGET_ARCHITECTURE.md` | Baris revisi v5; diagram §3.4 diganti sesuai kontrak (tanpa klaim keputusan klien) |

## Keputusan teknis kunci (usulan architect, dalam batas keputusan lead)
1. **Bagian per kanal** (`channel_code`), bukan per `company_code`: F&B/brand kelak = kanal baru tanpa breaking change. `checkout_ref` = `order_id`, `platform_order_ref` = `part_id` (satu per SO).
2. **Router internal `odoo-rpc-gateway`** (HAProxy, pola `s3-gateway`): mTLS CN `api-gateway`, POST ke **10 path persis** (bukan wildcard `efn.online.*` — wildcard akan meloloskan `action_efn_ready` dll.), DB header dipaksa, cookie dibuang. 3 metode UI staf tetap lewat web client WireGuard.
3. **Kode ambil**: dibuat BFF, AES-GCM di BFF (harus bisa ditampilkan ulang), **hash KDF lambat di Odoo** (mengubah spec E-28 Char(8) polos), endpoint terpisah `GET /v1/orders/:id/pickup-code` agar polling status tidak membawanya.
4. **Event Odoo → BFF = service key + HMAC body (secret baru `odoo_online_event_hmac`)** agar replay window bermakna; `seq` per order untuk menolak event basi; 404/409 final.
5. **Bayar terlambat tidak memanggil `mark_paid`** (mencegah race dengan pembatalan); langsung refund gateway penuh.
6. **Checkout sinkron sampai place + intent** (pelanggan menunggu ≤ ±10 s), sisanya async lewat 4 queue baru: `order.paid`, `order.unpaid_closed`, `order.compensate`, `order.refund.requested` (+ `notify.push` yang ada); timeout lewat sweeper DB (RabbitMQ tanpa delayed plugin).
7. Delta E-28 lain: error `UserError("efn_online:<kode>")`, cancel ref tak dikenal → `absent`, context dibersihkan kecuali `lang`, `payment_timeout_minutes` default 25 (BFF 15 + margin).
8. Gateway interface + `refund()` (mock saja; vendor → `manual_required`) dan `portions` (siap ADR-019 opsi C).

## Hal yang butuh keputusan lead
- **L-1** Setujui delta E-28 §10.4.4 (terutama hash kode ambil & HMAC event) — mengubah spesifikasi functional docs/08 §8.3; functional perlu diberi tahu.
- **L-2** Secret baru `odoo_online_event_hmac` vs cukup service key yang ada (tanpa replay window bermakna).
- **L-3** Refund CS pilot lewat **CLI BFF** (tanpa UI) — cukup untuk pilot?
- **L-4** DSAR: `DELETE /v1/me` ditolak `409 open_online_orders` selama ada pesanan dibayar yang belum selesai (alternatif: tetap hapus, pelanggan kehilangan akses kode ambil).
- **L-5** Retensi usulan (tautan member 730 hari, event 180 hari, baris keuangan 10 th) → masuk paket DPO; inventaris PDP versi berikut dijadwalkan setelah implementasi.
- **L-6** Usulan risiko **R-T15** (API key kanal kedaluwarsa → checkout berhenti) ke register docs/01; R-T13 di docs/01 terpakai dua kali (perlu dinomori ulang oleh pemilik register).
- **L-7** Paket kerja: frontend dapat mulai paralel dengan mock BFF; BFF memerlukan mock Odoo json2 di Jest sampai E-28 tersedia.

## Keputusan yang butuh tanda tangan klien
ADR-034 (arsitektur kanal; IT + Security + PO), ADR-019 revisi (A1/A2/C; Finance + Tax + Legal), Q-ON1..Q-ON13 (tabel di `docs/decisions/README.md`), masa berlaku & pemegang rotasi API key kanal (IT), poin online (Finance).

## Terverifikasi / belum terverifikasi
- **Terverifikasi dengan membaca repo:** `services/api-gateway/src/payments/**` (transisi monoton, `expired→paid` diterima, nominal beda tidak diubah, `simulate` dev-only, adapter vendor eksperimental), `03-platform-v3.sql` (DDL `payment_intent`, CHECK `company_code`/`method`), `02-platform-loyalty.sql` (`outbox`), `common/amqp/queues.ts` (queue & argumen DLQ), `infra/rabbitmq/rabbitmq-entrypoint.sh` (definitions broker), `docker-compose.yml` (`odoo-tls --allow-cn=traefik,blackbox-exporter`; router Traefik `api` publik kecuali `/v1/pos`, `/internal`, `/metrics`, webhook POST), `infra/s3-gateway/README.md` (pola filter L7 + pelajaran SEC-41), `superapp-web/lib/request-guard.ts` (`isSameOrigin`), `lib/mock-catalog.ts`/`CartDemo` (masih mock).
- **Dari docs/08 §8 (functional, tidak saya ulang verifikasi di source):** temuan #36–#45, bentuk 10 metode E-28, `api_key_duration` default 1 hari.
- **Belum terverifikasi:** status HTTP error `/json/2` per exception di 19.0; perlu/tidaknya `X-Odoo-Database`; CryptContext/pbkdf2 dari addon untuk hash kode ambil; `x-delivery-limit` pada versi RabbitMQ yang dipin; deprecation XML-RPC/JSON-RPC di 19.0 (dari dokumentasi Odoo, bukan source); estimasi minggu-engineer BFF/frontend/devsecops (asumsi architect); Mermaid tidak dirender. Tidak ada kode/test yang dijalankan.

# Gelombang 17 penutup — Inventaris PDP v6 (belanja online), status manajemen, governance SEC-111, keputusan 10 Okt (2026-10-10)

## Ringkasan (untuk manajemen)
Daftar data pribadi kini mencakup belanja online. Tambahan data pribadinya kecil: riwayat pesanan yang ditautkan ke akun lewat kode acak. Odoo tidak menerima identitas pembeli, dan kode ambil dihapus setelah pesanan selesai. Masa simpan masih usulan dan butuh keputusan DPO (Q-P17..Q-P21). Aturan "pembatal pesanan di Odoo ≠ penyetuju refund" kini tertulis lengkap dengan prosedur review akses bulanan, dan dicatat sebagai risiko R-S14. Keputusan pemilik proyek 10 Okt (kapasitas opsi B, bahasa id_ID ditunda) dicatat; ADR-034 tetap Proposed.

## File diubah
| File | Isi |
|---|---|
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v6**: ringkasan v6, penanda ⚠ DPO; §1 lima kategori online; **§2.1b** tabel BFF online (tautan `member_id` 730 h, baris keuangan 10 th, `pickup_code_enc` K + AAD per bagian, `qr_string` 1 h, `online_refund.initiated_by` = identitas karyawan, `online_admin_audit` tanpa retensi, event 180 h, katalog non-PII); **§2.2c** Odoo online tanpa PII (partner generik, `pickup_code_hash` KDF dikosongkan saat final, alasan batal di chatter, wizard tanpa simpan kode); §2.3 bucket `catalog`; §2.6 Redis `cart:*`/`oq:*`/`ocat:stk:*`/rate limit IP ter-HMAC, queue `order.*`, Loki `efn_online` (30 h) & `host-efn-online-cs` (400 h), log gateway; §2.7 browser, staf toko, Meta (template online tanpa parameter), payment gateway; §3 matriks; **Q-P17..Q-P21**; §5; §6 **INFO-2026-01** (kutipan fixture di laporan agent, bukan PII/secret) |
| `docs/STATUS_MANAJEMEN.md` | Ditulis ulang per 10 Okt: Fase 3 (fitur, smoke 267/0, review GO merge, online mati di prod), keputusan PP-1/PP-2, 7 syarat aktivasi + pemilik, Q-ON1..Q-ON13, risiko, permintaan ke manajemen, biaya, langkah berikutnya |
| `docs/runbooks/online-orders.md` | §CLI CS: approver bukan Sales Manager; **bagian baru `#sec-111`**: aturan 1–5, register peran di luar repo, review akses bulanan (perintah `getent`/`comm` + SQL read-only Sales Manager efektif via grup implied), tindak lanjut pelanggaran, retensi berkas review 13 bulan. (Bagian sizing diperbarui paralel oleh devsecops, tidak saya ubah.) |
| `docs/runbooks/key-custody.md` | §2 Peran: operator/approver CS online, larangan rangkap Sales Manager ↔ `efn-cs-approver`, Superadmin sebaiknya bukan approver rutin |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | **R-T15** (API key kanal kedaluwarsa, L-6); **R-S14** (SEC-111, kontrol prosedural, backlog peta `odoo_uid ↔ akun host`); R-T13 ganda (React Native) dinomori ulang **R-T16** (tidak ada rujukan lain) |
| `docs/decisions/README.md` | Catatan 10 Okt; baris ADR-034 (tetap Proposed); bagian **Keputusan pemilik proyek 10 Okt** (PP-1 sizing B, PP-2 id_ID ditunda); **Syarat aktivasi produksi online A-1..A-7** + pemilik; tabel UU PDP v6 Q-P17..Q-P21; baris sizing di tabel Fase 3 ditandai diputuskan |

## Keputusan yang dicatat
- **Pemilik proyek 10 Okt 2026:** PP-1 sizing opsi B (`ODOO_WORKERS=6`, `ODOO_RPC_MAXCONN=2`, pool 1 + 1); PP-2 id_ID Odoo tidak diaktifkan. Keduanya keputusan operasional; **ADR-034 tetap Proposed**.

## Butuh keputusan DPO / klien
- **DPO/Legal:**
  - **Q-P17** paket retensi L-5;
  - **Q-P18** penundaan hapus akun L-4 (sah? batas maksimum?);
  - **Q-P19** retensi `online_admin_audit` + SOP alasan tanpa nama pelanggan;
  - **Q-P20** DPA/lokasi/data pembayar payment gateway;
  - **Q-P21** PII pembeli di Odoo bila Q-ON7 = ya.
- **Klien (Superadmin/IT + Finance):** nama Sales Manager Odoo dan approver refund (orang berbeda), saksi review akses bulanan, register peran (di luar repo).
- **Finance + Legal + IT:** vendor payment (A-4).
- **PO/Ops/Finance/Tax:** Q-ON prioritas A.

## Temuan baru (untuk lead)
1. `online_admin_audit` tidak punya job retensi (tak terbatas): masuk Q-P19. Bila DPO memilih angka, kerjanya ±0,5 hari bff-engineer.
2. Erasure tidak menghapus key Redis `cart:<member_id>`. Key tertinggal ≤ 7 hari dengan UUID akun yang sudah dihapus, tanpa identitas lain. Usulan: `DEL` di erasure, ±1 jam bff-engineer (dicatat di Q-P17).
3. Staf Odoo masih bisa **mengetik** PII secara manual di SO online (chatter/catatan). Kontrolnya hanya SOP.

## Terverifikasi / belum terverifikasi
- **Dibaca di repo:**
  - `07-platform-online.sql`;
  - `online.repository.ts` (`retention`, `memberOpenPaidParts`);
  - `online-jobs.service.ts`;
  - `erasure.service.ts` (langkah 6b, SEC-100);
  - `online-privacy.service.ts` (isi export, batas 1.000);
  - `cart-store.ts` (TTL 7 hari, key);
  - `pickup-code.ts` (AAD v2);
  - `notification/templates.ts` (template online tanpa parameter);
  - `haproxy.cfg` (`log-format`);
  - `promtail-journal.yml` (job `host-journal`) dan `loki.yml` (retensi);
  - README `efn_online_order` dan `efn_online_common`/`sale_order` (alasan batal ke chatter);
  - alert `EfnOnlineApiKey*` di rules Prometheus;
  - `.gitleaksignore` dan commit `5e496ef`/`fb1cc9f`.
- **Belum terverifikasi:**
  - nama tabel `res_groups_implied_rel` di DB Odoo 19.0 EFN (ditandai di runbook, wajib dicek di staging);
  - wrapper dan jejak journald di host nyata;
  - job retensi pada data berumur nyata;
  - perbaikan SEC-112 (`32686c3`) dan SEC-110 (working tree, belum di-commit) belum dibaca ulang reviewer;
  - nomor pasal UU PDP;
  - estimasi Q-ON7 ±1–2 minggu (kasar);
  - tidak ada kode/test yang saya jalankan.

---

# Gelombang 18 — Pencatatan keputusan pemilik proyek 10 Okt 2026 (2026-10-10)

- **Lingkup tulis:** hanya `docs/`. Tidak ada kode yang diubah; tidak ada commit/push.

## Ringkasan (untuk manajemen)
Pemilik proyek menjawab semua pertanyaan terbuka (60 butir). Semua jawaban dicatat per ID beserta dampaknya. **8 ADR kini Accepted** (Gelombang 1 + ADR-032 opsi B). Satu ADR baru (**ADR-035**, portal) menunggu tanda tangan. Ada **5 risiko baru**, dan inventaris UU PDP naik ke **v7**. Jawaban memunculkan **28 paket kerja** (±52–79 minggu-engineer). Urutan yang direkomendasikan: pilot ritel dulu (G18–G19), F&B (G20), lalu produksi penuh (G21+).

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/README.md` | Pembaruan G18 di kepala; indeks: 8 Accepted, catatan 10 Okt di 019/020/022/023/027/030/031/033/034, baris ADR-035; urutan tanda tangan per 10 Okt; bagian baru **"Keputusan pemilik proyek 10 Okt 2026 (sesi tanya-jawab)"** (A–F per ID + G "masih menunggu data klien"); semua tabel pertanyaan lama dicoret "terjawab 10 Okt"; catatan pembaruan di syarat GO loyalty/KDS/aktivasi online |
| `ADR-001, 004, 005, 013, 017, 018, 021` | Status **Accepted** (pemilik proyek, 2026-10-10) + catatan penerimaan (001, 004, 005, 013) |
| `ADR-032` | **Accepted — opsi B**; bagian keputusan Q-QR1..Q-QR5 |
| `ADR-019`, `ADR-027` | Catatan 10 Okt (Q-ON9; nilai awal PB1/SC + ⚠ PBJT non-dine-in); status tetap Proposed |
| `ADR-020`, `ADR-022`, `ADR-023`, `ADR-030`, `ADR-031`, `ADR-033`, `ADR-034` | Catatan keputusan 10 Okt di kepala (status tidak dinaikkan kecuali rincian ADR-031 = "diputuskan") |
| `ADR-035-strategi-portal-pelanggan-vendor-franchisee-karyawan.md` | **Baru (Proposed)** |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | Risiko baru **R-B11, R-T17, R-L09, R-L10, R-S15**; R-T15 & R-L04 diperbarui |
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v7**: §0a keputusan DPO/retensi + status kode, kategori baru (rencana), §2.2d PII baru di Odoo & portal, §2.7 transfer, matriks §3, §4 dijawab, §5/§6 |
| `docs/10_RENCANA_GELOMBANG_18_PLUS.md` | **Baru**: 28 paket kerja (W-01..W-28), estimasi, urutan gelombang, alasan |
| `docs/STATUS_MANAJEMEN.md` | Ditulis ulang per keputusan 10 Okt |

## Keputusan yang butuh tanda tangan / konfirmasi
- **ADR-035** (IT + Security + PO), termasuk revisi terbatas ADR-023.
- Formalitas status ADR-030 (IT + Security). Jawaban bisnis sudah ada.
- **Penafsiran yang harus dikonfirmasi lead/Finance:**
  - Q-P7 vs Q-6: baris DWH disimpan 10 th, kolom pseudonim 5 th.
  - Q-V3 = `efn_account_reports` (opsi b).
  - Q-P18: setelah 14 hari erasure tetap jalan.
- **Keputusan lead/PO:**
  - apakah pilot ritel menunggu W-08 (enkripsi PII Odoo) atau berjalan dengan pengecualian sementara;
  - apakah F&B online benar-benar dijalankan bersamaan dengan pilot ritel.

## Temuan saat menulis
1. `ONLINE_ADMIN_AUDIT_RETENTION_DAYS` **sudah** punya job (default 400, maks 3650), sehingga inventaris v6 yang menyebut "tak terbatas" sudah usang. v7 sudah mengoreksinya.
2. Batas atas `ONLINE_PAYMENT_TIMEOUT_SECONDS` di `app-config.ts` = 3600, pas untuk keputusan 1 jam. Bila kelak butuh margin di atas 60 menit, batas config harus dinaikkan.
3. `ERASURE_SUPPRESSION_DAYS` maks 730, jadi 365 tidak perlu perubahan validasi.
4. Q-P21 + Q-E3 bertabrakan dengan pencarian standar Odoo (NPWP/HP terenkripsi tidak bisa dicari teks bebas). Butuh *blind index* dan fit-gap e-Faktur sebelum W-06.
5. P-12 "selain dine-in tidak dikenakan pajak" berisiko terhadap UU HKPD (R-L09). Usulan default konservatif menunggu Finance.
6. Dengan portal vendor, biaya 2FA `all_required` (penghalang ADR-033 opsi B) hilang. Ada risiko baru: user *share* KDS bisa login di host portal. Penangkalnya `efn_portal_guard` berbasis grup.

## Terverifikasi / belum terverifikasi
- **Dibaca di repo:**
  - `app-config.ts` (default retensi & timeout);
  - `online-jobs.service.ts` (job audit admin);
  - `clickhouse-init.sh` (TTL `RETENTION_YEARS`);
  - `docs/04` §9.3 (redeem = baris diskon);
  - `docs/08` §6.5–6.6, §7.6, §8.6–8.7;
  - ADR terkait.
- **Belum terverifikasi:**
  - semua estimasi (perkiraan kasar, tanpa fit-gap);
  - route portal vendor CE 19.0;
  - `auth_totp.policy=all_required` untuk portal di runtime;
  - Coraza/OWASP CRS di HAProxy repo;
  - fitur langganan/embedding Metabase OSS v0.58;
  - TTL kolom ClickHouse pada tabel yang ada;
  - pemodelan service charge sebagai pajak dengan `include_base_amount` di POS 19;
  - aturan PBJT takeaway per Perda (wajib konsultan);
  - nomor pasal UU PDP.

## Gelombang 18 — lanjutan: kontrak privasi L-21, runbook erasure paksa, status PDP v7 (2026-10-10)
Sumber: laporan efn-bff-engineer dan efn-data-ai-engineer, bagian Gelombang 18. Hanya dokumen; tidak ada commit.

| File | Perubahan |
|---|---|
| `docs/04_SERVICE_CONTRACTS.md` | Header v5.1. Isi kontrak baru: L-21 di §10.17, yaitu (a) hapus akun 409 → `?confirm_open_orders=true` → 202 `erasure_deadline`, tunda maks 14 h, eskalasi hari 3/10, lalu erasure paksa; (b) `age_confirmed` 17+; (c) `source_ref` opak; (d) migrasi 08 + env; (e) teks pelanggan menunggu Legal. Penempatan: §3.2 (`age_confirmed`), §8.9 (alur hapus akun), §9.6 setelah K-7 (`source_ref`). §10.8.3: judul "diputuskan 10 Okt", cart dihapus saat erasure, alur DSAR baru. L-4 ditandai "diganti L-21a" |
| `docs/runbooks/online-orders.md` | Bagian baru `#erasure-paksa`: sinyal hari 3/10/14, `online-erasure-pending` → `online-refund --full` (approver menyetujui) / `online-resolve` (cancel hanya approver) / serah terima setelah verifikasi kanal lain. Kode ambil tidak pernah ditampilkan ke CS. Catatan: subcommand wrapper belum ada |
| `docs/compliance/PDP_DATA_INVENTORY.md` | §0a "Status kode" diperbarui: Q-P3, P7/6/49, P8, P12, P13, P14 (Metabase), P17 (koreksi: hapus cart sudah sejak G17), P18, P19 = sudah di kode G18. Baris §2.1/§2.4/§3, ringkasan v7, §5 ikut diperbarui. Teks pelanggan ditandai menunggu Legal |
| `docs/decisions/README.md` | Koreksi baris Q-P17 (hapus cart sudah ada) |

**Belum:**
- Outbox Odoo GC 10 th dan W-17.
- Subcommand wrapper `erasure-pending` (devsecops).
- Smoke E2E BFF G18.
- Pernyataan usia untuk pendaftaran via kasir POS.
- `.env` dev lokal masih `CH_MART_RETENTION_YEARS=5`.

# Gelombang 19 — ADR-036 enkripsi kolom PII Odoo (W-08) (2026-10-18)
Branch `chore/wave-19`. Hanya dokumen, tanpa commit (commit oleh lead). ADR-022, `docs/04`, inventaris PDP, dan dokumen bisnis asli **tidak** diubah; perubahannya ditulis sebagai usulan di ADR-036.

## Ringkasan (untuk manajemen)
HP, email, NPWP/NIK, dan alamat pelanggan di Odoo akan dienkripsi oleh Odoo sebelum masuk database, dengan pola kunci yang sama seperti BFF. Database, backup, atau akun baca yang bocor tidak lagi membuka data itu. Kasir hanya bisa mencari pelanggan dengan HP/email/NPWP **lengkap**. Biaya ±4–6 minggu-engineer (±Rp20–54 jt), lisensi Rp0, didahului uji coba teknis 3 hari. Rekomendasi: pasang sejak DB produksi pertama dibuat, sehingga pengecualian E14 tidak perlu dipakai.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-036-enkripsi-kolom-pii-odoo.md` | **Baru (Proposed).** Konteks + fakta CE 19.0 terverifikasi; model ancaman; 5 opsi (disk saja, pgcrypto, ORM, TDE, vault BFF) dengan biaya; keputusan opsi C; cakupan S1; format `efnpii1:` + blob §7.2; key ring `odoo_pii_key_v<n>`; blind index HKDF/HMAC `odoo_pii_bidx_key`; perilaku pencarian/POS; mode terkunci; yang tidak didukung; Coretax; laporan; ETL; backup; rotasi; migrasi in-place (+ query verifikasi, VACUUM FULL/REINDEX, residu backup); erasure; skema log `EFN_PII_KEYRING`; usulan revisi ADR-022 (Keputusan 5, tabel kunci, kustodi, E14); usulan kontrak K-36-1..K-36-8; keputusan lead L-36-1..6; spesifikasi engineer (PoC gerbang, 3 modul, 11 test); Q-PII1..6; usulan R-T18 |
| `docs/decisions/README.md` | Catatan pembaruan 18 Okt; baris indeks ADR-036; baris urutan tanda tangan 2a |
| `docs/agent-reports/efn-architect.md` | Bagian ini |

## Keputusan yang butuh lead / PO
- **L-36-1 jadwal:** PP-3 tetap. Bila DB produksi dibuat setelah W-08 merge, W-08 dipasang sejak awal. Bila pilot mulai lebih dulu: E14 versi baru (larangan W-06, rehearsal migrasi) berakhir pada salah satu dari: migrasi terverifikasi, outlet ke-2, W-06, atau 31 Jan 2027, mana yang lebih dulu.
- L-36-2 cakupan S1.
- L-36-3 partner terlindungi tidak dipreload ke POS.
- L-36-4 `pos.order.email/mobile` tidak disalin.
- L-36-5 estimasi 3–5 → 4–6 minggu.
- L-36-6 gerbang PoC.

## Keputusan yang butuh tanda tangan klien
ADR-036 (IT + Security; Legal/DPO; Finance + Tax; PO + Ops) dan Q-PII1..Q-PII6:
- nama tetap plaintext;
- salinan kontak order POS dihapus;
- kasir mencari dengan HP lengkap;
- retensi backup off-site;
- kapan tahap 2 (vendor/karyawan);
- penyimpanan XML Coretax.

## Temuan untuk agent lain (lewat lead)
- **Fit-gap W-08 belum ada di `docs/08`** (G18 tidak mencakupnya walau direncanakan). Functional perlu mengerjakannya sebelum engineer (ADR-036 §8.1).
- Odoo 19.0 menyimpan **salinan plaintext** yang tidak disebut di `docs/10`: `email_normalized` (mail), `phone_sanitized` + indeks ekspresi (phone_validation), `pos.order.email/mobile` (compute stored). `vat` ber-index btree. `l10n_id_efaktur_coretax` menambah `l10n_id_nik` dan `l10n_id_buyer_document_number`. Field `mobile` tidak ada di `res.partner` 19.0.
- `member_hash_pepper` juga dipegang ETL, jadi tidak boleh dipakai sebagai kunci blind index Odoo.

## Terverifikasi / belum terverifikasi
- **Terverifikasi** (sumber primer `github.com/odoo/odoo` branch 19.0): field `res.partner` base, `_rec_names_search`, `_compute_same_vat_partner_id`, `email_normalized` stored (mail.thread.blacklist), `phone_sanitized` stored + SQL `REGEXP_REPLACE` (mail.thread.phone), `_load_pos_data_fields` / `get_new_partner` POS, `pos.order.email/mobile`, manifest + field partner `l10n_id_efaktur_coretax`, `cryptography==42.0.8` di requirements.
- **Terverifikasi di repo:** format/AAD/key ring BFF (`common/pii/*.ts`), `efn_member_hash` (sha256 + pepper, groups system), grant ETL tanpa `res_partner`, Dockerfile Odoo tanpa `cryptography` eksplisit.
- **Belum terverifikasi:**
  - hook ORM 19.0 yang menangkap semua jalur tulis (PoC);
  - domain pencarian klien POS;
  - cara generator Coretax membaca partner;
  - tracking field partner;
  - `cryptography` di image resmi;
  - durasi `VACUUM FULL`;
  - overhead dekripsi;
  - retensi off-site.

# Gelombang 20 (perencanaan) — ADR-036 Accepted, ADR-001 6 entitas, rencana G20+, draf DPIA (2026-10-18)
Branch `chore/wave-20`. Hanya dokumen, tanpa commit. Dokumen bisnis asli dan `docs/04` (milik lead) **tidak** diubah; usulan kontrak ditulis di ADR-036 §0.9 dan `docs/10` §A.2.

## Ringkasan (untuk manajemen)
- **Enkripsi data pribadi di Odoo disetujui** dengan cakupan yang lebih luas: pelanggan, vendor perorangan, karyawan, dan portal vendor; nama dan alamat ikut dienkripsi.
- **Pencarian** tetap bisa dengan nama lengkap, HP lengkap, dan awalan kata ≥ 3 huruf. Pencarian potongan di tengah kata dan urutan abjad tidak didukung.
- **Biaya hasil verifikasi** ±9–11,5 minggu-engineer, bukan 7–9. Selesai ±5–6 minggu dengan 2 engineer Odoo.
- **Struktur 6 perusahaan** dicatat di ADR-001. Biayanya murah sekarang (±2–3,5 minggu) dan mahal setelah ada data produksi.
- **Rencana G20:** struktur perusahaan, enkripsi pelanggan, dan bayar di kasir. Restoran mundur ke G22.
- **Draf DPIA** siap diisi DPO.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-036-enkripsi-kolom-pii-odoo.md` | Status **Accepted 18 Okt**. Ringkasan baru. **§0 baru** (menang atas §1–§14): dasar keputusan; cakupan S1+ (kelas P/V/A/K, protect-by-default, pengecualian K-a); tabel field per model (termasuk `email_normalized` terenkripsi + blind index, `pos.order` selalu terenkripsi, `account.move.invoice_partner_display_name`, `hr.employee`/`hr.version`, XML Coretax); SEC-138 → `efnpii2:` terikat id (rebind pasca-insert); kunci ketiga `odoo_pii_name_key`; desain token nama (normalisasi, f/w/p, HMAC-128, padding 16, kolom + GIN, fallback tabel, ukuran, kebocoran diterima, tanpa trigram); dampak per area; `efn_region` + view ETL; XML Coretax terenkripsi; ralat ADR-022 & K-36 (+K-36-9..11); status L-36; **AC-1..AC-14** (L-39 a–d, SEC-136/137/138/140); estimasi ±9–11,5; Q-PII7..12; risiko R-T18/R-T19/R-O07. Penanda "⚠ Diralat" di §4.1, 4.2, 4.4, 4.5, 4.7, 4.8, 4.10, 4.11, 5, 6, 7, 8.3, 9, 12, 14 |
| `docs/decisions/ADR-022-enkripsi-in-transit-at-rest.md` | Status: revisi 18 Okt. Keputusan 5 "Batas cakupan" dicoret → teks baru. Tabel kunci +3 baris. E14 direvisi. Q-E3 ditutup. ADR tetap Proposed |
| `docs/decisions/ADR-001-single-odoo-multicompany.md` | Catatan revisi 18 Okt: 6 entitas sebagai company root (bukti cabang Odoo 19); TP; pajak; kode kanal per PT; member/poin (penerbit, FIFO, akrual, breakage); ETL/konsolidasi; W-32; Q-AD1-1..7. Status tetap Accepted |
| `docs/decisions/ADR-019-…md`, `ADR-020-…md` | Catatan 18 Okt (header) |
| `docs/10_RENCANA_GELOMBANG_18_PLUS.md` | **Bagian A baru**: status G18 (PR #60 merged) / G19 (PR #62 menunggu merge); paket baru W-29..W-34 + kontrak usulan W-29/W-30; paket berubah (E-38a/b, W-14b, W-24b, W-17, W-05, W-06, W-13, W-15, W-16, W-19, W-23, W-28, F&B → G22); estimasi per gelombang; graf dependensi; urutan G20–G23+; tabel "tidak bisa sebelum staging"; keputusan yang dibutuhkan |
| `docs/compliance/DPIA_DRAFT.md` | **Baru**: kerangka Pasal 34 (teks diverifikasi), pemicu a–g, 14 kegiatan, minimisasi, 22 risiko (inheren/residu), 10 mitigasi terbuka, residu, konsultasi, isian DPO D-1..D-11 |
| `docs/decisions/README.md` | Catatan 18 Okt; baris indeks 001/022/036; urutan tanda tangan 2a dicoret; Q-PII7..12, Q-AD1, Q-DPIA di tabel E |

## Estimasi & urutan yang direkomendasikan
- **E-38 penuh ±9–11,5 minggu-engineer** (E-38a 7,25–9,25; E-38b 1,75–2,25).
  - Angka lead 7–9 hanya tercapai bila XML Coretax tetap plaintext, data karyawan ditunda, dan laporan kota hanya per outlet. Ketiganya meralat keputusan pemilik proyek.
- **G20 (±17–22 minggu-engineer, ±5 minggu kalender):** W-32 (pertama), E-38a (paralel), W-30, W-33, W-14b, W-24b, teks pelanggan, fit-gap W-29/W-31/W-34/W-23.
- **G21:** E-38b, W-29, W-31, W-34, W-06, W-23, W-26.
- **G22:** restoran (W-07, W-04, W-27, W-12, W-17).
- **G23+:** W-15, W-16, W-05, W-13.
- **Sisa total ±57–79 minggu-engineer.**

## Keputusan yang butuh tanda tangan / konfirmasi klien
- **Q-PII7..12** (DPO/Finance/PO): nama karyawan plaintext, login portal opak, rekening bank tahap 1b, kode wilayah kab/kota, urutan non-abjad, XML terenkripsi.
- **Q-AD1-1..7** (Finance/Tax/Legal/PO): harga FARM & antar-brand, PPN FARM, NITKU outlet, produk lintas entitas, pengendali data member, nilai tukar poin seragam, kode final.
- **Q-DPIA-1..4** + isian DPO D-1..D-11; 18-38 grup auditor.
- **Lead/PO:** L-G20-1 (urutan G20, F&B ke G22), L-G20-2 (terima estimasi E-38 ±9–11,5).

## Usulan untuk agent lain (lewat lead)
- **Lead:** `docs/04` — K-36-1..11 (ADR-036 §0.9), kode entitas/kanal (§1, §11.3), kontrak W-29/W-30 (`docs/10` §A.2); masukkan **R-T18** ke register `docs/01` + usulan R-T19, R-O07.
- **efn-odoo-functional:** fit-gap lanjutan E-38 (ADR-036 §0.15 & §0.12 baris 1), W-32, W-29, W-31, W-34, W-30 (faktur ganda pos_sale), W-23.
- **efn-data-ai-engineer:** view `efn_etl.partner_region`, `dim_region`, `dim_company` 6 entitas.
- **architect (berikut):** inventaris PDP **v8** (cakupan ADR-036 S1+, XML Coretax, HR, region, off-site 35 h/12 bln).

## Terverifikasi / belum terverifikasi
- **Terverifikasi (sumber primer `raw.githubusercontent.com/odoo/odoo/19.0`, 18 Okt):**
  - `res.partner`: `_order = "complete_name ASC, id DESC"`, `_rec_names_search`, `name` (index), `complete_name` (compute stored index, depends), `display_name` depends, `_commercial_fields`/`_synced_commercial_fields = ['vat']`, `ADDRESS_FIELDS`;
  - `res.company`: `parent_id`/`child_ids` "Branches", "The company hierarchy cannot be changed", delegasi `currency_id`; `account` company: template COA dari induk, lock date `child_of`;
  - `account.move.invoice_partner_display_name` stored + `_rec_names_search = ['name','partner_id.name','ref']`;
  - `hr.employee` `_inherits hr.version`, `private_phone/email`, `emergency_*`; `hr.version` field privat (`tracking=True`, `groups hr.group_hr_user`);
  - POS `get_new_partner`, `_load_pos_data_domain`/`fields`, `get_limited_partners_loading` (SQL `ORDER BY order_count DESC, name`);
  - Coretax `efaktur_document.py` (`ir.qweb._render`, `ir.attachment` `raw`, `message_post`, route unduh).
- **Terverifikasi (pasal.id):** UU 27/2022 Pasal 34 ayat (1)–(3), Pasal 20 ayat (1)–(2) huruf a–f (ringkas).
- **Belum terverifikasi:**
  - flush compute `complete_name` dengan `EfnPiiChar`;
  - kinerja GIN token pada 200 rb–1 jt baris;
  - UX cari POS 19 (otomatis ke server?);
  - `filter_domain` view faktur/PO;
  - titik override Coretax;
  - `auth_signup` reset via email;
  - `mail.mail` auto_delete struk;
  - layar pelanggan POS CE 19 (W-23);
  - sumber/lisensi kode wilayah Kemendagri;
  - status PP pelaksana UU PDP;
  - semua estimasi = perkiraan architect;
  - Mermaid tidak dirender.

# Gelombang 22 — inventaris PDP v8, RoPA/DPIA anonimisasi & notifikasi hangus, runbook QR meja, status rencana, register risiko (2026-10-19)
Branch `chore/wave-22`, tanpa commit. Dasar: kontrak `docs/04` §14 + L-70..L-74 (milik lead, **tidak diubah**). Dokumen bisnis asli tidak disentuh.

## Ringkasan (untuk manajemen)
- **Daftar data pribadi sudah diperbarui** untuk fitur G20–G22. Sebagian besar fitur baru tidak menyimpan nama atau HP pelanggan.
- **Poin hangus dan penghapusan akun member tidak aktif** dinilai sebagai keputusan otomatis yang merugikan secara ekonomi. Keduanya tetap **mati di produksi** sampai DPO/Legal menetapkan dasar hukum, teks syarat, dan jalur keberatan. Ada 8 pertanyaan baru untuk DPO.
- **Panduan operasional QR meja** siap untuk outlet, CS, dan IT. Fitur QR sendiri masih dibangun.
- **Register risiko bertambah 9 risiko.** Yang tertinggi (skor 12): hangus massal tanpa pemberitahuan sah, dan akun akuntansi PLACEHOLDER yang belum ditinjau Finance.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v8**: status/tanggal/terkait; ringkasan manajemen v8; **§0b** (18-14 meralat Q-P11 24 → 12 bln, 18-7/18-8/18-30..33/18-35/18-40, Q-PII9/10, L-63, L-68, L-70/71, L-73); §1 +7 kategori; catatan §2.2d (kini dibangun); **§2.8 baru**: ringkasan N1–N12 (dasar Pasal 20(2), retensi usulan, status, ⚠ DPO) + rincian BFF (§2.8.1), Odoo (§2.8.2), ClickHouse/ETL (§2.8.3), cache/log (§2.8.4), pihak ketiga (§2.8.5); §3 +15 baris retensi; §4 **Q-P22..Q-P29**; §5 +6 butir belum terverifikasi; §6 catatan G18–G22 (tanpa insiden tercatat) |
| `docs/compliance/DPIA_DRAFT.md` | Revisi 19 Okt: ringkasan tambahan; pemicu a & g diperluas; **P15–P18** (QR meja, poin online, hangus + notifikasi, anonimisasi retensi); **DR-23..DR-28**; M-4 diperbarui + **M-11..M-13**; isian **D-12..D-17**; pemicu tinjau ulang; **§13 baru**: RoPA R-22-A (anonimisasi karena retensi, D-22-14) & R-22-B (aktivitas, notifikasi WA T−30, hangus, D-22-16), alur Mermaid, kebutuhan & proporsionalitas, residu, kapan ditinjau |
| `docs/runbooks/fnb-qr-orders.md` | **Baru**: aturan wajib (token tidak disalin/difoto, tamu anonim, catatan tanpa nama), siklus sesi (Mermaid), A1 cetak ulang, A2 cabut sesi, A3 pesanan nyasar, A4 spam, A5 konfirmasi pelayan, A6 gangguan (outlet); B1–B3 CS (pertanyaan, poin QR, privasi); C1 gangguan BFF/Odoo/gateway, C2 kill switch (per POS/PT/rotasi darurat kunci token/poin), C3 investigasi anomali, C4 rekonsiliasi harian; batas jujur |
| `docs/runbooks/README.md` | Baris prosedur QR meja |
| `docs/10_RENCANA_GELOMBANG_18_PLUS.md` | Tanggal revisi; A.0 status 19 Okt; **A.1** menjadi "Status G18–G22": G19 #62, G20 #63, G21 #64 **merged** (isi paket, syarat aktivasi, sisa), G22 berjalan (selesai: kontrak §14, fit-gap §13, `efn_setup_role`, demo menu; berjalan: W-07/W-04/W-12/W-17) |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | Register: **R-B12** (spam QR, 9), **R-B13** (fraud kasir bayar-di-kasir/retur, 9), **R-T18** (hook enkripsi ORM terlewati — kini 8 setelah gerbang CI `odoo-test-pii`), **R-T19** (frekuensi token, 4, diterima), **R-T20** (ketergantungan QR/poin online pada BFF→Odoo, 6), **R-L11** (hangus massal tanpa pemberitahuan sah, 12), **R-S16** (peran/SoD tanpa pemeriksa kedua, 8), **R-O07** (keluhan pencarian → ekspor CSV, 6), **R-O08** (akun PLACEHOLDER G20–G22, 12); catatan pembaruan R-L10 |

## Keputusan yang butuh tanda tangan klien
- **L-73 (masih terbuka):**
  - D-22-12 definisi "aktif" (Finance + Legal; DPIA D-16);
  - **D-22-14 anonimisasi** (DPO + Legal; Q-P22, D-12);
  - **D-22-16 dasar & kategori template WA** (Legal + Meta; Q-P25, D-13);
  - Q-F22-1..6 (termasuk **Q-F22-4 teks syarat program**, yang memblokir aktivasi job hangus).
- **DPO, baru:**
  - Q-P22 pasal & masa tenggang anonimisasi;
  - Q-P23 kode wilayah (age-out, ambang sel, SEC-162);
  - Q-P24 erasure partner pembeli faktur (L-68);
  - Q-P25 dasar notifikasi & hangus saat notifikasi gagal;
  - Q-P26 isi template & bukti pemberitahuan;
  - Q-P27 jalur keberatan Pasal 10(1);
  - Q-P28 retensi HR/rekening & erasure karyawan;
  - Q-P29 paket retensi QR (termasuk catatan baris 90 h).
- **Finance:**
  - checklist akun PLACEHOLDER per PT sebelum aktivasi (R-O08);
  - pemulihan poin hangus atas keberatan (Q-P27).
- **Ops F&B:** Q-QR6 (mode konfirmasi; default `waiter`).

## Temuan untuk lead (tidak saya ubah, `docs/04` milik lead)
1. **Batas kiriman per sesi tidak selaras:** BFF `FNB_MAX_SUBMISSIONS_PER_SESSION=20` (§14.A.7) vs Odoo `efn_qr_max_submissions` default 10 (docs/08 §13.1b). Runbook memakai "yang lebih ketat berlaku".
2. **Istilah berbeda docs/08 §13.1b vs kontrak §14:**
   - `efn_qr_kitchen_mode confirm|auto` vs `efn_qr_confirm_mode waiter|auto`;
   - path `/internal/v1/fnb/table-sessions` vs `/v1/pos/fnb/table-sessions`;
   - body buka sesi `{config_ref, table_ref}` vs `{config_id, table_id, order_uuid}` (L-70 membuat `order_uuid` saat buka sesi kurang relevan).

   Lead perlu menetapkan satu versi untuk builder.
3. **Retensi Odoo `efn.pos.table.session` belum ada di spesifikasi.** Usulan: 400 h, atau ikut `pos.order` (Q-P29). Catatan baris QR ikut `pos.order` 10 th → usulan dikosongkan setelah 90 h.
4. **Bukti pemberitahuan hangus ikut terhapus saat anonimisasi** (§14.D.7 menghapus `loyalty_expiry_notice`). Bila DPO menginginkan bukti, perlu catatan tanpa identitas (±0,5 hari BFF, Q-P26).
5. **Template WA hangus membawa jumlah poin ke Meta.** Ini lebih banyak dari template online yang tanpa parameter. Perlu persetujuan DPO (Q-P26). Opsi tanpa jumlah poin biayanya Rp0.
6. **Belum ada alert** untuk sesi QR `open` > 4 jam, kiriman `submitting` macet, dan earn QR tertunda (usulan devsecops/data-ai, runbook C4).

## Terverifikasi / belum terverifikasi
- **Terverifikasi (pasal.id, 19 Okt 2026, teks — bukan sumber resmi JDIH):**
  - UU 27/2022 Pasal 16 ayat (2) huruf g;
  - Pasal 43 ayat (1) huruf a–d;
  - Pasal 44 ayat (1) huruf a–d + Penjelasan "memusnahkan";
  - Pasal 10 ayat (1) (sebagian kutipan + parafrase).
- **Dibaca dari repo:**
  - kontrak §11–§14;
  - docs/08 §13;
  - migrasi `09-platform-g20.sql`, `10-platform-g21.sql`;
  - `online.repository.ts` (retensi kode bayar);
  - README `efn_pii`, `efn_pii_hr`, `efn_region`, `efn_online_pos_counter`, `efn_pos_refund_origin` (retensi persetujuan), `efn_role` (pengecualian SoD), `efn_online_order` (partner pembeli);
  - `ci.yml` (job `odoo-test-pii` ada di `needs` gerbang akhir);
  - review r14 (SEC-154..163);
  - log git (#62–#64 di riwayat branch).
- **Belum terverifikasi:**
  - migrasi `11-platform-g22.sql`, `efn_pos_bff_order`, `efn_online_kds_bridge`, frontend `/meja` belum ada → isi G22 di inventaris/runbook mengikuti kontrak;
  - nama tombol POS;
  - kategori template WA (Meta);
  - `auto_delete` `mail.mail` struk POS 19;
  - status W-26/W-19 tambahan G21 dan W-14b/teks 18-36 G20 (tidak dicek terpisah);
  - penerapan pasal ke anonimisasi = penafsiran architect;
  - architect tidak menjalankan kode/test;
  - Mermaid tidak dirender.

# G22 r15 — sinkron dokumen setelah security review r15 & QA G22 (2026-10-19)
Branch `chore/wave-22`, tanpa commit, **hanya `docs/**`**. Sumber: `docs/reviews/SECURITY_REVIEW_2026-10-19_r15.md`, `docs/agent-reports/efn-qa-engineer.md` §G22, kontrak bersama r15 K1–K3 dari lead.

## Ringkasan (untuk manajemen)
- Isi kontrak QR meja kini sama dengan yang dibangun: 10 kiriman per sesi, satu event tutup membawa semua order meja, dan modifier menu ikut tampil.
- **Poin dari pesanan QR tetap mati.** Poin ini baru boleh dinyalakan setelah tiga celah r15 (refund, dobel dengan kasir, meja menyerap tamu berikutnya) terbukti tertutup, dan klien memutuskan cara staf mengoreksi klaim poin yang salah (G23). Pemesanan QR tanpa poin boleh dipilot.
- **Penukaran poin online tanpa verifikasi ulang** diterima sementara (poin online juga mati di produksi). Verifikasi ulang dibangun di G23.
- Peran Sales Manager Online yang juga bisa memvalidasi stok **diterima**, dengan syarat diperiksa di review akses bulanan.

## File diubah
| File | Perubahan |
|---|---|
| `docs/04_SERVICE_CONTRACTS.md` | **v9.1**. Catatan sinkron di awal §14. Diagram A.1 (tanpa `order_uuid` di buka sesi, order baru per kiriman, `orders[]`). A.2 keterikatan & token di memori (L-78). A.3: `lines` hasil submit + `attribute_value_ids`/`attributes_text`; daftar kiriman + `attributes_text`; filter catatan identik SEC-168 (NFKC → buang zero-width/bidi → aturan angka). A.4: body buka sesi tanpa `order_uuid`, kunci `fnb_open:<cfg>:<tbl>:<n>`, `print_no` monoton `n ≤ 99999999` (SEC-167), `reissue` diteruskan, syarat jam sesi ≥ TTL. Event: body 16 KB, `submission.order_uuid` (K1), `close.orders[]` ≤ 100 `{order_uuid, eligible_amount neto, company_code, pos_member_attached}` (K2), aturan lekat order SEC-166, rate limit sesudah guard (SEC-173), BFF tidak earn QR untuk `pos_member_attached:true` (SEC-165). Tabel K3 refund vs close (SEC-164). A.5: modul `efn_pos_bff_order`, grup `efn_pos_bff_order.group_qr_bff`, `order_uuid` di #14/#15, validasi order baru per kiriman. A.7: batas 10, baris event. A.8: `fnb_submission.order_uuid`. C.1 no. 4: step-up diralat menjadi rencana G23. D.4/D.8: `LOYALTY_EXPIRY_NOTICE_REQUIRE_CONSENT` default `true`. E.6: nama modul. **L-82** (a–d) setelah L-81 |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | Pembaruan r15 untuk R-B12, R-B13, R-T20, R-L11, R-S16. **R-B14 baru** (pencurian/penguncian poin QR: SEC-164/165/166/169; 9, OFF sampai syarat), **R-B15 baru** (redeem online tanpa step-up SEC-170; 6, residu diterima sementara) |
| `docs/runbooks/fnb-qr-orders.md` | Header v9.1 + risiko R-B14/R-T20. Batas kiriman 10 (catatan "20 vs 10" dihapus). **§1.1** syarat jam sesi Odoo ≥ TTL token. B2 status poin QR mati + `pos_member_attached`. C1 refund neto K3. C2 posisi default poin. **Bagian D baru**: 7 syarat aktivasi `FNB_QR_POINTS_ENABLED`. Batas jujur |
| `docs/runbooks/loyalty-inactivity-expiry.md` | Baris kontrol SEC-171, syarat consent di langkah aktivasi 1, batas/usulan metrik `skipped_no_consent` |
| `docs/agent-reports/efn-architect.md` | Bagian ini |

**Butir 5 (indeks review):** `docs/reviews/` **tidak punya** README/daftar, dan tidak ada indeks lain yang mendaftar r11–r14 (`docs/decisions/README.md` hanya mengutip r7/r8/r10 di bagian go/no-go). Tidak ada yang perlu ditautkan; saya tidak membuat indeks baru karena di luar brief. Usulan: `docs/reviews/README.md` berisi tabel r1–r15 (tanggal, gelombang, verdict, pemblokir aktivasi), ±30 menit.

## Keputusan yang butuh tanda tangan klien / pemilik
- **SEC-169 (G23):** mekanisme koreksi klaim poin QR. Pilihan: reset dari POS, OTP kasir mengalahkan klaim, batas perangkat/waktu, atau indikator. Pemilik: Ops F&B + Finance. Biaya ±2–4 hari Odoo+BFF+FE (perkiraan architect). Ini syarat runbook D no. 5.
- **SEC-170 (G23):** apakah klien ingin step-up untuk redeem online besar, dan berapa ambangnya. Biaya ±1–2 hari BFF + 0,5 hari FE. Wajib dijawab sebelum poin online aktif.
- **SEC-171:** nilai `LOYALTY_EXPIRY_NOTICE_REQUIRE_CONSENT` saat aktivasi. Ini keputusan Legal/DPO (Q-P25, D-22-16) dan bergantung pada kategori Meta.
- **SEC-172:** penerimaan L-82 c perlu diketahui Internal Audit (review akses bulanan). Opsi aturan SoD report-only ±0,5 hari.

## Temuan saat menulis (untuk lead)
1. Batas `orders[]` kini **100** dan body **16 KB** (kontrak bersama). QA mencatat kode BFF saat ini ≤ 50 / 8 KB, jadi builder harus menyamakannya di kedua sisi.
2. K3 menetapkan **hasil** (total earn = neto, tanpa hilang/dobel). Mekanismenya bisa Odoo menahan reverse sampai close `done`, BFF `409 earn_pending` berbasis `order_uuid` K1, atau reverse tertunda di BFF. Mekanisme ini belum saya lihat di kode dan perlu dicatat di README `src/fnb` / `efn_pos_bff_order`. Catatan: order pelayan/jangkar (bukan kiriman QR) tidak dikenal BFF lewat K1 sebelum close. Bila mekanisme hanya mengandalkan K1, jendela kedua SEC-164 tetap terbuka untuk order jenis itu.
3. DPIA §13 / PDP inventory belum menyebut filter catatan SEC-168 sebagai "upaya terbaik" dan saklar consent SEC-171. Usulan pembaruan kecil gelombang berikutnya (tidak saya ubah, di luar brief).
4. R-B14 merujuk runbook §D. Skor pasca-mitigasi 4 adalah usulan architect.

## Terverifikasi / belum terverifikasi
- **Dibaca:** review r15 (utuh); QA G22 §G22.1–G22.5; `docs/04` §14 (A–E, §14.7); `docs/01` §4.1–4.4; kedua runbook; daftar `docs/reviews/`; grep `services/api-gateway/src` untuk `earn_pending`/`pos_member_attached`/`ONLINE_REDEEM_STEPUP` (README orders mengonfirmasi step-up belum dibangun).
- **Belum terverifikasi:** implementasi K1–K3, SEC-164..168, SEC-171, SEC-173 (paralel, tidak dibaca); `print_no` monoton di Odoo; batas 100/16 KB di kode; penerusan env `LOYALTY_EXPIRY_NOTICE_REQUIRE_CONSENT` di compose/deploy-validate; semua estimasi = perkiraan architect; Mermaid tidak dirender; tidak ada test yang dijalankan.

# G41 — ESB Core → datamart ClickHouse: ADR-040, kontrak §25, Q-ESB (2026-11-17)
Branch `feat/wave-41-esb-datamart`, tanpa commit, hanya `docs/**`. Sumber: kontrak kerja G41 efn-lead, rencana induk
G41–G44, prototipe `aggregate.py` (kode saja; data klien tidak dibaca), spec publik ESB (`/inventory/stock-list` saja).

## Ringkasan (untuk manajemen)
- Data ESB kelima brand ditarik **hanya-baca**, satu akun per brand, pada malam hari, ke gudang data EFN. Hasilnya
  menjadi dasar dashboard (G42), migrasi ke Odoo (G43), dan forecast (G44). Data pelanggan/member tidak ditarik.
- Biaya ±2,5–3,5 minggu-engineer, Rp0 lisensi. Backfill 24 bulan ±4–5 malam per 10 toko (brand berurutan).
- Fitur mati secara default. Production menunggu klien: **akun API read-only** (Q-ESB1) dan **izin beban** (Q-ESB7).

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-040-integrasi-esb-core-datamart.md` | **Baru (Proposed).** Konteks + tabel pertentangan (prinsip PG/ClickHouse, ADR-003, ADR-014/037, R-O02, rencana induk), opsi A–F dengan biaya, keputusan, alasan tidak melanggar "PG = source of truth" (§3.2), beban API, konsekuensi G42/G43/G44 (ADR-041 menyusul), risiko, Q-ESB1..9, kapan ditinjau ulang |
| `docs/04_SERVICE_CONTRACTS.md` | **v17.0**, §25 baru: brand↔user↔PT, env/secret, aturan GET-only, entitas/endpoint/mode CLI, tabel `efn_esb` + mart `efn_dwh` (ORDER BY), aturan transform, view `v_esb_*` + semantik `v_esb_flow_daily`, akses ClickHouse, gerbang, **L-105..L-116**, **Q-ESB1..Q-ESB9** |
| `docs/decisions/README.md` | Baris ADR-040 + catatan pembaruan 17 Nov (total 40 ADR) |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | §5.12 baru (Q-ESB1..9); usulan risiko **R-O09** (perubahan API ESB), **R-O10** (beban server ESB), **R-S17** (akun admin ESB); catatan pengecualian di prinsip §6.1 no. 4 |
| `docs/agent-reports/efn-architect.md` | Bagian ini |

## Keputusan yang butuh tanda tangan klien
- **ADR-040** (Proposed): pemilik proyek + IT klien + Finance + Legal/DPO.
- **Q-ESB1** user read-only (pemblokir production) · **Q-ESB7** izin beban backfill (pemblokir backfill production) ·
  **Q-ESB6** tanggal cutover · **Q-ESB3** pemetaan Bacha BCR/BCF · **Q-ESB5** PT/NPWP/pajak IMD & CUP (pemblokir G43) ·
  Q-ESB2, Q-ESB4, Q-ESB8, Q-ESB9.

## Temuan untuk lead / agent lain
1. `CLAUDE.md` prinsip ClickHouse perlu catatan pengecualian ADR-040 (bukan wewenang architect).
2. **L-110 (data-ai):** field identitas orang di payload (nama/email/telepon user pembuat dokumen) dibuang sebelum
   `raw_doc`. Kontrak kerja awal tidak menyebut ini; cek implementasi.
3. **L-113 (data-ai):** definisi `line_no` ditetapkan di §25.5; cek kesesuaian kode.
4. **ORDER BY mart** di §25.5 adalah usulan architect (kontrak kerja hanya menetapkan `fact_esb_sales_line`); DDL menang.
5. Usulan: koreksi H-7 cukup sekali sehari di jendela malam (beban incremental 60 toko ±2 jam/hari pada 2 req/dtk).
6. `docs/compliance/PDP_DATA_INVENTORY.md` belum memuat entri datamart ESB (supplier perorangan) — gelombang berikut.
7. **Rekonsiliasi DDL (18 Nov, DDL menang):** §25 diselaraskan dengan `12-g41-esb.sql`, `esb-access.sql`,
   README `esb-extract`, dan overlay `docker-compose.esb.yml`. Yang diubah: `brand` di ORDER BY fakta; kolom tambahan
   (`menu_name`, `branch_id` payment, `uom`/`is_fin`, `active` produk, `line_no UInt32`); `payment_count`; tabel
   `efn_esb.bom_ratio`; semantik versi slice + batasan teruji; `doc_key` per slice; status `extract_run`; `written_at`;
   budget `ESB_BACKFILL_MAX_CALLS`, gap fill, jadwal branch/master; pemecah seri `line_no`; grant `metabase_reader`;
   network `esb` + `egress` (bukan `data`/`egress-esb`); env tambahan; kolom view. ADR-040: alur versi slice, network,
   koreksi estimasi incremental (sebelumnya ±8×, kini ±2× beban satu hari), estimasi PB dari engineer.

## Terverifikasi / belum terverifikasi
- **Dibaca:** kontrak kerja G41, rencana induk, `aggregate.py`, spec `/inventory/stock-list` (param `stockDate`,
  `branchID`), daftar path `/customer*` di spec, `clickhouse-init.sh` (mekanisme `efn_t2s_scope`), `efn_etl/config.py`
  (nama env `CH_*`), ClickHouse 24.8 di compose.
- **Belum terverifikasi:** semua fakta API production berasal dari prototipe (bukan uji ulang saya); `stock-list` di
  production; tidak ada endpoint penjualan per jam (belum dicari tuntas di spec 9,6 MB); estimasi beban & biaya =
  perkiraan architect; jumlah toko total per brand tidak diketahui; DDL & kode G41 belum ada; Mermaid tidak dirender.

# G42 — Insight web + SSO Odoo: ADR-041, kontrak §26 (2026-11-18)
Branch `feat/wave-42-insight-web`, tanpa commit, hanya `docs/**`. Sumber: kontrak kerja G42 efn-lead, ADR-038/040,
`docs/04` §23/§25, `services/text2sql/efn_text2sql/scope.py` (format sig), `12-g41-esb.sql` (`v_esb_data_quality`),
`infra/traefik/dynamic/middlewares.yml`, pesan lead (hasil fit-gap efn-odoo-functional G42).

## Ringkasan (untuk manajemen)
- Dashboard web staf "Insight" di atas data ESB; login cukup dari menu Odoo, tanpa password kedua; setiap orang hanya
  melihat PT yang boleh ia akses (ditegakkan di aplikasi dan di gudang data). Odoo tetap tidak terbuka ke internet.
- Biaya ±3,5–5 minggu-engineer, Rp0 lisensi. Mati secara default. Metabase tinggal untuk analis Holding.
- Perlu keputusan klien: siapa yang mendapat akses (terutama semua brand), apakah manajer outlet boleh membuka dari
  jaringan outlet, retensi log, durasi sesi.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-041-insight-web-sso-odoo.md` | **Baru (Proposed).** Konteks + pertentangan (Odoo tidak terekspos, SEC-182, Metabase OSS tanpa sandboxing, CE `auth_oauth` = klien saja, kunci text2sql, nomor ADR-041/042), opsi tempat dashboard A–D, SSO 1–6 (OIDC/Keycloak = masa depan; query string, cookie Odoo bersama, provider buatan sendiri ditolak), cakupan a–d, dengan biaya; keputusan; sequence Mermaid; konsekuensi (sesi tak bisa dicabut 8 jam, replika tunggal, blast radius); dampak G43/G44; risiko usulan R-S18; Q-INS1..9; tinjau ulang 31 Mar 2027 |
| `docs/04_SERVICE_CONTRACTS.md` | **v18.0**, §26 baru: alur, Odoo `efn_insight` (grup, respons per kondisi, cakupan, header CSP/no-store, audit `ir.logging`), token `eit1` byte-exact (sort_keys, kunci = ASCII hex bukan hex-decode, vektor uji + prosedur Python/Node), `POST /sso` (validasi berurutan, kode log), cookie `eis1`, `/api/health`, logout, ClickHouse `efn_insight` + row policy, halaman + katalog query bernama, filter, env/secret, infra/gerbang, **L-117..L-126**, **Q-INS1..Q-INS9**, celah C1–C7 (§26.13) |
| `docs/decisions/ADR-040-integrasi-esb-core-datamart.md` | Rujukan G43 → **ADR-042**; modul `efn_insight_sso` → `efn_insight` (ADR-041) |
| `docs/decisions/README.md` | Catatan pembaruan 18 Nov (total 41 ADR) + baris ADR-041; rujukan G43 di baris ADR-040 → ADR-042 |

## Penyesuaian atas pesan lead (fit-gap odoo-functional)
Kunci HMAC = byte ASCII string hex (bukan hex-decode, hex ≥ 64); payload `sort_keys=True` (menggantikan "urutan
daftar" di kontrak kerja); cookie juga urut abjad; `all_brands`: `cids` = **semua** company berkode ESB, codes tetap
6; tautan balik `/efn/insight/open`; CSP `script-src 'self'` + JS statis; audit `ir.logging` tanpa nama, retensi Q-INS3
(400 hari); Q-INS1..3 sesuai pesan lead, sisa digeser ke Q-INS4..9. `insight_scope_key` divalidasi ≥ 64 hex (kontrak
kerja: ≥ 32) agar seragam.

## Keputusan yang butuh tanda tangan klien
- **ADR-041** (Proposed): pemilik proyek, IT klien, DPO, Security.
- **Q-INS1** (siapa mendapat grup), **Q-INS4** (jaringan outlet) = pemblokir production; Q-INS2, Q-INS3 (DPO), Q-INS5..9.

## Celah keamanan yang ditemukan (tidak mengubah kontrak kerja diam-diam; dicatat di §26.13)
C1 login CSRF di `POST /sso` (usul cek `Origin`); C2 cookie tanpa prefix `__Host-`; C3 CSV/formula injection pada
ekspor; C4 row policy tanpa `company_code != ''`; C5 restart menghapus cache `jti`; C6 sinkron jam lintas mesin; C7
kompromi insight-web = semua PT (diterima, sama text2sql). Juga: kontrak kerja menyebut Traefik `internal-only`;
§26.11 memakai `internal-ops` sampai Q-INS4 (sesuai klausul "bila ragu").

## Terverifikasi / belum terverifikasi
- **Dibaca:** kontrak kerja G42, ADR-038/039/040, `docs/04` §23–§25, `scope.py` + `test_scope.py` (vektor
  `"ab"*16|1,3|BCR,PB`), `signing.py` (preseden kunci = byte file setelah strip), DDL `v_esb_data_quality` (baris
  `data_age_hours`/`last_run_not_ok` ber-`company_code=''`), middleware Traefik.
- **Belum terverifikasi:** **vektor uji §26.3 (`payload_b64`, `sig_b64`) belum dihitung** — sesi ini tanpa runtime
  Python/Node; prosedur ditulis, efn-lead wajib mengisi nilainya. Metabase OSS tanpa sandboxing/SSO JWT (dari
  pengetahuan dokumentasi Metabase, belum dicek ulang untuk versi repo). Perilaku CSP `form-action` terhadap redirect
  303 per browser; nama query katalog = usulan kanonik (engineer paralel bisa berbeda → selaraskan saat rekonsiliasi);
  estimasi biaya = perkiraan architect; `docs/01` (R-S18, Q-INS) dan inventaris PDP belum diperbarui; Mermaid tidak
  dirender.

---

# ADR-043 — VPS Bima Creative: dev (A) dan ekstraksi ESB (B) (2026-11-18)
Branch `feat/wave-43-esb-migration`, tanpa commit, hanya `docs/**`. Sumber: keputusan user 18 Nov 2026 (via efn-lead),
`CLAUDE.md` K25-02/K25-06, ADR-004, ADR-040, ADR-041, `docs/04` §25, inventaris PDP §2.7/§2.8.11, transfer P1–P8.

## Ringkasan (untuk manajemen)
- Tahap A (tempat kerja pengembang di VPS Bima Creative, tanpa data/password klien) boleh segera.
- Tahap B (penarikan data ESB dengan password klien di VPS) diblokir sampai persetujuan tertulis klien + DPO, perjanjian
  pemrosesan data, akun ESB khusus baca, izin beban, dan konfirmasi hak data. Sebelum Q-ESB1/Q-ESB7 dijawab, backfill
  penuh tidak boleh jalan di mesin mana pun, jadi VPS tidak mempercepat jadwal sebelum itu.
- Biaya B: ±3–5 hari engineer + sewa VM/VPS terpisah (perkiraan ±Rp0,5–1,5 juta/bulan, asumsi).

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-043-vps-bima-creative-dev-dan-ekstraksi-esb.md` | **Baru (Proposed).** Pertentangan K25-06/K25-02/ADR-004/inventaris/ADR-040; opsi 1–6 (+5b VPS atas nama klien) dengan biaya; batas A (A-1..A-7); gerbang B (G-1..G-10); kontrol B; sizing; risiko usulan R-S19/R-S20/R-O11; Q-VPS1..9; tinjau ulang 28 Feb 2027 |
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v16 (MENUNGGU DPO)**: baris §2.7 Bima Creative, §2.8.12, Q-P30/Q-P31, butir belum terverifikasi |
| `docs/compliance/PDP_TRANSFER_LINTAS_NEGARA.md` | P9 (lokasi belum diketahui) + Q-T8 |
| `docs/compliance/PERSETUJUAN_PEMROSESAN_VPS_BIMA.md` | **Baru.** Draf lampiran persetujuan untuk klien/Legal (pihak, tujuan, data, lokasi, kontrol, akses, retensi & hapus, insiden 24 jam, berakhir, prasyarat, tanda tangan) |
| `docs/decisions/README.md` | Catatan pembaruan + baris ADR-043 |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | §5.13 Q-VPS1..9 + catatan usulan risiko |

## Keputusan yang butuh tanda tangan klien
- Pemilik proyek: pengecualian K25-06 (lalu efn-lead mencatat di `CLAUDE.md`; architect tidak mengubahnya).
- Direksi + Legal/DPO: persetujuan pemrosesan + DPA (Q-VPS4, Q-P30), retensi & hapus (Q-VPS6/Q-P31), Q-T8 bila DC di
  luar Indonesia.
- IT klien: Q-ESB1, Q-ESB7; Legal: Q-ESB9. Bima Creative: Q-VPS1..3, Q-VPS8.

## Temuan untuk lead
- Working copy laptop memuat `secrets/esb_core_password_<brand>.txt` (5 brand, hanya nama file yang dilihat). VPS A wajib
  clone bersih dari GitHub; menyalin folder kerja = secret klien pindah ke pihak ketiga.
- Satu daemon Docker bersama untuk A dan B tidak bisa mengisolasi: anggota grup `docker` setara root.
- Runbook `vps-bima-dev.md` dan `vps-bima-esb.md` belum ada (devsecops).

## Terverifikasi / belum terverifikasi
- **Dibaca:** dokumen di atas dan `.gitignore` (`secrets/` diabaikan).
- **Belum terverifikasi:** penyedia/lokasi/spesifikasi/pemegang root VPS; harga sewa & mini PC (asumsi); dukungan
  Docker di Claude Code cloud; nomor pasal UU PDP (51 pemroses, 46 insiden, 56 transfer = rujukan kerja); sizing disk
  ClickHouse (belum diukur); Mermaid tidak dirender.

---

# G43 — Migrasi ESB → Odoo: ADR-042, kontrak §27, IMD/CUP di daftar kode PT (2026-11-18)
Branch `feat/wave-43-esb-migration`, tanpa commit, hanya `docs/**`. Sumber: kontrak kerja G43 bagian C, fit-gap
`docs/fit-gap/G43_MIGRASI_ESB_ODOO.md` (efn-odoo-functional), ADR-040/041, `docs/04` §25–§26, kode
`efn_demand_forecast`, `efn_setup_company` 19.0.1.9.0, pesan efn-lead (catatan BFF G43).

## Ringkasan (untuk manajemen)
- Data induk + saldo awal dipindah ke Odoo dengan fitur standar dan skrip yang bisa diulang serta diuji tanpa menyimpan.
- Histori 24 bulan tetap di gudang data (Insight); Odoo hanya ringkasan harian aliran produk (400 hari) untuk forecast.
  Membuat ulang struk/jurnal histori ditolak (stok, pajak, dan nomor dokumen jadi ganda).
- Biaya fase 2 ±5–7 minggu-engineer (±3–4 minggu kalender); **fase 2 menunggu persetujuan user atas ADR-042**.

## File dibuat / diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-042-migrasi-esb-odoo-dan-histori.md` | **Baru (Proposed).** Opsi histori a-penuh/a-ramping/b/c + biaya; keputusan (c)+(a-ramping); (b) ditolak dengan 5 alasan; hook forecast; master & saldo awal tanpa kode baru; alur berkas + user CH `efn_mig`; keamanan bundel; cutover; dry-run; risiko usulan R-O12/R-O13/R-L12; tinjau ulang 31 Mar 2027 |
| `docs/04_SERVICE_CONTRACTS.md` | **v19.0**: §27 (27.1 IMD/CUP + platform `18-platform-g43.sql`; 27.2 CLI; 27.3 bundel/manifest; 27.4 xmlid & field milik migrasi; 27.5 gerbang/dry-run/rekonsiliasi 7 butir; 27.6 cutover; 27.7 validator; 27.8 `efn_legacy_history` + hook; 27.9 parameter & user teknis; 27.10 ClickHouse `efn_mig` + kunci baru `map_esb_odoo`; 27.11 entitas esb-extract E1–E13; 27.12 L-127..L-138, Q-ESB10..24). Baris IMD/CUP di §12.1, catatan 9 entitas di §16.1, kode PT di §13.1 no. 6 dan §20.1, catatan §25.1 |
| `docs/decisions/README.md` | Catatan pembaruan + baris ADR-042 (sisipan; baris ADR-043 tidak diubah) |

## Penyesuaian atas fit-gap / kontrak kerja
- Aturan hash key dibuat deterministik (hash bila kode bukan `^[A-Z0-9_]{1,48}$`), sehingga contoh fit-gap §3 diralat.
- **`map_esb_odoo` G41 berkunci `(brand, entity, esb_key)` tanpa `company_code`** → produk kembar BCF/BCR saling menimpa.
  Kontrak: kunci baru + `odoo_model`, `run_id`; DROP+CREATE hanya bila tabel kosong.
- Hook forecast mengembalikan `(batas, dict)` agar `efn_demand_forecast` tidak tahu kunci parameter migrasi.
- Upsert memakai `write_uid` user teknis `efn_migration` untuk mendeteksi suntingan pengguna (tanpa model status baru).

## Keputusan yang butuh tanda tangan klien
- **User/pemilik proyek: ADR-042** (syarat fase 2), Q-ESB20 (histori di Odoo?), Q-ESB23 (urutan brand, master IMD/CUP).
- Finance: Q-ESB6 (cutover), Q-ESB16 (metode biaya, akun kliring), Q-ESB21 (TB/AR), Q-ESB24 (berita acara, retensi).
- Ops: Q-ESB10..15, Q-ESB17, Q-ESB22. Legal/Finance: Q-ESB5. DPO: Q-ESB19, entri inventaris bundel migrasi.

## Temuan untuk lead
- `docs/01`: R-O12/R-O13/R-L12 dan Q-ESB10..24 (§5.12) belum ditambahkan (agen ADR-043 sedang mengedit §5.13).
- `docs/08` §6.4 masih memakai kode PT `RTL/FNB` untuk validator.
- ADR-040 §3.1/§4.4 masih menyebut "histori 24 bulan masuk `efn_legacy_history`" → perlu dipersempit (tidak saya ubah).
- Inventaris PDP: entri "Bundel migrasi ESB" belum ada (file sedang diubah agen lain).

## Terverifikasi / belum terverifikasi
- **Dibaca:** dokumen sumber di atas; `_efn_daily_outflow` (stock.move 56 hari); keberadaan `18-platform-g43.sql`
  (11 CHECK + issuer, hanya grep); IMD/CUP di ETL/BFF/ClickHouse `08-g20-entities.sql`.
- **Belum terverifikasi:** fakta CE 19 dikutip dari fit-gap (tidak saya cek ulang di source); valuasi adjustment
  bertanggal mundur, `ir.model.data` modul non-addon, penomoran jurnal valuasi saat dry-run = **[B]**; endpoint ESB paket/
  AR/TB; ukuran data (perkiraan); estimasi biaya = perkiraan architect; kecocokan isi `18-platform-g43.sql` dengan
  daftar 11 CHECK tidak saya baca baris per baris; Mermaid tidak dirender.

---

# G43 fase 2 (W4) — ADR-042 Accepted + amendemen, §27 v19.1, risk register, PDP v17 (2026-11-18)
Branch `feat/wave-43-esb-migration`, tanpa commit, hanya `docs/**`. Sumber: kontrak kerja fase 2 efn-lead (keputusan
user 18 Nov: ADR-042 disetujui, Q-ESB20 = histori penjualan di Odoo rinci, Q-ESB23 = pilot PB, supermarket di luar G43),
DDL `12-g41-esb.sql` (`fact_esb_sales_line`, `v_esb_sales_daily`).

## Ringkasan (untuk manajemen)
- ADR-042 kini **Accepted**. Histori penjualan 24 bulan bisa dilihat di Odoo (harian per outlet × menu + per baris
  struk) sebagai arsip baca-saja; tetap bukan transaksi, jadi stok/pajak/nomor dokumen aman. Pilot = Paris Baguette.
- Dampak: DB Odoo **±2–2,7 GB untuk PB** (±4,5–6,5 GB lima brand, perkiraan) + backup ikut membesar; angka resmi dari
  uji coba PB. Biaya fase 2 naik dari ±5–7 ke **±6,5–9 minggu-engineer**.

## File diubah
| File | Perubahan |
|---|---|
| `docs/decisions/ADR-042-migrasi-esb-odoo-dan-histori.md` | Status **Accepted 18 Nov 2026** + §0 amendemen A1–A3; §2.2 opsi S0–S3 (ukuran baris/GB, backup, biaya); §3.1 tiga model arsip + bulk load; menu arsip; segmentasi bundel; dry-run ukur `table_bytes`; biaya ±6,5–9; R-T08 ditambah; Q-ESB2/20/23 terjawab |
| `docs/decisions/README.md` | Catatan pembaruan + baris ADR-042 → Accepted |
| `docs/04_SERVICE_CONTRACTS.md` | **v19.1**: §27 status Accepted; §27.2 importer `odoo_import_esb.py`, langkah grup `history`, **tabel urutan impor 1–13**, env `EFN_MIG_SALES_LINE_MONTHS`/`EFN_MIG_SEGMENT_MAX_ROWS`, tmpfs ≥ 768 MB; §27.3 manifest `sales_line_months`/`parent_run_id`/`segment`; **§27.3a segmentasi**; §27.5 gerbang (5) + rekonsiliasi 5a–5d; §27.7 aturan validator baru; §27.8 model `sales.daily`/`sales.line` + grup `group_legacy_sales_reader`; **§27.8a bulk load** + perkiraan ukuran; §27.9 parameter `sales_line_months`; §27.10 DDL `14-g43-migration.sql`; L-139..L-143; Q-ESB2 (§25.9), Q-ESB20, Q-ESB23 terjawab |
| `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` | R-O12, R-O13 (§4.5), R-L12 (§4.3); §5.12 blok Q-ESB10..24 (Q-ESB2/20/23 terjawab). §5.13 tidak disentuh |
| `docs/decisions/ADR-040-integrasi-esb-core-datamart.md` | §3.1 butir 1, diagram, §3.2, §4.4 dipersempit mengikuti ADR-042; Q-ESB2 terjawab; ADR-040 tetap Proposed |
| `docs/compliance/PDP_DATA_INVENTORY.md` | **v17** §2.8.13 (bundel migrasi, arsip histori Odoo, partner B2B), 3 baris retensi §3, **Q-P32**, catatan §5 |
| `docs/08_ODOO_FIT_GAP.md` | §6.4 kode PT `EFN/GL/PB/BCR/BCF/WTZ/IMD/CUP/FARM` (aturan 3 & 6) + rujukan `--source esb-bundle` |

## Temuan/keputusan kontrak yang perlu diketahui W1/W2/W3 (lewat lead)
1. **Segmentasi bundel histori (§27.3a, L-141)** — kontrak fase 1 satu bundel AES-GCM; PB ±8 juta baris tidak muat di
   memori 1 GB. Export histori = satu bundel per company × bulan (+ pecah per gudang bila > 500 ribu baris), gzip di
   dalam tar, batas dekompresi 50× / 512 MB.
2. `sales.line`: **tanpa constraint unik dan tanpa `run_id` per baris**, `_log_access=False` disarankan; idempotensi =
   ganti-per-irisan (DELETE + INSERT per company × gudang × bulan, satu transaksi). `product_id` boleh kosong
   (`esb_menu_code` disimpan).
3. Field `outflow` (flow.daily) dan `net` (sales.daily) diisi di SQL/export karena compute ORM tidak jalan pada bulk.
4. Grup baca penjualan = `efn_legacy_history.group_legacy_sales_reader` (imply dari `point_of_sale.group_pos_manager`);
   modul depends `point_of_sale` ditambahkan.
5. DDL ClickHouse migrasi = `14-g43-migration.sql` (13 sudah dipakai G42) — §27.10 diralat.
6. Nama flag pengaktif saldo awal di tabel urutan (`--enable-opening-balances`) = usulan; importer boleh memakai nama
   lain asalkan default mati dan dicatat di README.

## Keputusan yang butuh tanda tangan klien
- **Sudah:** ADR-042 (user, 18 Nov), Q-ESB20, Q-ESB23 (pilot PB).
- User: setelah dry-run PB — terima ukuran DB/backup aktual atau turunkan `sales_line_months`.
- Finance: Q-ESB6 (cutover PB lebih dulu), Q-ESB16, Q-ESB21, Q-ESB24. Ops: Q-ESB10..15, 17, 22. Legal/Finance:
  Q-ESB5. DPO: Q-ESB19, **Q-P32** (sales_num bukan PII, retensi bundel & arsip, partner B2B perorangan).
- PO: urutan brand setelah PB dan master IMD/CUP sebelum Q-ESB5 (default ADR-042 §3.6).

## Terverifikasi / belum terverifikasi
- **Dibaca:** DDL `fact_esb_sales_line` (kunci, kolom) dan `v_esb_sales_daily` (agregat semua `row_type`) dari repo;
  tidak ada modul `efn_legacy_history` di repo saat menulis (W2 paralel) → kontrak belum dicocokkan dengan kode.
- **Belum terverifikasi:** semua angka ukuran (25 toko PB, ±450 baris/toko/hari dari prototipe G41, byte/baris PG =
  hitungan architect, rasio kompresi WAL-G); akses `COPY` lewat cursor Odoo 19 **[B]**; perilaku Odoo saat model dengan
  `_log_access=False` dipakai view pivot/list (diasumsikan normal); jumlah toko brand lain; nomor pasal UU PDP (Legal);
  Mermaid tidak dirender.
# Supermarket — Gelombang 0: ADR-044..048, revisi ADR-041, kontrak §28 (2026-11-18)

Worktree `E:\Projects\efn-platform-g44`, branch `feat/wave-44-supermarket-foundation`. Dokumen saja, tanpa kode. Tidak di-commit.

## Ringkasan (untuk manajemen)
Lima keputusan arsitektur baru untuk bisnis supermarket (semua **Proposed**): WhatsApp tidak resmi hanya untuk promo
(mati di production sampai penerimaan risiko tertulis), gudang pusat di PT yang sama dengan toko, forecast statistik
dengan kalender budaya, pelacakan perilaku pengunjung berbasis persetujuan, dan email lewat SMTP. Dashboard Insight
diperluas ke level toko. Yang paling mendesak diputuskan klien: penerimaan risiko WhatsApp tidak resmi (pemilik +
Legal), dasar hukum pelacakan (DPO), serta perlakuan pajak & izin gudang DC (konsultan pajak + Legal).

## File dibuat / diubah
- **Baru:** `docs/decisions/ADR-044-whatsapp-unofficial-promo-notify-me.md`, `ADR-045-distribution-center-satu-pt-dan-restriksi-assortment.md`,
  `ADR-046-forecast-engine-g44-statistik-kalender-budaya.md`, `ADR-047-tracking-perilaku-visitor-dan-kampanye-tertarget.md`,
  `ADR-048-email-smtp-generik.md`.
- **Diubah:** ADR-011 (catatan "diubah sebagian oleh ADR-044"), ADR-041 (§3.3 cakupan outlet + 5 persona, sumber
  `res.users.efn_outlet_warehouse_ids`), `docs/decisions/README.md` (pembaruan + baris 044–048; 042/043 sengaja tidak
  dicantumkan), `docs/04_SERVICE_CONTRACTS.md` (header v20.0, §12.1 revisi kode `SMD`, **§28** baru),
  `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` (R-B16, R-B17, R-T21, R-L13, R-L14, R-S21, R-O14; §5.14),
  `docs/compliance/PDP_DATA_INVENTORY.md` (v16, §2.8.12, baris retensi §3).
- **Tidak diubah: `CLAUDE.md`** — lihat bagian berikut.

## Penomoran yang dipakai (menghindari bentrok dengan branch G43 yang belum masuk `main`)
- ADR **044–048** (042/043 milik G43). `docs/04` **§28** dan **L-144..L-163** (§27 + L-127..L-143 milik G43).
- `docs/01` **§5.14** (§5.13 milik G43). Risiko: **R-B16, R-B17, R-T21, R-L13, R-L14, R-S21, R-O14** (R-S18 dicadangkan
  ADR-041; R-S19/R-S20, R-L12, R-O11..R-O13 dipakai G43).
- Pertanyaan: **Q-SM1..Q-SM13 milik fit-gap** `docs/fit-gap/G45_SUPERMARKET.md` §7; architect **Q-SM14..Q-SM29**. Draf
  awal saya memakai Q-SM1..Q-SM19 dan sudah dinomori ulang di semua file setelah fit-gap masuk; yang tumpang tindih
  dirujuk ke nomor fit-gap (Q-SM1 kode PT, Q-SM5 pajak, Q-SM9 sisa umur, Q-SM11 jadwal kirim, Q-SM13 alkohol).

## Usulan perubahan `CLAUDE.md` (belum diterapkan — butuh efn-lead + persetujuan user)
Rencana Gelombang 0 meminta perubahan `CLAUDE.md`, tetapi permintaan itu datang lewat agent, dan aturan saya melarang
mengubah `CLAUDE.md` atas instruksi agent. Teks siap-tempel:
1. Sumber kebenaran butir 5, ganti akhir kalimat menjadi: "… multi-instance Odoo, Baileys untuk OTP/notifikasi
   transaksional (pengecualian terbatas promo & notify-me: ADR-044)."
2. Prinsip WhatsApp, ganti menjadi: "- WhatsApp **Cloud API resmi** untuk OTP, pesanan, pembayaran, loyalty, dan semua
   pesan transaksional. **Pengecualian terbatas (ADR-044, Proposed, K18-01):** library tidak resmi (Baileys) hanya
   untuk promo personal & notify-me/price alert supermarket, di service terisolasi `services/wa-unofficial` dengan nomor
   terpisah, `WA_UNOFFICIAL_ENABLED=false` default dan **OFF di production** sampai penerimaan risiko tertulis pemilik
   proyek + Legal (Q-SM14). Library unofficial lain tetap dilarang."
3. Baris baru di tabel K25 (setelah K25-13):
   `| **K18-01** | **Supermarket (18 Nov 2026)**: PT demo "PT Supermarket Demo" (`SMD`), DC + 5 outlet, kanal POS/Super-App/web/kiosk, siap pilot produksi. | DC = warehouse di PT yang sama (`resupply_wh_ids` CE) + `efn_assortment` (ADR-045); forecast statsforecast + kalender budaya + shelf-life cap, 4 keluaran dengan approval (ADR-046); lot + expiry semua SKU, markdown per lot `efn.lot.markdown` (berlaku offline); tracking perilaku dengan consent `tracking` + kampanye disetujui marketing (ADR-047, OFF prod sampai DPO); email SMTP (ADR-048); WA unofficial terbatas (ADR-044, OFF prod); dashboard per persona & per outlet di Insight (ADR-041 §3.3). Kontrak `docs/04` §28; fit-gap `docs/fit-gap/G45_SUPERMARKET.md`. Belum dibangun. | ADR-011 (diubah sebagian), ADR-041, ADR-044..048 |`

## Keputusan yang butuh tanda tangan klien
| Butir | Pemutus | Pemblokir apa |
|---|---|---|
| Q-SM14 penerimaan risiko tertulis WA unofficial | Pemilik proyek + Legal | `WA_UNOFFICIAL_ENABLED` di production |
| Q-SM16/17/26 dasar tracking, retensi, profiling (+ DPIA) | DPO | `BEHAVIOR_TRACKING_ENABLED`, `PROMO_CAMPAIGN_ENABLED` |
| Q-SM18 transfer nomor + isi promo ke WhatsApp tanpa DPA | DPO | WA unofficial |
| fit-gap Q-SM5 (+ tambahan architect) PPN DC → outlet, NITKU | Konsultan pajak | Struktur DC (ADR-045) sebelum go-live |
| Q-SM20 KBLI & pendaftaran gudang DC | Legal | Struktur DC (ADR-045) |
| fit-gap Q-SM1 nama/NPWP/kode PT (`SMD`) | Pemilik proyek | `efn_core` Selection (G44 awal) |
| Q-SM19 penyedia SMTP + DPA | IT klien + DPO | `EMAIL_ENABLED` |
| Q-SM23 usulan lewat cut-off, Q-SM24 cap kampanye, Q-SM29 persona Insight | Ops, Marketing + Finance, Pemilik | Default sementara dipakai |

## Temuan untuk lead / agent lain
1. **Koreksi brief regulasi:** PER-07/PJ/2021 menurut DDTC & pajak.go.id (sekunder) mengatur PPN ekspor/impor, bukan
   pemusatan; rezim kini PMK-81/2024 (NITKU). KBLI 2025 (sekunder) memindahkan pergudangan umum ke 52109; 52101 kini
   sistem resi gudang; 52102 gudang dingin. Dicatat di ADR-045 dan R-L14.
2. **Perbedaan dengan fit-gap (belum diputuskan):** voucher kampanye — architect merekomendasikan kode kupon **tanpa
   partner** (Odoo tidak menerima data member); fit-gap §5 mengusulkan `loyalty.card.partner_id` per member. Perlu
   keputusan efn-lead + efn-odoo-functional sebelum G46 (ADR-047 §3.4, `docs/04` §28.7).
3. **Masukan fit-gap yang sudah diterapkan:** rute DC = `resupply_wh_ids` (bukan `efn_ck_production`); DSD = rute Buy di
   orderpoint outlet; usulan PO = RFQ draft CE dari orderpoint manual (tanpa model usulan PO sendiri); `trigger=manual`;
   kelipatan `replenishment_uom_id`; `efn_assortment` di awal G44; outbox Odoo + klaim BFF (Odoo tidak publish ke
   RabbitMQ); `efn.lot.markdown` (offline, tidak online fase 1); FEFO POS + blok kedaluwarsa = gap `efn_expiry_monitor`.
4. **Keputusan desain architect:** net requirement usulan dihitung di Odoo dengan stok live, worker hanya mengirim
   forecast (L-147); event perilaku lewat PG staging 7 hari lalu ETL (tanpa pengecualian ADR-003, L-153);
   `notify.price_alert` ditambahkan di luar daftar brief; `to_e164` hanya di `notify.wa_unofficial` (L-159).
5. Tugas lanjutan architect (setelah DPO memberi arah): `PDP_CONSENT.md` (purpose `tracking`),
   `PDP_TRANSFER_LINTAS_NEGARA.md` (WhatsApp unofficial), `DPIA_DRAFT.md` (tracking/profiling).

## Terverifikasi / belum terverifikasi
- **Dibaca:** rencana supermarket (requirement terkunci), ADR-011/041, indeks ADR, `docs/04` §4/§10/§18/§26, `docs/01`
  register risiko & §5, inventaris PDP, `consent.service.ts` (purpose `location|marketing|privacy`), README
  `efn_demand_forecast` & `efn_ck_production`, fit-gap G45 §0–§8; penomoran G43 dibaca (read-only) dari worktree
  `E:\Projects\efn-platform` tanpa mengubahnya.
- **Belum terverifikasi (sumber sekunder/pengetahuan):** status pemusatan PPN saat ini & perubahan PMK-81/2024;
  KBLI 2025 dari OSS/BPS primer; ketentuan pendaftaran gudang Kemendag; teks ToS WhatsApp terbaru; versi & status
  Baileys dari npm/GitHub primer (sekunder: MIT, 7.0.0-rc13/rc14); daftar host egress WhatsApp; lisensi statsforecast
  (Apache-2.0) dan `holidays` (MIT) dari repo primer; cakupan "Cuti Bersama" `holidays` per tahun; volume event
  (asumsi ±0,5 juta/hari simulasi); semua estimasi biaya = perkiraan architect. Mermaid tidak dirender. Tidak ada
  runtime/test yang dijalankan (dokumen saja).

---

# Gelombang 47 — Kontrak byte-exact EFN Insight supermarket per persona (2026-11-20)

- **Branch/worktree:** `feat/wave-47-insight-supermarket` di `E:\Projects\efn-platform-g47`. Dokumen saja, tanpa kode.
- **Dibaca read-only:** `E:\Projects\efn-platform-g45` (PR #114, `efn_expiry_monitor`), `E:\Projects\efn-platform-g50`
  (PR #117: `16-g50-behavior.sql`, `20-platform-g50a.sql`, `efn_campaign`, `docs/04` v20.2).

## Ringkasan (untuk manajemen)
Kontrak dashboard supermarket untuk lima peran sudah lengkap di `docs/04` §28.13. Kepala toko hanya melihat tokonya, dan
margin/GMROI hanya terlihat oleh Direksi dan Category manager. Kedua aturan ini dikunci di database, tidak hanya di
layar. Estimasi ±25–33 hari-engineer, ditambah ±4,5 hari untuk kartu near-expiry dan marketing yang menunggu PR #114/#117.
Yang perlu diputuskan klien: siapa memegang peran apa (Q-SM29), definisi metrik (Q-INS-S1..S4, S12), dan akses kepala
toko dari ponsel (Q-SM45).

## File diubah
| File | Isi |
|---|---|
| `docs/04_SERVICE_CONTRACTS.md` | header v20.3; §28.11 menjadi penunjuk; **§28.13 baru** (16 subbagian: dependensi, persona, cakupan, `eit2`/`eis2`, setting & `SQL_efn_sig2`, row policy 3 kelas, 14 mart/dim + job/watermark, 28 view + pemetaan kartu, kesegaran, rute/filter/tautan Odoo, flag, L-186..L-199, Q-SM40..Q-SM45, risiko, estimasi) |
| `docs/decisions/ADR-041-insight-web-sso-odoo.md` | §3.4 revisi (opsi tanda tangan S1/S2, modul jembatan) + pemicu tinjau ulang |

## Keputusan teknis kunci (usulan architect; perlu diterima lead)
1. `SQL_efn_sig2` menandatangani juga `personas` dan `cats` (menyimpang dari ringkasan §28.11). Alasannya: biaya ±1 hari
   sekarang, sedangkan menambahkannya nanti butuh format token baru.
2. Modul jembatan `efn_insight_sm` (auto_install) memuat grup persona dan field `efn_insight_categ_ids`.
3. Baris tingkat PT memakai `warehouse_id = 0`. Kepala toko tidak mendapat nilai 0.
4. Q-SM37: pemetaan `(channel_code, outlet_code)` → `efn.online.outlet.warehouse_id`. Ini keputusan lead sementara (L-190)
   dan masih perlu dikonfirmasi Data + Ops.
5. `fact_visitor_funnel` tidak dibuat; funnel memakai agregat G50 yang sudah ada.
6. Fill rate DC dihitung per baris usulan: qty terkirim di picking usulan beserta backorder-nya, dibagi `qty_approved`.
7. Kesegaran stok memakai ambang 75/135 menit, bukan 30/60 seperti permintaan desain, karena snapshot stok hanya per
   60 menit (L-195).
8. Urutan merge #114 → #117 → G47. Bila G47 masuk lebih dulu, view perilaku ditahan di file `18-g47-…`.

## Penyelarasan dengan spesifikasi desain (`docs/design/insight-supermarket.md`)
Semua ID kartu ST-/EX-/CM-/DC-/MK- sudah dipetakan ke view dan kolom (§28.13.9). Kartu yang menunggu atau tidak bisa
dipenuhi:
- **MK-0 "≈ N% perangkat":** tidak dapat dipenuhi, karena perangkat tanpa consent memang tidak dicatat.
- **MK-1 pengunjung unik per periode:** hanya sebagian (Σ perangkat-hari).
- **MK-4 omzet inkremental:** tidak dihitung.
- **EX-1 YoY:** baru tersedia setelah ada 12 bulan histori SMD.
- **Omzet online:** menunggu ETL `source='online'`.

Butir dari lead yang sudah ditangani:
- `outlet_type` ada di semua view yang memuat warehouse.
- Cakupan Price Hunter tersedia lewat `sample_n_30d`, `last_sample_date`, dan `v_sm_price_coverage`.
- Kesegaran diekspos lewat `v_sm_freshness`.
- Basis omzet tanpa PPN, tanpa istilah PB1.
- Id record Odoo tersedia untuk tautan "Buka di Odoo".
- Q-INS-S9 default "tidak". Karena allowlist persona sudah memuat `exec`, mengubahnya nanti cukup di aplikasi.

## Keputusan yang butuh tanda tangan klien
- **Q-SM29 dan Q-SM44:** penetapan persona, dan apakah kepala toko boleh melihat nilai HPP near-expiry dan susut.
- **Q-INS-S1..S4, S12:** definisi GMROI, OOS, stok kritis, fill rate, dan basis pajak. Kontrak sudah memakai default.
- **Q-SM40:** sumber nilai susut SMD.
- **Q-SM41:** definisi "pengunjung".
- **Q-SM42:** `company_id` produk.
- **Q-SM43:** panjang kode outlet online.
- **Q-SM45:** akses dari ponsel / jaringan outlet.

## Temuan untuk lead / agent lain
- `fact_sales_line` belum memuat penjualan online, jadi omzet SMD saat ini hanya POS dan kiosk.
- ETL waste G32 membaca kolom `efn_ck_production`. Untuk scrap SMD perlu fallback `stock_location.warehouse_id`, dan
  nilai susut belum terbukti terisi (Q-SM40).
- `efn_etl` di-REVOKE dari `platform.campaign*` (G50). Hasil kampanye diambil lewat view agregat baru
  `platform.v_campaign_stats` yang tidak memuat `member_id`.
- Regex `outlet_code` di event dibatasi 16 karakter, sedangkan di Odoo 24 karakter (Q-SM43).
- Nilai `payload_b64`/`sig_b64` dan sig2 untuk vektor uji **belum dihitung**. Builder Odoo dan insight-web menghitungnya,
  lalu lead membandingkan sebelum merge (pola G42).

## Terverifikasi / belum terverifikasi
- **Terverifikasi** di source Odoo 19.0 (raw.githubusercontent.com/odoo/odoo/19.0):
  - `stock.location.warehouse_id` dengan `store=True`;
  - `stock.move.quantity`, `product_uom_qty`, `location_final_id`, `move_dest_ids` (`stock_move_move_rel`);
  - `pos.order.line.coupon_id` → `loyalty.card`.
- **Terverifikasi** dari kode repo (main, #114, #117): nama tabel/kolom mart G44/G50, model `efn.expiry.alert`,
  `efn.lot.markdown`, `efn.replenishment.*`, `efn.online.outlet`, dan `efn.campaign`.
- **Belum terverifikasi:**
  - nilai vektor HMAC/SHA256;
  - `efn_waste_value` pada scrap SMD;
  - CE yang menggabungkan move beberapa usulan ke satu picking;
  - kupon di `sale.order.line`;
  - `purchase.order.line.qty_received` tersimpan;
  - pola URL `/odoo/...`;
  - perilaku CREATE VIEW ClickHouse 24.8 atas tabel yang belum ada;
  - harga SMD termasuk pajak.

  Semua estimasi adalah perkiraan architect. Tidak ada test yang dijalankan.

## G47 lanjutan — keputusan pemilik proyek 20 Nov 2026 (L-200..L-203)

**Ringkasan (manajemen):** definisi KPI kini diatur per PT di Odoo tanpa ubah kode, Omzet tampil termasuk PPN, dan
kepala toko boleh melihat nilai HPP susut dan near-expiry tokonya. Tambahan biaya ±2–2,5 hari-engineer; total G47 menjadi
±31,5–40 hari-engineer.

**Perubahan di `docs/04` §28.13 (v20.3):**

*Konfigurasi KPI (§28.13.8c, baru)*
- Model Odoo `efn.insight.sm.kpi` (per PT, kunci tertutup, validasi tipe/rentang) dan grup
  `efn_insight_sm.group_insight_kpi_admin`, teraudit `efn_audit`.
- ETL `sm_dims` menyalin ke `dim_sm_kpi_config`; insight-web membaca lewat view `v_sm_kpi_config`.
- 39 kunci: definisi GMROI, OOS, stok kritis, fill rate, waste, ambang warna, dan ambang kesegaran.
- Perubahan berlaku ≤ 1 siklus ETL dan **ikut menghitung ulang angka historis**, karena mart kini menyimpan nilai mentah
  dan view yang menghitung status.

*Mart dan view*
- `agg_sm_stock_daily` kini menyimpan nilai mentah (`sold_28d`, `qty_sold_28d`); status OOS/kritis tidak lagi disimpan.
- `fact_dc_fill_rate` mendapat kolom `qty_received` dan `last_received_at`.
- View stok, stok kritis, fill rate, GMROI, dan kesegaran membaca konfigurasi.
- Kolom `net_sales_incl_tax`, `tax`, dan `avg_basket_incl_tax` ditambahkan di `v_sm_sales_daily` dan
  `v_sm_outlet_daily`.

*Keputusan*
- **L-199 digantikan L-202:** Omzet termasuk PPN; margin, GMROI, Waste %, dan HPP tanpa PPN. Label kartu ditabelkan di
  §28.13.11.
- **L-203 (menutup Q-SM44):** persona `store` dapat melihat nilai HPP susut dan near-expiry, hanya untuk `wids`-nya, tanpa
  kelas policy baru. Daftar persona view memang sudah memuat `store`.
- Margin, GMROI, nilai stok total, dan PO tetap tertutup bagi `store`.
- Konsekuensi yang dicatat: HPP satuan lot bisa diturunkan dari `value_cost / qty`.

**Default yang berbeda dari contoh pemilik (L-201)** — definisi contoh pemilik tetap tersedia sebagai opsi konfigurasi:
- **Penyebut OOS:** SKU ber-orderpoint, karena kebijakan assortment `open` membuat penyebut "ter-assortment" sama dengan
  seluruh katalog.
- **Stok kritis:** ≤ min **atau** cakupan < 2 hari. SKU tanpa penjualan tidak pernah kritis bila hanya memakai cakupan.
- **Fill rate:** qty **dikirim**. Penerimaan di outlet sering divalidasi terlambat.

**Pertanyaan yang ditutup:** Q-INS-S1..S4, Q-INS-S12, Q-SM44.

**`docs/design/insight-supermarket.md` (milik designer):** catatan architect ditambahkan di §0, baris kamus metrik
diselaraskan, §7 butir 4 (pajak) dan catatan ambang di §8 disesuaikan, dan Q di §10 dicoret sebagai ditutup.

**Belum dilakukan:** commit lokal. Agent ini tidak punya akses shell/git di sesi ini, jadi perubahan masih berupa file yang
belum di-commit di worktree `E:\Projects\efn-platform-g47`.

**Belum terverifikasi:**
- Rantai `stock_move_move_rel` dari picking DC ke penerimaan outlet di resupply CE 19 (untuk `qty_received`).
- Besaran PPN efektif SMD; contoh 11 % hanya ilustrasi.
# G50 — kontrak §28 diselaraskan dengan implementasi kampanye supermarket (2026-11-20)

Worktree `E:\Projects\efn-platform-g50`, branch `feat/wave-50-supermarket-campaign`. Dokumen saja, tanpa kode, tidak
di-commit.

Kontrak kampanye supermarket kini mengikuti kode yang sudah dibangun (v20.2). Semua fitur mati secara default dan
terkunci di production sampai ada nomor persetujuan DPO/Marketing/Finance/Legal (termasuk DPA email) dan izin
Superadmin. Temuan penting: Odoo dan BFF, serta segment-worker dan Odoo, belum memakai format data yang sama, sehingga
uji end-to-end pasti gagal sampai Odoo (payload klaim) dan segment-worker (ringkasan segmen) diperbaiki (±1,5–2
hari-engineer). Sembilan pertanyaan klien baru (Q-SM30..Q-SM39; Q-SM35 sudah diputuskan lead → L-185).

- `docs/04_SERVICE_CONTRACTS.md`: header v20.2; §28 (status + penomoran G50 + ringkasan); §28.1; §28.5a (catatan);
  §28.6 (consent/galat/`company_code`/`unknown_channel`/`purchase`); **§28.6a baru** (staging `behavior.*`, retensi,
  erasure `subject_erasure`, ClickHouse); §28.7 (tabel queue + catatan); **§28.7a** (RPC `efn_campaign`), **§28.7b**
  (payload kanonik + selisih implementasi, fixture normatif), **§28.7c** (segmen → BFF); §28.8 + **§28.8a**
  (`GET /v1/me/inbox`, price alert, `GET /v1/config`); §28.9; §28.10 (flag, gate, secret, izin RMQ); §28.11 (catatan);
  §28.12 (L-154/L-156/L-163 dianotasi, **L-169..L-185**, **Q-SM30..Q-SM39**).
- **Koreksi lead (putaran 2, 20 Nov 2026), sudah diterapkan:** ringkasan segmen = validator Odoo (`metrics` datar
  `{kunci: angka}`, `generated_at`, `summary` ≤ 256), segment-worker menyesuaikan; `voucher_program_ref` =
  `loyalty.program:<id>`; konvensi tanggal WIB → UTC dipakai; Odoo: regex `segment_code` 40 karakter, tolak kampanye
  tanpa kanal, `kind=segment` wajib segmen saat approval; Q-SM35 → **L-185** (event `purchase` dari `order.paid`, consent
  `tracking` akun, POS belum tercakup); `features.notify_channels` di §28.8a; layar `/inbox` Super-App (sedang dibuat);
  normalizer payload lama di BFF dihapus (satu format + fixture normatif).
- **Re-review security (putaran 3, 20 Nov 2026), sudah diterapkan:** §28.7c body segmen wajib `company_code` (satu run =
  satu PT, `409 run_company_mismatch`, `400 unsupported_schema`, fixture `services/segment-worker/tests/fixtures/
  segment_members_v1.json`; SEC-G50-16/SEC-08); §28.6 + Q-SM33/Q-SM35: teks consent `tracking` wajib menyebut pembelian
  online & penautan akun sebelum production (SEC-G50-17); DLQ WA TTL 24 jam + max-length, `behavior.event.dlq` 7 hari.
  `docs/compliance/PDP_DATA_INVENTORY.md` **v19**: §2.8.12a baru (member_email, email_outbound, email_unsubscribe_used,
  wa_unofficial_recipient/outbound, antrean WA, purchase_emitted, event `purchase`, subject_erasure, segment_member,
  inbox/delivery, member_voucher — tujuan, dasar, kolom PII, enkripsi, retensi dari kode, penerima SMTP/WhatsApp) +
  9 baris retensi §3 (SEC-G50-18). Temuan: `member_email.email_enc` dan `member_voucher.code_enc` belum terdaftar di
  registry rotasi kunci; email & jejak WA belum ikut DSAR export.
- ADR-044 §3.2, ADR-047 §6a, ADR-048 §3.1: bagian "Revisi G50"; status tetap Proposed.

## Temuan (untuk lead)
1. **Pemblokir end-to-end (SEC-G50-02 + temuan kedua):** (a) `_efn_outbox_payload` Odoo mengirim `title`/`body` datar,
   `voucher{…}` bersarang, `voucher_program_ref` integer, tanggal `YYYY-MM-DD`, tanpa `voucher_value_idr` → semua baris
   ditolak `parseCampaignPayload` BFF; (b) **belum tercatat di security review:** `efn_campaign_proposal_upsert` menolak
   `metrics` bukan angka, padahal segment-worker mengirim `as_of` (string), `top_products` (list), `reason_counts`
   (objek) → semua ringkasan `422 invalid_input`. Kontrak (L-181, koreksi lead): (a) Odoo menyesuaikan ke BFF,
   (b) segment-worker menyesuaikan ke Odoo — `top_products` dan `as_of` tidak dikirim di v1.
2. Regex `segment_code` Odoo `{1,47}` vs BFF `{1,39}`; Odoo mengizinkan kampanye tanpa kanal, BFF menolak — Odoo
   menyesuaikan (§28.7b). Catatan: `summary` Odoo saat ini menerima ≤ 500, kontrak menetapkan ≤ 256.
3. Pemisahan user `efn_segment_<kode>` / `efn_campaign_<kode>` hanya ditegakkan gateway (path per CN); kedua user satu
   grup Odoo `group_campaign_bot` → usulan grup per metode (backlog).
4. README `services/segment-worker` dan docstring `config.py`/`odoo.py` masih menyebut `odoo_api_key_campaign_<kode>`;
   compose sudah menunjuk secret segmen — README perlu disesuaikan.
5. Fixture `efn_campaign/tests/fixtures/campaign_payload_v1.json` belum ada di worktree; gate `EMAIL_DPA_APPROVAL_REF`
   belum ada di `deploy-validate.sh` — keduanya dicatat "menyusul" di kontrak.

Q-SM30 `member_bound` (Marketing + DPO), Q-SM31 markdown lewat approval (Marketing + Ops), Q-SM32 ambang 4-eyes
(Marketing + Finance), Q-SM33 teks banner (DPO + Legal), Q-SM34 alur email member (Pemilik + DPO), Q-SM36 host egress WA (IT/Security, PoC), Q-SM37 `outlet_code → warehouse_id` (Data + Ops),
Q-SM38 consent per purpose vs kanal (DPO), Q-SM39 re-grant `tracking` (DPO). Tetap terbuka: Q-SM14/16/17/18/19/24/26.

- **Dibaca dari kode:** `odoo-campaign.ts`, `campaign-message.ts`, `campaign-inbox.controller.ts`, `behavior.controller.ts`,
  `behavior-message.ts`, `alert-message.ts`, `wishlist.controller.ts/service.ts`, `segment-ingest.service.ts`,
  `segment-internal.server.ts`, `wa-unofficial.contract.ts`, `email.notifier.ts`, `efn_campaign.py`,
  `efn_campaign_outbox.py`, `campaign_api.py`, `segment-worker/contract.py`, `config.py` (grep), `haproxy.cfg` (grep),
  `deploy-validate.sh`, `docker-compose.segment.yml` (grep), daftar tabel `20/21-platform-g50*.sql`, `16-g50-behavior.sql`.
- **Diverifikasi sumber primer (github.com/advisories, 20 Nov 2026):** GHSA-qvv5-jq5g-4cgg (Baileys < 6.7.22, kritis,
  CVE-2026-48063); GHSA-c7w3-x93f-qmm8 (nodemailer < 8.0.4, rendah).
- **Belum terverifikasi:** semua perilaku runtime (tidak ada test yang saya jalankan); kolom lengkap tabel SQL (hanya
  nama tabel + laporan agent); host egress WhatsApp; lisensi nodemailer 10.x; isi `rabbitmq-entrypoint.sh`; bahwa
  consumer `notify.push` adalah jalur WhatsApp Cloud API (diambil dari keputusan lead/laporan BFF).

---

# G47 — koreksi fit-gap C-1..C-9 diserap ke §28.13 v20.4 (2026-11-21)

## Ringkasan (untuk manajemen)
Kontrak dashboard supermarket disamakan dengan kode G47 yang sudah ditulis. Sembilan koreksi fit-gap Odoo diperiksa
satu per satu terhadap kode; semuanya ada di kode, dengan beberapa perbedaan kecil yang kini tercatat. Dua keputusan
pemilik proyek 21 Nov dicatat: pengelola definisi KPI boleh siapa saja (tanpa SoD sistem), dan outlet SMD menerima
barang dua langkah sejak awal. Tidak ada biaya atau waktu tambahan, karena semuanya sudah dibangun.

## File diubah (worktree `efn-platform-g47`, tanpa menyentuh kode)
- `docs/04_SERVICE_CONTRACTS.md`: judul v20.4; §28.13 header + ringkasan v20.4 + status; §28.13.1 (file `18-g47` tidak
  dibuat); §28.13.2 (privilege per grup, `kpi_admin` tanpa SoD, audit `CONTROL_SPECS`); §28.13.3 (`cats`); §28.13.8
  (baris tabel fill rate/PO/`fact_scrap`/kampanye, definisi `qty_shipped`/`qty_received` + UoM, `from_orderpoint`,
  redemption online, `fact_scrap`, grant v20.4, view `efn_etl.purchase_partner`); §28.13.8c (seed, kanonik, hak);
  §28.13.9 (`is_default`); §28.13.10 (mart `waste` = `sm_scraps`); §28.13.11 (pola URL Odoo 19); §28.13.13 (L-204..L-215);
  §28.13.14 (Q-SM40 bagian teknis, Q-G47-1/2 diputuskan); §28.13.15 (daftar verifikasi baru).
- `docs/fit-gap/G47_INSIGHT_SM.md`: catatan pembaruan di atas; kolom Status tabel §9 ("diserap docs/04 v20.4 (L-xxx)");
  tanda inline C-1/C-2/C-5; Q-G47-1 ditandai diputuskan; Q-G47-2 merujuk L-207.

## Perbedaan kode vs fit-gap/kontrak (kode menang, sudah dicatat)
1. C-8: tautan daftar log bias (`efn_replenishment_bias_log_action`) ada di fit-gap §5.2 dan kontrak v20.3, tetapi
   **tidak ada** di `lib/odoo-links.ts`. Dicatat "tidak dibangun" (L-213).
2. C-2: bagian SoD opsional tidak dibangun (sesuai Q-G47-1). Sequence privilege 20..70, bukan 10..60.
3. C-4: grant `sale_order` lebih sempit dari fit-gap (`id, company_id, state`). Aturan satu-sumber di kode bergantung pada
   asumsi E-45 (order pelunasan di kasir tanpa kupon), yang belum diuji runtime.
4. C-6: kode memakai `NULLIF(Σ|value|, 0)` dan fallback akhir `0`, dengan tautan lewat `stock_move.scrap_id`. Mart
   `waste` membaca kesegaran dari job `sm_scraps` (kontrak v20.3 menyebut `waste_scrap` G32).
5. Di luar C-n: grant `res_partner` di kontrak v20.3 diganti view `efn_etl.purchase_partner` di kode (L-215, lebih
   aman). Odoo juga menjalankan seed KPI saat company menjadi PT SM, dan mengkanonikkan nilai KPI (L-204).
6. Tanggal: L-200..L-203 tercatat 20 Nov 2026, sedangkan brief lead menyebut keputusan KPI/PPN/HPP toko 21 Nov 2026.
   Saya menganggapnya konfirmasi ulang: tanggal L lama tidak diubah, dan ditambahkan kalimat "dikonfirmasi ulang 21 Nov".

## Keputusan yang butuh tanda tangan klien
- Tidak ada yang baru. L-206 (tanpa SoD `kpi_admin`) dan L-207 (dua langkah) sudah diputuskan pemilik proyek. Yang
  masih terbuka: Q-SM29 (persona per jabatan), Q-SM40 bagian bisnis (basis nilai susut), Q-SM41..43, Q-SM45.

## Terverifikasi / belum terverifikasi
- **Dibaca dari kode:** `efn_insight_sm` (security XML, `res_users.py`, README), `efn_role/models/role_policy.py` (grep),
  `efn_audit/models/audit_policy.py` (grep), `efn_setup_supermarket` (grep `reception_steps`),
  `services/etl/efn_etl/sm.py` (fill rate, PO, kampanye, scrap), `waste.py` `scrap_sql`, `sm_cycle.py` (grep),
  `sql/odoo-readonly-grants.sql` blok G47, `17-g47-insight-sm.sql` (DDL + `v_sm_kpi_config` + grep grace/waste),
  `insight-sm-access.sql` (grep), `insight-web/lib/odoo-links.ts`, `SmCard.tsx` (grep `rel`).
- **Diverifikasi sumber primer (github.com/odoo/odoo 19.0, 21 Nov 2026):** `uom.uom.factor` tersimpan ("Absolute
  Quantity") dan `_compute_quantity = qty × self.factor / to_unit.factor`, sehingga rumus konversi ETL benar arahnya;
  `stock.move.scrap_id` (Many2one `stock.scrap`).
- **Belum terverifikasi:** semua perilaku runtime (tidak ada test yang saya jalankan); `stock.move.value` pada scrap SMD;
  cara baca `standard_price` jsonb; jenis picking di `proposal.picking_id`; aturan satu-sumber redemption online ↔ POS;
  vektor `eit2`/sig2.

---

# G51 — SMD end-to-end: kontrak §28.14 v21.0 + addendum ADR-041 §3.5 (2026-11-21)

## Ringkasan (untuk manajemen)
Spesifikasi lead G51 (SMD sebagai filter di halaman F&B Insight + data demo lengkap) dituangkan ke kontrak `docs/04`
§28.14. Direksi bisa memilih SMD di halaman F&B tanpa login/kunci baru. Data demo dilengkapi hanya di DB demo, default
production tidak berubah. Estimasi ±15–20 hari-engineer. Klien perlu memutuskan apakah total gabungan F&B + SMD
ditampilkan, karena basis pajaknya berbeda (Q-SM46).

## File diubah (worktree `efn-platform-g47`, tanpa kode, tanpa menyentuh spesifikasi lead)
- `docs/04_SERVICE_CONTRACTS.md`: judul v21.0; §28.14 baru (28.14.1–28.14.16): filter SMD + ralat §26.9/§28.13.6, basis uang,
  3 view + `shelf_life_days` + policy 32 + grant, Forecast, umur simpan, Distribusi, rekonstruksi stok, forecast as-of,
  seed A1–A6, deploy `-V`, outlet online opsional, flag, selisih spesifikasi, L-219..L-233, Q-SM46..Q-SM47, risiko, estimasi.
- `docs/decisions/ADR-041-insight-web-sso-odoo.md`: header tanggal, §3.5 addendum (opsi U1/U2/U3, rekomendasi U1), §7
  pemicu tinjau ulang.

## Selisih spesifikasi lead ↔ kontrak/kode (perlu keputusan lead; rinci di §28.14.12)
1. §28.13.6 menyembunyikan menu F&B bila sesi tanpa kode ESB. B1 butuh menu itu untuk `exec` SMD saja, jadi diralat.
2. Order POS histori seed G48 dibuat **tanpa stock move**. Rekonstruksi B6 di demo tidak turun karena penjualan, sehingga
   GMROI demo bias. Opsi: terima dengan label, atau tambah tahap seed picking POS harian (±1,5–2 hari).
3. `agg_sm_stock_daily` = RMT(`computed_at`): baris rekonstruksi bisa menimpa snapshot nyata. Wajib cek per siklus.
   Saya mengusulkan kolom `is_reconstructed` (di luar spesifikasi, menunggu lead).
4. As-of tidak bisa lewat RPC: ingest Odoo menolak tanggal < hari ini, dan close `ok` mengaktifkan run serta memicu usulan
   replenishment. Jalur yang saya tetapkan: worker `--as-of --out` lalu muat lewat ORM seed (`is_active=False`, tanpa hook).
   Selain itu `ETL_FORECAST_ACCURACY_WEEKS` default 2, jadi demo perlu 8.
5. Basis omzet campuran (ESB tanpa PB1/SC vs SMD termasuk PPN) pada total & porsi PT; HPP % SMD wajib basis tanpa pajak.
6. `v_sm_lot_expiry` hanya memuat lot yang punya alert, jadi "lot terdekat kedaluwarsa" tidak lengkap (Q-SM47).
7. `v_sm_replenishment_line` dipakai B5 padahal L-218 menundanya. Ini pengecualian, bukan konflik.
8. Tipe kolom view (UInt32/DateTime/Float64) ≠ tabel sumber (UInt64/DateTime64/Decimal), jadi perlu cast.
9. Nama `v_sm_product_sales_daily` (baru) mirip `efn_dwh.v_sm_sales_product_daily` (internal G47).
10. A5 sebagian besar sudah ada: tahap 2 seed G48 sudah mengisi `expiration_time` per kelompok.

## Keputusan yang butuh tanda tangan klien
- **Q-SM46** total gabungan F&B + SMD (default: tampil berlabel "basis campuran").
- **Q-SM47** tabel umur simpan: lot ber-alert saja (default) atau semua lot.
- Tetap terbuka: Q-SM29, Q-SM40 (bisnis), Q-SM41..43, Q-SM45. ADR-041 tetap Proposed.

## Terverifikasi / belum terverifikasi
- **Dibaca dari repo:** spesifikasi lead; `docs/04` §26.7–§26.12, §28.2, §28.13; `insight-sm-policy.sh` (29 view);
  `insight-sm-access.sql` (grant definer); DDL `04-fase1-marts.sql` (`fact_pos_payment`), `15-g44-forecast.sql`,
  `17-g47-insight-sm.sql` (`agg_sm_stock_daily`, `v_sm_product_list`, `v_sm_sales_product_daily`); `efn_demand_forecast`
  (validasi ingest, `is_active`, autovacuum 35 hari, action); ETL `forecast.py` (aturan `generated_at < forecast_date`),
  `config.py` (`ETL_FORECAST_ACCURACY_WEEKS`), `sm.py`/`sm_cycle.py` (outlet online opsional); `deploy.sh` +
  runbook multi-env (`-V`); seed G48 + runbook.
- **Diverifikasi di sumber primer (github.com/odoo/odoo 19.0, 21 Nov 2026):** `product.template.expiration_time`
  Integer tersimpan (`product_expiry/models/product_product.py`).
- **Belum terverifikasi:** semua runtime; worker `--as-of` (belum ada); backdate `stock.move.date` setelah `done` tanpa
  efek valuasi; `stock.move.value` scrap demo; `standard_price` jsonb; konsinyasi (`owner_id`) di demo; estimasi ±15–20
  hari = perkiraan architect, bukan dari builder.

# G52 — Insight F&B persona (Eksekutif, Toko, Marketing dari ESB): kontrak §28.15 v21.1 + addendum ADR-041 §3.6 (2026-11-22)

## Ringkasan (untuk manajemen)
Keputusan pemilik proyek 22 Nov 2026 sudah masuk ke kontrak `docs/04` §28.15. Isinya tiga halaman F&B baru dari data
ESB, grup persona yang sama dengan supermarket, dan kepala toko F&B yang hanya melihat cabangnya. Pembatasan cabang
ditegakkan di Odoo, aplikasi, dan ClickHouse. Estimasi ±14–19 hari-engineer. Status: kontrak, belum dibangun.

## File diubah (worktree `efn-platform-nav`, branch `feat/insight-nav-dual-menu`, tanpa kode)
- `docs/04_SERVICE_CONTRACTS.md`: judul v21.1; §28.15 (28.15.1–28.15.16). Isinya: sidebar, relokasi grup, model cabang
  ESB, aturan cakupan v3, token `eit3`/`eis3` (T1–T8, vektor D–G, negatif N6–N14), `SQL_efn_brs` + `SQL_efn_sig3`, policy
  ESB kelas PT/BR (14, test E1–E9), 4 view `v_esb_store_*`, rute `/fnb/*` + 18 named query, flag, kombinasi persona,
  L-237..L-249, Q-INS-F1..F4, risiko, rencana bangun per agent, estimasi.
- `docs/decisions/ADR-041-insight-web-sso-odoo.md`: header + §3.6. Alasan: letak grup di §3.4 dibalik, dan cakupan ESB
  per PT di §2.3 diperluas menjadi per cabang.

## Penyimpangan dari usulan lead/fungsional
- Klaim `brs` = `"<esb_brand>:<branch_id>"` (bukan `"<CODE>:<id>"`). Alasannya, kunci mart adalah `(brand, branch_id)`,
  Bacha melayani BCF + BCR (`config.py:22-23`), dan formatnya sama dengan filter `branch` (`lib/filters.ts:66`).
- Token naik ke `eit3`/`eis3`, karena validator `eit2` mewajibkan tepat 13 kunci.
- Store + marketing **tidak** menerbitkan `store`. `roles` adalah satu himpunan lintas domain, jadi menambah `store`
  membuka kembali SEC-G47-01 di `v_sm_payment_daily`.
- Toko memakai view baru tanpa `cogs`/`mdr`, bukan view lama dengan predikat cabang, karena row policy tidak bisa
  menyembunyikan kolom.

## Keputusan yang butuh tanda tangan klien
Q-INS-F1 (persona berlaku untuk semua PT user), Q-INS-F2 (pengelola pemetaan cabang), Q-INS-F3 (HPP untuk kepala toko,
default tidak), dan Q-INS-F4 (daftar metode bayar kanal online). ADR-041 tetap Proposed.

## Belum terverifikasi
- `_process_end` Odoo 19 saat xmlid pindah modul.
- Mekanisme audit record `efn.insight.esb.branch`.
- Nilai nyata `payment_method` ESB.
- Performa `v_esb_store_menu_daily` sebelum agregat `20-esb-aggregates.sql`.
- Semua runtime.
- Yang sudah dibaca dari repo: `controllers/main.py:89-119`, `lib/insight_token.py:47-59`, `lib/claims.ts`,
  `lib/scope.ts`, `lib/sm-personas.ts`, `lib/queries.ts:123-198`, `clickhouse-init.sh:410-460`,
  `insight-access.sql:79-126`, `12-g41-esb.sql`, `19-insight-review.sql`, laporan fungsional 22 Nov.

# V-01 23 Nov 2026 — log kunjungan anonim (amandemen ADR-047 + kontrak §28.6–§28.10)

## Ringkasan (untuk manajemen)
Keputusan pemilik proyek 23 Nov 2026 ("kunjungan visitor tidak masuk PDP; ada log visitor dan masuk ke Insight; demo di
SMD dan PB") sudah dicatat sebagai amandemen ADR-047 §6b. Kontrak `docs/04` juga diperbarui. Kunjungan dicatat tanpa
banner dengan kode perangkat yang disamarkan, tidak disambungkan ke akun, dan tidak dipakai untuk promo. Fitur ini OFF di
production sampai DPO meninjaunya (Q-SM48). Tambahan biaya ±1,5–2 minggu-engineer. Status: dokumen saja, belum dibangun.

## File diubah (worktree `efn-platform-visitor`, branch `feat/visitor-log`, tanpa kode)
- `docs/decisions/ADR-047-tracking-perilaku-visitor-dan-kampanye-tertarget.md`:
  - ringkasan manajemen + paragraf amandemen;
  - §6b baru: opsi B parsial khusus log kunjungan, tabel perubahan per bagian beserta biaya, batas V-01 (6 butir),
    risiko residual R-L13 dan R-L13a, serta Q-SM48;
  - §7 diberi pemicu tinjau ulang baru.
- `docs/04_SERVICE_CONTRACTS.md`:
  - judul v21.4;
  - §28.6.1 baru: gerbang, device ID, tabel penentuan mode, `page_view` + `page`, tipe yang ditolak dalam mode anonim,
    `mode` di respons, perilaku klien;
  - §28.6a: kolom `consented` dan `page` di PG dan ClickHouse, `agg_visitor_page_daily`, view segmen dengan
    `consented = 1`, erasure tidak menyentuh event anonim;
  - §28.7: payload `behavior.event` ditambah `subject_kind: "anon"` dan `consented`;
  - §28.8a: `features.visit_log`;
  - §28.10: baris flag `BEHAVIOR_ANON_VISIT_ENABLED` + catatan gate;
  - §28.12: L-286..L-291 dan Q-SM48.
- `docs/decisions/README.md`: catatan amandemen di baris indeks 047.
- `docs/compliance/PDP_DATA_INVENTORY.md`:
  - entri versi v20;
  - baris baru §2.8.12a dengan kategori "pengenal perangkat pseudonim anonim", retensi 7 h / 90 h / 2 th, dan keterangan
    tidak ikut DSAR;
  - baris retensi §3 (v20).
- `CLAUDE.md` tidak diubah. Baris K18-01 ("tracking OFF prod") masih benar.

## Penomoran
Penomoran mengikuti `main` di worktree ini: L-286..L-291 (L tertinggi sebelumnya L-249) dan Q-SM48 (Q-SM46/47 sudah
dipakai G51). Kalau branch lain yang paralel memakai nomor yang sama, lead perlu menomori ulang saat merge.

## Keputusan yang butuh tanda tangan klien
- **Q-SM48** (DPO + Legal): log anonim diterima di luar consent, atau cukup disebut di kebijakan privasi, atau perlu
  pemberitahuan penyimpanan perangkat. Juga nomor dokumen persetujuan untuk gate production. Default: jalan di
  dev/stg/gladi, OFF prod.
- Q-SM33 (teks banner) perlu disesuaikan: kunjungan dicatat anonim, sedangkan setuju berarti rekomendasi/promo personal.

## Keputusan desain architect di dalam batas V-01 (perlu dikonfirmasi lead)
- Rate limit per device memakai satu kunci untuk mode anonim dan consent, supaya satu device tidak mendapat kuota ganda.
- `schema_version` `behavior.event` tetap 1. `consented` bersifat opsional dengan default `true`. Kombinasi
  `subject_kind`/`consented` yang tidak konsisten masuk DLQ.
- Gate production `BEHAVIOR_ANON_VISIT_ENABLED` mengikuti pola L-180. Ref DPO boleh sama dengan ref tracking bila DPO
  mencakupnya.

## Belum terverifikasi
- Nama view/query Insight "Pengunjung" belum ditetapkan (menunggu spesifikasi Insight V-01).
- `deploy-validate.sh` belum memuat flag baru.
- Klaim bahwa log anonim "di luar PDP" adalah keputusan pemilik proyek dan belum diverifikasi DPO/Legal (R-L13).
- Kode BFF/ETL tidak dibaca ulang untuk tugas ini. Kontrak dibuat berdasarkan teks §28.6–§28.10 yang ada dan V01_CONTRACT.
# G65 — Migrasi ESB → Odoo PB: histori pembelian, harga beli supplier, HPP cutover, stok awal (2026-11-24)

## Ringkasan (untuk manajemen)
Keputusan user 24 Nov (cakupan penuh termasuk histori pembelian, PB saja, gladi efn-prod cutover uji 1 Des, saldo awal =
stok saja) sudah dituangkan ke amandemen ADR-042 dan kontrak `docs/04` §27.13. Stok dan HPP awal diambil dari satu
laporan ESB (saldo awal per tanggal), harga beli dari histori PO. Neraca dan utang/piutang tetap ditunda. Estimasi
±13–16 hari-engineer; target 1 Des ketat. Status: kontrak, belum dibangun.

## File diubah (worktree `efn-platform-esbmig`, tanpa kode)
- `docs/decisions/ADR-042-migrasi-esb-odoo-dan-histori.md`: header + §0b "Amandemen G65" (keputusan user, kontradiksi
  hasil probe vs §3.3/§27.6, opsi sumber stok/HPP/harga/histori dengan biaya, keputusan Proposed, Mermaid, konsekuensi,
  risiko termasuk usulan R-O15, pertanyaan, kapan ditinjau).
- `docs/04_SERVICE_CONTRACTS.md`: judul v21.4; §27.13.1–27.13.9 (entitas `purchase_line` + `stock_opening`, DDL
  `23-g65-esb-purchase-stock.sql`, grant, langkah export, validator/rekonsiliasi, model `efn.legacy.purchase.line`,
  importer, parameter cutover, L-250..L-258, Q-ESB25..Q-ESB29).

## Keputusan desain penting
- Pembelian diekstrak per **hari** (slice + checkpoint G41), bukan per bulan seperti di fit-gap: lebih banyak GET
  (±2 rb vs ±90) tetapi koreksi H-1/H-7 dan ganti-per-hari tetap berlaku.
- Cabang/supplier diambil dari header PO via `purchaseNum`; nama hanya fallback berlabel `map_source`;
  `dim_esb_supplier.supplier_id` ditambah.
- `stock_opening --date` = tanggal cutover (beda konvensi P2 `cutover − 1`), per cabang, hanya Beginning qty ≠ 0.
- Status PO untuk harga = daftar izin (lebih ketat dari default fit-gap).
- Model histori pembelian mengikuti fit-gap (warehouse nullable, irisan company × bulan, depends `purchase`) + `map_source`.
- Valuasi PB periodik → closing draft lewat runbook, bukan importer.

## Keputusan yang butuh tanda tangan klien
Penerimaan amandemen §0b (Proposed); Q-ESB25 (lokasi damage/expired), Q-ESB26 (HPP rata-rata per PT, harga sebelum
diskon/tanpa PPN), Q-ESB27 (stok negatif), Q-ESB28 (status PO), Q-ESB29 (larangan transaksi PB efn-prod mulai 1 Des
sampai stok dimuat, atau reset); tetap Q-ESB16, Q-ESB21.

## Belum terverifikasi
Semua runtime; nama field `supplierID` `/supplier`; limit header PO; `branchCode` = `dim_esb_branch.branch_code`;
`unitToShow`; pembulatan `amountBalance`; arti `discount`/`total`; RFQ dengan `product_uom_id` beda; filter `at_date`
closing; efek tanggal mundur pada AVCO. R-O15 belum dimasukkan ke `docs/01` (milik lead).
---

# G66 — Production planning CK di atas ESB: ADR-051, kontrak §30 v21.4 (2026-11-24)

## Ringkasan (untuk manajemen)
Planner CK PB mendapat halaman Production Order di Insight: kebutuhan bahan dari resep, kemasan utuh + usulan batch,
usulan transfer yang disetujui kepala gudang, lalu dokumen transfer/produksi dibuat di ESB oleh service baru `prodplan`.
Uji staging: dokumen produksi ESB langsung sah (tanpa draft) → persetujuan dua orang dipindah ke aplikasi (perlu
konfirmasi pemilik proyek). Tulis ke ESB production terkunci di kode. Biaya ±3–4 minggu-engineer (tahap 1) + ±1,5–2 (tahap 2).

## File dibuat / diubah (worktree `efn-platform-prodplan`, tanpa kode)
- `docs/decisions/ADR-051-production-planning-esb.md` (baru, Proposed)
- `docs/04_SERVICE_CONTRACTS.md`: §30 baru, baris versi v21.4
- `docs/decisions/ADR-040-...md` §6a dan `ADR-041-...md` §3.7 (catatan amandemen), `docs/decisions/README.md` (indeks)

## Keputusan yang butuh tanda tangan klien
Q-PP1 (akun API non-admin), Q-PP2 (penyimpangan "draft di ESB" untuk produksi), Q-PP3 (mode costing PB), Q-PP4..Q-PP12
(`docs/04` §30.14). Risiko baru usulan: R-S23, R-O15, R-T23 (belum masuk `docs/01`, tugas lead).

## Belum terverifikasi
- `GET /product/branch-stock` mengembalikan stok per lokasi untuk semua bahan (jumlah panggilan per job).
- Nama parameter filter `additionalInfo` pada list goods-transfer-request; path detail `GET /production/simple-manufacturing/{num}`
  memuat `additionalInfo`.
- Mode `standard` (`…/assembly`) di production PB; desimal qty diterima ESB; batas panjang `additionalInfo`/`notes`.
- Arti `yieldPercent`; apakah pesanan outlet FIN selalu lewat PR.
- Perilaku `samenet` pg_hba dengan postgres di dua network (asumsi: mencakup kedua subnet) dan aturan check-encryption yang
  perlu diubah devsecops.
- Semua runtime (tidak ada kode yang ditulis).

---

# G67 — Insight PB dari ESB: laba rugi outlet, waste & pemakaian internal, fill rate outlet → CK (2026-11-25)

## Ringkasan (untuk manajemen)
Tiga halaman Insight baru untuk Paris Baguette dari data ESB yang hanya dibaca: Laba Rugi per outlet per bulan (khusus
Eksekutif), Waste & Pemakaian Internal, dan Fill Rate permintaan outlet ke CK. Histori 24 bulan ditarik dalam 2–3 malam
(±61 rb GET), lalu harian (±210 GET/hari). Estimasi ±12–15,5 hari-engineer, dua engineer paralel. Tujuh definisi/akses
menunggu klien; sampai dijawab dipakai default berlabel.

## File diubah (worktree `efn-platform-g67`, tanpa kode)
- `docs/04_SERVICE_CONTRACTS.md`: baris versi v21.6; §31 baru (§31.1–§31.14: entitas `profit_loss`, `item_journal`,
  `transfer_request`, `delivery_ref` + mode `retransform`, env, DDL `24-g67-esb-pl-waste-fillrate.sql`, 7 view efn_dwh / 5
  view efn_insight, rumus fill rate, grant/policy 15 → 20, rute `/pnl` `/waste` `/fill-rate`, 15 query, glosarium,
  L-260..L-268, Q-ESB30..Q-ESB36, risiko, estimasi W-A/W-B).
- `docs/decisions/ADR-040-integrasi-esb-core-datamart.md`: header + §6b "Amandemen G67" (Proposed).

## Keputusan desain penting
- P&L per cabang × tahun (1 GET = semua bulan s.d. M); disimpan per cabang × bulan × akun + baris summary; total brand
  disimpan sebagai pembanding → baris "Tidak teralokasi ke outlet". Laba memakai `summaries` ESB. Whitelist PDP wajib
  (denylist `redact()` membuang `description` = nama akun).
- Referensi GD → GTR: tabel baru `fact_esb_delivery_ref_line` (usulan lead = ALTER `fact_esb_delivery`; ditolak karena
  ORDER BY tidak bisa diubah, `qty_ea` mencampur kirim/terima, dan flow/agregat tidak boleh tersentuh). Diisi dari
  `raw_doc` lewat `retransform` tanpa API; nomor dokumen yang dipakai ulang ESB → `raw_missing` → backfill paksa.
- Fill rate baris = rata-rata `least(dikirim/diminta, 1)` (tak bersatuan); % baris penuh; % permintaan penuh; fill rate qty
  hanya per produk-satuan; kohort tanggal permintaan; matang 7 hari; satuan beda tidak dihitung.
- `productID` jurnal item → kode lewat `dim_esb_product_id` (dipelajari dari detail GTR), di-resolve saat query.
- Semua view kelas PT; `/pnl` hanya exec; tanpa Metabase/text2sql.

## Temuan untuk lead
- **Nomor L bentrok:** L-250..L-258 dipakai G65 (§27.13) dan L-250..L-257 dipakai G66 (§30.15). G67 mulai L-260. Perlu
  penomoran ulang salah satu (usul: G66 → L-270..L-277, di luar rentang G67).
- Dua file init bernomor 23 (`23-g65-…`, `23-insight-yoy.sql`); G67 memakai 24.
- Glosarium sudah punya `fill-rate` (definisi SMD DC); F&B memakai id baru `fill-rate-line`.

## Keputusan yang butuh tanda tangan klien
Penerimaan amandemen ADR-040 §6b; Q-ESB30 (arti purpose, PRODUCTION SUPPLIES), Q-ESB31 (fill rate resmi: requestQty vs
qty), Q-ESB32 (status GTR, bypassGoodsDelivery), Q-ESB33 (akun P&L HO/alokasi, penutupan buku), Q-ESB34 (tanda beban,
arti hpp), Q-ESB35 (siapa boleh melihat P&L), Q-ESB36 (kepala toko lihat waste/fill rate cabang); Q-ESB7 tetap.

## Belum terverifikasi
Struktur `summaries.details` per bulan; kelengkapan `periods`; tanda beban; Σ cabang vs total brand; filter tanggal list
item-journal/GTR; stabilitas `ID` detail jurnal; arti `hpp`/`qty`/`bypassGoodsDelivery`; arah origin/destination GTR;
daftar status; `referenceNumber` header vs baris; `productID` di `/product`; performa join fill rate. Semua runtime.

# G66 amandemen A1 — login per pengguna ESB + shadow user Odoo: ADR-051 §8, kontrak §30.17 (2026-11-25)

## Ringkasan (untuk manajemen)
Keputusan pemilik proyek 25 Nov dicatat: Q-PP2 diterima, Q-PP1 diganti "login per pengguna ESB", Q-PP6 = izin cabang ESB,
tulis production dari akun admin ditahan. Modul Produksi punya halaman masuk ESB sendiri; password tidak pernah disimpan,
token ESB (≤ 1 jam) hanya di memori `prodplan`; akun ESB bersama dihapus; login sukses dicatat sebagai user Odoo diarsipkan
untuk migrasi. Biaya ±3 minggu-engineer, Rp0, tanpa dependency baru.

## File diubah (worktree `efn-platform-pplogin`, tanpa kode)
- `docs/decisions/ADR-051-production-planning-esb.md`: status/tanggal, judul §3.4, §8 baru (A1)
- `docs/04_SERVICE_CONTRACTS.md`: catatan di awal §30 + §30.17 baru (30.17.1–30.17.16)
- `docs/01_REVIEW_RISK_GAP_ANALYSIS.md` §5.15: status Q-PP1/2/6, R-S24..R-S26, R-O16, R-T24, Q-PP15..19
- `docs/decisions/README.md` (baris 051), `docs/decisions/ADR-041-insight-web-sso-odoo.md` (catatan §3.7)
- `docs/compliance/PDP_DATA_INVENTORY.md` v21 + §2.8.15a

## Keputusan yang butuh tanda tangan klien
Q-PP15 (refresh token), Q-PP16 (penyaringan per pengguna di ESB), Q-PP17 (akun perorangan; staging minimal 2 akun non-admin
untuk uji SoD), Q-PP18 (lockout ESB), Q-PP19 (`authorized`, `userRoleID` admin), Q-ESBU1..6 (fit-gap G66b), DPO untuk
§2.8.15a. Rincian teknis A1 tetap Proposed.

## Belum terverifikasi
- Kolom `/user/access` yang memuat kode `B.4` dkk. (`accessID` vs `indexAccess`) dan nama field `/branch/list/user`.
- Apakah ESB menyaring data per pengguna (Q-PP16); arti klaim `authorized`; endpoint refresh (Q-PP15).
- Kode akses untuk mode `standard` (`…/assembly`: B.1 atau B.4).
- Bentuk body `/json/2` untuk `efn_esb_provision`; oktet 26 untuk `prodplan-rpc` bebas di semua branch.
- `CLAUDE.md` belum diubah (agent tidak boleh mengubahnya; usulan kalimat di laporan ke lead).

# G69 — ESB OMS penjualan level struk: ADR-040 §6c, kontrak §33 (2026-11-25)

## Ringkasan (untuk manajemen)
Data per jam/kanal/pax/promo per struk PB ditarik baca-saja dari ESB OMS (API kedua vendor ESB) untuk dashboard penjualan
per jam & kanal dan sell-through per jam. Member & kartu dibuang. Biaya ±1,5–2 minggu-engineer, Rp0 lisensi. Mati
default; production menunggu akun read-only (Q-ESB1) dan izin beban intraday (Q-OMS2, ±5.800–9.800 panggilan/hari).

## File diubah (worktree `efn-platform-oms`, tanpa kode)
- `docs/decisions/ADR-040-integrasi-esb-core-datamart.md`: §6b baru; header Tanggal; rujukan di §3.1 butir 3 dan §7
- `docs/04_SERVICE_CONTRACTS.md`: §33 baru (§32 dicadangkan PR G68; header versi dan nomor L-xxx diserahkan ke lead)
- `docs/compliance/PDP_DATA_INVENTORY.md`: v21, §2.8.16, baris retensi §3
- `docs/01_REVIEW_RISK_GAP_ANALYSIS.md`: Q-OMS1..3 di §5.12
- `docs/decisions/README.md`: satu baris pembaruan

## Keputusan yang butuh tanda tangan klien
Q-ESB1 (kini mencakup OMS), Q-OMS2 (beban intraday; fallback harian ±370 panggilan/hari), Q-OMS3 (retensi), Q-ESB9;
Q-OMS1 di luar G69. Entri PDP §2.8.16 menunggu DPO.

## Tambahan atas brief (perlu diterima lead)
`brand` di semua tabel (pola §25.5); `salesInfo[]` dibuang utuh; `table_name` opsional di `fact_esb_oms_bill`;
`ESB_OMS_MAX_PAGES` (ikut `ESB_MAX_PAGES`); `ESB_OMS_ENABLED=true` mensyaratkan `ESB_ENABLED=true`; slice yang menyentuh
batas halaman = `partial` tanpa checkpoint; H-1/H-7 dijadwalkan setelah `ESB_SALES_READY_HOUR_WIB`.

## Belum terverifikasi
- Nilai `statusID` untuk struk final/void/batal dan baris menu batal.
- Kunci menu ↔ BOM untuk `v_esb_oms_fin_hourly` (`menu_code` ↔ `bom_code` atau nama ternormalisasi).
- Semantik `total` vs `discount_value` baris menu; `salesDateOut` kosong pada struk terbuka.
- Angka beban (dari satu probe; rata-rata halaman intraday diasumsikan ±4).

# G70 — Oriental Kopi + Insight Anomali Penjualan: ADR-040 §6d, ADR-041 §3.8, kontrak §34 (2026-12-04)

## Ringkasan (untuk manajemen)
Oriental Kopi (`ok`, PT placeholder `OK`) jadi brand keenam di data ESB lewat jalur normal Core + OMS (login Core sudah
terverifikasi 4 Des). Insight mendapat halaman Anomali Penjualan untuk PB, IMD, dan OK. Biaya ±10–15 hari-engineer,
Rp0 lisensi; flag mati default. Batas kode PT di token Insight naik 7 → 12 supaya akun Holding tetap bisa masuk.

## File diubah (worktree `efn-platform-g70`, tanpa kode, tanpa commit)
- `docs/decisions/ADR-040-integrasi-esb-core-datamart.md`: §6d baru + baris Tanggal
- `docs/decisions/ADR-041-insight-web-sso-odoo.md`: §3.8 baru (hitungan ukuran cookie) + baris Tanggal
- `docs/decisions/README.md`: baris pembaruan 4 Des
- `docs/04_SERVICE_CONTRACTS.md`: §34 baru; baris OK di §12.1, §25.1; §25.2 (`ESB_BRANDS`, `ESB_USER_OK`,
  `ESB_PASSWORD_OK_FILE`, `ESB_COMPANY_OK`, `ESB_OMS_RETAIL_CATEGORIES`); rujukan ke §34 dari §33.3/§33.5/§33.7/§33.8.
  Baris versi di kepala file belum diubah (milik lead).

## Ukuran cookie (ADR-041 §3.8)
Nama + nilai terburuk 3.060 byte (`__Host-eis=` 11 + `eis3.` + payload 3000 + `.` + sig 43), dibanding batas browser
4.096; `Set-Cookie` lengkap 3.114. Batas yang mengikat = payload ≤ 3000 (Odoo `MAX_PAYLOAD_B64`, regex insight-web), bukan
jumlah kode. 12 kode hipotetis × 8 huruf = 133 byte JSON. Menaikkan batas tidak menaikkan ukuran terburuk.

## Temuan untuk efn-lead (kontrak lead tidak bisa jalan persis seperti tertulis / perlu keputusan)
- **T-0 (blokir, row policy):** regex `SQL_efn_brs` di `infra/clickhouse/access/insight-esb-policy.sh:71` (dan test
  `test_insight_fnb_access.py:172`) hanya `bacha|cup|imd|pb|wtz`. Tanpa `ok`, setiap sesi kepala toko yang memegang
  cabang `ok` gagal predikat di **semua** view ESB (gagal tertutup, tapi data hilang). Juga hard-coded di insight-web
  `lib/filters.ts:66,69`, `lib/fnb-store.ts:8`, `lib/g68-vm.ts:114`, Odoo `_BRS_RE`. Kontrak butir A/B tidak
  menyebutnya → sudah saya masukkan di §34.1 baris "Regex brand".
- **T-reparse (blokir):** kontrak A.4 "tulis ulang mart dengan `_version` baru" saja akan **menyembunyikan** slice:
  semua view G69 memfilter `(brand, branch_code, sales_date, _version) IN extract_checkpoint`. Reparse wajib menulis
  checkpoint `oms_sales` baru (terakhir). Sudah ditulis di §34.2 dan ADR-040 §6d.3 butir 4.
- **T-1:** rumus `tax_on_sc` mengabaikan `other_tax_on_vat`. Bila `otherTaxOnVat=0` berarti SC tidak masuk dasar
  pajak, `tax_on_sc` seharusnya 0. Usul: `tax_on_sc = 0` bila `other_tax_on_vat = 0`; perlu cek di data efn-reports.
- **T-2:** `hidden_tax = total − price×qty − SC − vat_value` mengasumsikan `discount_value` per baris = 0 dan baris
  ber-nilai SC. Untuk baris berdiskon menu atau `other_tax_value` NULL, PPN tersembunyi bisa salah terdeteksi.
- **T-3:** `v_esb_oms_recon_daily` LEFT JOIN dari ringkasan; tanpa `join_use_nulls`, cabang yang slice `sales-head`-nya
  gagal/belum ditarik muncul dengan `bills_oms = 0` → `summary_gap` palsu. §34.4 membatasi ke cabang-hari ber-checkpoint
  `oms_sales`. Cabang yang ada di OMS tapi tidak di ringkasan tidak terdeteksi (catatan saja).
- **T-4:** hari berjalan ditarik ulang tiap 15 menit (ringkasan dan struk di waktu berbeda) → selisih sementara.
  §34.4 mengecualikan hari ini dari semua view anomali.
- **T-5:** `payment_gap` berasumsi `paymentTotal` = jumlah diterapkan, bukan uang tunai diterima. Kalau ternyata
  termasuk kembalian, setiap struk tunai jadi anomali. Wajib dicek sebelum flag dinyalakan.
- **T-6:** dimensi kategori retail berbentuk ReplacingMergeTree `(brand, menu_category_name)`: kategori yang dihapus
  dari env tidak pernah hilang. §34.2 mewajibkan view membaca `_version` terbaru per brand + baris penanda `''` untuk
  brand OMS tanpa kategori; pembanding `upper(trim())`.
- **T-7:** tidak ada persona "Finance" di token (PERSONAS = category, dc, exec, marketing, store). §34.6 mengikuti pola
  `/waste`: semua sesi eis3 ber-kode ESB boleh (`brs=[]` → PT penuh). Akibatnya persona marketing-saja juga melihat.
  Kalau tidak diinginkan, batasi ke tanpa persona ∪ exec ∪ store.
- **T-8:** `parseCodes` v1 di insight-web memakai `ESB_CODES.length` → v1 ikut menerima `OK` dan maks 7 kode. Formatnya
  tidak berubah; dicatat di ADR-041 §3.8. `claims.ts` di worktree **sudah** berisi `OK` + `MAX_CODES_V2 = 12`, tapi
  Odoo `insight_token.py` masih 7 dan tanpa `OK` (wajib rilis bersamaan).
- **T-9:** `ESB_POLICY_EXPECTED=32` terkunci di 4 file test (`test_insight_access.py`, `test_g68_ddl.py`,
  `test_margin.py`, `test_oms.py`), jadi 38.
- Minor: nama `oms-reparse` vs mode G68 `retransform --entity` (bisa diseragamkan; kontrak memakai `oms-reparse`).
  `docs/01` §5.12 (Q-OMS4..7) dan PDP inventory §2.8.16 belum diperbarui (di luar lingkup tugas ini).

## Keputusan yang butuh tanda tangan klien
Q-OMS4 (nama legal/NPWP/pajak PT OK), Q-OMS5 (batas hari bisnis 04:00), Q-OMS6 (penindak lanjut anomali),
Q-OMS7 (perbaikan SC retail di ESB); Q-ESB1/Q-OMS2/Q-OMS3 kini mencakup `ok`. ADR-040 §6d dan ADR-041 §3.8 = Proposed.

## Belum terverifikasi
- Arti `otherTax`/`otherTaxValue`/`otherTaxOnVat` dan `paymentTotal` (dari tarikan data, bukan spec vendor).
- Apakah `filterSalesDate*` OMS menyaring berdasarkan `salesDate` atau `salesDateIn` (menentukan apakah
  `esb_sales_date` = hari slice).
- Pola `billNum` untuk PB/IMD; nilai `statusID` (masih pakai penanda teks).
- Bahwa `raw_doc` slice lama memuat `otherTax*`/`salesDate`: disimpulkan dari kode `strip_oms`/`is_pii_key` (tidak ada
  kunci yang cocok denylist), belum dicek di data.

# G72 — mode pratinjau berlogin Insight, forecast pesanan toko, MOQ & atribut bahan: ADR-051 §9 (A3), kontrak §30.18 (2026-12-07)

## Ringkasan (untuk manajemen)
Keputusan pemilik proyek 7 Des dicatat: modul Produksi PB bisa dipakai dengan login Insight (tanpa login ESB) dalam mode
pratinjau. Forecast pesanan toko ke CK 4 / CKWH 38, saran MOQ, dan saran repack tampil; rencana tersimpan, tetapi tidak
ada dokumen yang dikirim ke ESB. ±2,5–3 minggu-engineer, Rp0 lisensi. Risiko utama: akun baca ESB sementara masih akun
admin (R-S17).

## File diubah (worktree `efn-platform-g72`, tanpa kode)
- `docs/decisions/ADR-051-production-planning-esb.md`: baris status/tanggal + §9 baru (A3: 9.1–9.8)
- `docs/04_SERVICE_CONTRACTS.md`: catatan di awal §30 + §30.18 baru (30.18.1–30.18.11)
- `services/prodplan/README.md`: paragraf "Mode pratinjau (A3, G72)"

## Keputusan yang butuh tanda tangan klien
Q-PPA3-1 (user ESB khusus baca), Q-PPA3-2 (location ID CKWH 38 + lokasi gudang), Q-PPA3-3 (status GTR yang dihitung),
Q-PPA3-4 (batas MOQ 50, ambang curah 5 kg/5 L, ukuran pouch), Q-PPA3-5 (pemilik data atribut/MOQ), Q-PPA3-6 (metode
forecast). Rincian teknis A3 = Proposed.

## Penyimpangan dari brief (perlu diterima lead)
- `PRODPLAN_SOURCE_LOCATIONS` memakai format lama `pb:4=8|9;13=21` (parser `parse_location_map` yang masih ada),
  bukan `pb=4:7,4:12,…`.
- `order_moq` memakai `updated_by_sub` + `updated_by_name` + `company_code` (konvensi §30.6), bukan satu kolom `updated_by`.
- `demand-forecast` mewajibkan `row_version`; baris per toko disimpan agregat per produk (`UNIQUE (plan_id,
  product_detail_id, source)` yang sudah ada) dengan rincian di kolom baru `plan_demand.forecast_lines`.
- `GET /v1/moq-suggestions` mewajibkan `codes` (1..50) agar beban ESB terbatas (ledakan BOM per produk).
- `PUT /v1/order-moq` menerima `moq: null` untuk menghapus; mode `insight` juga menolak start bila provisioning Odoo
  aktif; mutasi rencana lintas mode → 409 `plan_auth_mode_mismatch` (cegah satu orang memegang dua identitas di SoD).
- Nomor pertanyaan sementara `Q-PPA3-n` (hindari bentrok dengan A2 yang belum di-merge); `docs/01` (R-S17, Q) belum
  diperbarui — tugas lead.

## Belum terverifikasi
- `git show aede44f` tidak bisa dijalankan dari sesi ini (tanpa shell); format `ppa1` dan `PRODPLAN_SOURCE_LOCATIONS`
  diambil dari `docs/04` §30.3/§30.7 dan `config.py` saat ini.
- Location ID CKWH 38, lokasi gudang, arti `status_id` GTR, apakah ESB bisa memberi user baca tanpa hak tulis, performa
  view forecast di data PB penuh.

# G74 — EFN Guest 360 (ADR-053) + EFN Reserve v2 (ADR-054), kontrak §36–§37 v21.11, PDP v24 (2026-12-16)

## Ringkasan (untuk manajemen)
Keputusan pemilik proyek 16 Des dicatat: dua aplikasi dengan alamat web sendiri (`reserve.` untuk pelanggan, `guest.`
untuk marketing/kepala toko) di atas backend yang sama; pilot OK, PB, BCF. Reserve v2 inti ±9–11 minggu-engineer (G75),
Guest 360 v1 ±11–14 (G76), personalisasi + deposit + acara ±11–15 (G77); Rp0 lisensi. Semua fitur mati default.
Penghambat utama: data outlet/denah OK di Odoo, persetujuan DPO untuk profiling, dan keputusan Finance soal deposit.

## File dibuat / diubah (dokumen saja, branch `feat/guest360-reserve-adr`)
- Baru: `docs/decisions/ADR-053-guest-360-customer-behaviour.md`, `docs/decisions/ADR-054-reserve-v2-booking-platform.md`
- `docs/04_SERVICE_CONTRACTS.md`: baris versi v21.11 di kepala, catatan silang di awal §15, §36 (Reserve v2) dan §37
  (Guest 360) baru (L-308..L-324)
- `docs/decisions/README.md`: pembaruan 16 Des + baris indeks 053/054
- `docs/compliance/PDP_DATA_INVENTORY.md`: v24 (§2.8.17 + baris retensi §3 bertanda (v24))
- Tidak disentuh: `infra/compose/docker-compose.yml`, `data/`, `infra/clickhouse/config.d/thread-limits.xml`, kode.

## Keputusan rancangan utama
- Guest 360 = app sendiri `guest360-web` (`guest.`, WG-only) dengan SSO Odoo pola ADR-041 tetapi token/kunci/cookie/user
  ClickHouse sendiri (`egt1`/`egs1`/`g3a1`/`efn_guest360`); **bukan** halaman Insight (Insight dirancang tanpa data
  pelanggan).
- PII profil di PG `efn_platform.guest` (BFF); ClickHouse hanya `guest_key` = HMAC(pepper BFF, member_id); consent baru
  `personalization`.
- Pencocokan ESB: v1 = **klaim struk oleh member**, dicocokkan ETL ke `fact_esb_oms_bill`, hasil balik lewat
  `guest.receipt.matched` (publisher `efn-etl`). Redaksi member OMS §33.6 **tidak** diubah; pseudonim `memberCode`
  hanya lewat amandemen ADR-040 setelah DPO + verifikasi isi `memberCode`. Odoo POS: `loyalty_pos_earn` (+ QR member
  opsional).
- Reserve = tenant `reserve` di `superapp-web`; tablet Host = layar Odoo (WG); outlet booking dari `efn.booking.settings`
  (RPC baru `efn_booking_outlets`) agar OK tidak butuh kanal katalog + gudang palsu.

## Keputusan yang butuh tanda tangan klien
Q-GU1..Q-GU5 (DPO: dasar profiling, teks consent, istilah terlarang, retensi, data member ESB), Q-GU6 (isi `memberCode`
ESB), Q-GU7 (WG-only), Q-BK8 (data outlet/denah OK & BCF), Q-BK10/Q-BK11 (akuntansi deposit, pemakaian di kasir ESB),
Q-BK12 (bonus poin), Q-BK13/Q-BK14 (WA pengingat/survei transaksional vs marketing).

## Untuk lead
- `docs/01`: usulan R-L15, R-L16, R-S28, R-T25, R-B18, R-O17 belum dimasukkan. `docs/10`: G74–G77 belum dicatat.
- Penomoran: ADR-052, L-292..L-307, R-S27, v21.10, §28.17 diasumsikan milik PR #188 (dari memori kerja, bukan dari repo).
  Catatan: `main` sudah memakai L-292/L-293 (§26, §32) — bentrok dengan penomoran PR #188.
- Belum diubah: `PDP_CONSENT.md` (purpose `personalization`), `DPIA_DRAFT.md` (profiling), runbook
  `odoo-booking-api-key.md` (baris OK), `docs/design/superapp-concept.md` (tenant reserve).
- 2FA wajib untuk grup g360 bertentangan dengan efn-prod (2FA OFF sampai SMTP ada) → uji di efn-prod butuh pengecualian.

## Terverifikasi / belum terverifikasi
- Terverifikasi (sumber primer 16 Des): `odoo/odoo` 19.0 — `event` (LGPL-3, model ticket/slot/registration), `event_sale`,
  `pos_event`, `survey`, `pos_restaurant` manifest; `appointment` 404 (Enterprise). OCA `partner-contact` 19.0 punya
  `partner_contact_birthdate`/`_age_range` (referensi saja). Repo: `efn.online.outlet` wajib `channel_id` + `warehouse_id`;
  validator event BFF hardcode PB/BCF (`booking.model.ts:155`).
- Belum terverifikasi: isi `memberCode` ESB; master OK (gudang, POS, meja) di DB; konfigurasi POS restoran BCF; perilaku
  `event_slot` untuk kelas berulang; cakupan enkripsi ADR-036 atas `event.registration`; Cybrosys
  `table_reservation_on_website` 19.0; repo OCA reservasi restoran 19.0.

## G74 lanjutan (16 Des 2026, permintaan lead "lengkapi")
- `docs/01`: R-B18, R-T25, R-L15, R-L16, R-S28, R-O17 masuk tabel §4 (tidak bentrok: R-T22..R-T24, R-S22..R-S26,
  R-O15/R-O16 dipakai usulan ADR-051, R-S27 PR #188); §5.16 baru (Q-GU1..Q-GU14, Q-BK8..Q-BK22, Q-BK1 terjawab).
- `docs/10` §A.14: G74–G77 (G74 = nomor bebas pertama; G64–G73 terpakai).
- `PDP_CONSENT.md` §8: purpose `personalization` (draf teks untuk Legal).
- `DPIA_DRAFT.md` §14: kegiatan P19 (profiling Guest 360) + P20 (Reserve v2), DR-29..DR-33, isian D-18..D-21.
- Runbook `odoo-booking-api-key.md`: baris `BOOKING-OK` bertanda belum dibangun (G75) + catatan.
- `docs/design/superapp-concept.md` §3: catatan tenant `reserve`.
- Path gateway: `infra/odoo-rpc-gateway/haproxy.cfg` bernomor sampai #32 (`efn_campaign_proposal_upsert`); path
  prodplan tanpa nomor → P-R1..P-R6 diganti **#33..#38** di `docs/04` §36 (nomori ulang bila PR lain mengambil #33+).
- ADR-053/054 §4.3 dan tabel risiko diselaraskan.
