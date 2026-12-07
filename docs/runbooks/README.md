# Runbook Operasional EFN

Indeks runbook untuk alert Prometheus (`infra/observability/alert-rules.yml`) dan ruler Loki (`infra/observability/loki-rules/`) — anotasi `runbook_url` — serta prosedur operasional. Diperbarui gelombang 12 (7 Okt 2026). Audiens: on-call IT EFN / vendor ops.

## Konvensi di host staging/prod

```bash
cd /opt/efn/compose
DC="docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.host.yml"
$DC ps                       # status + health
$DC logs --tail=200 <service>
```

Layout host: `/opt/efn/{compose,traefik,observability,backup,minio,clickhouse,postgres,wireguard}` (isi `infra/`), `/opt/efn/scripts`, `/opt/efn/etl-sql`, `/opt/efn/secrets` (`root:efn-superadmin 0750`, tidak pernah disinkronkan dari repo; [key-custody.md](key-custody.md)). Grafana: `https://ops.<domain>` (WireGuard subnet staf saja), dashboard **EFN - Platform Overview**.

## Alert → runbook

| Alert | Severity | Runbook |
|---|---|---|
| EfnServiceDown, EfnHealthProbeFailed, EfnPublicEndpointDown, EfnPostgresDown, EfnRedisDown | critical | [service-down.md](service-down.md) |
| EfnOdooHttp5xxHigh | critical | [odoo-http-5xx.md](odoo-http-5xx.md) |
| EfnOcrQueueBacklog, EfnOcrNoConsumer | warning | [rabbitmq-ocr-backlog.md](rabbitmq-ocr-backlog.md) |
| EfnDeadLetterNotEmpty | warning | [rabbitmq-dlq.md](rabbitmq-dlq.md) |
| EfnOtpVerifyFailureRateHigh, EfnOtpSendFailureRateHigh (metrik diusulkan) | warning / critical | [otp-failure-rate.md](otp-failure-rate.md) |
| EfnBackupFailed, EfnBackupStale, EfnBackupMetricMissing, EfnWalArchiveFailing, EfnWalArchiveStale | critical / warning | [backup-failed.md](backup-failed.md) |
| EfnRestoreTestFailed, EfnRestoreTestOverdue | critical / warning | [backup-restore.md](backup-restore.md) |
| EfnDiskUsageHigh, EfnDiskUsageCritical | warning / critical | [disk-usage.md](disk-usage.md) |
| EfnCertExpiringSoon, EfnCertExpiryCritical | warning / critical | [tls-cert-expiry.md](tls-cert-expiry.md) |
| EfnInternalTlsHandshakeFailed, EfnInternalCertExpiringSoon, EfnInternalCertExpiryCritical | critical / warning / critical | [internal-pki.md](internal-pki.md) |
| EfnWgCertProbeFailed (sertifikat wg-https dari service `acme-dns`, SEC-37) | warning | [acme-dns-token.md](acme-dns-token.md#5-operasi-service-acme-dns) |
| EfnAltchaMaxLevelSpike (ALTCHA adaptif level 3, SEC-34) | warning | [otp-failure-rate.md](otp-failure-rate.md#altcha-level-3) |
| EfnOnlineOrderStuck, EfnOnlineAmountMismatch, EfnOnlineDlqNotEmpty, EfnOnlineCircuitOpen, EfnOnlineCatalogStale, EfnOnlineRefundPending (metrik diusulkan) (penjualan online, G17) | critical / critical / warning / warning / warning / warning | [online-orders.md](online-orders.md) |
| EfnOnlineOdooAuthFailure, EfnOnlineApiKeyExpiringSoon, EfnOnlineApiKeyExpiryCritical, EfnOnlineApiKeyExpiryUnknown, EfnOnlineApiKeyRotationFailed, EfnOnlineApiKeyRotationNotRunning, EfnOnlineApiKeyExtraKeys (API key Odoo kanal online, R-T15, rotasi otomatis W-11) | critical / warning / critical / warning / warning / warning / warning | [odoo-online-api-key.md](odoo-online-api-key.md) |
| EfnDsarErasureForcedOpenOrders (erasure dipaksa setelah 14 hari, W-18) | warning | [online-orders.md](online-orders.md#erasure-paksa) |
| EfnMetabaseHousekeepingStale (akun Metabase tidak aktif 90 hari, W-19) | warning | [retention.md](retention.md#metabase-housekeeping) |

### Alert dari log (ruler Loki, `infra/observability/loki-rules/`)

| Alert | Severity | Runbook |
|---|---|---|
| EfnAuditCriticalAccessChange (G13), EfnAuditControlChange, EfnAuditUnexpectedPurge, EfnAuditRetentionPurgeBurst, EfnAuditSinkUnsigned (G13), EfnAuditSinkPiiPattern (G15b, deteksi PII lolos mask) (sink audit Odoo v2) | critical / warning / critical / warning / warning / warning | [audit-sink-alerts.md](audit-sink-alerts.md) |
| EfnKdsTicketFailed, EfnKdsTicketFailedSpike, EfnKdsAlertFormatUnrecognized (tiket Kitchen Display gagal, G15b SEC-76) | warning / critical / warning | [kds-ticket-failed.md](kds-ticket-failed.md) |
| EfnPosPinFailures, EfnPosPinBruteForce, EfnPosPinLogFormatUnrecognized (tebakan PIN supervisor POS: retur tanpa struk E-41 + override lot kedaluwarsa, G45 SEC-216) | warning / critical / warning | [pos-pin-bruteforce.md](pos-pin-bruteforce.md) |
| EfnForecastApiKeyNoExpiry (API key bot forecast tanpa tanggal kedaluwarsa, G45 SEC-223) | warning | [forecast-worker.md](forecast-worker.md#key-tanpa-kedaluwarsa) |
| EfnAuditReconAnomaly, EfnAuditCopyFailing (salinan audit tamper-evident ETL) | critical / warning | [etl-audit-copy.md](etl-audit-copy.md) |
| EfnEtlCycleMissing, EfnEtlSalesFactStale, EfnEtlStockSnapshotStale, EfnAuditCopyMissing, EfnAuditReconMissing (dead-man heartbeat ETL, G13) | warning / warning / warning / warning / critical | [etl-audit-copy.md](etl-audit-copy.md#dead-man-etl-gelombang-13-sec-52-butir-1) |
| EfnS3GatewayDeniedBurst (burst 403 filter object storage) | warning | [s3-gateway-denied.md](s3-gateway-denied.md) |
| EfnOnlineReconDeadman, EfnOnlineAnomalyCritical, EfnOnlineAnomalyWarning (penjualan online, G17) | warning / critical / warning | [online-orders.md](online-orders.md) |
| EfnOdooRpcGatewayDenied (filter BFF → Odoo `/json/2` menolak request, G17) | warning | [online-orders.md](online-orders.md#efnodoorpcgatewaydenied) |
| EfnOnlineCsDeniedRepeated, EfnOnlineCsDualRole, EfnOnlineCsRefundVolumeHigh (wrapper CLI CS `efn-online-cs`, journald host, SEC-107/108) | warning / warning / warning | [online-orders.md](online-orders.md#cli-cs) |
| EfnOnlineApiKeyRollbackFailed, EfnOnlineApiKeyOldKeyStillAccepted (timer `efn-rotate-online-key`, journald host, W-11) | critical / warning | [odoo-online-api-key.md](odoo-online-api-key.md#rollback-gagal) |
| EfnAuditEpochDivergenceBlocked, EfnAuditEpochNew (epoch rantai salinan audit setelah restore DB Odoo, G18) | critical / warning | [etl-audit-copy.md](etl-audit-copy.md#epoch) |
| EfnLoyaltyAnomalyCritical, EfnLoyaltyAnomalyWarning, EfnLoyaltyReconMissing, EfnLoyaltyReconFailing (Poin EFN, G13c SEC-61); EfnLoyaltyReconStale (Prometheus) | critical / warning / warning / warning / warning | [loyalty-anomaly.md](loyalty-anomaly.md) |
| EfnLoyaltyExpiryAborted, EfnLoyaltyExpiryFailed, EfnLoyaltyExpiryHeartbeatMissing (poin hangus tidak aktif W-17, G22 §14.D.9) | critical / warning / warning | [loyalty-inactivity-expiry.md](loyalty-inactivity-expiry.md) |
| EfnOnlineApiKey* dengan label `channel="QR-PB"` / `"QR-BCF"` (API key user teknis QR meja, G22) | sama dengan kanal online | [odoo-qr-api-key.md](odoo-qr-api-key.md#alert) |
| EfnOnlineApiKey* dengan label `channel="BOOKING-PB"` / `"BOOKING-BCF"` (API key user teknis reservasi meja, G23) | sama dengan kanal online | [odoo-booking-api-key.md](odoo-booking-api-key.md#alert) |
| EfnOnlineApiKey* dengan label `channel="PROMO-PB"` (API key user teknis promo Super-App, G27) | sama dengan kanal online | [odoo-promo-api-key.md](odoo-promo-api-key.md#alert) |

Alert keamanan yang tidak terjelaskan → pintu masuk insiden: [security-incident.md](security-incident.md).

## Prosedur

| Prosedur | Runbook |
|---|---|
| Backup, restore test, pemulihan bencana (DR), migrasi volume PostgreSQL | [backup-restore.md](backup-restore.md) |
| Rotasi secret (semua secret di `scripts/secrets.list`) | [secret-rotation.md](secret-rotation.md) |
| PKI internal 3 tingkat & mTLS: rotasi leaf (otomatis)/intermediate/root, migrasi | [internal-pki.md](internal-pki.md) |
| Kustodi kunci Superadmin, root CA offline, break-glass, audit akses secret; paket segel brankas Direksi, log brankas, uji pemulihan disaksikan, Superadmin tidak tersedia (W-28, R-B11) | [key-custody.md](key-custody.md#brankas-direksi) |
| Rotasi kunci enkripsi PII (key ring, re-encrypt) | [pii-key-rotation.md](pii-key-rotation.md) |
| Hub WireGuard + firewall nftables, onboarding outlet (OpenWrt / klien POS) & staf, VLAN Wi-Fi tamu | [wireguard-outlet.md](wireguard-outlet.md) |
| Firewall origin (443 hanya Cloudflare + WireGuard) | [origin-firewall.md](origin-firewall.md) |
| Enkripsi disk host (LUKS2) | [luks-disk.md](luks-disk.md) |
| Kegagalan pelindungan data pribadi 3×24 jam (UU PDP) | [breach-response-72h.md](breach-response-72h.md) |
| Redaksi PII/rahasia di log (Promtail), uji regresi, deteksi & hapus baris bocor di Loki | [log-redaction.md](log-redaction.md) |
| Insiden keamanan (deteksi, severity, containment, forensik) — pintu masuk | [security-incident.md](security-incident.md) |
| Token DNS ACME, service `acme-dns` (sertifikat wg-https), uji staging LE | [acme-dns-token.md](acme-dns-token.md) |
| Ubah grup/hak user Odoo (UI/RPC, bukan `odoo shell`); traceback JSON-RPC (sisa SEC-22) | [odoo-access-changes.md](odoo-access-changes.md) |
| journald host (efn-deploy, backup) → Loki | [host-journal-loki.md](host-journal-loki.md) |
| Operasi pesanan online (kill switch `ONLINE_ENABLED`, order macet, DLQ saga, refund CLI L-3, rotasi HMAC event) | [online-orders.md](online-orders.md) |
| Pesanan QR meja F&B (G22): cetak ulang QR, cabut sesi, pesanan nyasar, spam, konfirmasi pelayan, gangguan BFF, kill switch, poin QR | [fnb-qr-orders.md](fnb-qr-orders.md) |
| CLI CS online lewat wrapper `efn-online-cs`: pasang sudoers, grup `efn-cs` / `efn-cs-approver`, alasan via stdin | [online-orders.md](online-orders.md#cli-cs) |
| API key Odoo kanal online: pemasangan timer rotasi otomatis 30 hari `efn-rotate-online-key`, rotasi darurat, metrik (R-T15, W-11) | [odoo-online-api-key.md](odoo-online-api-key.md) |
| Mengaktifkan kanal online PT ke-7 WTZ (PT Wetzel's Pretzels, G24 docs/04 §16): overlay `online-wtz`, key `--channel=WTZ --bootstrap`, migrasi 13 | [odoo-online-api-key.md#kanal-baru](odoo-online-api-key.md#kanal-baru) |
| Mengaktifkan kanal online supermarket SMD (PT Supermarket Demo, 23 Nov 2026; pickup + pre-order, web `supermarket.`): overlay `online-smd`, key `--channel=SMD --bootstrap`, migrasi 19 | [odoo-online-api-key.md#kanal-baru](odoo-online-api-key.md#kanal-baru) |
| API key Odoo user teknis QR meja `QR-PB`/`QR-BCF` (G22): key pertama `--bootstrap`, aktivasi `FNB_QR_ENABLED`, rotasi, hentikan | [odoo-qr-api-key.md](odoo-qr-api-key.md) |
| API key Odoo user teknis reservasi meja `BOOKING-PB`/`BOOKING-BCF` (G23): key pertama `--bootstrap`, aktivasi `BOOKING_ENABLED`, rotasi, hentikan | [odoo-booking-api-key.md](odoo-booking-api-key.md) |
| API key Odoo user teknis promo Super-App `PROMO-PB` (G27): key pertama `--bootstrap`, aktivasi `PROMO_ENABLED`, persetujuan privasi, rotasi, hentikan | [odoo-promo-api-key.md](odoo-promo-api-key.md) |
| Rotasi kunci token sesi meja `fnb_table_token_key` dan HMAC event QR `odoo_fnb_event_hmac` (G22) | [fnb-table-token-key.md](fnb-table-token-key.md) |
| Aktivasi poin hangus 12 bulan tidak aktif & anonimisasi (L-73: izin `EFN_ALLOW_FEATURE_ON` di host) | [loyalty-inactivity-expiry.md](loyalty-inactivity-expiry.md#aktivasi) |
| Retensi data W-19 (env default, deploy pertama G18 / stop ETL, timer housekeeping Metabase) | [retention.md](retention.md) |
| Ekstraksi ESB Core → ClickHouse (G41): secret password per brand, `ESB_ENABLED`, probe, backfill 24 bulan di jendela malam, pantau checkpoint, 429/401, rotasi, hentikan | [esb-extract.md](esb-extract.md) |
| Migrasi ESB → Odoo (G43, ADR-042): jendela migrasi (secret `clickhouse_password_mig`/`migration_bundle_key`, direktori pertukaran), dry-run PB end-to-end di dev, ukuran tabel histori, berita acara, hapus bundel ≤ 90 hari, rollback | [migrasi-esb-odoo.md](migrasi-esb-odoo.md) |
| Dashboard Insight + SSO Odoo (G42, ADR-041): aktivasi (grup, `INSIGHT_ENABLED`, secret), rotasi kunci SSO/sesi/cakupan, NTP, 401 SSO, alert `EfnInsightWebDown` / `EfnHostClockNotSynced`, Metabase hanya Holding | [insight-web.md](insight-web.md) |
| Insight Admin — akses penuh (G64, ADR-052 §3.3): urutan deploy, beri/cabut `group_insight_admin` (odoo shell, efn-prod), kill switch `INSIGHT_ADMIN_ENABLED`, 2FA (Q-INS-A5), review berkala | [insight-admin.md](insight-admin.md) |
| forecast-worker Supermarket (G44, ADR-046): menyalakan di dev/stg (`FORECAST_ENABLED`, overlay `forecast`), user teknis + API key `efn_forecast_smd`, rotasi key/mTLS/password ClickHouse, run gagal (`why=` gateway), sizing worker Odoo | [forecast-worker.md](forecast-worker.md) |
| Halaman masuk staf `login.<domain>` (G62, ADR-050): boot, sertifikat `tls_login_gateway`, gotcha recreate sidecar (502), verifikasi curl, alert `EfnLoginGatewayDown`, rollback | [login-gateway.md](login-gateway.md) |
| Kampanye supermarket (G50, ADR-044/047/048): menyalakan per flag di dev (tracking, wishlist/alert, kampanye, email Mailpit, segment-worker, WA tidak resmi), pairing WA tidak resmi (non-production), alert `EfnWaUnofficialDown` / `EfnWaUnofficialBanned`, daftar persetujuan sebelum production | [supermarket-campaign-channels.md](supermarket-campaign-channels.md) |
| forecast-worker Supermarket (G44, ADR-046): menyalakan di dev/stg (`FORECAST_ENABLED`, overlay `forecast`), user teknis + API key `efn_forecast_smd`, rotasi key/mTLS/password ClickHouse, run gagal (`why=` gateway), sizing worker Odoo; alert `EfnForecastRunFailed` / `EfnForecastRunStale` / `EfnForecastOdooAuthFailure` / `EfnForecastApiKey*` (SEC-215), aktivasi production lewat rilis bertanda tangan | [forecast-worker.md](forecast-worker.md) |
| Seed data simulasi Supermarket (G48, dev/stg saja): DB `efn_smd_demo` dengan demo, `seed_demo_supermarket.py` (400 SKU, stok lot, markdown, kalender, histori 24 bulan sebagai order POS sintetis), parameter `SMD_SEED_*`, ETL/forecast v2 di atas DB demo, 4 skenario demo | [demo-supermarket-seed.md](demo-supermarket-seed.md) |
| Lock dependency Python ber-hash (SEC-214): membuat/memperbarui `requirements.lock` (`scripts/lock-python-deps.sh`), CI `check-py-lock.sh` gagal, cek lisensi transitif | [python-dependency-lock.md](python-dependency-lock.md) |
| Deploy gagal: modul Odoo wajib (`efn_pos_refund_origin`) belum `installed` (SEC-129) | [deploy-odoo-modules.md](deploy-odoo-modules.md) |
| Boot stack dev di laptop (Docker Desktop/WSL2), upgrade modul Odoo dev | [dev-stack-boot.md](dev-stack-boot.md) |
| Tiga environment lokal K25-06 (`efn-prod` gladi produksi, `efn-stg`/`efn-dev` cermin prod): `EFN_STACK`/`EFN_SUBNET_BASE`, worktree per env, sertifikat edge lokal tanpa ACME, urutan seed, sidecar `*-tls`, anggaran memori 12 GB | [multi-env-local.md](multi-env-local.md) |
| VPS Bima Creative (ADR-043, Proposed): **A** lingkungan pengembangan Claude Code + Docker tanpa data/secret klien (SSH key-only, UFW + WireGuard `10.90.0.0/24`, plafon memori dev 8 GiB, validasi CI lokal, tmux); **B** stack ekstraksi ESB + ClickHouse (DIBLOKIR sampai checklist go/no-go: LUKS, egress hanya ESB, backup `age` + uji restore, akses per orang + auditd, crypto-erase saat selesai) | [vps-bima.md](vps-bima.md) |
| CI GitHub di repo privat paket gratis: kuota artifact/menit, code scanning, suppression scanner, Dependabot | [ci-github-free-plan.md](ci-github-free-plan.md) |

## Baseline hardening container (`infra/compose/docker-compose.yml`)

Setiap service: `restart`, logging dibatasi 5×20 MB, `no-new-privileges`, limit memori, healthcheck. `cap_drop: [ALL]` dan `read_only` + `tmpfs` dipasang bila image mendukung. Pengecualian yang disengaja:

| Service | Pengecualian | Alasan |
|---|---|---|
| postgres | tidak `read_only` | socket/lock di `/var/run/postgresql` |
| odoo | tidak `read_only` | `entrypoint-efn.sh` merender `/etc/odoo/odoo.conf` |
| rabbitmq, redis | `cap_add` CHOWN/SETUID/SETGID (+DAC_OVERRIDE/FOWNER untuk rabbitmq) | entrypoint resmi chown data lalu turun ke user non-root; wrapper menulis ACL/definitions dari secret |
| minio, ollama | tidak `read_only` | menulis config/runner di luar volume |
| clickhouse, metabase, uptime-kuma | tanpa `cap_drop` | entrypoint chown / butuh IPC_LOCK |
| cadvisor | root (tanpa capability) + `cgroup: host`, mount `/sys/fs/cgroup` & `/var/lib/docker/image` ro | statistik cgroup; tanpa docker.sock/rootfs (SEC-09) |
| loki, prometheus, alertmanager, grafana, exporter | healthcheck Docker dinonaktifkan | endpoint hanya TLS dan image tanpa klien TLS ber-CA; dipantau `up`/probe Prometheus + Uptime Kuma |
| docker-socket-proxy | satu-satunya yang me-mount `docker.sock` (ro), listen 127.0.0.1 | Traefik, Promtail, cAdvisor lewat sidecar ghostunnel mTLS :2376 (GET only) |
| odoo-rpc-gateway (G17) | tanpa pengecualian (non-root, `read_only`, `cap_drop: [ALL]`, 64M, network `internal` + `forecast-rpc` bila overlay forecast G44) | filter L7 BFF → Odoo `/json/2`, `infra/odoo-rpc-gateway/README.md` |
| sidecar `*-tls` (ghostunnel) | `network_mode: service:<app>` | TLS untuk app tanpa TLS native; app listen 127.0.0.1 |
| `ocr-worker-metrics-tls` + `ocr-worker-metrics-bridge` | dua ghostunnel (server mTLS `--allow-cn=prometheus` → loopback → client TLS) | worker HTTPS hanya di 127.0.0.1:9101; prometheus-client tidak bisa membatasi CN (E12 ditutup, gel. 12) |
| `acme-dns-init` | root dengan CAP_CHOWN+FOWNER, `network_mode: none`, one-shot | chown volume `acme-dns-*` ke 65532:0 + titik mount `base/`, `dev/` (SEC-37) |
| `acme-dns` | satu-satunya pemegang token DNS; tanpa port, hanya network `egress`, non-root 65532 | ACME DNS-01 terpisah dari Traefik (SEC-37) |
| `esb-extract` (G41, overlay `docker-compose.esb.yml`) | tanpa pengecualian hardening; network `esb` (hanya ClickHouse) + `egress`, bukan `data` | satu-satunya service dengan password ESB dan jalur keluar ke ESB; allowlist host di aplikasi ([esb-extract.md](esb-extract.md) §9) |
| `esb-migrate` (G43, overlay `docker-compose.esb.yml`, profil `migrate`) | sekali jalan: `restart: "no"`, healthcheck dinonaktifkan; uid/gid = user `odoo` (`EFN_MIG_UID/GID`); hanya network `esb` (tanpa egress), `read_only` + tmpfs `/work` 768 MB, limit 1536M | export/writeback/reconcile migrasi; plaintext hanya di tmpfs ([migrasi-esb-odoo.md](migrasi-esb-odoo.md)) |
| `insight-web` + `insight-web-tls` (G42) | tanpa pengecualian hardening; network `insight-ingress` (Traefik/blackbox) + `insight-data` (hanya ClickHouse), bukan `internal`/`data`/`egress`; replika 1 | dashboard read-only; memegang kunci SSO/sesi/cakupan + password ClickHouse `efn_insight` ([insight-web.md](insight-web.md)) |
| `login-gateway` + `login-gateway-tls` (G62) | tanpa pengecualian hardening; TANPA secret aplikasi; hanya network `login-ingress` (Traefik/blackbox); replika 1 | halaman masuk staf, redirect ke allowlist URL, tidak memegang password ([login-gateway.md](login-gateway.md)) |
| `forecast-worker` (G44, overlay `docker-compose.forecast.yml`) | tanpa pengecualian hardening (non-root 65534, `read_only` + tmpfs 256m, `cap_drop: [ALL]`); network `forecast-ch` (hanya ClickHouse) + `forecast-rpc` (hanya odoo-rpc-gateway), tanpa egress | satu-satunya pemegang API key Odoo forecast + sertifikat klien CN `forecast-worker` ([forecast-worker.md](forecast-worker.md)) |
| `segment-worker` (G50, overlay `docker-compose.segment.yml`) | tanpa pengecualian hardening (non-root 65534, `read_only` + tmpfs 64m, `cap_drop: [ALL]`); network `segment-ch` / `segment-rpc` / `segment-bff` saja, tanpa egress | pemegang API key Odoo `efn_segment_smd` + sertifikat klien CN `segment-worker` ([supermarket-campaign-channels.md](supermarket-campaign-channels.md) §4) |
| `wa-unofficial` + `wa-egress-proxy` + `wa-admin-relay` (G50, overlay `docker-compose.wa-unofficial.yml`, profil `wa-unofficial`) | tanpa pengecualian hardening; wa-unofficial user `app`, network `rmq` + `wa-egress` + `wa-admin` (bukan `data`/`internal`/`egress`, tidak berbagi network dengan Traefik/Prometheus: masuk lewat relay TCP di `wa-ingress`, SEC-G50-06); proxy uid haproxy bind :443 lewat sysctl `ip_unprivileged_port_start=0`, satu-satunya di `wa-internet` | Baileys terisolasi, OFF di production (ADR-044); egress = TLS passthrough allowlist SNI ([supermarket-campaign-channels.md](supermarket-campaign-channels.md) §5) |
| `mailpit` (G50, dev saja) | non-root 65534, `read_only` + tmpfs, network `mail` (hanya api-gateway), UI 127.0.0.1:8025 | penangkap email dev dengan TLS CA dev, tanpa relai |
| `promtail-journal` (prod) | mount `/var/log/journal` + `/etc/machine-id` read-only, root tanpa capability | journald host (efn-deploy, backup) → Loki |
| `traefik`, `promtail` (K25-06) | `entrypoint` = `infra/stack/render-config.sh` (sh, menulis konfigurasi statis ter-render ke tmpfs `/tmp`, lalu exec) | konfigurasi statis tidak bisa membaca env; filter discovery per project compose (`EFN_STACK`) ([multi-env-local.md](multi-env-local.md)) |

Di prod hanya Traefik yang mem-publish port (80/443); dicek otomatis di CI job `infra`.
