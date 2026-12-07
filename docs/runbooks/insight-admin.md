# Runbook: Insight Admin — akses penuh (`group_insight_admin`, `INSIGHT_ADMIN_ENABLED`)

- **Gelombang / kontrak:** G64, `docs/04_SERVICE_CONTRACTS.md` §28.17.3 (v21.4), ADR-052 §3.3 (**Proposed**), keputusan
  L-300..L-305. Pertanyaan klien terbuka: Q-INS-A1..Q-INS-A6.
- **Risiko:** R-S27 (usulan; akun admin diambil alih → seluruh data penjualan/biaya F&B + SMD terbaca), R-S10 (insider),
  R-S18 (kunci SSO bocor).
- **Komponen:** modul Odoo `efn_insight` (grup + cakupan), `efn_insight_sm` (hook cakupan SM), `efn_role` (grup sensitif,
  tidak ikut sinkron jabatan), `efn_audit` (critical grant); service `insight-web` + sidecar `insight-web-tls`.
- **Runbook terkait:** [insight-web.md](insight-web.md) (aktivasi Insight, rotasi kunci, troubleshooting SSO),
  [odoo-access-changes.md](odoo-access-changes.md) (perubahan grup Odoo, cache `has_group`),
  [audit-sink-alerts.md](audit-sink-alerts.md) (`EfnAuditCriticalAccessChange`), [multi-env-local.md](multi-env-local.md)
  (stack `efn-prod`, `--renew-anon-volumes`), [security-incident.md](security-incident.md).

## 1. Tujuan

Grup `efn_insight.group_insight_admin` ("Insight Admin — akses penuh") memberi satu sesi Insight dengan cakupan penuh:

- semua kode F&B (BCF, BCR, CUP, IMD, PB, WTZ) dan semua company berkode ESB, semua cabang (`brs = []`);
- persona F&B `exec, marketing, store` bila `INSIGHT_FNB_PERSONA_ENABLED=true`;
- bila `INSIGHT_SM_ENABLED=true`: semua PT supermarket aktif (tanpa melihat `Allowed Companies` user), semua warehouse
  (termasuk DC) + warehouse 0 (baris tingkat PT), kelima persona SM, termasuk halaman `/warehouse` dan data margin/HPP.

Grup ini **tidak** memberi hak tindakan apa pun di Odoo dan hanya meng-imply `group_insight_user`. Efeknya hanya ada bila
ketiga syarat terpenuhi: `INSIGHT_ADMIN_ENABLED` = string persis `true` (dua sisi), user memegang grup, dan
`EFN_INSIGHT_TOKEN_VERSION=3`. Bila salah satu tidak terpenuhi, user jatuh ke cakupan grup Insight lain miliknya (fail
closed).

### Kill switch dua sisi `INSIGHT_ADMIN_ENABLED` (default `false`)

| Sisi | `false` (atau nilai apa pun selain `true` persis: `1`, `True`, kosong) |
|---|---|
| Odoo | grup admin diabaikan; token `eit3` tidak pernah memuat `admin` |
| insight-web | token `/sso` ber-`admin` ditolak `401` generik (log `admin_disabled`); cookie `eis3` ber-`admin` dianggap tidak sah → `/sesi-berakhir` + cookie dihapus. **Semua sesi admin berakhir seketika** (tanpa menunggu 2 jam, L-303) |

Satu variabel compose `INSIGHT_ADMIN_ENABLED` dipakai oleh `odoo` dan `insight-web` (`infra/compose/docker-compose.yml`),
diteruskan `scripts/deploy.sh`, divalidasi boolean di `scripts/lib/deploy-validate.sh`, dan termasuk
`EFN_GATED_FEATURES`: di production nilai `true` hanya diterima bila Superadmin mencantumkan `INSIGHT_ADMIN_ENABLED` di
`EFN_ALLOW_FEATURE_ON` (`/etc/efn/deploy.conf`). Variabel berlaku ke container hanya setelah container itu
di-recreate, sehingga kedua sisi bisa dimatikan terpisah (lihat §6).

### Status per lingkungan

| Lingkungan | `INSIGHT_ADMIN_ENABLED` | Syarat |
|---|---|---|
| dev / stg | boleh `true` untuk uji | — |
| `efn-prod` (gladi lokal) | `true` (keputusan §28.17.3 h) | prosedur §3–§4 |
| production | **`false`** | Q-INS-A2 dijawab + review security G64 lulus + inventaris PDP (`docs/compliance/PDP_DATA_INVENTORY.md`) diperbarui + 2FA (Q-INS-A5, §8) + izin Superadmin `EFN_ALLOW_FEATURE_ON` |

## 2. Variabel shell yang dipakai runbook ini

Jalankan dari root worktree yang melayani stack `efn-prod` (Git Bash). Jangan menulis username asli ke repo, tiket
publik, atau chat; isi variabel hanya di terminal operator.

```bash
DC="docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.prod.yml \
  -f infra/compose/docker-compose.local-edge.yml --env-file infra/compose/.env"
ODOO_DB=efn_odoo
# Login Odoo akun yang SUDAH ADA dan akan diberi grup admin (placeholder, ganti di terminal saja):
EFN_INSIGHT_ADMIN_LOGIN='<login-odoo-pemegang>'
```

## 3. Urutan deploy (wajib, §28.17.3 h)

Urutan ini membuat setiap langkah fail closed: insight-web lama menolak token admin, dan Odoo lama tidak mengenal grup.

0. **Prasyarat.** Kode rilis G64 sudah ter-merge ke worktree `efn-prod`; `INSIGHT_ADMIN_ENABLED` belum ada di `.env`
   atau bernilai `false`. Render bersih:
   ```bash
   $DC config -q && bash scripts/check-encryption.sh
   $DC config | grep -n 'INSIGHT_ADMIN_ENABLED'     # dua baris (odoo + insight-web), nilai "false"
   ```
1. **insight-web dulu** (validator baru mengenal base role `admin`; flag masih mati):
   ```bash
   $DC --profile data build insight-web
   $DC --profile data up -d --force-recreate --no-deps insight-web insight-web-tls
   $DC ps insight-web insight-web-tls                # keduanya healthy
   ```
   Uji cepat: buka Insight dari Odoo dengan akun non-admin → tetap normal.
2. **Odoo: upgrade empat modul sekaligus** (jangan sebagian; pelajaran G52 di [insight-web.md](insight-web.md) §6):
   ```bash
   $DC --profile core build odoo
   $DC --profile core stop odoo odoo-tls odoo-ws-tls
   $DC --profile core run --rm --no-deps odoo odoo -d "$ODOO_DB" --no-http --stop-after-init \
     -u efn_insight,efn_insight_sm,efn_role,efn_audit
   $DC --profile core up -d --renew-anon-volumes odoo odoo-tls odoo-ws-tls odoo-rpc-gateway
   ```
   `--renew-anon-volumes` wajib (L-232; tanpa itu container baru menjalankan addon lama dari anonymous volume). Cek
   versi terpasang (`efn_insight` 19.0.3.1.0, `efn_insight_sm` 19.0.2.1.0, `efn_role` 19.0.1.2.4, `efn_audit` naik patch):
   ```bash
   $DC exec -T odoo odoo shell -d "$ODOO_DB" --no-http --log-level=warn <<'PY'
   for m in env["ir.module.module"].search([("name", "in", ["efn_insight", "efn_insight_sm", "efn_role", "efn_audit"])]):
       print(m.name, m.state, m.installed_version)
   PY
   ```
3. **Beri grup** ke akun yang ditunjuk (§4). Flag masih mati, jadi grup belum berefek.
4. **Nyalakan flag di kedua sisi.** Tambahkan ke `infra/compose/.env` (atau file override env yang dipakai stack
   `efn-prod`):
   ```dotenv
   INSIGHT_ADMIN_ENABLED=true
   ```
   Recreate insight-web lalu Odoo (Odoo selalu bersama sidecar dan `-V`):
   ```bash
   $DC config | grep -n 'INSIGHT_ADMIN_ENABLED'     # dua baris, nilai "true"
   $DC --profile data up -d --force-recreate --no-deps insight-web insight-web-tls
   $DC --profile core up -d --force-recreate --renew-anon-volumes odoo odoo-tls odoo-ws-tls odoo-rpc-gateway
   ```
   Staging/production memakai konfigurasi rilis (`INSIGHT_ADMIN_ENABLED` ada di `EFN_RELEASE_CONFIG_VARS`), bukan
   `.env`; production tambahan izin Superadmin `EFN_ALLOW_FEATURE_ON` (§1).
5. **Verifikasi fungsi** (login Odoo sebagai pemegang, `https://erp.efn.local:9443`):
   - menu *Dashboard Insight* → chip **"Admin · akses penuh"**;
   - semua grup sidebar tampil, termasuk Supermarket (bila `INSIGHT_SM_ENABLED`), `/warehouse`, `/fnb/*` (bila
     `INSIGHT_FNB_PERSONA_ENABLED`), dan halaman persona SM (`/store`, `/category`, `/dc`, ...);
   - baris audit pembukaan memuat `roles=admin`:
     ```bash
     $DC exec -T -e EFN_INSIGHT_ADMIN_LOGIN="$EFN_INSIGHT_ADMIN_LOGIN" odoo odoo shell -d "$ODOO_DB" --no-http \
       --log-level=warn <<'PY'
     import os
     u = env["res.users"].search([("login", "=", os.environ["EFN_INSIGHT_ADMIN_LOGIN"])])
     log = env["ir.logging"].sudo().search(
         [("name", "=", "efn_insight"), ("message", "=like", "insight_open uid=%d %%" % u.id)], order="id desc", limit=1)
     print(log.create_date, log.message)   # tanpa login/nama; harus memuat "v=3" dan "roles=admin"
     PY
     ```
   - akun non-admin (mis. exec biasa) tetap ditolak di `/store` (Q-INS-S9 tidak berubah).

## 4. Memberi grup ke akun yang ada (efn-prod, `odoo shell`)

Sebelum mulai: buat tiket akses (pemohon, penyetuju, alasan, durasi, nama operator). Penyetuju default: admin user
`base.group_erp_manager` (Q-INS-A1, belum dijawab klien). Pemegang maksimum default **2** akun aktif; skrip di bawah
menolak pemegang ketiga.

Catatan cara: [odoo-access-changes.md](odoo-access-changes.md) §1 menyarankan UI (Settings → Users → privilege
"Insight Admin — akses penuh" = dipilih) karena `odoo shell` tidak meng-invalidasi cache `has_group` worker yang
berjalan. Jalur `odoo shell` di bawah tetap tercatat `efn_audit` (perubahan ORM, setelah `env.cr.commit()`), tetapi
aktornya tercatat sebagai superuser, bukan operator: nama operator wajib ada di tiket. Bila dijalankan sebelum langkah
§3.4, recreate Odoo di langkah itu sudah membersihkan cache; bila dijalankan saat Odoo berjalan normal, restart Odoo
bersama sidecar sesudahnya (`$DC --profile core restart odoo odoo-tls odoo-ws-tls`).

```bash
$DC exec -T -e EFN_INSIGHT_ADMIN_LOGIN="$EFN_INSIGHT_ADMIN_LOGIN" odoo odoo shell -d "$ODOO_DB" --no-http \
  --log-level=warn <<'PY'
import os
from odoo import Command
from odoo.addons.efn_audit.models.audit_policy import CRITICAL_GROUP_XMLIDS
from odoo.addons.efn_role.models.role_policy import SENSITIVE_GROUP_XMLIDS

XMLID = "efn_insight.group_insight_admin"
MAX_HOLDERS = 2  # Q-INS-A1 default; ubah hanya setelah klien menjawab

# Prasyarat modul: grup sensitif (tidak ikut sinkron jabatan efn_role) dan critical grant (efn_audit).
if XMLID not in SENSITIVE_GROUP_XMLIDS or XMLID not in CRITICAL_GROUP_XMLIDS:
    raise SystemExit("ABORT: efn_role/efn_audit belum versi G64 (ulangi §3 langkah 2)")
group = env.ref(XMLID)
user = env["res.users"].with_context(active_test=False).search([("login", "=", os.environ["EFN_INSIGHT_ADMIN_LOGIN"])])
if len(user) != 1 or not user.active or user.share:
    raise SystemExit("ABORT: login tidak ditemukan tepat satu, nonaktif, atau bukan user internal")
if user in group.user_ids:
    print("SUDAH pemegang uid=%d" % user.id)
else:
    others = group.user_ids.filtered("active") - user
    if len(others) >= MAX_HOLDERS:
        raise SystemExit("ABORT: pemegang aktif sudah %d (maks %d); cabut dulu atau minta keputusan Q-INS-A1"
                         % (len(others), MAX_HOLDERS))
    user.write({"group_ids": [Command.link(group.id)]})
    env.cr.commit()
    print("GRANT uid=%d pemegang_aktif=%d" % (user.id, len(others) + 1))
PY
```

Output hanya memuat id user (tanpa login/nama, aturan PDP §26.3). Catat `uid` di tiket.

### 4.1 Verifikasi audit critical grant

1. **Odoo:** Pengaturan → Audit → Log, model `res.users`, ID record = `uid` di atas: ada entri `write` dengan field
   `group_ids` (ref baru memuat id grup admin). Atau lewat shell:
   ```bash
   $DC exec -T -e EFN_UID=<uid> odoo odoo shell -d "$ODOO_DB" --no-http --log-level=warn <<'PY'
   import os
   for l in env["efn.audit.log"].sudo().search(
           [("model_name", "=", "res.users"), ("res_id", "=", int(os.environ["EFN_UID"]))], order="id desc", limit=3):
       print(l.id, l.create_date, l.operation, [x.field_name for x in l.line_ids])
   PY
   ```
2. **Loki (salinan di luar kendali admin Odoo, retensi 400 hari):** Grafana → Explore:
   ```logql
   {stream="efn_audit_sink", critical="true"} |= "efn_insight.group_insight_admin"
     | regexp `EFN_AUDIT_SINK (?P<payload>[{].*[}])` | line_format "{{.payload}}" | json
   ```
   Harus ada satu baris `audit_op="access_grant"`, `critical=true`, `groups_added` memuat
   `efn_insight.group_insight_admin`, `users_added=[<uid>]`, `mac` tidak `null`.
3. **Alert:** pemberian ini memicu `EfnAuditCriticalAccessChange` (severity critical,
   [audit-sink-alerts.md](audit-sink-alerts.md)). Itu yang diharapkan: tutup alert dengan merujuk tiket. Alert tanpa
   tiket = insiden ([security-incident.md](security-incident.md)).
4. **efn_role:** grup ini tidak boleh ikut sinkron jabatan. Prasyarat skrip §4 sudah memastikan xmlid ada di
   `SENSITIVE_GROUP_XMLIDS`; setelah sinkron peran berikutnya (atau perubahan jabatan user), jalankan ulang skrip §4:
   output harus `SUDAH pemegang` (tidak dihapus sinkron) dan user lain tidak mendapat grup ini lewat peran.

## 5. Mencabut grup (rutin)

Efek: Odoo tidak lagi menerbitkan `admin` pada **pembukaan berikutnya**. Sesi admin yang sedang berjalan tetap berlaku
sampai kedaluwarsa (maks 2 jam, L-217) kecuali dipotong (lihat akhir bagian ini).

```bash
$DC exec -T -e EFN_INSIGHT_ADMIN_LOGIN="$EFN_INSIGHT_ADMIN_LOGIN" odoo odoo shell -d "$ODOO_DB" --no-http \
  --log-level=warn <<'PY'
import os
from odoo import Command
group = env.ref("efn_insight.group_insight_admin")
user = env["res.users"].with_context(active_test=False).search([("login", "=", os.environ["EFN_INSIGHT_ADMIN_LOGIN"])])
if len(user) != 1:
    raise SystemExit("ABORT: login tidak ditemukan tepat satu")
if user not in group.user_ids:
    print("BUKAN pemegang uid=%d" % user.id)
else:
    user.write({"group_ids": [Command.unlink(group.id)]})
    env.cr.commit()
    print("REVOKE uid=%d sisa_pemegang=%d" % (user.id, len(group.user_ids.filtered("active"))))
PY
$DC --profile core restart odoo odoo-tls odoo-ws-tls   # buang cache has_group worker (odoo-access-changes.md §1)
```

- `group_insight_user` (implied) **tetap** dimiliki user. Cabut juga lewat UI bila user tidak boleh memakai Insight sama
  sekali.
- Audit: entri `efn.audit.log` `res.users` `group_ids` + baris sink `audit_op="access_revoke"` (`critical=false`,
  `groups_removed` memuat xmlid admin). Catat di tiket.
- **Memotong sesi admin yang sedang berjalan** untuk satu orang tanpa mematikan admin lain: rotasi
  `insight_session_key` ([insight-web.md](insight-web.md) §4.2) — semua user Insight harus membuka ulang dari Odoo,
  dan pemegang yang dicabut kini mendapat cakupan non-admin. Bila semua pemegang boleh terputus, pakai §6 (lebih cepat).

## 6. Mematikan darurat (akun diduga diambil alih, data biaya bocor, atau bug validator)

1. **insight-web dulu (seketika):** set `INSIGHT_ADMIN_ENABLED=false` di `.env` / konfigurasi rilis, lalu recreate
   hanya insight-web:
   ```bash
   $DC --profile data up -d --force-recreate --no-deps insight-web insight-web-tls
   $DC exec -T insight-web printenv INSIGHT_ADMIN_ENABLED     # false
   ```
   Semua cookie `eis3` ber-`admin` langsung tidak sah (`/sesi-berakhir`), dan `/sso` menolak token admin `401
   admin_disabled` (terlihat di `$DC logs insight-web | grep admin_disabled`; log tidak memuat token). Sesi non-admin tidak
   terpengaruh.
2. **Odoo (berhenti menerbitkan token admin):** recreate Odoo dengan nilai yang sama:
   ```bash
   $DC --profile core up -d --force-recreate --renew-anon-volumes odoo odoo-tls odoo-ws-tls odoo-rpc-gateway
   ```
   Pemegang kembali ke cakupan grup Insight lain miliknya (bisa "Tidak ada PT" bila tidak punya grup lain).
3. Bila akun diduga diambil alih: nonaktifkan user di Odoo (UI, `active=False`), cabut grup (§5), simpan bukti dari
   Loki (`insight_open ... roles=admin` di `ir.logging` + stream `efn_audit_sink`), lanjut
   [security-incident.md](security-incident.md) / [breach-response-72h.md](breach-response-72h.md) (penilaian 72 jam
   UU PDP).
4. Lebih keras lagi (seluruh Insight): `INSIGHT_ENABLED=false` atau `$DC stop insight-web insight-web-tls`
   ([insight-web.md](insight-web.md) §2).

Menyalakan kembali = §3 langkah 4 setelah akar masalah ditutup dan dicatat di tiket.

## 7. Review berkala (Q-INS-A4, default bulanan)

Tanggal 1–5 setiap bulan (bersamaan dengan review akses bulanan Superadmin, [key-custody.md](key-custody.md)), dan
segera setelah pemegang pindah jabatan/keluar:

1. Daftar pemegang aktif (id saja):
   ```bash
   $DC exec -T odoo odoo shell -d "$ODOO_DB" --no-http --log-level=warn <<'PY'
   g = env.ref("efn_insight.group_insight_admin")
   print("pemegang_aktif", sorted(g.user_ids.filtered("active").ids), "nonaktif", sorted((g.user_ids - g.user_ids.filtered("active")).ids))
   PY
   ```
   Cocokkan dengan register tiket (di luar repo). Jumlah > maks (default 2) atau id tanpa tiket = cabut (§5) + insiden.
2. Loki 30 hari terakhir: semua `access_grant` grup admin punya tiket.
3. Pemakaian: pemegang yang tidak membuka Insight sebagai admin selama 90 hari (`ir.logging` `insight_open uid=<id>`
   ... `roles=admin`) → usulkan pencabutan (least privilege).
4. Status flag per lingkungan sesuai §1 (production tetap `false` sampai syarat terpenuhi).
5. Catat hasil review (tanggal, peninjau, saksi, temuan) di register akses.

## 8. 2FA (Q-INS-A5)

- 2FA Odoo di `efn-prod` **saat ini mati** (kebijakan `auth_totp` dihapus sementara karena SMTP belum tersedia). Artinya
  akun admin Insight di `efn-prod` hanya dilindungi password + akses jaringan WireGuard staf (router `erp.`/`insight.`
  internal). Ini diterima hanya untuk gladi lokal dengan data demo.
- Default usulan Q-INS-A5: 2FA **wajib** bagi pemegang admin di production setelah 2FA dinyalakan kembali; mekanisme
  cek field TOTP CE 19 sebelum token diterbitkan **belum terverifikasi** dan belum dibangun.
- Sampai Q-INS-A5 dijawab: jangan menyalakan `INSIGHT_ADMIN_ENABLED` di production; di `efn-prod` batasi pemegang ke
  akun yang memakai password kuat unik, dan nyalakan TOTP per user secara sukarela bila SMTP sudah ada.
- Saat 2FA efn-prod dinyalakan lagi: pastikan setiap pemegang (§7 langkah 1) sudah mendaftarkan TOTP; tinjau ulang
  ADR-052 (§7 ADR).

## 9. Yang belum / sisa risiko

- Q-INS-A1..A6 belum dijawab klien; ADR-052 masih **Proposed**.
- Alert Loki khusus pembukaan `roles=admin` belum dibuat (opsional menurut §28.17.3 g). Pembukaan admin pada jam kerja
  normal bukan anomali, jadi alert per pembukaan akan berisik; jejak cukup lewat `ir.logging` + review §7, dan
  pemberian grup sudah memicu `EfnAuditCriticalAccessChange`.
- `.github/workflows/deploy.yml` belum memetakan `vars.INSIGHT_ADMIN_ENABLED` ke konfigurasi rilis (sama dengan
  `INSIGHT_SM_ENABLED` / `INSIGHT_FNB_PERSONA_ENABLED`); staging/production memakai default `false` sampai dipetakan.
- Satu akun admin yang diambil alih membuka seluruh data biaya lintas PT (R-S27) sampai 2FA wajib berlaku.
