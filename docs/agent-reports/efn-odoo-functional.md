# Laporan efn-odoo-functional — 2026-10-05

## Ringkasan
- Fit-gap fase 1–2: `docs/08_ODOO_FIT_GAP.md` — 26 kebutuhan: **19 Standar CE**, **3 OCA**, **4 Custom** (OTP promo, poin member BFF↔POS, KDS, QC intake petani).
- Modul konfigurasi data-only baru (tanpa Python, belum pernah di-install):

| Modul | Lisensi | depends (terverifikasi 19.0) | Isi |
|---|---|---|---|
| `efn_setup_company` | LGPL-3 | `efn_core`, `l10n_id` | IDR aktif; 4 company EFN/RTL/FNB/FARM (nama placeholder); CoA `l10n_id` via `try_loading`; demo: PB1 10% PLACEHOLDER di PT F&B + jadi pajak default, RTL harga termasuk pajak, Holding = agen penagih |
| `efn_setup_security` | LGPL-3 | `auth_totp`, `auth_totp_mail`, `auth_password_policy` | `auth_totp.policy = employee_required`, `auth_password_policy.minlength = 12` |
| `efn_setup_audit` | AGPL-3 | `auditlog` (OCA), `product`, `stock`, `loyalty` | 8 aturan auditlog: pricelist, pricelist item, product.template, loyalty program/reward/rule, stock.quant (opname saja), res.partner |
| `efn_setup_pos` | LGPL-3 | `point_of_sale`, `pos_restaurant`, `pos_self_order`, `pos_loyalty`, `pos_mrp`, `pos_hr`, `pos_discount`, `efn_setup_company` | `ir.default` pos.config: `restrict_price_control=True`, `manual_discount=False`; 3 filter audit baris POS; demo: kategori stasiun, 2 printer ePOS, denah meja; checklist pos.config di README |
| `efn_setup_mrp` | LGPL-3 | `mrp`, `product_expiry`, `efn_kitting` | Lot/serial, Storage Locations, Multi-Step Routes; kategori *Perishable (FEFO)*; demo: paket lot+expiry, 2 reorder rule Manufacture |

`efn_setup_audit` dipisah dari `efn_setup_security` karena lisensi AGPL dan dependensi berat.

## Tindak lanjut pesan efn-lead (sisa risiko SEC-07/SEC-12)
1. **Kasir mengubah nomor HP pelanggan** — standar 19.0 (terverifikasi): ACL `res.partner` untuk `base.group_user` hanya read; write/create hanya `base.group_partner_manager`, yang tidak di-imply grup POS; frontend POS menyimpan partner lewat ORM biasa. → Kontrol = **user terminal POS tanpa *Contacts: Creation*** (didokumentasikan di README `efn_setup_pos`) + audit `res.partner` (`efn_setup_audit`). Gap tersisa: bila kasir harus bisa **membuat** pelanggan baru tapi tidak mengubah HP pelanggan lama → tidak ada setting standar (lihat rekomendasi E-6).
2. **Harga/diskon manual** — `restrict_price_control` ada (19.0, hanya harga) → default True; `manual_discount` default False (diskon baris mati, diskon hanya lewat program promo). Keduanya `ir.default` untuk pos.config baru.
3. **Audit baris diskon tanpa `reward_id`** — 3 `ir.filters` bersama di Order Lines POS: diskon tanpa `reward_id`, `price_type='manual'`, baris negatif non-reward (diskon global).
4. **2FA** — `auth_totp.policy = employee_required` di `efn_setup_security` (terverifikasi; `auth_totp_mail_enforce` 404 di 19.0).

## Audit modul custom & rekomendasi untuk efn-odoo-engineer

### `efn_pos_otp_gate` — **PERTAHANKAN** (tidak menduplikasi pos_loyalty), sederhanakan sedikit
- Modul ini memakai program/reward/rule standar dan hanya menambah flag + verifikasi server; perhitungan reward tetap oleh `pos_loyalty`. Bukan duplikasi.
- Alternatif standar yang dievaluasi: program `coupons` + `loyalty.card` sekali pakai, divalidasi server oleh `pos.config.use_coupon_code` (cek `expiration_date`, `partner_id`, poin). **Tidak cukup**: tidak ada batas percobaan (kasir bisa brute force kode pendek), tidak mengirim WA, tidak terhubung ke ledger BFF / consume token per order. Jadi OTP tetap custom.
- E-1 *Sederhanakan:* pengecualian kiosk/self-order lebih baik lewat konfigurasi standar `loyalty.program.pos_config_ids` (program ber-OTP tidak ditautkan ke config self-order), bukan logika tolak/hapus; pertahankan pengecekan server sebagai *defense in depth*.
- E-2 *Batasi* `efn_requires_otp` ke `program_type` yang bermakna (`promotion`, `buy_x_get_y`, `promo_code`, `coupons`); untuk `gift_card`/`ewallet`/`loyalty` sembunyikan/tolak — `loyalty`/`ewallet` tidak boleh dipakai untuk poin member (ADR-020).
- E-3 Saklar global `efn.pos.otp_required_for_promo` + flag per program = dua lapis; boleh dipertahankan sebagai *kill switch*, tetapi dokumentasikan bahwa mematikannya **membuka** promo tanpa OTP (risiko fraud) dan catat perubahannya di audit (ir.config_parameter belum diaudit).

### `efn_kitting` — **PERTAHANKAN guard, SEDERHANAKAN sisanya**
- Guard "paket CK tidak boleh punya BoM Kit/Phantom & harus storable" tidak ada di CE → custom kecil yang sah.
- E-4 `mrp.bom.efn_kitting_role` (stored compute) redundan — sepenuhnya turunan `type` + `efn_is_kitting_package`. Hapus, atau jadikan non-stored bila hanya untuk tampilan.
- E-5 **Koreksi README** langkah 2: di 19.0 route Manufacture `product_selectable=False` (route gudang via `manufacture_to_resupply`); tidak dipasang di form produk.
- E-7 **Konflik demo:** demo `efn_kitting` membuat company kode `FNB`; `efn_setup_company` juga → UNIQUE `efn_brand_code` gagal bila keduanya di-install dengan demo. Usulan: `efn_kitting` demo depends `efn_setup_company` dan memakai `efn_setup_company.company_fnb` (lalu `efn_setup_mrp` demo ikut ref yang sama). UoM Porsi boleh tetap di `efn_kitting`.
- Demo paket kini bertracking lot (oleh `efn_setup_mrp` demo) — uji manual MO perlu lot; test otomatis `efn_kitting` tidak terdampak (membuat produk sendiri).

### `efn_core.res_company` — **PERTAHANKAN kode, SEDERHANAKAN turunan**
- `efn_brand_code`: `res.company` 19.0 tidak punya field kode → pertahankan.
- E-8 `efn_business_type`: relasi 1:1 tetap dengan kode (dipaksa constraint) → redundan. Jadikan computed dari `efn_brand_code` (atau hapus). Rezim pajak harus berasal dari konfigurasi standar (`account_sale_tax_id`, fiscal position), bukan field ini.
- E-9 `efn_is_merchant_of_record`: ADR-019 memakai istilah "pemegang akun gateway/agen penagih" dan hanya satu company → tambahkan constraint maksimal satu company True atau ganti dengan parameter `efn.gateway_holder_company_code`.
- Jangan memakai `res.company.parent_id` (Branches) untuk PT.

### Gap baru untuk engineer
- E-6 (bila klien memilih kasir boleh membuat pelanggan) kunci field `phone`/`mobile` partner yang sudah ada untuk user non-manager (override `write` kecil atau field-level group), tetap dengan audit.
- E-10 Integrasi poin member POS ↔ ledger BFF (F-25): redeem sebagai baris diskon dengan token BFF (pola sama dengan OTP gate), earn setelah sync.
- E-11 Bila `try_loading` dalam data XML gagal di CI: pindahkan ke `post_init_hook` kecil di `efn_setup_company`.
- E-12 (opsional) `post_init_hook` pembuat `pos.config` per outlet dengan `with_company(...)` setelah Q-18 dijawab.
- E-13 Keamanan: QRIS CE menyimpan `l10n_id_qris_api_key` di DB (`res.partner.bank`) — bila dipakai, batasi akses field ke grup akuntan/admin dan masukkan ke runbook rotasi; ini menyimpang dari prinsip secret di `/run/secrets` → butuh keputusan/pengecualian tercatat.
- E-14 Tambahkan `efn_setup_audit` ke daftar install CI setelah `scripts/fetch-oca.sh` (sudah mengambil `auditlog`).

## Pertanyaan untuk klien (prioritas)
1. **Q-22 + konsultan pajak:** PB1 per kota (tarif), include/exclude harga menu, service charge di DPP; status PKP tiap PT; PPN hasil pertanian (PT Farming); PT F&B yang juga menjual barang kemasan.
2. **Penyedia QRIS di kasir:** qris.online (bawaan CE, siap) vs Xendit (ADR-016; butuh custom POS).
3. **Q-18/Q-19/Q-20/Q-24:** jenis layanan, stasiun dapur & routing, layout meja, printer per outlet.
4. **Q-1/Q-2:** nama legal & NPWP 4 PT; CoA seragam? akun liabilitas PB1, dana titipan, poin.
5. **Q-27/Q-28:** approval void/refund/diskon; apakah kasir boleh diskon baris manual (default kini mati).
6. **Q-12:** kasir boleh mendaftarkan pelanggan baru di POS, atau hanya lewat Super-App?
7. **Q-34/Q-35:** umur simpan paket, FEFO, waste; produksi CK berbasis forecast atau pesanan.
8. **Q-54:** kebijakan password/SSO; SMTP untuk kode 2FA email.
9. **Q-3/Q-4:** transfer pricing & settlement inter-company (memblokir `efn_setup_intercompany`).

## Gelombang 5 — 2026-10-06 (keputusan user: pajak configurable, gateway agnostik, erasure UU PDP)

### Konfigurasi yang diterapkan
| Modul | Perubahan |
|---|---|
| `efn_setup_company` 19.0.1.1.0 | Baris `efn_business_type` dihapus dari 4 company (QA U6). **Baru `data/account_tax_pb1_data.xml`** (noupdate, dimuat setelah CoA): grup pajak *PB1 (Pajak Restoran / PBJT)*, pajak *PB1 Default 10% (PLACEHOLDER)* tanpa `price_include_override` (ikut `res.company.account_price_include`), dijadikan `account_sale_tax_id` PT F&B — xmlid lama dipertahankan. **Demo**: pajak *PB1 Kota Contoh 5%* (`original_tax_ids` = PB1 default) + fiscal position *Outlet Kota Contoh*; grup + pajak *Service Charge 5%* (`sequence` 5, `include_base_amount` → masuk dasar PB1); RTL `tax_included`; Holding merchant of record. README: panduan admin menambah tarif PB1 kota, include/exclude, opsi service charge |
| `efn_setup_pos` 19.0.1.1.0 | **Baru `data/pos_payment_method_data.xml`**: *Kartu Debit/Kredit (EDC manual)* untuk RTL & FNB (jurnal bank PT via `search`). Tunai tidak dibuat (satu metode kas per outlet, dibuat otomatis). QRIS `id_qr` sengaja tidak dikonfigurasi. README: checklist fiscal position/preset/payment per outlet |

### Spesifikasi gap untuk efn-odoo-engineer (detail: `docs/08` §4)
- **E-15 `efn_pos_payment_gateway`** (F-30): metode terminal `use_payment_terminal='efn_gateway'`; RPC create/status/cancel ke BFF §8.3 (cek grup POS); model `efn.pos.payment.intent` (multi-company); **validasi server saat sinkron order** (intent `paid`, amount & order cocok, tidak dipakai ulang); JS `PaymentInterface` + `register_payment_method`, nonaktif saat offline, polling 2 s, QR di layar pelanggan via `order.qrPaymentData`; cancel; tanpa reversal; cron rekonsiliasi; `efn.bff.client.get`.
- **E-16 `efn_privacy`** (F-29): `res.partner.efn_member_hash` (compute stored indexed, pepper dari `EFN_MEMBER_HASH_PEPPER_FILE`, vektor uji bersama BFF); cron pull → anonimisasi partner + `pos.order.email/mobile` + chatter/auditlog → `privacy.log` → complete; retensi faktur/pos.order dipertahankan.
- **E-17** jangan membuat logika pajak/field tarif custom; `efn_business_type` bukan penentu rezim pajak.
- E-13 (QRIS API key di DB) **gugur** bila E-15 dipakai dan `id_qr` tetap tak terkonfigurasi.

### Usulan kontrak ke efn-lead
- §8.3 tidak punya **refund** QRIS; fase 1 refund via metode lain (SOP). Bila dibutuhkan: `POST /v1/pos/payments/:id/refund`.
- §8.4: sebutkan bahwa Odoo juga menghapus salinan kontak `pos.order` dan log audit partner; nama secret file default `member_hash_pepper`.

### Asumsi belum terverifikasi
Penerapan `default_fiscal_position_id`/preset & `include_base_amount` di frontend POS; posting pajak tanpa akun (jatuh ke akun pendapatan); atribut `search` + `ref()` di XML; bentuk `order.qrPaymentData`; label menu CE untuk pajak/fiscal position; `phone_sanitized` (`mail.thread.phone`) tidak dipakai. Tarif PB1, SC, akun PB1 = keputusan konsultan pajak (Q-22, Q-2).

### Pertanyaan klien tambahan
Q-22 diperluas: daftar kota outlet + tarif PBJT Perda, perlakuan takeaway/delivery, SC dipungut di outlet mana & masuk DPP? Q-2: akun liabilitas PB1 & pendapatan SC. DPO: retensi partner POS, faktur atas nama perorangan.

## Batasan
Tidak ada yang di-install/dijalankan. Field, model, dan xmlid diverifikasi pada source 19.0 via WebFetch (dirangkum per file di `docs/08`); perilaku runtime (offline POS, ePOS, QRIS, FEFO di POS, inter-company stok) menunggu PoC. Modul `efn_core`/`efn_pos_otp_gate`/`efn_kitting` tidak diubah.

## Gelombang 10 — 2026-10-06 (kebijakan baru: tanpa dependency OCA/Cybrosys/vendor)

### Perubahan fit-gap (`docs/08`)
| ID | Sebelum | Sesudah |
|---|---|---|
| F-03 Inter-company | **O** — OCA `purchase_sale_inter_company` + `account_invoice_inter_company` | **C** — `efn_intercompany` fase 1 (§5.2). CE 19 hanya `account_payment_interco` (kliring pembayaran online `payment.transaction`), lokasi *Inter-company transit*, `ref_company_ids` |
| F-17 Audit log | **O** — OCA `auditlog` (+ `patches.py`) | **C** — `efn_audit` **segera** (§5.1); standar CE parsial (chatter tracking, `stock.move.is_inventory`, `restrictive_audit_trail`) |
| F-19 Konsolidasi | **O** — `mis_builder`, `account_financial_report` (+ `report_xlsx`, `date_range`) | **S + jalur data** — Invoice Analysis/Journal Items + ekspor xlsx standar; konsolidasi di Metabase/ClickHouse; custom Odoo hanya bila Q-6 menolak |
| F-01 | saran `base_multi_company`/`product_multi_company` | `product.template.company_id` standar; OCA hanya referensi bila Q-8 = subset PT |
| F-04, F-10 | saran `pos_session_sequence`, `pos_edit_order_line`, `pos_partner_birthdate` | dihapus (tidak dibutuhkan) |
| F-07, F-12, F-16, F-26 | OCA sebagai opsi | jadi kolom *Referensi* (+ Cybrosys `pos_kitchen_screen_odoo` untuk KDS) |
Rekap: Standar 19→**20**, OCA 3→**0**, Custom 8→**10**. Temuan baru §2 no. 11–17.

### Referensi terverifikasi (WebFetch `__manifest__.py` @19.0, 2026-10-06)
| Modul | Versi | Lisensi | Dipakai untuk |
|---|---|---|---|
| OCA/server-tools `auditlog` | 19.0.2.0.0 | AGPL-3 | konsep rule/log/line, exclude field, autovacuum (cron `autovacuum(180)` nonaktif), tanpa multi-company |
| Cybrosys `user_audit` | 19.0.1.0.0 | LGPL-3 | hanya ide filter user; log dari JS, tanpa nilai lama/baru, log bisa dihapus wizard → tidak cocok |
| OCA/multi-company `purchase_sale_inter_company` | 19.0.1.0.1 | AGPL-3 | PO→SO (`button_approve`, `ref_company_ids`, `so_from_po`, user inter-company) |
| OCA/multi-company `account_invoice_inter_company` | 19.0.1.0.3 | AGPL-3 | invoice→bill (`action_post`, `auto_invoice_id`, cancel berantai) |
| Cybrosys `inter_company_synchronization` | 19.0.1.0.0 | AGPL-3 | PO→SO di `button_confirm`, cegah loop via `origin`, tanpa invoice |
| OCA/mis-builder `mis_builder` | 19.0.1.2.1 | AGPL-3 | (cadangan F-19) |
| OCA/reporting-engine `report_xlsx` | 19.0.1.0.2 | AGPL-3 | tidak perlu (ekspor xlsx standar CE) |
| OCA/server-ux `date_range` | 19.0.1.0.0 | LGPL-3 | tidak perlu |
| OCA/account-financial-reporting `account_financial_report` | 19.0.0.0.26 | AGPL-3 | (cadangan F-19) |
| Cybrosys `dynamic_accounts_report` / `base_accounting_kit` | 19.0.1.1.2 / 19.0.3.3.1 | LGPL-3 | (cadangan F-19; menarik `cybrosys_support_client`) |
| OCA `product_multi_company` | 19.0.1.0.1 | AGPL-3 | referensi F-01 |
| OCA `mrp_multi_level` | 19.0.1.0.5 | LGPL-3 | referensi F-12 |
| OCA `quality_control_oca` | 19.0.1.0.0 | AGPL-3 | referensi F-16 |
| OCA `pos_printing_qztray` | 19.0.1.0.1 | AGPL-3 | referensi F-07 |
| Cybrosys `pos_kitchen_screen_odoo` | 19.0.1.0.0 | LGPL-3 | referensi F-26 |
CybroAddons punya branch 19.0 (juga 20.0, saas-19.4). Padanan Cybrosys untuk audit log *lengkap* (nilai lama/baru) **tidak ditemukan** (listing tree terpotong + WebSearch) — "belum terverifikasi tidak ada".

### `efn_setup_audit` 19.0.2.0.0 (data-only, LGPL-3)
- `depends`: `efn_audit`, `product`, `stock`, `loyalty` (OCA `auditlog` dihapus). `__init__.py` tidak lagi mengimpor `patches.py`. **`installable: False`** sampai `efn_audit` ada.
- `data/efn_audit_rule_data.xml` (noupdate): 9 aturan `efn.audit.rule` — pricelist, pricelist item, product.template, loyalty program/reward/rule, stock.quant (hanya `inventory_quantity`, `inventory_date`, `user_id`), res.partner (`name`, `phone`, `email`, `vat`, `active`, `company_id`; **phone & email ter-mask**), ir.config_parameter (`efn.%` + `auth_totp.policy` + `auth_password_policy.minlength`). Header file = kontrak nama field model.
- `data/ir_config_parameter.xml`: `efn.audit.retention_days = 730` (PLACEHOLDER).
- README: tabel aturan, yang sudah standar, migrasi dari OCA (uninstall `auditlog` wajib karena patch tidak dimuat lagi), keputusan klien.

### Rekomendasi untuk efn-odoo-engineer
- **E-18 (segera) `efn_audit`** — spesifikasi lengkap `docs/08 §5.1`: hook di `_inherit="base"` (create/write/unlink, tanpa monkeypatch registry, tanpa `ThrowAwayCache`), rule di-cache `ormcache` sebagai data polos, filter field sebelum `read`, nilai lama via `read()` sebelum `super().write`; model rule/log/line; masking HP/email sebelum simpan; immutable (write/unlink ditolak kecuali penanda `cr.cache` purge); grup auditor/manager; record rule multi-company; `@api.autovacuum` retensi; API `_efn_audit_purge_records` untuk erasure. Lalu set `efn_setup_audit` `installable: True`.
- **E-19** `efn_privacy`: ganti cabang OCA `auditlog.log` → `_efn_audit_purge_records("res.partner", ids)`; depends `efn_audit`. `efn_pos_otp_gate`: test & docstring yang menyebut auditlog/patch registry disederhanakan (masalah urutan patch hilang).
- **E-20** `git rm efn_setup_audit/patches.py efn_setup_audit/data/auditlog_rule_data.xml` (agent ini tidak bisa menghapus file).
- **E-21 (fase 1)** `efn_intercompany` — `docs/08 §5.2`; jangan mulai sebelum Q-3/Q-4 dan konsultan pajak menjawab.
- E-14 (Gelombang 1: tambahkan `efn_setup_audit` ke CI setelah fetch OCA) **gugur**.

### Untuk efn-lead / efn-devsecops-engineer (di luar wewenang tulis agent ini)
- `.github/workflows/ci.yml` `pick()`: hapus cabang `auditlog`; selama `efn_audit` belum ada, `efn_setup_audit` ber-`installable: False` — Odoo diperkirakan melewatinya pada `-i` (state `uninstallable`), **belum diuji di 19.0**; lebih aman lewati di `pick()` bila `services/odoo/addons/efn_audit/__manifest__.py` belum ada. Sama untuk `e2e-nightly.yml` (`-i ...,efn_setup_audit,...`).
- `scripts/fetch-oca.sh`, `services/odoo/oca/README.md`, `docs/06 §2` (daftar OCA untuk fetch) perlu diselaraskan dengan kebijakan tanpa OCA (efn-architect/devsecops).
- DB dev/staging yang sudah memasang OCA `auditlog`: uninstall `auditlog` setelah `efn_audit` aktif (tanpa `patches.py`, bug flush ORM 19 kembali).
- **efn-data-ai-engineer**: ETL akuntansi (`account_move_line` dst.) + dashboard konsolidasi Metabase (`docs/08 §5.3`) — belum ada di `services/etl`.

### Pertanyaan klien (Gelombang 10)
1. **Q-6 / auditor eksternal:** apakah laporan keuangan & konsolidasi di Metabase (data warehouse, near-real-time 15 menit) dapat diterima, atau laporan wajib keluar dari Odoo?
2. **Q-49 + DPO:** retensi log audit (placeholder 2 tahun)? Apakah cukup nomor HP/email **tersamar** di log audit, atau auditor perlu nilai lengkap (butuh enkripsi kolom + persetujuan DPO)?
3. Siapa auditor internal per PT (grup *EFN Audit: Auditor*)? Perlu audit tambahan untuk pajak/fiscal position, metode pembayaran POS, hak akses user?
4. **Q-3/Q-4:** harga transfer CK→Retail (harga PO vs pricelist F&B), siapa yang membuat dokumen (PO Retail memicu SO F&B?), SO otomatis dikonfirmasi?, settlement/netting bulanan? PPN atas penjualan paket CK antar-PT (konsultan pajak).
5. **Q-8:** produk dipakai semua PT, satu PT, atau sebagian PT?
6. Biaya produk AVCO (`product.product.standard_price`) perlu diaudit? (volume: tiap penerimaan barang).

### Asumsi belum terverifikasi (Gelombang 10)
xmlid `base.field_ir_config_parameter__key/value` dan `base.field_res_partner__name/phone/email/vat/active/company_id` (konvensi, belum diuji install); perilaku `-i` atas modul `installable: False`; aktivasi *Inter-company transit*; overhead hook `base` (ukur di PoC); `restrictive_audit_trail` perilaku detail.

## Gelombang 13 — 2026-10-07 (Fase 1: pilot POS retail 1 toko, loyalty POS §9, migrasi)

Detail lengkap: `docs/08_ODOO_FIT_GAP.md` §6 (F-31..F-42, G13-1..G13-7, P-1..P-10, K-1..K-8).

### Konfigurasi standar yang diterapkan (`efn_setup_pos` 19.0.1.1.0 → 19.0.1.2.0)
| File | Isi | Mengapa |
|---|---|---|
| `data/barcode_nomenclature_data.xml` (baru) | Nomenklatur *EFN Retail (IDR)* → `res.company.nomenclature_id` PT Retail: harga Rupiah `23.....{NNNNN}`, berat `21.....{NNDDD}`, pelanggan 042, karyawan 041, kupon 043\|044, produk `.*` | Aturan harga bawaan `{NNNDD}` maks 999,99; **aturan diskon bawaan `22{NN}` memberi diskon tanpa cek peran/`manual_discount` (fraud) — tidak dibuat**; aturan lot `10` berisiko salah baca EAN impor |
| `data/pos_bill_idr_data.xml` (baru) | Pecahan Rp100..Rp100.000; 13 pecahan USD bawaan dihapus (`forcecreate="0"` → tidak kembali) | Hitung kas buka/tutup per pecahan (R-O06) |
| `data/pos_retail_defaults.xml` (baru) | `ir.default` `order_edit_tracking=True`, `set_maximum_difference=True`, `amount_authorized_diff=0`; `point_of_sale.limited_product_count=20000` (PLACEHOLDER) | Void tersinkron tercatat; setiap selisih kas butuh supervisor; katalog offline (default CE 5000) |
| `data/pos_audit_filters.xml` | +4 filter: refund tanpa struk, order refund per kasir, order diedit/void baris, harga manual non-timbang | R-O05; label harga timbangan menandai `price_type='manual'` (positif palsu filter lama) |
| `demo/pos_retail_demo.xml` (baru) | Kategori *Fresh (Timbang)*, produk kg berbarcode berat & berlabel harga, pricelist *Harga Member (DEMO)* 5% | Q-25/Q-9 belum dijawab |
| `README.md` | Matriks peran `pos_hr` (minimal/basic/manager) per aksi, SOP refund/void/kas/Z, barcode timbangan, multi-UoM, FEFO, mekanik promo, checklist outlet pilot retail | |

Catatan: blok `noupdate` (default, nomenklatur PT Retail, hapus pecahan) hanya berlaku saat **install**; DB dev yang sudah memasang 19.0.1.1.0 perlu install bersih atau set manual.

Template migrasi (baru): `docs/templates/migrasi/` — `01_produk.csv`, `02_lot.csv`, `03_stok_awal.csv`, `04_pelanggan_odoo.csv`, `05_member_bff.csv`, `06_saldo_poin_awal_bff.csv`, `07_karyawan_kasir.csv` (judul kolom saja) + `README.md` (urutan impor, kolom, aturan UU PDP, ringkasan validator). Saldo poin & consent → BFF, bukan Odoo. PIN karyawan tidak pernah di file.

### Temuan standar CE 19 (terverifikasi source 19.0)
- "Approval supervisor" CE = supervisor mengambil alih kasir via PIN (`pos_hr`); tidak ada dialog persetujuan inline atau jejak "disetujui oleh". Peran **minimal** memblokir refund, tombol `-`, harga, diskon; **basic** bisa refund; **manager** bisa ubah pembayaran & tutup sesi berselisih.
- Hash PIN karyawan (SHA-1) dimuat ke browser → PIN pendek mudah ditebak pemegang perangkat (**untuk efn-security-reviewer**).
- Batas selisih kas hanya ditegakkan frontend; `cash_register_difference` tidak stored.
- Kas masuk/keluar hanya POS Manager atau grup *Invoicing*.
- Refund tidak dibatasi ke metode bayar asal; void sebelum sinkron tidak tercatat; `remove_from_ui` menghapus draft tersinkron (`sudo().unlink()`).
- `product.template.taxes_id` tanpa `check_company` → risiko pajak PT lain saat impor.

### Rekomendasi untuk efn-odoo-engineer
- **E-22 (WAJIB fase 1) `efn_pos_loyalty_ledger`** — `docs/08 §6.3`: produk "Poin EFN" via `_get_special_products`; model `efn.pos.loyalty.reservation` & `efn.pos.loyalty.outbox` (transactional outbox, idempotency key unik, payload dibangun saat kirim — HP tidak disimpan, backoff, `_trigger`, urutan reverse setelah earn); RPC balance/reserve/release; tombol "Tukar Poin EFN" di layar pembayaran (OTP `pos_redeem`, baris per kelompok pajak, `price_type: "automatic"`), dialog batal saat kembali ke layar produk, blokir offline; validasi server saat sync (deteksi baris poin dari produk — SEC-12, `UserError` tanpa reservasi, review bila nilai/partner beda); earn/reverse via outbox dengan ratio; test & tour terdaftar di spesifikasi.
- **E-23** perluasan kecil `efn_pos_otp_gate`: `efn.pos.otp.challenge.purpose` + parameter `purpose` di `efn_otp_request`/`efn_otp_flow.js`; gate promo hanya menerima `pos_promo` (cegah challenge tukar poin membuka promo).
- **E-24** setelah E-22: filter audit "Baris negatif non-promo" (`efn_setup_pos`) akan menampilkan baris Poin EFN — modul baru menyediakan filter pengganti yang mengecualikan produk poin (efn_setup_pos tidak bisa me-`ref` produk modul yang belum ada).
- **E-25 (WAJIB sebelum migrasi) validator pra-impor** — `docs/08 §6.4` (skrip CLI, bukan modul Odoo; pemilik diputuskan efn-lead).
- **Opsional menunggu Q-27/Q-29:** G13-2 `efn_pos_supervisor_approval`, G13-3/5 `efn_pos_void_log`, G13-4 refund ke metode asal, G13-6 batas selisih kas di server (`docs/08 §6.5`). **Jangan dibangun** sebelum klien menjawab; pilot bisa jalan dengan standar.
- **Jangan dikustom:** peran `pos_hr`, layar refund/tutup sesi, `pos.bill`, nomenklatur barcode (konfigurasi), `loyalty.program` untuk poin.

### Usulan kontrak ke efn-lead (docs/04 §9) — K-1..K-8 di `docs/08 §6.7`
Ringkas: definisi `eligible_amount` ambigu (K-1); kategori tanpa poin harus di Odoo (K-2); commit membawa `member_ref`/`value_idr` dan diterima setelah kedaluwarsa bila belum di-release (K-3); token `pos_redeem` di-consume saat reserve (K-4); release idempoten (K-5); reverse sebelum earn → 409 retryable (K-6); endpoint migrasi member+consent & saldo poin awal (K-7); rate limit/OTP untuk balance (K-8).

### Pertanyaan klien yang memblokir pilot (P-1..P-10, `docs/08 §6.6`)
Toko pilot & jumlah SKU; Q-25 timbangan & format label; Q-27 peran kasir/refund/void/toleransi selisih/setoran; Q-28 daftar promo; Q-29 metode bayar, pembulatan, refund ke metode asal; Q-55/Q-56 internet & perangkat; Q-13 + Finance parameter poin & retur berpoin; konsultan pajak (PPN atas penukaran poin); Q-5/Q-12 sumber data & consent; Q-34 lot di kasir.

### Asumsi belum terverifikasi (Gelombang 13)
Install modul dengan data baru belum dijalankan (`<delete>` pada blok noupdate, penulisan `nomenclature_id` ke company milik modul lain, `eval` `obj(...)` untuk `taxes_id` demo); check digit barcode demo dihitung manual; perilaku POS untuk barcode kemasan `product.uom`, FEFO otomatis tanpa lot, layar timbangan/IoT, monitor pelanggan, offline dengan 20.000 produk; format xmlid pajak per company (`account.<id>_tax_ST4`); akun selisih jurnal tunai `l10n_id`; produk khusus `_get_special_products` dimuat walau tanpa kategori POS. Tidak ada test/CI yang dijalankan oleh agent ini.

## Gelombang 14 — 2026-10-08 (Fase 2: POS F&B + KDS + QR order 1 outlet, kitting CK)

Detail: `docs/08_ODOO_FIT_GAP.md` §7 (F-43..F-54, temuan #29–35, E-26 spesifikasi §7.3, opsi QR §7.4, P-11..P-18).

### Konfigurasi diterapkan (`efn_setup_pos` 19.0.1.3.0 → 19.0.1.4.0)
| File | Isi | Mengapa |
|---|---|---|
| `data/pos_fnb_defaults.xml` (baru, noupdate) | preset master Delivery `available_in_self=False`; Takeout `use_timing=False` | pesan-antar lewat Super-App/BFF + minimisasi alamat; slot takeout bawaan = kalender demo Odoo (Selasa–Sabtu, main company) |
| `demo/pos_fnb_demo.xml` (baru) | lantai Teras (3 meja), atribut no_variant Level Pedas/Permintaan Dapur/Gula, 2 menu ber-PB1 default (Dapur Panas, Bar), preset *Bungkus – Kota Contoh* | Q-18..Q-22 belum dijawab |
| `tests/test_fnb_defaults.py` (baru) | 3 test default preset | regresi data |
| `README.md` | tabel SOP restoran standar CE 19, aturan preset × fiscal position, printer HTTPS, checklist outlet F&B pilot (24 langkah), peringatan QR order | |

### Temuan standar CE 19 (terverifikasi source 19.0)
- Meja/denah, open bill, split, pindah/gabung meja (`transferOrder`, `mergeTableOrders`, `restaurant.table.parent_id`), **course** (`restaurant.order.course`), catatan baris/order, modifier atribut, combo, preset dine-in/takeout/delivery: semua standar.
- **Service charge tetap tidak ada** di CE 19 (cek ulang `res.config.settings` point_of_sale & pos_restaurant).
- `setPreset()` mengganti fiscal position config (tidak digabung) → **preset takeaway per kota**.
- `pos.printer` CE hanya `iot`/`epson_epos`; HTTPS ke printer lewat domain sertifikat Epson dari nomor seri (`omnilinkcert.epson.biz`) — [B].
- **QR order ponsel** (`pos_self_order` mobile/consultation) = route `auth='public'` di Odoo, tanpa rate limit → **bertentangan ADR-023/CLAUDE.md**; kiosk di jaringan WireGuard aman. `pos_self_order` ter-auto-install bersama `pos_restaurant`.
- **Bus Odoo 19 tidak membatasi kanal string** → kanal KDS wajib token acak (`pos.bus.mixin`); pola Cybrosys (`pos_order_created_{config_id}`) tidak aman — **untuk efn-security-reviewer**.

### Rekomendasi untuk efn-odoo-engineer
- **E-26 (Fase 2, WAJIB) `efn_pos_kds`** — `docs/08 §7.3`: `efn.kds.station` (pos.bus.mixin, kategori, mode `kds`/`kds_printer`/`printer`, printer cadangan, SLA, user perangkat, heartbeat), `efn.kds.ticket`(+line) per order × stasiun × pengiriman, delta qty dihitung server (`pos.order.line.efn_kds_sent_qty`) di `_process_saved_order` saat `last_order_preparation_change` berubah, course yang di-*fire*, bump/recall via RPC dengan cek user perangkat, `_notify` ke kanal token, layar OWL `/efn_kds/<id>` `auth='user'`, grup `group_kds_device` + 2FA, fallback printer di `sendOrderInPreparation`, autovacuum, tanpa data pelanggan; test & tour terdaftar.
- **E-27 (opsional, menunggu Q-23 + ADR)** QR order via Super-App/BFF (`efn.pos.bff.order.create`) — opsi B §7.4; jangan dikerjakan sebelum ADR.
- **Jangan dikustom:** service charge, routing printer, model meja/denah/preset, status `pos.order`, `updateLastOrderChange`.
- **Audit modul yang ada:** `efn_kitting` tetap (guard paket vs phantom; tidak menduplikasi `pos_mrp`). Saran: menu lintas stasiun pakai `type='combo'`, bukan Kit BoM (Kit tercetak/ditiket sebagai satu menu di satu stasiun).

### Untuk efn-lead
- Hapus file sisa sesi terputus: `services/odoo/addons/efn_setup_pos/README.md.tmp.30200.6cb4dbb0441e` (duplikat README; agent ini tidak bisa menghapus file).
- ADR baru QR order ponsel (opsi §7.4) — pemilik efn-architect.
- ETL `efn_kds_ticket` → ClickHouse untuk KPI dapur (efn-data-ai-engineer) setelah E-26.

### Pertanyaan klien (P-11..P-18, `docs/08 §7.6`)
Outlet pilot & perangkat; layanan & takeaway (Q-18); stasiun & target menit (Q-19); peran split/gabung/course (Q-20); modifier berbahan (Q-21); PB1 kota/SC/include (Q-22, konsultan pajak); QR kiosk vs ponsel, bayar di kasir vs online (Q-23); printer Epson ePOS & layar KDS, kebijakan cetak cadangan (Q-24/Q-56).

### Asumsi belum terverifikasi (Gelombang 14)
Install data/demo baru belum dijalankan (penulisan field `pos_self_order` ke xmlid `pos_restaurant`; `taxes_id` ref PB1; atribut line pada template demo); picking anak combo & lot paket CK di POS; self-order menulis `last_order_preparation_change`; tombol UI rotasi token QR; HTTPS printer Epson + DNS; saklar UI course; perilaku multi-perangkat meja saat offline. Tidak ada test/CI yang dijalankan.

## Gelombang 17 — 2026-10-09 (Fase 3: penjualan online Super-App)

Detail: `docs/08_ODOO_FIT_GAP.md` §8 (F-55..F-74, temuan #36–45, spesifikasi E-28 §8.3, `efn_setup_online` §8.4, titipan Holding §8.5, default pilot §8.6, Q-ON1..Q-ON13 §8.7, usulan kontrak K-ON1..K-ON5 §8.8). Verifikasi dari source Odoo 19 CE di container dev `efn-odoo-1` + query baca-saja DB `efn_odoo` (tanpa perubahan data). Tidak ada modul yang dibuat/diubah di gelombang ini; `efn_setup_online` baru dibuat setelah E-28 ada (bergantung model kanal).

### Standar vs Custom
- **Standar CE (konfigurasi):** `sale`/`sale_stock` (SO per PT, picking outlet, faktur, nota kredit via qty negatif/retur, `client_order_ref`), pricelist per kanal, mesin pajak + fiscal position **outlet pemenuhan** (PPN RTL / PB1 FNB, ADR-027), `free_qty` per gudang outlet, `pos.category` + `image_1920` untuk katalog, jurnal/akun titipan Holding (A1), `account.cash.rounding`, API key `/json/2` + grup + record rule.
- **Tidak dipakai:** `website*` (route publik; flag/kategori/pickup website tidak tersedia), `delivery` (pilot pickup), `payment.transaction` jalur sale (1 SO per transaksi), `sale_loyalty` (dimatikan).
- **Custom wajib:** **E-28 `efn_online_order`** (kanal & outlet, flag katalog, ekspor katalog/stok/gambar, quote, place idempoten, mark_paid saga, cancel, refund parsial + settled, status outbox, kode ambil). **Opsional:** E-29 dapur F&B online (Q-ON2). **Ditunda:** ongkir/slot/3PL (BFF, Q-39/40), otomasi jurnal Holding (A2 `account_payment_interco`, PoC setelah opini pajak).

### Temuan penting (terverifikasi source 19.0)
- Memasang `sale` meng-auto-install `sale_loyalty`, `pos_sale`(+`sale_management`), `sale_mrp`, `sale_stock_product_expiry`; **`sale_loyalty.action_confirm` dapat mengubah total SO setelah pelanggan membayar** dan `loyalty.program.sale_ok` default True (program POS yang ada ikut berlaku) → `sale_ok=False` + assert total di E-28.
- `action_cancel` menolak SO `locked` → jangan aktifkan *Lock Confirmed Sales*.
- API key `/json/2`: masa berlaku maks dari `res.groups.api_key_duration`, **default 1 hari** → grup user teknis wajib mengatur durasi + runbook rotasi.
- IDR dev `rounding=0.01` → total bersen vs QRIS/VA Rupiah bulat → keputusan Finance (Q-ON6).
- `account_payment_interco` (CE 19) sudah mengimplementasikan kliring agen penagih lintas company — kandidat otomasi ADR-019 opsi A, [B] perlu PoC.
- `sale` membawa route portal publik `/my/orders` (aman selama Odoo privat; BFF tidak boleh meneruskan URL portal).

### Rekomendasi untuk efn-odoo-engineer
- **E-28 `efn_online_order`** sesuai §8.3 (model, metode, alur saga, keamanan, test). Perkiraan 4–5 minggu. Prasyarat lingkungan: `sale_stock` terpasang di DB dev/CI (akan memicu auto-install di atas — jalankan seluruh test `efn` setelahnya).
- Tambahkan entri `RPC_ALLOWLIST` (efn_core/tests/test_rpc_surface.py) — **13 metode**: `efn.online.channel`: `efn_online_catalog`, `efn_online_stock`, `efn_online_image`, `efn_online_quote`; `efn.online.order`: `efn_online_place`, `efn_online_mark_paid`, `efn_online_cancel`, `efn_online_refund`, `efn_online_refund_settled`, `efn_online_status` (semua `_efn_online_check_caller`), `action_efn_ready` (grup stok + check_access), `action_efn_retry_events` (sales manager); `efn.online.handover.wizard`: `action_confirm` (grup stok + check_access order).
- Jangan dikustom: harga/pajak, picking/reservasi/retur, faktur/nota kredit, state SO.

### Untuk efn-lead
- **Kontrak** K-ON1..K-ON5 (§8.8) untuk docs/04 + baris identitas Odoo per service di §7.3.
- **efn-devsecops:** router internal path-allowlist `/json/2/efn.online.*` (mTLS CN `api-gateway`) di depan `odoo-tls`; secret `odoo_api_key_online_rtl`/`_fnb`; runbook pembuatan & rotasi API key user teknis.
- **efn-bff-engineer:** klien Odoo (`/json/2`, TLS CA internal, timeout, retry hanya untuk langkah idempoten), saga per SO, cache katalog pull 5 menit, BFF **tidak** menghitung harga/pajak (hanya Σ `amount_payable`).
- **efn-architect:** catatan di ADR-019 (opsi A1 vs A2 `account_payment_interco`; F&B online = SO atau `pos.order`), keputusan Q-ON2 bersama ADR-032.
- **efn-security-reviewer:** permukaan `/json/2` user teknis (`base.group_user` masih bisa membaca model umum bila path tidak difilter), kode ambil (brute force), route portal `sale`.

### Keputusan/asumsi default pilot (configurable, §8.6)
PT Retail saja, pickup 1 toko, delivery & FNB online mati; cek stok tanpa reservasi, batas bayar 15 menit, stok kurang setelah bayar → batal + refund penuh porsi PT; faktur saat bayar; partner generik tanpa PII; promo = pricelist; harga tampil termasuk pajak; pembulatan kas Rp1; jurnal titipan A1 manual di Holding.

### Pertanyaan klien (Q-ON1..Q-ON13, `docs/08 §8.7`)
PT/outlet pilot & SKU; jalur F&B online; delivery/ongkir/slot (Q-39/40); reservasi stok & kebijakan stok kurang; harga termasuk pajak; pembulatan Rupiah; faktur ber-NPWP; waktu faktur; MDR & settlement titipan; mekanik promo online; kebijakan refund; katalog per PT/brand; pesanan tidak diambil.

### Asumsi belum terverifikasi (Gelombang 17)
Compute `sale.order.new()` untuk quote di 19; perilaku `account.cash.rounding` pada pembayaran jurnal titipan; retur picking pickup → nota kredit `final=True`; alur A2 `account_payment_interco` lintas company; pembuatan API key user teknis lewat shell & batas `api_key_duration`; dampak auto-install `pos_sale`/`sale_loyalty` terhadap test POS yang ada; OCA `sale_order_type` 19.0 (tidak di-WebFetch). Tidak ada test/CI yang dijalankan.

## Gelombang 17 lanjutan — 2026-10-10 (G17-QA-04 label pajak, demo `--with-demo`)

### G17-QA-04 — label pajak ke pelanggan
- **Akar masalah (terverifikasi di kode & DB dev):** `efn_online_order` mengambil label baris dari `account.tax.invoice_label` (fallback `name`) dan label subtotal dari `tax_totals.group_name` = `account.tax.group.name`. Field yang dipakai **sudah benar** — tidak ada perubahan modul gap. Template `l10n_id` 19.0 mengisi `invoice_label = "12%"` (bukan kosong seperti tertulis di laporan QA) untuk `tax_ST4` yang tarif efektifnya 11% (12% × DPP 11/12), dan nama grup Inggris "Non-luxury Good Taxes" — yang terakhir itulah yang dilihat QA di `tax_groups`.
- **Solusi (data-only, ADR-027):** `efn_setup_company/data/account_tax_label_data.xml` (versi 19.0.1.3.0, `noupdate="1"`, dimuat setelah CoA) menimpa nilai en_US di 4 PT: `invoice_label` pajak penjualan (`PPN 11%`, `PPN 12%`, `PPnBM 20%`, `PPN 0%`, `Bebas PPN`) dan nama grup (`PPN 11%`, `PPN 12%`, `PPnBM`, `PPN 0%`, `Bebas PPN`, `Pajak`). PB1 F&B sudah `PB1`. README §"Label pajak ke pelanggan".
- **Test:** `efn_setup_company/tests/test_tax_labels.py` (4 test: label pajak, nama grup, pajak default per PT termasuk PB1, `group_name` dari mesin `tax_totals`).
- **Bahasa id_ID — rekomendasi: JANGAN dipasang di gelombang ini (keputusan lead/klien).** Alasan: (1) memasang bahasa memuat terjemahan semua modul dan mengubah teks yang dilihat BFF (`lang=id_ID`) untuk UoM/kategori/dll. — perlu cek kontrak katalog; (2) bila id_ID diaktifkan, `account.chart.template._load_translations` (overwrite=False) akan mengisi versi id_ID nama grup dari template ("Pajak Barang", …) karena modul ini hanya menulis en_US → regresi G17-QA-04 di jalur BFF. `update_field_translations` menolak bahasa yang belum aktif dan `context lang` tidak valid memicu UserError, jadi tidak bisa disiapkan sebelumnya dari data. Bila id_ID diputuskan: aktifkan **sebelum** install `efn_setup_company` di DB baru lalu efn-odoo-engineer menambahkan penulisan terjemahan id_ID, atau admin mengisi terjemahan id_ID setelah aktivasi (README). Staf POS memakai bahasa user masing-masing; tour/test lama memakai user en_US sehingga tidak terdampak oleh aktivasi bahasa saja (belum diuji).
- **DB dev `efn_odoo` TIDAK diubah** (noupdate → upgrade tidak menerapkan). Untuk smoke ulang, lead dapat menerapkan sekali lewat UI atau `odoo shell` (tulis `invoice_label`/`name` en_US pada record `account.<company_id>_tax_ST4`, `..._l10n_id_tax_group_non_luxury_goods`, dst.).

### Demo `--with-demo`
- `efn_setup_pos/demo/pos_retail_demo.xml` (19.0.1.5.1): barcode tomat `2100001000004` bentrok dengan demo CE `point_of_sale` "Newspaper Rack" → diganti blok kode 09xxx: `2109001000007` (label 1,250 kg = `2109001012505`, check digit EAN-13 dihitung ulang). README diperbarui.
- Ditemukan saat verifikasi: `efn_setup_mrp/demo/mrp_demo.xml` (19.0.1.0.1) gagal — company FNB (dibuat sebelum `stock` terpasang) tidak punya gudang (orderpoint `warehouse_id` NOT NULL), dan produk paket `efn_kitting` jatuh ke `base.main_company` (crossover company). Perbaikan data-only: gudang demo `Central Kitchen (DEMO)` (CK01) + orderpoint memakai company **produk** paket dan `warehouse_id` eksplisit.
- **Verifikasi:** DB baru `--with-demo -i efn_setup_company,efn_setup_pos,efn_setup_mrp,efn_setup_audit,efn_setup_online` → exit 0, tanpa ERROR/"demo data failed"; barcode baru ada, 6 orderpoint, label pajak RTL sesuai tabel.

### Hasil test (container `efn-odoo:ci-g17qa` + addons working tree, PostgreSQL 16.15 terpisah; DB dev tidak disentuh)
- Suite efn penuh (14 modul `EFN_TEST_MODULES` CI, `--test-tags efn`), DB baru: **0 failed, 0 error dari 405 test** (termasuk 4 test baru `TestTaxLabels`).
- Run pertama (tepat setelah Docker Desktop restart, working tree sedang diubah agent lain) mencatat 1 fail + 1 error di `efn_online_order` (`test_ops_cancel_from_sale_order_ui`, `test_handover_other_company_denied` — hak akses grup, tidak terkait pajak); tidak terulang pada run ulang DB baru. Baseline HEAD (tanpa perubahan ini): 0 failed dari 391.
- Load demo DB baru `--with-demo`: exit 0, tanpa ERROR.
- Belum: `efn_setup_security` install-after (tidak disentuh), tour POS `odoo-tour`, struk POS dengan label baru (dilihat di UI), smoke online ulang di DB dev.

## Gelombang 18 — 2026-10-10 s.d. 12 (fit-gap W-03, W-01, W-24, W-20, W-25; konfigurasi W-22, W-10, W-11, W-25, W-03)

Detail: `docs/08_ODOO_FIT_GAP.md` §9 (PoC W-03 §9.1, desain W-01 + usulan kontrak K-18-1..K-18-8 §9.2/§9.5, E-31 §9.3, GS1 §9.4, W-25 + usia 17+ §9.5, konfigurasi §9.6, gap E-30..E-34 §9.7, Q-F18-1..7 §9.9). PoC nyata di PostgreSQL 16.15 terpisah (network `efn-fg18`). DB dev `efn_odoo` tidak disentuh. Container, network, dan DB uji sudah dihapus.

### Hasil PoC W-03 (IDR 0,01 vs Rp1, transaksi identik)
- Faktur PPN exclude: 98.388,18 → **98.388**. Faktur PPN include: total 81.963, PPN 8.122. **e-Faktur Coretax menghasilkan Σ PPN 8.123 (selisih Rp1)** karena DPP 11/12 dibulatkan per baris (Q-F18-2).
- Faktur F&B dengan SC 5 % + PB1 10 %: 89.679,98 → **89.680**. SC tetap masuk DPP PB1.
- SO + pricelist member 5 %: 52.273,75 → **52.274**. Harga satuan tetap 2 desimal.
- POS tunai: **84.346,25** (tidak bisa dibayar tunai) → **84.346**. Tutup sesi seimbang di kedua DB.
- Odoo menolak menaikkan presisi bila sudah ada jurnal IDR (`account/models/res_currency.py` `write`), jadi perubahan hanya berlaku di DB baru. Demo `l10n_id` sudah membuat jurnal IDR sebelum `efn_setup_company` terpasang, sehingga nilai di XML membuat install `--with-demo` gagal. Karena itu nilai dipindah ke `pre_init_hook` kecil: pada DB demo hook melewati perubahan dengan WARNING.
- Cash rounding POS dan online tidak diperlukan lagi.

### Desain W-01 (ringkas)
"Poin EFN" menjadi `pos.payment.method` per PT: jurnal bank, `payment_method_type='none'`, `outstanding_account_id` = akun liabilitas atau kliring poin. **PoC: Dr Liabilitas Poin 5.000 / Cr Piutang PoS 5.000; penjualan dan PPN tetap atas harga penuh; sesi ditutup sukses.**
Isi E-30:
- penanda `efn_is_loyalty_points`;
- tombol kasir menambah baris pembayaran yang terkunci;
- validasi server: Σ = `value_idr` (toleransi 0), partner, batas %, reservasi;
- larangan selisih saat tutup sesi;
- refund poin negatif proporsional + `points_restored_value`;
- earn = `eligible × (1 − bayar_poin/total)` (menunggu keputusan Finance);
- offline tetap mati.

Usulan kontrak §9 v6: K-18-1..K-18-7, ditambah K-18-8 (`age_confirmed` untuk POS `pos_enroll`).

### Gap untuk efn-odoo-engineer
| Kode | Isi | Estimasi |
|---|---|---|
| E-30 | Poin EFN = metode bayar (W-01) | 1,5–2 minggu |
| E-31 | `efn_pos_refund_origin`, refund ke metode asal (W-24) | 1 minggu |
| E-32 | (opsional) pricelist member hanya untuk member (R-B06) | 2–3 hari |
| E-33 | (opsional) cek kedaluwarsa lot + AI harga GS1 di POS (W-20) | 1,5–2 minggu |
| E-34 | OTP `pos_enroll` + centang pernyataan usia 17+ → `age_confirmed` ke BFF (W-25) | 2 hari (+0,5 BFF) |

### Konfigurasi diterapkan
| Modul | Versi | Perubahan |
|---|---|---|
| `efn_setup_company` | 19.0.1.4.0 | `hooks.py` `pre_init_hook`: IDR `rounding = 1` di DB baru tanpa jurnal. Test `test_currency_idr.py` (3) |
| `efn_setup_pos` | 19.0.1.6.0 | depends baru `efn_pos_kds` dan `efn_pos_otp_gate`. Data: `pos_kds_defaults.xml` (warn 5 / late 10), `pos_cashier_groups.xml` (grup "Kasir: boleh membuat pelanggan"). Demo: `pos_kds_demo.xml` (Bakery/Pastry + Bar Kopi, expo diarsipkan), `pos_promo_demo.xml` (3 promo standar). Test `test_g18_config.py` (5). README diperbarui |
| `efn_setup_online` | 19.0.1.1.0 | `api_key_duration` grup kanal = 35 (noupdate=0). **`base.group_user.api_key_duration = 0`** (temuan devsecops: durasi efektif = maksimum dari semua grup; CE memberi Internal User 90 hari). Test `TestEfnOnlineApiKeyDuration` (4); test lama diperketat ke = 35 |
| `scripts/smoke/odoo_online_smoke.py` | — | default `SMOKE_KEY_DAYS` 85 → 30 (85 hari kini ditolak Odoo) |

**Dampak W-11 ke user manusia:**
- User internal tanpa grup berdurasi kini hanya bisa membuat API key maksimal 1 hari (fallback CE).
- Admin/Settings dan `sudo()` tetap tidak dibatasi (`is_system`). Karena itu rotasi key wajib memakai `with_user(<user teknis>)`; skrip `efn-rotate-online-key` sudah demikian.
- Tidak ada layanan EFN lain yang memakai API key user manusia (dicek dengan grep `odoo_api_key*`).
- `-u base` mengembalikan nilai 90, tetapi `efn_setup_online` ikut ter-upgrade sebagai modul dependen sehingga nilai dinormalkan lagi.

### Hasil verifikasi (image `efn-odoo:ci` / `efn-odoo:ci-test` + addons working tree, DB baru)
- Suite efn penuh pola CI (15 modul `EFN_TEST_MODULES` termasuk `efn_online_pos_sale`, `--test-tags efn`): **0 failed, 0 error dari 430 test**. Tes baru: IDR 3, G18 POS 5, durasi API key 4. Hasil DB: IDR `rounding` 1,0; hanya grup kanal yang punya durasi (35).
- `efn_setup_security` di-install setelah suite di DB yang sama: exit 0, tanpa ERROR.
- Tour POS (`efn_tour`, 5 modul CI): **0 failed, 0 error dari 20 test**. Tour dijalankan sebelum perubahan W-11 `base.group_user`; DB tour tidak memasang `efn_setup_*`, jadi tidak terdampak.
- Install `--with-demo` untuk 5 modul `efn_setup_*`: exit 0, tanpa ERROR. Stasiun KDS 5/10, expo diarsipkan, 3 promo demo terbentuk. Di DB demo, IDR tetap 0,01 (WARNING hook, sesuai desain).
- ruff check + format: bersih (170 file).

### Belum / catatan untuk lead
- DB dev `efn_odoo` tetap IDR 0,01 sampai dibuat ulang. W-11 ikut diterapkan saat `-u efn_setup_online`. DB produksi wajib dibuat dari versi ini tanpa demo; cek `SELECT rounding FROM res_currency WHERE name='IDR'` = 1.
- Nomenklatur GS1 untuk PT Retail **belum** diterapkan; menunggu model scanner/timbangan dan label supplier, lalu PoC scan di perangkat nyata.
- Data metode bayar "QRIS (statis)" dan "Poin EFN" belum dibuat: QRIS butuh akun merchant, Poin EFN butuh field dari E-30.
- Belum diuji: smoke online BFF di atas IDR Rp1 (bff/QA), struk POS di UI, rumus dua tahap `account_tax_python` (Q-F18-2), FEFO pada picking POS tanpa lot.
- `scripts/check-odoo-deps.sh` tidak bisa dijalankan lokal karena butuh Python di host. Depends baru hanya `efn_*`.
- Pertanyaan klien: Q-F18-1..7 (`docs/08 §9.9`).

### Gelombang 18 lanjutan — 2026-10-12 (L-23 harga member = promo OTP; draf data Poin EFN)
- **L-23 (Q-F18-7)** di `efn_setup_pos` 19.0.1.7.0:
  - `data/pos_member_price_data.xml` berisi template promo *Harga Member 5% - wajib OTP (PLACEHOLDER)* untuk PT Retail: `promotion` otomatis, diskon 5 % per order, `efn_requires_otp`.
  - Template **nonaktif** (`active=False`, `pos_ok=False`). Alasannya, constraint `efn_pos_otp_gate` mewajibkan program OTP ditautkan ke `pos_config_ids` POS kasir, sedangkan pos.config tidak dibuat lewat XML. Nonaktif juga mencegah `sale_loyalty` menerapkannya ke SO.
  - Pricelist demo *Harga Member* diarsipkan. Checklist README: `available_pricelist_ids` = pricelist umum saja; promo diaktifkan per outlet.
  - Test `TestEfnMemberPriceOtp` (3): bentuk template, aktivasi wajib POS kasir, tidak ada pricelist "member" yang ditawarkan ke POS mana pun.
  - E-32 tidak diperlukan.
  - Sisa risiko: admin POS masih bisa menambahkan pricelist apa pun ke POS (kontrol prosedural + review akses).
- **Draf data Poin EFN (W-01/E-30):** `efn_setup_pos/data/drafts/pos_loyalty_points_payment.xml.draft`, **tidak dimuat** manifest.
  - Isi per PT Retail & PT F&B: jurnal bank PEFN, akun `liability_current` PLACEHOLDER (Q-F18-3), metode "Poin EFN" (`none`, bukan tunai, `outstanding_account_id` = akun poin).
  - Penanda field E-30 masih `__E30_FLAG_FIELD__`. Working tree E-30 saat ini memakai `efn_is_loyalty_points`, tetapi belum final, jadi tidak saya kunci.
  - Draf (tanpa baris penanda) sudah dicoba dimuat via `convert_file` di DB uji lalu di-rollback: OK, jurnal bank, akun liabilitas, bukan tunai.
  - Langkah aktivasi ada di komentar file.
- **Verifikasi** (DB baru, PostgreSQL 16.15 terpisah). Working tree saat itu memuat pekerjaan engineer lain yang sedang berjalan: E-30 di `efn_pos_loyalty_ledger`, E-31 `efn_pos_refund_origin` baru, perubahan `efn_pos_otp_gate`, dan test `efn_core`.
  - **Working tree penuh:** suite 440 test → 2 failed + 2 error, tour 3 failed dari 20. Semua kegagalan ada di kode E-30 yang sedang dikerjakan engineer: `test_rpc_surface` (metode publik baru belum di-allowlist), 3 test `test_loyalty_ledger`, 3 tour Poin EFN (tombol `.efn-redeem-points` sudah tidak ada). **Tidak ada yang terkait `efn_setup_*`.**
  - **Isolasi** (HEAD untuk semua modul + `efn_setup_company`/`efn_setup_pos`/`efn_setup_online` dari working tree): suite **0 failed / 0 error dari 433 test**, `efn_setup_security` install-after exit 0, tour **0 failed / 0 error dari 20 test**, ruff bersih.
  - Container, network, DB uji, dan salinan addons isolasi sudah dihapus.

### Gelombang 18 lanjutan 2 — 2026-10-12 (data Poin EFN final setelah E-30 `fe56a07`)
- `efn_setup_pos` 19.0.1.8.0, depends baru `efn_pos_loyalty_ledger`:
  - `data/pos_loyalty_points_payment.xml` (noupdate), per PT Retail & PT F&B: jurnal bank *Poin EFN* (PEFN, tanpa rekening), akun `liability_current` 21990091 *Liabilitas / Kliring Poin EFN* (PLACEHOLDER Q-F18-3) sebagai `outstanding_account_id`, dan metode "Poin EFN" (`efn_is_loyalty_points=True`, `payment_method_type='none'`, tanpa split).
  - Penautan ke POS yang redeem-nya aktif (pos.config tidak dibuat lewat XML) ada di `models/pos_config_points.py`:
    - otomatis saat POS dibuat atau diubah dengan `efn_loyalty_redeem_enabled`;
    - `data/pos_loyalty_points_link.xml` (noupdate=0) menautkan ulang setiap install/upgrade;
    - POS dengan sesi terbuka dilewati (dicatat di log); hanya menambah, tidak pernah menghapus.
  - Override `_default_payment_methods`: default CE memasang semua metode non-tunai company ke POS baru (ditemukan dari test yang gagal), sehingga Poin EFN dikecualikan dan POS tanpa redeem/kiosk tidak mendapatkannya.
  - Draf `.xml.draft` dihapus. README (tabel data + checklist) dan `docs/08 §9.6` diperbarui.
  - Test `TestEfnPointsPaymentMethodData` (4): metode per PT, ditautkan saat dibuat, ditautkan saat redeem diaktifkan belakangan (bukan sebelumnya, dan bukan metode PT lain), fungsi upgrade menautkan ulang.
- **Hasil uji** (working tree, DB baru, PostgreSQL 16.15 terpisah):
  - suite efn penuh 16 modul (termasuk `efn_pos_refund_origin`): **0 failed / 0 error dari 456 test**;
  - `efn_setup_security` install-after: exit 0;
  - tour 6 modul CI: **0 failed / 0 error dari 22 test**. Tour dijalankan sebelum override `_default_payment_methods`; DB tour tidak memasang `efn_setup_pos`, jadi tidak terdampak;
  - ruff bersih (182 file).
- Container, network, dan DB uji sudah dihapus.
- Catatan: rename draf sempat ter-stage oleh `git mv`; index sudah dikembalikan (`git restore --staged`), sehingga perubahan hanya ada di working tree. Working tree juga berisi `efn_pos_loyalty_ledger/static/tests/tours/efn_loyalty_tour.js` yang diubah agent lain (bukan saya).

### Gelombang 18 — SEC-121 (review r11, L-25i), 2026-10-14
- **`efn_setup_pos` 19.0.1.9.0:** grup "Kasir: boleh membuat pelanggan" tidak lagi mewarisi `base.group_partner_manager` (`implied_ids` di-set ulang ke POS User saja, sehingga user lama ikut kehilangan hak saat upgrade).
  - ACL `res.partner` grup ini: baca + buat (tanpa write/unlink).
  - Record rule grup: partner yang dibuat wajib individu, tanpa induk, dan `company_id` = company POS aktif.
  - Rule pembanding (domain semua) untuk `base.group_partner_manager` menjaga user Contact Creation standar tetap tidak dibatasi.
  - `models/res_partner.py`: default field `company_id` = company aktif khusus kasir ber-grup sempit. Hanya default; nilai kiriman klien tidak diubah. Override field (bukan `default_get`) dipilih agar tidak menambah metode publik — `efn_core` `test_rpc_surface` sempat menolak `default_get`.
- **Cek kebutuhan POS standar:** alur kasir CE 19 tidak menulis partner; pelanggan baru dibuat via form → `web_save` (create). Karena itu tidak ada field yang perlu dibuka untuk write. Mengedit pelanggan lama = supervisor/back office.
- **Verifikasi `call_kw` HTTP sebagai kasir** (login nyata, image `efn-odoo:ci`, DB uji terpisah):
  - diizinkan: `default_get` company = PT F&B; `web_save` pelanggan individu → partner PT F&B; read partner;
  - ditolak `AccessError`: create perusahaan, partner bersama, partner PT lain, kontak anak; write nama/HP partner sendiri dan partner bersama; unlink; create/write `res.partner.bank`.
- **Test** `TestEfnG18Config` (6 test SEC-121 baru, menggantikan 3 test W-25 lama). Kunci HP member (SEC-115) milik engineer di `efn_pos_otp_gate`, tidak saya sentuh.
- **Tidak dicek eksplisit:** cashier yang punya akses lebih dari satu company (field company tampil di form) — default tetap company aktif, tetapi bisa diubah ke PT lain lalu ditolak rule.
- **Hasil uji (SEC-121):** suite efn penuh 16 modul (working tree, termasuk WIP engineer SEC-113/115) **479 test: 0 failed, 1 error** di `efn_pos_loyalty_ledger` `test_sec113_points_payment_only_via_sync` (AccessError `res.currency` pada user uji test itu — WIP engineer, bukan partner/grup kasir); seluruh test `efn_setup_pos` (termasuk 6 SEC-121) dan `efn_core` `test_rpc_surface` lulus. `efn_setup_security` install-after exit 0. Tour 6 modul CI **0 failed dari 25** (DB tour tidak memasang `efn_setup_pos`). ruff `efn_setup_pos` bersih; `efn_pos_refund_origin/tests/test_payment_integrity_rpc.py` (WIP agent lain) E501. Container/DB uji dihapus.

## Gelombang 19 — 2026-10-18 (pilot online ritel: W-02, W-09, W-21, W-14, W-08; ringkas W-04, W-06)

Detail: `docs/08_ODOO_FIT_GAP.md` §10. Verifikasi = source odoo/odoo 19.0 via WebFetch. **Sesi ini tidak punya akses shell/Docker → tidak ada PoC dan test belum dijalankan** (lihat "Belum").

### Ringkasan per paket
| Paket | Standar vs gap | Estimasi tervalidasi | Status konfigurasi |
|---|---|---|---|
| W-02 reservasi 1 jam | Standar: konfirmasi SO saat place → picking `at_confirm` tercadang, batal melepas (`_do_unreserve`). Gap kecil **E-35** di `efn_online_order` (mode `confirm` masih ditolak constraint; cek stok saat bayar harus pakai status move, bukan `free_qty`). **POS dapat mencabut reservasi** lewat `_free_reservation` (kecuali move `picked`) | 1–1,5 mg (sesuai) | Demo kanal 70 menit |
| W-09 promo online | Standar `sale_loyalty` (tanpa website), batas per brand via `loyalty.program.pricelist_ids`. Gap **E-36**: klaim reward otomatis (pola CE `website_sale_loyalty._auto_apply_rewards`), kode promo di quote/place, hash, constraint tipe program. Quote tidak boleh `new()` (loyalty.card dibuat dengan `order_id`) | 1,5–2 mg (ujung atas) | — (data Marketing) |
| W-21 kanal per brand | Standar + E-28: kanal = brand, pricelist & tim per brand, Bacha = 2 kanal 2 PT. Opsional **E-37** `brand_code` | 1–2 mg (turun) | Demo 4 kanal brand |
| W-14 pajak F&B | Standar: SC ditambahkan fiscal position dine-in (PB1 → SC + PB1 Dine-in), non-dine-in tanpa SC; preset POS per layanan. PB1 non-dine-in **TODO R-L09** (default tetap dipungut) | 0,5–1 mg sisa (tour POS, kota) | **Diterapkan (data)** |
| W-08 PII | Dampak: `email_normalized`, `phone_sanitized`, `mail.tracking.value`, `_rec_names_search`, `same_vat_partner_id`, POS loader, Coretax (baca ORM) | 3–5 mg, kemungkinan 4–5 | — (ADR architect) |
| W-04 F&B online | E-29a: tiket KDS dengan sumber SO (skema `efn.kds.ticket` `order_id` wajib → opsional + sumber online, unik, migrasi), outlet→POS config, sinkron ready | 4–5,5 mg | — |
| W-06 faktur pembeli | Coretax: NPWP dari `commercial_partner_id`, nama/alamat dari `partner_id` → partner pembeli mandiri + `partner_invoice_id`; **E-39** setelah E-38 | 2–3 mg (sesuai) | — |

### Konfigurasi diterapkan (belum di-commit; lead yang commit)
| Modul | Versi | Perubahan |
|---|---|---|
| `efn_setup_company` | 19.0.1.4.0 → **19.0.1.5.0** | `data/account_tax_fnb_service_data.xml` (baru, noupdate): `account_price_include=tax_excluded` PT F&B; grup + pajak *Service Charge 5% (dine-in)* (xmlid lama, dipindah dari demo; `include_base_amount`, Replaces PB1 default); *PB1 Dine-in 10%*; *PB1 Non-Dine-in 10% (TODO R-L09)*; FP *F&B Dine-in (PB1 + SC 5%)* & *F&B Non-Dine-in*. Demo: SC dihapus dari demo, tambah pasangan dine-in kota contoh. Test `tests/test_fnb_service_taxes.py` (8). README |
| `efn_setup_pos` | 19.0.1.9.0 → **19.0.1.10.0** | `data/pos_fnb_service_presets.xml` (baru): preset *Makan di tempat (F&B)* & *Bawa pulang (F&B)*. Demo: preset dine-in kota contoh. Test `TestEfnFnbServicePresets` (2). README (data + checklist F&B no. 5,6,8,9) |
| `efn_setup_online` | 19.0.1.1.0 → **19.0.1.2.0** | Demo: kanal `RTL` 25 → 70 menit; 4 kanal brand `RTL-GL`, `RTL-BACHA`, `FNB-PB`, `FNB-BACHA` (nonaktif) + pricelist & tim per brand. Data: hanya komentar (ir.default 70 sengaja **tidak** dipakai, lihat bawah). Test: `test_demo_channels` (70), `test_demo_fnb_outlet_is_non_dine_in`, `TestEfnOnlineBrandChannels` (2). README |

**Keputusan teknis yang perlu diketahui lead:**
- `ir.default efn.online.channel.payment_timeout_minutes = 70` sempat ditulis lalu **dibatalkan**: suite CI memasang semua modul di satu DB, sehingga default itu mengubah kanal yang dibuat `efn_online_order/tests/common.py` dan menggagalkan `test_online_api.py:304` (mengharapkan 24–25 menit). Default field = E-35 (engineer, sekalian memperbarui test itu).
- Urutan aktivasi W-02: Odoo kanal 70 dulu, baru BFF `ONLINE_PAYMENT_TIMEOUT_SECONDS=3600`. `scripts/smoke/odoo_online_smoke.py:148` masih menulis 25 (bff/QA mengubah saat BFF pindah).
- DB demo/dev lama yang sudah punya SC dari demo: xmlid noupdate → SC lama tanpa "Replaces" → FP dine-in hanya memetakan PB1 (tanpa SC). DB dev memang harus dibuat ulang (W-03).

### Rekomendasi untuk efn-odoo-engineer
| Kode | Isi | Estimasi |
|---|---|---|
| E-35 | Reservasi saat place, cek move `assigned` saat bayar, `picked` saat siap, default batas bayar 70 + update `test_online_api.py` | 3–4 hari |
| E-36 | Promo `sale_loyalty` di quote (SO nyata dalam savepoint) & place, `promo_codes`, hash, constraint program online, satu kode error generik | 5–6 hari |
| E-37 | (opsional) `brand_code` kanal; pricelist per outlet nanti | 0,5 + 1 hari |
| E-38 | Enkripsi PII partner (setelah ADR) | 3–4 minggu |
| E-29a | `efn_online_kds_bridge` (G20) | 2,5–3 minggu |
| E-39 | Partner pembeli + `partner_invoice_id` (G20, setelah E-38) | 1–1,5 minggu |
Tidak ada yang perlu dihapus dari modul `efn_*` yang ada: reservasi, promo, pajak, dan katalog per brand semuanya memakai mesin standar; E-28 tidak menduplikasi fitur CE.

### Pertanyaan klien
Q-F19-1..Q-F19-6 (`docs/08 §10.10`): PB1 bawa pulang (konsultan pajak), SOP penyisihan barang tercadang, aturan kode promo, akses merchandising per brand, kode kanal & domain per brand, NIK untuk faktur tanpa NPWP.

### Belum / tidak terverifikasi
- **Semua test G19 belum dijalankan** (12 test baru/diubah) dan ruff belum dijalankan; perlu suite CI (`--test-tags efn`, DB terpisah) + install `--with-demo` untuk test demo.
- PoC POS `include_base_amount` SC→PB1 hanya level source + test server; **tour POS & tutup sesi belum**.
- Perilaku `sale_loyalty` pada `sale.order.new()` dan nomor SO yang terpakai saat quote berpromo ([B]).
- Apakah `phone_validation` (sumber `phone_sanitized`) terpasang di DB EFN ([B]).
- Mekanisme persis mematikan tracking `email`/`phone` di `res.partner` ([B], untuk ADR W-08).

## Gelombang 20 — 2026-10-18 (keputusan pemilik proyek 18 Okt 2026: 18-1, 18-5, 18-6, 18-9..18-11, 18-14..18-16, 18-18, 18-19, 18-23, 18-24, 18-26, 18-27)

Detail: `docs/08_ODOO_FIT_GAP.md` §11. Verifikasi = source odoo/odoo 19.0 via WebFetch (daftar file di §11). Referensi vendor diperiksa: `OCA/server-backend@19.0 base_user_role` (LGPL-3), `OCA/pos@19.0` (tidak ada modul retur/persetujuan), `CybroOdoo/CybroAddons@19.0 pos_refund_password` (AGPL-3) — ide saja. **Tanpa shell → test belum dijalankan.** File arsitek (ADR-036, ADR-001, docs/10) tidak disentuh.

### A. Diterapkan (data-only, belum di-commit)
| Modul | Versi | Perubahan |
|---|---|---|
| `efn_setup_company` | 19.0.1.5.0 → **19.0.1.6.0** | **18-1:** `tax_pb1_non_dine_in_fnb` 10 → **0 %**, nama *PB1 Non-Dine-in 0%*, deskripsi "keputusan pemilik 18 Okt; bisa diubah tanpa kode", FP *F&B Non-Dine-in (tanpa SC, PB1 0%)*; demo `tax_pb1_kota_contoh_fnb` → *PB1 Kota Contoh Non-Dine-in 0% (DEMO)*. **18-6:** `data/account_tax_rounding_data.xml` (baru) `round_globally` eksplisit 4 PT. **18-27:** nama tampilan Holding EFN / PT Grand Lucky / PT Paris Baguette / FARM (xmlid & kode tetap). Test: `test_fnb_service_taxes.py` (ganti `test_non_dine_in_pb1_is_todo_placeholder` → `test_non_dine_in_pb1_zero_and_configurable`; `test_non_dine_in_without_service_charge_nor_pb1` total 100.000; baru `test_non_dine_in_rate_change_needs_no_code`), `test_tax_rounding.py` (baru, 2). README |
| `efn_setup_pos` | tetap 19.0.1.10.0 | Hanya komentar (manifest, `pos_fnb_service_presets.xml`) + README: baris preset bawa pulang (PB1 0 %), bagian baru **Profil perangkat kasir** (18-23: dual screen, single screen, tablet) |
| `efn_setup_online` | tetap | Hanya komentar demo (PB1 0 %, rencana kanal Bacha) |

**18-27 tidak diterapkan penuh (berisiko):** `efn_brand_code` adalah Selection `efn_core` + `UNIQUE` dan kontrak `company_code` lintas Odoo/BFF/ETL (`catalog.service.ts:46`, `loyalty.service.ts:8`, `etl/jobs.py:20`) → menambah PT Bacha butuh K-20-1 (lead) + E-43 (engineer) + BFF/ETL dulu. 89 referensi xmlid company di 23 file sudah dipetakan; rencana per file di docs/08 §11.3. Rekomendasi: **jangan** ganti kode RTL/FNB; tambah `BCR`/`BCF`; kanal `BCR-BACHA`/`BCF-BACHA`.

### B. Fit-gap ringkas
| Butir | Standar vs gap | Estimasi |
|---|---|---|
| 18-5 PPN Coretax | `account_tax_python` hanya `min`/`max` (tanpa round) → tidak bisa; Coretax ekspor hanya `out_invoice` PKP → **E-40** jurnal penyesuaian ke akun pembulatan per PT | 1–1,5 mg |
| 18-9/10/11 poin per PT + akrual | Tidak ada standar (ADR-020) → **E-44** policy per PT (maker ≠ approver) → event ke BFF dengan plafon; RPC akrual harian idempoten | W-29 3–4 mg |
| 18-14 hangus 12 bln | Job BFF + breakage via E-44; `LOYALTY_POINT_EXPIRY_DAYS` BFF berubah semantik | odoo 1–2 hari; BFF 1–1,5 mg |
| 18-15 retur tanpa struk | `pos_hr` hanya pengambilalihan PIN di browser; `employee_id` dari klien → **E-41** persetujuan diverifikasi server | 1–1,5 mg |
| 18-16 berat | `delivery.carrier.max_weight` standar untuk kirim; pickup **E-35b** | 2–3 hari tim |
| 18-18 bayar di kasir | Kiosk/QR: standar. SO online: `pos_sale` settle ditolak (SEC-105) → **E-45** baris pelunasan + kliring | W-30 3–4 mg |
| 18-19 kurir internal | `delivery`/`stock_delivery` (tarif/zona) standar; penugasan & status → **E-46** (butuh E-38) | 4,5–5,5 mg |
| 18-23 perangkat | Standar (layar pelanggan CE, ePOS, tablet) | 0 (README) |
| 18-24 OC & SoD | `hr.department`/`hr.job` per company standar; tanpa jabatan→grup → `efn_setup_org` (data) + **E-47** opsional | 1–2 hari + 1–1,5 mg |
| 18-26 portal vendor | Portal `purchase` CE (tanpa unggah tagihan) + field fungsi per vendor di `efn_portal_guard` | +2–3 hari (W-13) |

### Rekomendasi untuk efn-odoo-engineer
E-40, E-41, E-43, E-44, E-35b, E-45, E-46, E-47 (opsional) — tabel docs/08 §11.12. **Tidak ada yang dihapus**: semua memperluas modul yang ada atau mengisi gap CE; W-30 sengaja tidak membuka `pos_sale` settle.

### Untuk lead
- **K-20-1:** kode company `BCR`/`BCF` + kode kanal `<company>-<brand>` (kontrak docs/04 §1/§10) — memblokir 18-27 penuh.
- **L-G20-a:** nilai poin satu (Holding/global) vs per PT — rekomendasi satu nilai; laju & batas per PT.
- Kontrak §9 (policy poin + akrual) dan §10 (`payment_mode=counter`, kode bayar) untuk W-29/W-30.

### Pertanyaan klien
Tidak ada yang baru (default configurable). Konfirmasi yang sudah di register: teks syarat hangus (Legal), PB1 bawa pulang per kota (konsultan pajak, R-L09 — risiko diterima), PPN B2C digunggung (konsultan pajak), akun pembulatan/liabilitas/breakage per PT (Finance; PLACEHOLDER).

### Belum / tidak terverifikasi
- **Test G20 belum dijalankan**; ruff belum. Wajib: suite `--test-tags efn` di DB terpisah + install `--with-demo`.
- Tampilan grup "PB1 Rp0" di struk/quote non-dine-in ([B], tour POS).
- Mekanisme pembaruan layar pelanggan lokal vs jarak jauh ([B]); perilaku Coretax untuk `out_refund` ([B]); nama record rule multi-company produk 19.0; parameter `product.weight_in_lbs` 19.0; `OCA/l10n-indonesia` belum diperiksa.

## Gelombang 21 — 2026-10-19 (W-31 struktur organisasi → peran & SoD, W-23 profil perangkat; paket D docs/04 §13.6)

Kontrak: docs/04 §13.3 + L-64; keputusan 18-24, 18-27, 18-40, 18-41. Detail: `docs/08_ODOO_FIT_GAP.md` §12. Verifikasi = source odoo/odoo 19.0 via WebFetch (daftar file di §12). Referensi vendor: `OCA/server-backend@19.0` `base_user_role` (LGPL-3), `base_user_role_company` (AGPL-3, sengaja tidak diikuti), `base_user_role_history` (lisensi belum terverifikasi) — ide saja. **Tanpa shell → test belum dijalankan; tidak di-commit.**

### A. Diterapkan (data-only)
| Modul | Versi | Isi |
|---|---|---|
| `efn_setup_org` (**baru**) | 19.0.1.0.0 | depends `hr`, `efn_setup_company`. `data/hr_department_data.xml`: 9 departemen × 6 PT; `data/hr_job_data.xml`: 15 jabatan × 6 PT (`no_of_recruitment=0`, `user_id` kosong); semua `noupdate="1"`, tanpa nama orang. Test `tests/test_setup_org.py` (6 test: departemen/jabatan per PT, company konsisten, jumlah record, tanpa data orang + noupdate, isolasi rule multi-company standar, nama sama lintas PT). README + `static/description/index.html` |
| `efn_setup_pos` | tetap | Hanya README: alasan W-23 tidak dijadikan data (19.0 tanpa `customer_display_type`; nilai per perangkat). Test lama tidak disentuh |

### B. Fit-gap ringkas
| Kebutuhan | Standar? | Hasil |
|---|---|---|
| OC per PT | Ya (`hr.department`, `hr.job`) | diterapkan |
| Jabatan → grup, ganti grup EFN user | Tidak (`hr.job` tanpa tautan grup) | **E-47** `efn_role` |
| SoD | Tidak (`disjoint_ids` hanya tipe user) | **E-47** `efn.sod.rule` + `efn.sod.exception` |
| Review akses bulanan | Sebagian (ekspor list user standar; tanpa grup efektif terjamin, peran, snapshot, tanda tangan; auditor perlu hak Access Rights) | interim prosedur + **E-47c** snapshot |
| Profil perangkat | Ya (checklist) | README |

### C. Matriks peran (ringkas; lengkap docs/08 §12.2b)
Direktur `account.group_account_readonly` · Finance Manager `account.group_account_manager` · Staf Finance `account.group_account_user` · Store Manager `point_of_sale.group_pos_manager` · Kasir `point_of_sale.group_pos_user` + `efn_role.group_role_cashier` (+ opsional `efn_setup_pos.group_efn_cashier_contact_creation`) · Merchandiser `sales_team.group_sale_manager` + `stock.group_stock_user` · Staf Pengadaan `purchase.group_purchase_user` + `stock.group_stock_user` · Staf Gudang `stock.group_stock_user` (+ `mrp.group_mrp_user` di CK) · Kurir tanpa user Odoo · Staf CS `sales_team.group_sale_salesman_all_leads` · Approver Refund CS idem + `efn_role.group_refund_approver` (cermin BFF) · Sales Manager Online `sales_team.group_sale_manager` · Loyalty Manager `base.group_user` + `efn_loyalty_accounting.group_loyalty_manager` · Superadmin `base.group_system` + `efn_audit.group_manager` · Auditor `account.group_account_readonly` + `efn_audit.group_auditor` (holding/DPO: `group_auditor_personal`). Akun teknis (`group_online_channel`, `group_kds_device`) di luar peran.

**SoD minimal:** SOD-01 `sales_team.group_sale_manager` ⟂ `efn_role.group_refund_approver`; SOD-02 `efn_role.group_role_cashier` ⟂ `point_of_sale.group_pos_manager`; SOD-03 `efn_loyalty_accounting.group_loyalty_manager` ⟂ `account.group_account_manager`; SOD-04 promo tidak dibuat (CE tanpa alur persetujuan promo). Usulan `report_only`: SOD-05 pengadaan ⟂ akuntansi, SOD-06 auditor ⟂ `base.group_erp_manager`.

### D. Rekomendasi untuk efn-odoo-engineer (paket D)
- **Tambah E-47** `efn_role` (5–7 hari): `efn.role`, `efn.role.line` (tanggal, sumber manual/jabatan), flag `res.users.efn_role_managed` (user tanpa flag tidak disentuh), apply "nothing more, nothing less" hanya pada grup terkelola, `efn.sod.rule` (`block`/`report_only`), `efn.sod.exception` (Superadmin lain, alasan, ≤ 90 hari), SoD dievaluasi pada **grup efektif** di `res.users` **dan** `res.groups` (`implied_ids`/`user_ids`), grup penanda `group_role_cashier` & `group_refund_approver`, audit 4 model. Spesifikasi & 17 test: docs/08 §12.3, §12.8.
- **Tambah E-47c** (2–3 hari): `efn.access.review` + snapshot `efn.access.review.line` + list/pivot + cron bulanan; auditor membaca tanpa hak Access Rights.
- Opsional **E-47b** `efn_role_pos` (SoD karyawan POS di `advanced_employee_ids`).
- **Koordinasi paket A:** `efn_loyalty_accounting.group_loyalty_manager` tidak mewarisi `base.group_user` (boleh, peran menambah eksplisit); pastikan test E-44 tidak memberi satu user Loyalty Manager + Accounting Manager sekaligus (akan ditolak SOD-03 bila `efn_role` + data SoD terpasang di run gabungan).
- **Tidak ada yang dihapus/disederhanakan:** tidak ada modul `efn_*` yang menduplikasi `hr`/`res.groups` standar; `efn_setup_pos.group_efn_cashier_contact_creation` tetap (sempit, SEC-121) dan dipakai ulang sebagai grup peran Kasir opsional.
- Setelah E-47: functional membuat `efn_setup_role` (data peran per PT × jabatan + SOD-01..03, 05..06) — docs/08 §12.6.

### E. Untuk lead
- Tambahkan `efn_setup_org` ke `EFN_TEST_MODULES` di `.github/workflows/ci.yml` (wilayah devsecops; tidak saya ubah).
- §12 meralat §11.10: grup peran tidak dibuat sebagai `res.groups` di `efn_setup_org` (kontrak memilih `efn.role`).

### F. Pertanyaan klien
Q-ORG-1 (departemen/jabatan per PT), Q-ORG-2 (CS/IT/Audit terpusat di Holding? terkait 18-38), Q-ORG-3 (nama jabatan resmi), Q-ORG-4 (SOD-05/06 jadi `block`?), Q-ORG-5 (jumlah Superadmin ≥ 2 & masa pengecualian). Nama orang & anggota `efn-cs-approver` tetap A-5. Tidak ada yang memblokir `efn_setup_org`.

### G. Belum terverifikasi (G21)
Test `efn_setup_org` belum dijalankan. [B]: group-by M2M di list `res.users`, ekspor `all_group_ids`, hak baca grup user lain bagi non-Access Rights, titik penegakan `base.group_allow_export`, hak tulis promo/pricelist dari `group_sale_manager`, jabatan aktif karyawan (`hr.version`), state `loyalty.program`, sintaks unique parsial 19.0, perilaku `pos.config.other_devices`.

## Gelombang 22 — 2026-10-19 (paket restoran: W-07 E-27 QR ponsel, W-04 E-29a, W-27 modifier & combo, data peran `efn_setup_role`)

Dasar: ADR-032 **Accepted opsi B**; keputusan 18-1, 18-14, 18-18, 18-22, 18-27, 18-41, 18-42; L-64, L-65, L-67, L-69. Detail: `docs/08_ODOO_FIT_GAP.md` **§13**. Verifikasi = source `odoo/odoo@19.0` via WebFetch (daftar file di §13). Referensi vendor: tidak ada yang relevan (pola self-order OCA/Cybrosys memakai route publik Odoo — bertentangan ADR-023). **Tanpa shell → test belum dijalankan; tidak di-commit.**

### A. Diterapkan (data-only)
| Modul | Versi | Isi |
|---|---|---|
| `efn_setup_role` (**baru**) | 19.0.1.0.0 | depends `efn_role`, `efn_setup_org`, `efn_audit`, `efn_loyalty_accounting`, `account`, `point_of_sale`, `sales_team`, `stock`, `purchase`, `mrp`. `data/efn_role_data.xml`: 82 `efn.role` (13 jabatan × 6 PT + Terminal POS × GL/PB/BCR/BCF), noupdate, tanpa penetapan; `sync_from_job` hanya Kasir & Staf Gudang. `data/ir_config_parameter.xml`: `efn_role.sensitive_group_xmlids` (6 grup tambahan). `data/efn_sod_rule_data.xml`: `<function>` `_efn_ensure_default_rules` (aturan dirujuk lewat kode, tidak dibuat ulang). Test 13. README + index.html |
| `efn_setup_pos` | 19.0.1.12.0 | `demo/pos_fnb_menu_demo.xml` (W-27, PB & BCF): atribut `no_variant`, nilai berharga, add-on + BoM Kit ke bahan storable, `product.combo`. Test `tests/test_fnb_menu_demo.py` (8). README (demo, checklist #14, #20 — kunci SEC-75 tetap walau ADR-032 Accepted) |
| `efn_setup_online` | 19.0.1.6.0 | demo outlet BCF `CAFE-01` (gudang `OL03`, FP non-dine-in BCF). Test `test_fnb_channels_outlets_non_dine_in_pb1_zero` (PB & BCF). README |

### B. Fit-gap ringkas
| Kebutuhan | Standar? | Hasil |
|---|---|---|
| W-07 QR ponsel → `pos.order` draft di meja, harga server, PB1 dine-in, notifikasi, bayar di kasir | Mesin **ya** (`sync_from_ui`, `recompute_prices`, preset FP, multi-order per meja, kanal kasir `efn_pos_kds`); jalur masuk & token meja dinamis **tidak** | **E-27** `efn_pos_bff_order` (§13.1b) |
| W-04 F&B online + KDS | SO + FP non-dine-in **ya** (diuji PB & BCF); jembatan KDS **tidak** | **E-29a** dengan 6 penyesuaian (§13.2) |
| W-27 modifier & combo | **Ya** (4 pola standar) | demo + test |
| Peran per PT × jabatan | **Ya** dengan `efn_role` | `efn_setup_role` |

### C. Rekomendasi untuk efn-odoo-engineer
- **Tambah E-27** `efn_pos_bff_order` (7–9 hari odoo): `pos.config` (`efn_qr_enabled`, `efn_qr_preset_id`, `efn_qr_kitchen_mode` confirm/auto, batas sesi), `efn.pos.table.session` (id sesi BFF saja, bukan token), `efn.pos.bff.order.request` (idempotensi sha256), `pos.order` (`efn_qr_table_session_id`, `efn_qr_order_ref`, klaim kirim), grup teknis `group_qr_bff` + user per PT. Payload order **dibangun server** lalu `sync_from_ui` + `recompute_prices` standar; **jangan** memakai `_check_pos_order` (butuh preset `available_in_self` → melemahkan SEC-75; meneruskan field klien). Satu kiriman = order draft baru (recompute seluruh order akan menimpa harga order pelayan). Server tidak membuat tiket/cetak dapur; mode `confirm` default. QR dirender server dari respons BFF, tidak disimpan/di-log. 17 test (§13.1b).
- **E-29a** — pakai kode kanal `PB`/`BCF`; peta outlet → POS lewat gudang (seperti E-45), `kds_config_id` hanya override; label tanpa kode ambil/bayar; `groups` pada `efn_online_order_id` tiket. Opsional: constraint FP outlet F&B ≠ FP preset dine-in.
- **E-47d** (0,5 hari): tambah `efn_pos_bff_order.group_qr_bff` ke `TECHNICAL_GROUP_XMLIDS`; jadikan `efn_role.sensitive_group_xmlids` parameter kontrol `efn_audit` (selalu diaudit).
- **Tidak ada yang dihapus/disederhanakan.** Pola E-45 (pelunasan SO di kasir) **tidak** dipakai untuk QR (order sudah `pos.order`); hanya pola cek pemanggil/idempotensi/outbox yang dipakai ulang. W-17 sisi Odoo sudah selesai di `efn_loyalty_accounting`.

### D. Untuk lead
- Tulis kontrak `docs/04` bagian `fnb` (ADR-032 draf): RPC `efn_qr_catalog`, `efn_qr_order_submit`, `efn_qr_order_status`; Odoo → BFF `POST /internal/v1/fnb/table-sessions` (+ `…/{id}/close`, POST karena klien `efn_core` belum DELETE); secret `odoo_api_key_qr_{pb,bcf}`.
- Tambahkan `efn_setup_role` (dan `efn_setup_org` bila belum) ke `EFN_TEST_MODULES` CI (devsecops).
- Estimasi W-07 naik menjadi ±4–4,5 minggu-engineer (docs/10: 3–4).
- W-12 belum di-fit-gap rinci (butuh kontrak §9/§10 dulu); arah awal di §13.5.

### E. Pertanyaan klien
**Q-QR6** (baru): pesanan QR langsung ke dapur atau dikonfirmasi pelayan dulu? Default dikonfirmasi, configurable. Selebihnya data yang sudah di register: master modifier/paket per brand (18-22), printer slip QR (P-18), 18-38.

### F. Belum terverifikasi (G22)
Semua test G22 belum dijalankan. [B]: `ir.actions.report.barcode` 19.0, pemilihan order di denah saat > 1 order/meja, keys wajib payload `_process_order`, `source` baru di frontend, cetak gambar QR di Epson ePOS, penurunan stok bahan kit di picking POS (tour), UI combo + atribut, `qty_free`/`qty_max` combo, `<function>` metode privat saat install (source [V]).

## Gelombang 42 — 2026-11-18 (fit-gap SSO akun Odoo → dashboard eksternal `insight-web`)

Kebutuhan (kontrak G42 §A, ADR-041 draf): staf membuka dashboard Next.js `insight-web` memakai akun Odoo CE 19; data
dibatasi PT yang boleh diakses user; Odoo tetap tidak diekspos ke internet; tanpa dependency pihak ketiga (ADR-031).
Legenda: [V] diverifikasi di source `odoo/odoo` 19.0 (WebFetch 18 Nov 2026), [R] diverifikasi di repo ini,
[B] belum terverifikasi.

### A. Fit-gap

| # | Kebutuhan | Standar CE 19 | Cukup? | Keputusan |
|---|---|---|---|---|
| 1 | Odoo sebagai *identity provider* untuk aplikasi lain | `auth_oauth` = **klien** OAuth2 saja: model `auth.oauth.provider` menyimpan `auth_endpoint`/`validation_endpoint`/`client_id` IdP eksternal; tidak ada endpoint otorisasi/token yang dilayani Odoo [V]. CE tidak punya OIDC/SAML provider. `auth_signup` = daftar/reset sandi; `portal` = user eksternal (bukan staf) — keduanya tidak relevan. | Tidak | Gap → `efn_insight` (token HMAC sekali pakai, kontrak §A). |
| 2 | Kredensial mesin per user | `res.users.apikeys` (`name`, `scope`, `expiration_date`; `_generate(scope, name, expiration_date)` menyimpan hash, plaintext sekali; `_check_credentials(scope=, key=)`) [V] | Tidak untuk kasus ini | API key = kredensial jangka panjang untuk RPC ke Odoo; insight-web tidak memanggil Odoo, dan memberi key ke browser/insight-web melanggar least privilege. **Jangan dipakai.** |
| 3 | Cakupan PT user | `res.users.company_ids` (m2m `res_company_users_rel(user_id, cid)`), `company_id` [V]; `res.company.efn_brand_code` (efn_core) [R]. `env.user` di Odoo = record sudo → `company_ids` lengkap, PT arsip tersaring `active_test` [B untuk 19.0, perilaku lama]. | Ya (data) | Pakai standar; hitung di controller (§C.4). |
| 4 | Peran "pengguna" vs "semua brand" | `res.groups` + `implied_ids`; `has_group` memakai `all_group_ids` = `group_ids.all_implied_ids` (implied ikut) [V]; `res.groups.privilege` di 19.0 [R pola efn_data_ask]. | Ya | Dua grup baru di `efn_insight` (data XML, bukan logika). |
| 5 | Menu yang membuka URL | `ir.actions.act_url` (`url`, `target` ∈ `new`/`self`/`download`, default `new`) [V]; web client: `self` → `browser.location.assign(url)`, `new` → `browser.open(url,"_blank")` dengan peringatan bila popup diblok, URL relatif diberi `/` [V `action_service.js`]. `ir.actions.path` unik, regex `[a-z][a-z0-9_-]*`, prefix `action-`/`m-` dan `new` dicadangkan [V]. | Ya | act_url `target="self"` ke `/efn/insight/open`. Client action OWL **tidak perlu**. |
| 6 | Halaman perantara POST auto-submit | `request.render(template, qcontext)` = respons lazy, dirender di akhir dispatch; header boleh diubah sebelum flatten [V `http.py`]; pola sama di `efn_pos_kds/controllers/main.py` [R]. QWeb `t-att-*` meng-escape atribut. | Ya | Template QWeb + controller `type="http"`. |
| 7 | CSP halaman controller | Odoo 19 `Application.set_csp`: selalu `X-Content-Type-Options: nosniff`; **CSP hanya dipasang untuk `image/*`** (`default-src 'none'`) dan tidak menimpa CSP yang sudah ada; tidak ada mekanisme nonce [V]. Traefik `secure-headers@file` tidak memasang CSP (hanya HSTS, `frameDeny`, nosniff, referrer, permissions) [R `infra/traefik/dynamic/middlewares.yml`]. | Sebagian | Inline script **saat ini tidak diblok**, tetapi halaman ini wajib memasang CSP ketatnya sendiri (§C.5). |
| 8 | Audit pembukaan | `efn_audit` hanya mencatat CRUD (`OPERATIONS` = create/write/unlink/purge) per aturan model [R]; tidak ada API event akses. `ir.logging` CE (`name`, `type` client/server, `dbname`, `level`, `message`, `path`, `func`, `line`) [V]. | Cukup untuk G42 | `ir.logging` + `_logger.info` (§C.6). Model log khusus/ event `access` di efn_audit = G berikutnya bila Auditor butuh anti-hapus. |
| 9 | Kill switch, URL & secret dari env | Pola `efn_data_ask` (`_enabled()`, `plaintext_allowed()` dari `efn_core.models.efn_bff_client`) [R] | Ya (pola) | Ditiru. |

**Referensi desain (bukan dependency):** OCA `server-auth` 19.0 berisi `auth_oidc`, `auth_saml`, `auth_oauth_multi_token`
(semuanya Odoo sebagai **klien** IdP — arah terbalik), `auth_api_key`/`auth_api_key_group` (key mesin → grup; ide
"grup menentukan cakupan" sejalan), dan `cross_connect_client` (AGPL-3, Akretion): user lokal dengan grup tertentu
mendapat menu yang membuka Odoo lain dalam keadaan login — konsep paling mirip (menu + grup → SSO ke aplikasi lain).
Format/pengiriman token `cross_connect_*` [B] (README tidak menyebut). Ide yang diambil: menu per grup + token singkat
dari server; yang **tidak** diambil: sinkron grup jarak jauh dan API key per server. Cybrosys: tidak ada modul relevan
yang diverifikasi. Kesimpulan: **gap kecil, dibangun sendiri** sebagai `efn_insight` (±1–1,5 hari engineer + test).

### B. Ditutup CE standar (tanpa kode)
Grup + implied, menu + `ir.actions.act_url`, `request.render` QWeb, `company_ids`, `ir.logging`, redirect login untuk
`auth='user'` (perilaku standar `ir.http` → `/web/login?redirect=…` [B ulang di 19.0]).

### C. Rekomendasi teknis untuk efn-odoo-engineer (`efn_insight`, 19.0.1.0.0, LGPL-3)

1. **Struktur**: `__manifest__.py` (depends `efn_core` saja; `web` ikut lewat base), `security/efn_insight_security.xml`
   (privilege + 2 grup), `views/efn_insight_actions.xml` (act_url + menu), `views/efn_insight_templates.xml` (QWeb),
   `controllers/main.py`, `static/src/js/insight_autosubmit.js`, `tests/test_insight_sso.py`, `README.md` (ADR-041,
   R-xxx, belum: multi-replika jti, efn_audit event). **Tanpa model baru** → tanpa `ir.model.access.csv` (catat di
   README), tanpa metode model publik (helper di controller/modul fungsi; bila ada di model wajib awalan `_`).
2. **Grup**: `group_insight_user` ("Insight: pengguna"), `group_insight_all_brands` ("Insight: semua brand/Holding",
   `implied_ids` → user), keduanya di bawah satu `res.groups.privilege` (pola `efn_data_ask_security.xml`). Catatan
   untuk lead: user Holding (company EFN) tanpa `all_brands` mendapat 0 kode (EFN ∉ ESB_CODES) → wajib grup all_brands.
   Tambahkan kedua grup ke data peran `efn_setup_role` hanya bila Q-INS1 dijawab (§E); jangan otomatis.
3. **Menu/aksi**: `ir.actions.act_url` xmlid `action_open`, `url="/efn/insight/open"`, `target="self"` (bukan `new`:
   `browser.open` terjadi setelah RPC load action → rawan diblok popup). `path` opsional `"insight"` (lolos regex).
   `menuitem` "Dashboard Insight" top-level, `groups="group_insight_user"`. Tautan balik dari insight-web sebaiknya
   langsung `{EFN_INSIGHT_ODOO_URL}/efn/insight/open` (GET `auth='user'` → login dulu bila sesi habis) daripada
   `/odoo/action-efn_insight.action_open` (deep link act_url via router [B]) → minta architect menyelaraskan §A kontrak.
4. **Controller** `@http.route("/efn/insight/open", type="http", auth="user", methods=["GET"], sitemap=False)`:
   urutan: (a) `user = request.env.user`; tanpa `has_group("efn_insight.group_insight_user")` →
   `raise werkzeug.exceptions.Forbidden()` (403, kontrak). (b) kill switch `INSIGHT_ENABLED` false → render halaman
   info "Insight belum diaktifkan" (tanpa token). (c) konfigurasi: `EFN_INSIGHT_URL` wajib `https://` (kecuali
   `plaintext_allowed()`), tanpa query/fragment/userinfo, buang `/` akhir; key dari `EFN_INSIGHT_SSO_KEY_FILE`
   (default `/run/secrets/insight_sso_key`) dibaca tiap request, `strip()`, valid hanya hex ≥ 64 char; gagal → halaman
   generik "Konfigurasi Insight belum lengkap, hubungi admin" + `_logger.error` tanpa isi key. (d) cakupan:
   - default: `companies = user.company_ids` (sudo, PT arsip tidak ikut) — atau SQL `SELECT cid FROM
     res_company_users_rel WHERE user_id=%s` lalu `browse(...).filtered("active")`; **jangan** membaca m2m sebagai
     non-sudo (kasus PT "hilang", komentar `efn_data_ask.action_ask` baris 242). Ambil yang
     `efn_brand_code ∈ ESB_CODES`; `codes = sorted({kode})`, `cids = sorted(id)`. BCF dan BCR terpisah otomatis
     karena kode per company.
   - `all_brands`: `codes = sorted(ESB_CODES)` = `["BCF","BCR","CUP","IMD","PB","WTZ"]`; `cids` = id semua company
     (sudo search) dengan kode ∈ ESB_CODES — **minta architect menegaskan** isi `cids` untuk all_brands di §26 (sig
     ClickHouse memakai cids).
   - `roles = ["all_brands"]` bila punya grup itu, selain itu `["user"]`.
   - `codes` kosong → render "Tidak ada PT yang bisa ditampilkan" (tanpa token).
   `ESB_CODES = frozenset({"PB","WTZ","BCF","BCR","IMD","CUP"})` konstanta modul (sama dengan G41).
   (e) token: payload sesuai kontrak; `json.dumps(payload, sort_keys=True, separators=(",", ":"))`,
   base64url **tanpa padding**; `sig = hmac.new(key.encode("ascii"), ("eit1." + p).encode("ascii"), sha256)`.
   **Kunci HMAC = byte ASCII string hex apa adanya (bukan hasil hex-decode)** — tuliskan di docs/04 §26 + test vector
   bersama dengan insight-web (risiko interop terbesar). `name` = `user.name[:64]`; tanpa login/email/telepon;
   `iat=int(time.time())`, `exp=iat+60`, `jti=uuid.uuid4().hex`.
5. **Render aman**: `response = request.render("efn_insight.sso_post", {"action": url + "/sso", "token": t})`;
   template memakai `t-att-action` dan `t-att-value` (auto-escape) — **dilarang** `t-raw`/`Markup`/string HTML di
   Python. Form `method="post"`, `<input type="hidden" name="t">`, `<button type="submit">Lanjut</button>`, `<noscript>`
   penjelasan. Auto-submit lewat **file statis** `<script src="/efn_insight/static/src/js/insight_autosubmit.js"
   defer>` (`document.getElementById("efn-insight-sso").submit()`), tanpa inline script/`onload`/inline style.
   Header yang dipasang di respons: `Content-Security-Policy: default-src 'none'; script-src 'self';
   form-action <origin insight>; base-uri 'none'; frame-ancestors 'none'` (origin = skema+host+port dari
   `EFN_INSIGHT_URL`; `form-action` juga berlaku pada redirect 303 insight → `/`, yang tetap satu origin),
   `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. Alternatif setara: inline script konstan + `script-src
   'sha256-…'` dihitung saat import (lebih ketat, tapi hash wajib ikut berubah). Halaman info/gagal memakai template
   yang sama tanpa form, CSP `default-src 'none'; frame-ancestors 'none'`.
6. **Audit**: setelah token dibuat, `request.env["ir.logging"].sudo().create({"name": "efn_insight", "type": "server",
   "dbname": request.env.cr.dbname, "level": "INFO", "message": f"insight_open uid={uid} codes={','.join(codes)}
   roles={...} jti={jti}", "path": "efn_insight", "func": "open", "line": "0"})` + `_logger.info` baris yang sama
   (ke Loki). **Jangan** mencatat token/sig/key/nama/login. Retensi `ir.logging` tidak dibersihkan otomatis oleh CE →
   cantumkan di README (usul 400 hari, keputusan DPO). Penolakan 403 cukup `_logger.info("insight_denied uid=%s")`.
7. **RPC surface**: controller bukan metode model → tidak menambah entri `RPC_ALLOWLIST`
   (`efn_core/tests/test_rpc_surface.py`); `TestEfnRpcSurfaceStatic` otomatis memindai `efn_insight/**` dan akan gagal
   bila ada metode model publik. Jangan menambah model/AbstractModel publik.
8. **Test** (`HttpCase`, tag `post_install`, `-at_install`, `efn`; env & key file di-patch via `patch.dict(os.environ)`
   + file sementara berisi key uji non-rahasia):
   - anonim → redirect ke `/web/login` (tanpa token);
   - user internal tanpa grup → 403;
   - `INSIGHT_ENABLED` tidak diset/false → 200, tidak ada `name="t"` di HTML;
   - grup user dengan company PB + BCF + GL → token: prefix `eit1.`, HMAC valid dengan key uji, `codes=["BCF","PB"]`,
     `cids` urut = id PB+BCF (GL tidak ikut), `roles=["user"]`, `exp-iat==60`, `aud/iss/v` benar, `jti` 32 hex dan
     berbeda antar dua request, payload **tanpa** kunci `login`/`email`/`phone`, `name` ≤ 64;
   - company arsip tidak ikut;
   - hanya company GL/EFN → halaman "tidak ada PT", tanpa token;
   - `all_brands` → 6 kode urut, `roles=["all_brands"]`; implied: `has_group(group_insight_user)` True;
   - key hilang / < 64 hex / `EFN_INSIGHT_URL` http di non-dev → halaman konfigurasi, tanpa token, log tanpa key;
   - header respons: CSP memuat `form-action https://insight.test` dan `frame-ancestors 'none'`, `Cache-Control:
     no-store`; `action` form = URL + `/sso` ter-escape (uji URL berisi `"` ditolak di validasi);
   - satu baris `ir.logging` `name=efn_insight` per pembukaan tanpa token di `message`;
   - data: menu `groups` = grup user, act_url `target=self`.
   Tambahkan `efn_insight` ke `EFN_TEST_MODULES` CI (devsecops).

### D. Audit modul existing
Tidak ada duplikasi fitur standar yang perlu dihapus. `efn_data_ask` tetap (Tanya Data ≠ dashboard); logika
cakupan PT-nya sebaiknya **diekstrak** nanti ke helper bersama di `efn_core` (`_efn_company_scope(user, allowed_codes)`)
agar text2sql dan insight tidak menyimpang — opsional, bukan blok G42.

### E. Pertanyaan klien
- **Q-INS1**: jabatan mana yang mendapat "Insight: pengguna" dan "semua brand/Holding" (default: manajemen PT +
  planner = pengguna; direksi/analis Holding = semua brand)? Menentukan data `efn_setup_role`.
- **Q-INS2**: cakupan = semua PT di `company_ids` user (kontrak) atau hanya PT yang sedang aktif di pemilih company
  Odoo? Rekomendasi: semua `company_ids` (sederhana, sesuai kontrak); filter brand dilakukan di insight-web.
- **Q-INS3** (DPO): retensi log pembukaan Insight (`ir.logging`) — usul 400 hari.

### F. Belum terverifikasi (G42)
Redirect login `auth='user'` di 19.0 (perilaku lama), deep link `/odoo/action-<xmlid>` untuk act_url, filter PT arsip
pada `user.company_ids` di 19.0, format token `cross_connect_*` OCA. Tidak ada kode yang ditulis; tidak ada test yang
dijalankan.

## Gelombang 43 — 2026-11-18 (fit-gap migrasi ESB Core → Odoo CE 19; dokumen saja)

Dokumen lengkap: `docs/fit-gap/G43_MIGRASI_ESB_ODOO.md` (folder baru; docs/08 tetap untuk fit-gap fitur). Sumber data =
datamart ClickHouse G41, bukan API ESB langsung. Legenda [V]/[R]/[B] sama dengan G42.

### Temuan utama
- Datamart G41 **cukup untuk histori** tetapi **belum cukup untuk master & saldo awal**: tanpa komponen BOM (hanya
  daftar BOM mentah di `raw_doc`), tanpa harga menu & tautan menu → resep, tanpa HPP, UoM produk sering kosong, tanpa
  customer B2B, tanpa stok opname (stok harian default mati, 0 baris), tanpa AR/AP/TB [R]. Endpoint pengganti
  ditemukan di spec ESB: `/product/bom/{bomID}` (bomDetails qty/uom/convertionQty/lastHpp/yieldPercent),
  `/menu/browse-for-product` (price, bomName), `/customer` (memuat address/picName/picPhone → whitelist),
  `/location*`, `/inventory/stock-opname*`, `/purchase/purchase-invoices`, `/payable-settlement`, `/finance/disbursement`,
  `/accounting/coa` [V path]; faktur AR B2B, TB/GL, komposisi paket **[B]**.
- Fakta cabang dari efn-lead dimasukkan sebagai pola (tanpa nama): PB 41 / WTZ 9 / Bacha 13 / IMD 9 / CUP 7; CK PB 4&38,
  WTZ 5&6, IMD 2, CUP 4&6; Bacha #6 Retail → BCR, #10 B2B Consignment → Q-ESB10; CK bersama WTZ/CUP → Q-ESB11;
  Q-ESB2 terjawab (WP = WTZ).
- CE 19 [V]: `stock.warehouse.code` maks 5 karakter unik per company (perlu tabel pemetaan cabang);
  `stock.quant._apply_inventory(date)` + `accounting_date` (stock_account) untuk stok awal bertanggal cutover;
  `res.company.account_opening_move_id/_update_opening_move` untuk neraca pembukaan; `product.category` tanpa
  `company_id`; `mrp.bom.line` tanpa field yield; `pos.order` menghabiskan sequence config dan menolak sesi tertutup.
- `efn_demand_forecast` v1 membaca `stock_move` done keluar gudang 56 hari [R] → tanpa histori legacy, usulan
  min/max kosong ±8 minggu setelah cutover.

### Rekomendasi
1. **Histori: (c) ClickHouse sebagai arsip + (a) ramping** — satu model `efn.legacy.flow.daily` (hari × company ×
   gudang × produk stok, kolom aliran = `v_esb_flow_daily`, default 400 hari) + hook outflow forecast untuk tanggal <
   cutover. Model menu bulanan hanya bila Q-ESB20. **(b) ditolak** (valuasi, pajak, penomoran ganda).
2. External ID `efn_mig_esb.<brand>_<company>_<entity>_<key>` (company ditambahkan karena produk kembar BCF/BCR) +
   normalisasi/hash; `map_esb_odoo` = salinan, ditulis setelah commit Odoo; alur export (stack data, user CH `efn_mig`)
   → `odoo shell` → writeback, tanpa jalur jaringan Odoo ↔ ClickHouse.
3. Menu takeaway `" T"` digabung ke menu dasar (preset POS + fiscal position); BATCH bukan UoM (BoM `product_qty` =
   rasio EA); paket → combo/kit setelah konfirmasi Ops; resep menu → BoM phantom, resep produksi → BoM normal (ADR-018).
4. Stok awal = `stock.quant` inventory mode dari opname cutover; neraca pembukaan + AR/AP **per dokumen terbuka** sebagai
   baris jurnal pembukaan (bukan faktur ulang), lawan akun "Saldo Awal – Kliring" untuk mencegah nilai persediaan ganda.
5. Tidak ada modul custom yang perlu dihapus; template migrasi lama perlu kode PT baru.

### Pertanyaan klien baru
Q-ESB10..Q-ESB23 (dokumen §12): Bacha #10, CK bersama WTZ/CUP, komposisi paket, cabang non-toko, produksi di toko,
harga per cabang & takeaway, metode biaya & akun kliring, BOM bruto/neto, P&L per outlet, sumber member & consent,
histori di Odoo vs Insight, TB & AR via API, dokumen berjalan saat cutover, urutan cutover per brand.

### Belum terverifikasi
Lihat dokumen §13. Tidak ada kode yang ditulis; tidak ada test yang dijalankan.
## Gelombang 0/G45 — 2026-11-18 (fit-gap Supermarket: DC + 5 outlet, lot/expiry, markdown, assortment, replenishment)

Dokumen utama: `docs/fit-gap/G45_SUPERMARKET.md` (worktree g44, branch `feat/wave-44-supermarket-foundation`).
Tidak ada kode yang ditulis dan modul `efn_setup_supermarket` **belum** dibuat (lingkup tugas = fit-gap). Verifikasi
dilakukan lewat source 19.0 (WebFetch), tidak ada instance yang dijalankan.

### Temuan kunci
1. **Lot di POS**: lot dari barcode hanya lewat nomenklatur GS1 (AI 10). Syaratnya:
   - `pos.config.fallback_nomenclature_id` = EFN Retail untuk EAN-13 biasa;
   - POS tidak punya FEFO otomatis (hanya 1 lot / `fifo` / `lifo`) dan tidak memblokir lot kedaluwarsa;
   - risiko EAN berawalan `13` gagal parse tanpa fallback (Error biasa, bukan `GS1BarcodeError`).
2. **Harga per lot**: pricelist dan `loyalty.rule` tanpa field lot, sehingga ini gap. Opsi yang dipilih:
   `efn.lot.markdown` + aset POS (offline lewat data sesi; FEFO otomatis melewati lot markdown; markdown hanya dari
   pindaian stiker GS1/pilihan eksplisit).
3. **Route DC**: CE murni `resupply_wh_ids` (transit internal company, in-transit terlihat). `efn_ck_production` tidak
   dipakai (syarat CK + depends mrp). DSD = rute Buy per orderpoint outlet.
4. **Usulan PO**: orderpoint DC manual + `qty_to_order_manual` + supplierinfo → RFQ draft = usulan buyer. `qty_multiple`
   tidak ada di 19.0 (diganti `replenishment_uom_id`).

### Rekomendasi untuk efn-odoo-engineer
- **Tambah**:
  - `efn_assortment` (dibangun **pertama**, karena `efn_replenishment` bergantung padanya; minta lead menggeser ke
    awal G44);
  - perluasan `efn_demand_forecast` (`efn.forecast.calendar`, season `payday`/`holiday`);
  - `efn_replenishment`;
  - `efn_expiry_monitor` (backend lalu POS);
  - `efn_setup_supermarket` tahap A (CE-only) lebih awal untuk seed G48, tahap B setelah modul gap;
  - `efn_campaign` (G46).

  Rincian depends/model/record rule: §5 dokumen.
- **Sederhanakan**: jangan membuat objek usulan PO sendiri (pakai RFQ draft CE); jangan memperluas `efn_ck_production`
  untuk DC.
- **Wajib**: orderpoint yang dikelola `efn_replenishment` dipaksa `trigger=manual` (anti-dobel dengan scheduler CE).
- **Kontrak untuk architect**:
  - kode `efn_brand_code` baru (Selection tetap di `efn_core` + docs/04 §12.1);
  - event `promo.campaign.requested` lewat outbox + klaim BFF (Odoo belum pernah publish RabbitMQ langsung);
  - `res.users.efn_outlet_warehouse_ids` sebagai sumber cakupan outlet untuk revisi ADR-041.

### Pertanyaan klien
Q-SM1..Q-SM13 di §7 dokumen. Prioritas: Q-SM3 (timbangan/pemindai GS1), Q-SM4 (wewenang markdown), Q-SM5 (pajak),
Q-SM2 (outlet).

### Belum terverifikasi
Daftar §8 dokumen. Yang paling kritis: uji katalog barcode dengan nomenklatur GS1, perilaku server POS untuk lot yang
tidak ditemukan, kupon personal di kiosk/online, dan perilaku lot pada order kiosk.

## G44 — 2026-11-18 (`efn_setup_supermarket` tahap A, data-only)

Worktree g44, branch `feat/wave-44-supermarket-forecast`. Modul: `services/odoo/addons/efn_setup_supermarket`
(19.0.1.0.0, LGPL-3). Belum di-commit. Tidak ada instance Odoo yang dijalankan.

### Yang dibangun
- **Data** (noupdate):
  - company `company_smd` "PT Supermarket Demo (PLACEHOLDER)", `efn_brand_code=SMD`, root, IDR;
  - NPWP fiktif 16 nol, alamat "Jl. Contoh Fiktif";
  - CoA `l10n_id` (PPN `tax_ST4`), label pajak, `round_globally`; admin ditambahkan;
  - nomenklatur company GS1 + `ir.default` per company `pos.config.fallback_nomenclature_id` = EFN Retail;
  - grup lot / multi-lokasi / multi-step;
  - DC `SMDDC` (`two_steps`/`pick_ship`);
  - 16 kategori dengan FEFO di setiap kategori.
- **Demo** (noupdate):
  - outlet `SMD01`..`SMD05` di 5 provinsi, `resupply_wh_ids` = DC;
  - `pos_type_id` outlet `use_existing_lots=True` / `use_create_lots=False`;
  - `account_price_include = tax_included`.
- **Test** `tests/test_setup_supermarket.py` (tag `efn`, post_install): company/kode/business type, PPN, nomenklatur +
  fallback, DC, grup, FEFO per kategori + `_get_removal_strategy` = `fefo`. Test demo (skip bila tanpa demo): rute
  resupply lewat transit, kota berbeda, flag lot POS, harga include.

### Keputusan/penyimpangan dari brief
1. **Tracking lot/expiry default per kategori tidak dipasang.** CE tidak punya field itu di kategori [V].
   `ir.default` per company untuk `tracking`/`is_storable` ditolak karena ikut mengenai produk service/hadiah POS
   (produk diskon reward, tip), sehingga produk non-stok bisa memunculkan popup lot. Penggantinya: seed G48 mengisi
   per produk; default per kategori tetap gap `efn_expiry_monitor` (S-05).
2. **FEFO diisi di setiap kategori, termasuk induk.** `stock.quant._get_removal_strategy` tidak menelusuri induk
   kategori [V].
3. **Ralat fit-gap S-03.** Rute resupply tidak masuk `route_ids` outlet; ia terbaca lewat `resupply_route_ids` [V].
   Dokumen fit-gap sudah dikoreksi.
4. **DC dibuat eksplisit.** `res.company.create` (stock 19.0) tidak membuat gudang di luar mode test [V]. Di mode test,
   stock otomatis membuat 1 gudang tambahan, dan test tidak mengasumsikan jumlah gudang.
5. **Nomenklatur GS1 di `data/`** (sesuai §28.1). Risikonya prefiks EAN `13/15/17`. Mitigasinya checklist README +
   noupdate, sehingga admin bisa kembali ke EFN Retail.

### Untuk efn-odoo-engineer / lead
- `efn_core`: tambah `("SMD", ...)` ke `EFN_BRAND_CODES` **dan** `"SMD": "retail"` ke `EFN_BRAND_BUSINESS_TYPE`.
  Tanpa keduanya, install modul ini gagal dan test `efn_business_type` merah.
- CI: tambahkan `efn_setup_supermarket` ke `EFN_TEST_MODULES` (`.github/workflows/ci.yml`) **setelah** SMD masuk
  `efn_core`. Belum saya ubah, untuk menghindari konflik dengan kerja paralel.
- Perhatikan modul yang mengiterasi semua company berkode, mis. `efn_loyalty_accounting`
  (`search([("efn_brand_code","!=",False)])`). Company ke-8 tanpa akun/jurnal Poin EFN bisa memicu galat runtime/test
  bila modul itu dipasang bersama. Perlu dicek saat CI.
- Tahap B (G45): depends `efn_assortment`/`efn_replenishment`/`efn_expiry_monitor` + sub-lokasi zona
  (`cyclic_inventory_frequency`), ambang, capability, jadwal contoh.

### Pertanyaan klien (tetap)
Q-SM1 (kode/nama legal/NPWP/PKP), Q-SM2 (outlet & DC), Q-SM3 (timbangan/pemindai GS1), Q-SM5 (pajak; R-L14).

### Belum terverifikasi
- Seluruh install/test belum dijalankan (tidak ada Odoo lokal di sesi ini).
- NPWP `0000000000000000` lolos `check_vat_id`: dibaca dari source, belum diuji.
- Comprehension `ref` di `<function>` demo (pola sama dengan `efn_setup_company`).
- Perilaku `ir.default` fallback saat config dibuat dari UI multi-company.
- Nama field di test sudah dicek: `stock.rule.location_src_id/location_dest_id` [V], `stock.route.rule_ids` [R],
  karena dipakai `efn_ck_production`. Bentuk rantai rule resupply (apakah lokasi transit muncul sebagai src/dest)
  belum diuji runtime.
- Apakah `current_test` aktif saat install `--test-enable`, sehingga ada gudang auto tambahan.

## G45 — 2026-11-19 (`efn_setup_supermarket` tahap B, data-only)

Worktree g44, branch `feat/wave-45-supermarket-expiry`. Modul `services/odoo/addons/efn_setup_supermarket` naik ke
**19.0.2.0.0**. Belum di-commit. Tidak ada instance Odoo yang dijalankan.

### Yang dibangun
- **Depends baru**: `efn_assortment`, `efn_replenishment`, `efn_expiry_monitor`.
- **`post_init_hook` tahap A dihapus.** `efn_is_dc = True` sekarang diisi langsung di record DC
  (`data/stock_config_data.xml`).
- **Data** `data/product_category_expiry_data.xml` (noupdate): 16 kategori diisi `efn_near_expiry_days`,
  `efn_markdown_days`, `efn_min_receipt_days`. Semua nilai placeholder (Q-SM28/Q-SM9). Pola yang dipakai:
  `markdown <= near` dan `min_receipt >= near`. Root 30/14/30 menjadi fallback.
- **Demo**:
  - `efn_assortment_demo.xml`: matriks capability dan kebijakan. Alkohol hanya di SMD01/SMD04. SMD05 tanpa freezer.
    SMD03 `closed` dengan 8 baris allow. SMD02 punya deny Impor Premium.
  - `stock_location_demo.xml`: 19 zona dengan `cyclic_inventory_frequency` (Fresh 7, Chiller 14, Freezer 30, Dry 30),
    49 putaway rule per kategori, dan Stock DC 30 hari.
  - `efn_replenishment_demo.xml`: 44 jadwal kirim, satu per outlet × kategori yang lolos assortment. Fresh/Chilled
    harian dengan cut-off 21:00. Frozen Sel+Jum, ambient Sen+Rab+Jum, cut-off 17:00. Lead 1 hari; SMD05 lead 2 hari
    dan zona waktu `Asia/Makassar`.
  - `res_users_demo.xml`: 5 kepala toko (`efn_outlet_warehouse_ids` = outlet sendiri), buyer DC (+ Purchase User),
    markdown manager, dan supervisor ops (override expiry + Assortment Manager). Semua tanpa password.
  - `ir_config_parameter_demo.xml`: `efn_replenishment.enabled=true` (demo saja).
- **Migrasi** `migrations/19.0.2.0.0/post-migrate.py`. Data/demo noupdate tidak menulis record lama dan tidak
  menjalankan `<function>` saat upgrade, karena `tools/convert.py` 19.0 melewatinya [V]. Migrasi ini menerapkan ulang
  file tahap B lewat `convert_file(..., mode="init", noupdate=True)` [V signature] dengan penjaga idempoten.
- **Test** (tag `efn`, post_install):
  - ambang 16 kategori;
  - `_efn_min_remaining_days` membaca ambang (L-151);
  - flag DC;
  - sakelar (`efn_expiry_monitor.enabled` selalu false);
  - matriks capability;
  - 8 skenario `_efn_assortment_allowed` (ok/denied/not_listed/missing_capability);
  - zona + frekuensi + `next_inventory_date`;
  - putaway per kategori (termasuk rule induk Fresh);
  - jadwal per outlet (kategori saling lepas, kadens, tz, lead);
  - scope dan SoD user;
  - record rule: kepala toko SMD01 hanya melihat usulan SMD01, buyer melihat semua.

### Keputusan/penyimpangan dari brief
1. **`efn_expiry_monitor.enabled` tetap false, juga di demo.** Syarat §28.10 adalah ambang diisi category manager,
   sedangkan nilai di modul ini masih placeholder. Hanya `efn_replenishment.enabled` yang dinyalakan di demo.
2. **Satu jadwal per kategori, bukan satu jadwal "dry".** Alasannya:
   - `efn.delivery.schedule.product_group` adalah Many2one tunggal dengan `child_of`;
   - jadwal tanpa kategori yang dipasang bersama jadwal berkategori mengusulkan produk yang sama dua kali.
3. **Frekuensi cycle count per kategori = zona + putaway rule.** CE 19 tidak punya frekuensi per kategori di
   `stock.location` [V]. Putaway rule dibuat eksplisit per kategori, tidak memakai satu rule di root, agar tidak
   bergantung pada tie-break urutan.
4. **Kapasitas rak (S-16)**: `stock.storage.category.capacity` CE hanya untuk putaway [V]. Tidak ada data kapasitas;
   cap usulan = `efn.assortment.line.shelf_capacity_qty` per produk (seed G48).
5. **Capability "halal"** dipetakan ke kode kontrak yang ada, `non_halal_allowed`. Tidak ada kode `halal`.
6. **Syarat capability produk tidak diisi** (tidak ada produk). Rekomendasi per kategori untuk seed G48 ada di README.
7. Ditambah persona **Supervisor Ops**, agar override sisa umur dan assortment bisa didemokan tanpa melanggar SoD
   (bukan kepala toko penerima).

### Untuk efn-odoo-engineer
- **`efn_replenishment`: cegah jadwal tumpang-tindih.** Tambah constraint per `(warehouse_id, active)`: tidak boleh
  ada dua jadwal yang `product_group`-nya sama, saling induk/anak, atau kosong bersama berkategori. Pertimbangkan juga
  `product_group_ids` Many2many untuk mengurangi jumlah jadwal (44 record untuk 5 outlet).
- **`efn_expiry_monitor`**: modul ini bergantung pada:
  - field Integer `product.category.efn_near_expiry_days` / `efn_markdown_days` / `efn_min_receipt_days`;
  - grup `group_markdown_manager` dan `group_expiry_override`;
  - parameter `efn_expiry_monitor.enabled` dengan default `false` (dibuat modul itu).

  Bila ada constraint antar-field, nilai di sini lolos untuk `markdown <= near`; nilai sama (1/1/1) harus diizinkan.
  Jelaskan apakah ambang kategori daun dibaca dengan fallback ke induk. Data di sini mengisi induk juga.
- **Record rule markdown/alert**: bila dibatasi `efn_outlet_warehouse_ids` untuk semua grup, user Markdown Manager
  demo (tanpa outlet) tidak melihat apa pun. Mohon rule "semua outlet PT" untuk grup manager.
- **`efn_assortment/__init__.py` + README**: komentar "pasangannya post_init_hook efn_setup_supermarket" sudah usang.
  Hook efn_assortment tetap berguna untuk urutan install lama.

### Untuk efn-lead / devsecops
- CI `EFN_TEST_MODULES` (`.github/workflows/ci.yml` baris 41): tambahkan `efn_expiry_monitor` **sebelum**
  `efn_setup_supermarket`. Tanpa itu install gagal.
- `docs/04` §28.1: baris "`efn_setup_supermarket` tahap B" bisa diubah ke "Dibangun G45 (belum diuji di container)".
  Tidak saya ubah agar tidak bentrok dengan kerja paralel.

### Pertanyaan klien
- Q-SM9 dan Q-SM28: ambang per kategori.
- Q-SM10: frekuensi per zona dan opname tahunan.
- Q-SM11: jadwal/cut-off, termasuk kelayakan pasok fresh dari DC Bekasi ke Bali.
- Q-SM13 dan Q-SM21: outlet alkohol/non-halal; apakah alkohol juga syarat `non_halal_allowed`.
- Q-SM29 dan Q-SM4: pemetaan persona.

### Belum terverifikasi
- Install, upgrade (migrasi), dan semua test belum dijalankan.
- `efn_expiry_monitor` belum ada di worktree saat ditulis; nama field/grup mengikuti kontrak.
- `obj(ref(...)).lot_stock_id.id` di `<field model="stock.warehouse">`: konteks `obj` diverifikasi di `convert.py`
  19.0 [V], belum diuji. Comprehension multi-baris di `<function>` (putaway, jadwal) juga belum diuji.
- `_get_putaway_strategy(product)` mengembalikan zona: alur dibaca dari source [V], belum diuji.
- `convert_file` dari migrasi untuk file demo.
- Pemuatan demo saat mode update; migrasi ditulis aman untuk kedua kemungkinan.

## G47 — 2026-11-21 (fit-gap EFN Insight supermarket per persona, `efn_insight_sm`)

Dokumen utama: `docs/fit-gap/G47_INSIGHT_SM.md`. Worktree g47, branch `feat/wave-47-insight-supermarket`.
Dokumen saja: tidak ada kode, tidak ada modul `efn_setup_*` baru, dan tidak ada instance yang dijalankan. Legenda
[V]/[R]/[B] sama dengan G42.

### Temuan kunci
1. **Privilege Odoo 19 = satu pilihan [V].** Widget `res_user_group_ids` merender setiap `res.groups.privilege`
   sebagai field selection.
   - Grup yang tidak saling `implied` di privilege yang sama tidak bisa dipegang bersamaan.
   - Menyimpan perubahan hak user memakai `set(...)`, sehingga grup kedua **dihapus diam-diam**.
   - Untuk G47: **satu privilege per persona** (6 privilege di kategori `efn_insight.module_category_efn_insight`).
     Tanpa itu, vektor kontrak A (exec + store) tidak bisa dipertahankan.
2. **Grup & field kategori** dibuat di modul jembatan `efn_insight_sm` (setuju dengan L-187). Field kategori adalah
   gap nyata: `product.category` tanpa field user/active/company [V], dan `responsible_id` per produk tidak cocok.
3. **Audit `efn_insight_categ_ids`.** `res.users` adalah model kontrol `efn_audit` dengan field bawaan tetap, dan
   `efn.audit.rule` unik per model.
   - Rekomendasi: tambahkan `efn_outlet_warehouse_ids` + `efn_insight_categ_ids` ke `CONTROL_SPECS["res.users"]`.
   - Ini sekaligus menutup celah G44: `efn_outlet_warehouse_ids` belum teraudit [R].
4. **Model `efn.insight.sm.kpi` dikonfirmasi.** Alternatif `ir.config_parameter`, `res.company`, maupun record bertipe
   per PT ditolak (alasan di dokumen §4.1).
5. **Deep link [V].** Pola `/odoo/action-<xmlid>/<id>` per model sudah ditetapkan. `purchase.order` lewat
   `purchase.purchase_rfq`, karena `purchase_form_action` ber-domain `state='purchase'`. Sesi habis → login → kembali
   ke tautan.
6. **ETL**:
   - `qty_received` PO tersimpan [V].
   - `sale.order.line.coupon_id` tersimpan, tetapi `is_reward_line` **non-stored** [V].
   - 19.0 tidak menggabungkan move tanpa `reference_ids` ke picking yang ada, dan orderpoint tidak mengisinya [V
     source], sehingga `picking_shared` ≈ 0.
   - Rumus `qty_received` kontrak bisa dobel pada penerimaan outlet 2 langkah.
   - `efn_waste_value` hanya ada bila `efn_ck_production` terpasang. Fallback `stock.move.value` (19.0) +
     `stock_location.warehouse_id`.

### Rekomendasi untuk efn-odoo-engineer
- **Tambah**:
  - `efn_insight_sm` 19.0.1.0.0 (struktur §7.2 dokumen);
  - `efn_insight` 19.0.2.0.0 (builder `eit2`, hook privat `_efn_insight_sm_scope`, kill switch SM di controller).
- **Ubah kecil**:
  - `efn_role`: 5 xmlid sensitif;
  - `efn_audit`: 2 field cakupan `res.users` + test;
  - test runtime `efn_replenishment` yang mengunci jenis picking di `proposal.picking_id` (ship, bukan pick).
- **Perbaiki (di luar G47, rendah biaya)**: privilege berisi grup independen di `efn_replenishment` (store/buyer/admin),
  `efn_expiry_monitor` (markdown manager/override), dan `efn_audit` (auditor_personal/manager). Pisahkan privilege,
  atau rantai `implied_ids` bila memang hierarkis.
- **Jangan**:
  - persona meng-implies grup tindakan;
  - mengisi parameter `efn_role.sensitive_group_xmlids` dari data;
  - membuat `efn.audit.rule` `res.users` di `efn_insight_sm` (mengunci slot unik).

### Untuk efn-lead / architect (perubahan kontrak C-1..C-9, dokumen §9)
- `is_default` view KPI;
- privilege per persona;
- `qty_received` hanya move yang melintasi batas outlet + `qty_shipped` via lokasi transit;
- reward online `reward_id IS NOT NULL` + SO `state='sale'`;
- `cats` tanpa "aktif";
- fallback scrap;
- `from_orderpoint` via `orderpoint_id` ⋈ `efn_replenishment_managed`;
- pola URL + `rel="noopener noreferrer"`;
- pemindahan butir ke [V] di §28.13.15.

### Untuk efn-odoo-functional (berikutnya)
`efn_setup_supermarket` 19.0.3.0.0 (demo persona + 2 user demo + kategori contoh) setelah `efn_insight_sm` ada.
Template peran `efn_setup_role` setelah Q-SM29.

### Pertanyaan klien
- Q-G47-1: pemegang `kpi_admin` + SoD.
- Q-G47-2: penerimaan outlet 1 atau 2 langkah.
- Q-SM29 dan Q-SM40 tetap.

### Belum terverifikasi
Dokumen §12. Yang terpenting:
- runtime rantai move (jenis picking, push Input → Stock);
- konversi UoM;
- `stock.move.value` scrap SMD;
- pembacaan SQL `standard_price` jsonb;
- pindah company otomatis pada deep link;
- lisensi referensi OCA.

### Lanjutan G47 — 21 Nov 2026: `efn_setup_supermarket` 19.0.3.0.0

Keputusan pemilik proyek: Q-G47-2 = outlet menerima barang dua langkah. Detail di README modul, bagian "G47".

**Yang diubah:**
- `demo/stock_warehouse_demo.xml`: 5 outlet `reception_steps = two_steps`. DC tetap `two_steps`/`pick_ship`.
- `demo/stock_location_demo.xml`: catatan bahwa putaway tetap di Stock (komentar saja).
- Demo baru `demo/res_users_insight_demo.xml`:
  - persona store untuk 5 kepala toko, dc untuk buyer, category + kategori (Fresh, Dairy & Chilled, Frozen) untuk
    markdown manager;
  - user baru Direksi (exec) dan Marketing (marketing);
  - kpi_admin tidak diberikan.
- `depends` + `efn_insight_sm`.
- Migrasi `migrations/19.0.3.0.0/post-migrate.py` (khusus DB demo).

**Test baru:**
- konfigurasi dua langkah dan leg resupply;
- rantai runtime pick → ship → receipt (Input) → storage (push, putaway ke Zona Dry), dengan predikat C-3 dan picking
  ship pertama;
- persona per user, kategori, cakupan store;
- satu privilege per persona (C-2).

**Dampak ke modul lain** (dibaca dari kode, tanpa perubahan):
- `efn_assortment`: transit → Input dinilai, Input → Stock tidak.
- `efn_replenishment`: `on_hand`/`in_transit` per gudang tidak menghitung dua kali.
- `efn_expiry_monitor`: dicek sekali di picking receipt.
- Seed g48: quant di zona Stock, aman.
- C-3 menjadi wajib.

**Belum dijalankan:** install (butuh `efn_insight_sm`), migrasi, dan semua test.

## 22 Nov 2026 — Insight F&B persona & scope cabang ESB

Worktree `efn-platform-nav`, branch `feat/insight-nav-dual-menu`. Analisis/desain saja: tidak ada kode addon, tidak ada
modul `efn_setup_*` baru. Keputusan pemilik proyek 22 Nov (final): halaman persona F&B (ESB) `/exec`, `/store`,
`/marketing`; (1) grup persona yang sama untuk F&B dan SMD, dipindah dari `efn_insight_sm` ke `efn_insight`;
(2) kepala toko F&B dibatasi ke cabang ESB yang dipegangnya (klaim token + predikat cabang di row policy ClickHouse).
Legenda: [V] = diverifikasi di source (repo ini atau odoo/odoo 19.0), [R] = rekomendasi, [B] = belum terverifikasi.

### Fakta yang diperiksa
- Cakupan ESB: `efn_insight/controllers/main.py:89-107` (`_insight_scope`). `all_brands` = 6 kode; lainnya = PT
  ber-kode ESB di `res_company_users_rel`, `roles=["user"]`. **Tidak ada pembatasan cabang**: siapa pun dengan
  `group_insight_user` + PT PB melihat semua cabang PB [V]. `merge_scope` di `main.py:110-119` [V].
- Grup persona: `efn_insight_sm/security/efn_insight_sm_security.xml:10-89` (6 privilege + 6 grup; semua
  `implied_ids` → `efn_insight.group_insight_user`) [V]. Peta persona → xmlid di
  `efn_insight_sm/models/res_users.py:11-17`. Hook (`:40-84`) mengembalikan kosong tanpa PT SM aktif (`:52-53`). store
  dibuang bila dipegang bersama persona PT selain exec (`:65-66`, SEC-G47-01) [V].
- Token: `insight_token.py:51-54` (`SM_CODES`, `PERSONAS` 5, `ORG_PERSONAS` 4), `:265`
  `bool(wids) == bool(personas) == bool(codes ∩ SM_CODES)` [V]. Artinya persona apa pun **tanpa** kode SM saat ini
  ditolak validator. Persona F&B butuh revisi kontrak §28.13.4.
- Referensi lain ke `efn_insight_sm.group_insight_*` (53 kemunculan, 12 file) [V]:
  - `efn_role/models/role_policy.py:40-44` (xmlid sensitif);
  - `efn_role/tests/test_g47.py`;
  - `efn_insight_sm/tests/common.py`;
  - `efn_setup_supermarket/demo/res_users_insight_demo.xml` + test;
  - docs/04, G47 fit-gap, README.
- Cabang ESB **tidak ada sebagai record Odoo** [V]:
  - `efn_dwh.dim_esb_branch` (`12-g41-esb.sql:80-94`) berkunci `(brand, branch_id)`. `branch_id` hanya unik per akun
    ESB (`:157`), mis. Bacha melayani BCF + BCR.
  - Di Odoo, `esb_branch_id` hanya ada sebagai `Integer` histori di `efn.legacy.flow.daily` (`efn_legacy_history/models/efn_legacy_flow_daily.py:50`)
    dan `efn.legacy.sales.daily` (`efn_legacy_sales_daily.py:39`).
  - G43 memetakan cabang toko → `stock.warehouse` + `pos.config` (xmlid `efn_mig_esb.<brand>_<company>_branch_*`,
    entitas `branch_wh/branch_loc/branch_pos` di `scripts/migration/efn_mig/xmlid.py:18`). Salinannya di
    `map_esb_odoo` (`14-g43-migration.sql:197-211`). Pemetaan ini **hanya ada untuk brand yang sudah dimigrasi**.
  - Cabang Warehouse/Storage dipetakan ke `stock.location`, bukan ke gudang (G43 fit-gap §2 baris 76).
  - Eksekusi impor per brand di DB mana pun [B].
- CE 19 [V]:
  - `sale_stock/models/res_users.py`: `property_warehouse_id` (M2o `stock.warehouse`, `company_dependent`,
    `check_company`) termasuk `SELF_WRITEABLE_FIELDS`. Field ini adalah gudang default yang bisa diubah user sendiri,
    jadi **tidak sah sebagai batas akses**.
  - `stock/models/res_users.py` dan `point_of_sale/models/res_users.py` tidak mendefinisikan field user→gudang/POS.
- `efn_audit` `CONTROL_SPECS["res.users"]` (`audit_policy.py:98-110`) melewati field yang modulnya belum terpasang [V].
  Field baru cukup ditambahkan namanya.

### 1. Fit-gap "cabang ESB yang dipegang user"

| Opsi | Penilaian |
|---|---|
| Standar CE: `company_ids` | Granularitas PT saja. Tidak cukup |
| Standar CE: `property_warehouse_id` | Bisa ditulis user sendiri (self-writeable) dan hanya satu gudang. Ditolak |
| M2M ke `stock.warehouse` / `pos.config` ber-xmlid `efn_mig_esb.*` | Hanya brand yang sudah dimigrasi G43. Cabang storage → lokasi; gudang bisa tidak 1:1 dengan cabang. Gagal untuk brand yang masih ESB. Ditolak |
| M2M ke `res.partner` | Tidak ada partner per cabang. Ditolak |
| Field Char/int list di `res.users` | Tanpa integritas, nama, company rule, atau validasi. `branch_id` bentrok antar-brand. Ditolak |
| **Model kecil `efn.insight.esb.branch` + M2M di `res.users`** | Tidak bergantung pada status migrasi; multi-company; bisa diaudit. **Direkomendasikan** [R] |

Spesifikasi untuk engineer (modul **`efn_insight`**: inti F&B, tanpa dependency SM; `depends` tetap `efn_core`) [R]:
- **Model `efn.insight.esb.branch`**, field:
  - `company_id` (M2o `res.company`, wajib; domain `efn_brand_code ∈ ESB_CODES`);
  - `esb_brand` (Char/Selection akun ESB: pb, wtz, bacha, imd, cup);
  - `esb_branch_id` (Integer > 0, ≤ UInt32);
  - `name`, `branch_code`, `is_store` (Boolean), `active`.
- **Constraint** `UNIQUE(esb_brand, esb_branch_id)`. `company_id` = `dim_esb_branch.company_code` (sumber tunggal
  pemetaan PT, G43 §2).
- **Klaim** dibentuk dari `company_id.efn_brand_code` + `esb_branch_id`. Pasangan `(company_code, branch_id)` unik,
  karena PT adalah fungsi dari cabang.
- **Field `res.users.efn_insight_esb_branch_ids`** (M2M; tabel relasi eksplisit, mis. `efn_res_users_insight_esb_branch_rel`):
  - domain `company_id in company_ids`;
  - **jangan** dimasukkan ke `SELF_WRITEABLE_FIELDS`;
  - halaman form user hanya untuk `base.group_erp_manager` (pola `efn_insight_categ_ids`).
- **Keamanan:**
  - ACL model: baca + tulis `base.group_erp_manager`, tanpa akses untuk `group_insight_user`. Scope dihitung `sudo`
    hanya untuk id milik user.
  - Record rule `[('company_id', 'in', company_ids)]`.
- **Audit:**
  - tambahkan `efn_insight_esb_branch_ids` ke `CONTROL_SPECS["res.users"]`;
  - model cabang ikut dilacak: perubahan `company_id`/`esb_branch_id` = perubahan hak.
- **Pemeliharaan:**
  - menu Settings → Users & Companies → "Cabang ESB (Insight)";
  - diisi lewat **impor CSV standar Odoo** dari ekspor `v_esb_branch_list` (langkah runbook `esb-extract`). Volume
    puluhan baris.
  - Odoo **tidak** membaca ClickHouse, dan esb-extract **tidak** menulis ke Odoo: tanpa kredensial baru.
  - Cabang yang salah/tidak ada di CH → row policy tidak mengembalikan baris (fail closed).
- **Pasca-cutover:** sumber data toko pindah ke POS Odoo (warehouse). Kaitan opsional `warehouse_id` ditunda
  (YAGNI). Catatan: `efn_outlet_warehouse_ids` ada di `efn_assortment` (modul G44 supermarket), jadi F&B **tidak
  boleh** memakainya. Saat dibutuhkan, field netral perlu dibuat (keputusan architect).

### 2. Relokasi grup persona
**Dipindah kelima grup persona beserta privilege-nya** [R]:
- Konstanta `PERSONAS` sudah ada di inti (`insight_token.py:52`), jadi peta persona → grup cukup satu, di
  `efn_insight` (konstanta `PERSONA_GROUPS`, diimpor `efn_insight_sm`).
- `kpi_admin` + model KPI tetap di `efn_insight_sm`.
- **F&B memakai exec, store, marketing.** dc dan category tetap khusus SMD: diabaikan oleh scope F&B, dengan
  deskripsi privilege "(supermarket)".

Rencana migrasi (xmlid lama dipertahankan sebagai record yang sama; id grup dan keanggotaan user tidak berubah):
1. `efn_insight` 19.0.3.0.0 `migrations/19.0.3.0.0/pre-migrate.py`: `UPDATE ir_model_data SET module='efn_insight'
   WHERE module='efn_insight_sm' AND model IN ('res.groups','res.groups.privilege') AND name IN (5 grup + 5
   privilege)`. Lalu XML grup/privilege dipindah ke `efn_insight/security/` dengan nama xmlid yang **sama**
   (`group_insight_exec`, …, `res_groups_privilege_insight_sm_*`; ganti label saja, mis. "Insight: Direksi").
2. **SQL yang sama (idempoten)** dipasang juga di `efn_insight_sm` 19.0.2.0.0 pre-migrate. Alasannya, bila operator
   menjalankan `-u efn_insight_sm` saja, `_process_end` akan menghapus record yang tidak lagi dideklarasikan modul
   itu, beserta keanggotaan user [B: perilaku runtime, uji wajib].
3. Ganti semua referensi menjadi `efn_insight.group_insight_*`: `efn_role` SENSITIVE (`role_policy.py:40-43`; store
   tetap tidak sensitif), test `efn_role`/`efn_insight_sm`, demo + test `efn_setup_supermarket`, docs/04 §28.13.2.
4. Test migrasi: user demo SMD tetap memegang persona yang sama (id grup sama) setelah upgrade. DB F&B tanpa
   `efn_insight_sm` mendapat grup baru dari install biasa.
- Referensi pola: OCA `openupgradelib` `rename_xmlids` (konsep saja, bukan dependency; lisensi [B]). Ditolak:
  "grup baru + implied_ids ke grup lama" (dua grup per persona, widget privilege Odoo 19 rawan menghapus salah satu).

Konsumsi:
- Hook SM tidak berubah perilakunya. Ia hanya mengimpor `PERSONA_GROUPS` dari inti dan tetap memakai filter PT SM
  (`res_users.py:50-53`).
- Inti menambah scope F&B (bukan hook):
  - persona ∩ {exec, marketing, store} untuk PT ESB di `company_ids`;
  - store → `brs` = cabang dari `efn_insight_esb_branch_ids` yang PT-nya aktif di `company_ids`.

### Untuk efn-architect / lead (revisi kontrak §26/§28.13 sebelum kode)
1. **Klaim baru** `brs`: list string `"<CODE>:<branch_id>"` terurut, maks ±50. Aturan `:265` dipecah per domain:
   wids ⇔ persona ∧ kode SM; brs ⇔ store F&B ∧ kode ESB.
2. **Least privilege:**
   - user store F&B **tanpa** exec/marketing/all_brands harus kehilangan cakupan ESB penuh dari `company_ids`
     (sekarang `roles=["user"]` membuka semua cabang). Predikat cabang di semua view `efn_insight.v_esb_*`;
   - view tanpa `branch_id` → tolak untuk scope store-only;
   - view mutasi `origin_branch_id`/`dest_branch_id` (`19-insight-review.sql`) → aturan eksplisit.
3. **Kombinasi persona:** store + exec → exec menutup (seperti `STORE_COVERING_PERSONAS`). store + marketing → analog
   SEC-G47-01, perlu keputusan.

### Pertanyaan klien
- **Q-INS-F1:** grup persona berlaku untuk semua PT di `company_ids`. Contohnya, exec di SMD sekaligus store di PB
  **tidak bisa** dinyatakan. Diterima? Default: ya. Bila tidak, pakai akun terpisah.
- **Q-INS-F2:** daftar kepala toko F&B → cabang (siapa pengelola impor CSV)? Default: admin TI per PT.
- **Q-INS-F3:** apakah kepala toko F&B boleh melihat HPP/margin cabangnya? Default: tidak (sama dengan SMD).

### Belum terverifikasi
- Perilaku `_process_end` saat pindah modul xmlid (uji upgrade);
- status impor G43 per brand;
- lisensi `openupgradelib`;
- tidak ada referensi Cybrosys yang relevan (tidak dicari lebih jauh).

## 23 Nov 2026 — G54 / G55 / G61 (kesiapan POS, menu Finance/Accounting, kategori produk)

Worktree `efn-platform-odoo`, branch `feat/odoo-completion`. Dokumen saja:
`docs/fit-gap/G54_G55_G61_ODOO_SETUP.md`. Diverifikasi di source CE 19 lokal (subset) + GitHub `odoo/odoo@19.0` (base).
Tidak ada referensi OCA/Cybrosys yang diperlukan.

Rekomendasi untuk efn-odoo-engineer:
- **G54 (tambah)** di `efn_setup_pos`:
  - wizard `efn.pos.setup.wizard` dengan mode check/apply, per company, idempoten, apply butuh
    `account.group_account_manager`;
  - tunai per config: jurnal `<brand>C<nn>` (kode ≤ 5), akun kas otomatis 1111xxxx, loss/profit dari company;
  - link EDC + QRIS manual (data baru, `payment_method_type=none`);
  - Poin EFN hanya untuk config redeem;
  - PB1 default di menu tanpa pajak;
  - data EDC/Poin IMD/CUP + preset IMD/CUP.
- **G55 (tambah)** modul `efn_setup_menu` (depends `account`, `mrp`; **tidak** ke `efn_account_reports`):
  - `account.menu_finance` diberi label "Finance";
  - root baru "Accounting" (grup readonly + manager) menampung entries/review/reporting/configuration;
  - label diterapkan untuk semua bahasa terpasang lewat satu method kecil `ir.ui.menu._efn_apply_menu_labels`
    (dipanggil `<function>` noupdate=0). `update_field_translations` menolak bahasa yang belum aktif.
  - Upgrade `account`/`mrp` ikut memicu upgrade modul ini (`button_upgrade` rekursif).
- **G61 (ubah)**:
  - satu CSV pemetaan `scripts/migration/efn_mig/category_role_map.csv`, dipakai efn_mig (importer memiliki
    `categ_id`/flag, jadi impor ulang akan mengembalikan struktur lama bila efn_mig tidak diubah) **dan** skrip
    `g61_recategorize.py` (dry-run default);
  - pohon bersama tanpa prefiks merek; SMD tidak disentuh;
  - mengubah `type`/`is_storable` aman saat 0 move.
- **Hapus/sederhanakan:** tidak ada. Kategori ESB lama yang kosong dihapus oleh skrip.

Pertanyaan klien: Q-G54-1..3, Q-G55-1..2, Q-G61-1..2, Q-ESB16 (tabel di akhir dokumen fit-gap).
Belum terverifikasi: daftar di akhir dokumen fit-gap (terjemahan id CE, menu modul non-subset di efn-prod,
`_run_average_batch` tanpa move, `stock_landed_costs`).

## 23 Nov 2026 — G59 / G60 (port accounting `odoo-platform`: PPh, deferred, recurring, voucher, MDR, outlet)

Worktree `efn-platform-odoo`, branch `feat/odoo-completion`. Dokumen saja: `docs/fit-gap/G59_G60_ACCOUNTING_PORT.md`.
ADR-049 (port), ADR-027, ADR-031. Diverifikasi di subset CE 19 lokal + GitHub `odoo/odoo@19.0` (`l10n_id` pajak/CoA,
`l10n_account_withholding_tax`). Tidak overlap dengan G57/G58 (asumsi koordinasi di §0 dokumen).

Rekomendasi untuk efn-odoo-engineer:
- **Sederhanakan** `custom_tax_id` → `efn_tax_withholding`: PPh = pajak negatif CE + fiscal position. Hanya
  `account.tax.efn_pph_kind/efn_bupot_object_code`, nomor bupot di baris pajak, dan list "Daftar Pemotongan PPh".
  Drop engine aturan, DPP Nilai Lain (dobel dengan Coretax CE 11/12), NPWP/NIK, Faktur Pengganti.
- **Port** `custom_account_deferred` → `efn_account_deferred`. Rename field ke `efn_*`. Wajib menyalin
  `analytic_distribution` ke entri deferral/pengakuan.
- **Hapus** `custom_accounting_recurring`: CE `auto_post` monthly/quarterly/yearly sudah menutupnya. Cukup tambah menu
  "Entri Berulang" data-only di `efn_setup_menu`.
- **Tambah** `efn_account_localization`, berisi:
  - voucher/receipt (port), dengan 4-eyes `account.payment` di atas ambang per PT;
  - `efn.mdr.rate` per metode bayar: estimasi MDR saat tutup sesi via override `_create_bank_payment_moves`, lalu true-up
    di reconcile model G58. Tanpa BIN;
  - plan analitik Outlet per gudang yang dicap ke baris P&L jurnal sesi POS.
- **Gap terpisah:** `efn_account_reports` tanpa filter analitik. Usulan: filter P&L dari `account.analytic.line`.

Pertanyaan klien: Q-G59-1..5, Q-G60-1..9 (tabel di dokumen). Belum terverifikasi: daftar di akhir dokumen.

## 23 Nov 2026 — G57 / G58 (port accounting `odoo-platform`: aset, kas kecil, rekonsiliasi, impor mutasi, batch)

Dokumen saja: `docs/fit-gap/G57_G58_ACCOUNTING_PORT.md`. ADR-049, ADR-031. Diverifikasi di subset CE 19 lokal + GitHub
19.0 (`l10n_id` CoA, `requirements.txt`). Diselaraskan dengan G59/G60: MDR true-up = `account.reconcile.model` yang
diterapkan wizard G58; persetujuan payment di G60.

Rekomendasi untuk efn-odoo-engineer (tambah 5 modul):
- `efn_account_asset`:
  - port `custom_accounting_asset`;
  - **baru**: tagihan vendor kategori G61 `Aset Tetap / …` membuat draf aset pool, dipicu kategori (akun `12210030`
    dipakai bersama);
  - seed 6 kelompok ke akun `l10n_id`, LVA tetap dibebankan;
  - perbaiki nilai buku laporan register.
- `efn_petty_cash`:
  - buang `hr` (pemegang = partner/user);
  - mesin persetujuan generik diganti empat mata;
  - **baru**: fund imprest outlet;
  - buang hook yang memberi grup ke semua user internal.
- `efn_account_reconcile`:
  - port; SQL view ringkasan wajib per company (sumber menjumlah lintas PT);
  - ide generik Levi's: batas tanggal, isi otomatis setoran, tanpa auto-match tunai, write-off dari reconcile model.
- `efn_bank_import`:
  - CSV generik + BCA korporat;
  - **buang** H2H dan bypass lock date (fail-closed);
  - dedup per company + fingerprint baris.
- `efn_account_batch_payment`:
  - CSV aman;
  - ekspor fail-closed bila keyring `efn_pii` terkunci;
  - file tidak disimpan permanen;
  - empat mata validasi ≠ ekspor;
  - format bank diblokir sampai diverifikasi.

Hapus/sederhanakan: parser/render publik → privat; deteksi duplikat pembayaran pakai `_fetch_duplicate_reference` CE;
rantai konfigurasi `res.company` petty cash dibuang.

Pertanyaan klien: Q-G57-1..6, Q-PC1..5, Q-G58-1..5 (§9). Belum terverifikasi: §10.

## 23 Nov 2026 — Kanal online SMD (pickup + pre-order), `efn_setup_supermarket_online`

Worktree `efn-platform-smweb`, branch `feat/supermarket-web`. Keputusan user 23 Nov: SMD punya kanal online sendiri
(ambil di toko + slot pre-order), tanpa dine-in/QR/reservasi, independen dari brand lain. Fit-gap: docs/08 §14.

### Hasil
- **Semua standar/efn yang ada, tanpa kode baru:** `efn_online_order` (kanal + outlet), `efn_online_slot` (generik,
  tidak khusus F&B, mendukung ritel) [V repo], `resource.calendar` CE, `pos.category` CE.
- Modul baru `services/odoo/addons/efn_setup_supermarket_online` 19.0.1.0.0 (data-only). Depends: `point_of_sale`,
  `sale_stock`, `resource`, `efn_online_order`, `efn_online_slot`, `efn_setup_supermarket`. **Tidak** depends
  `efn_setup_online`. Modul terpisah dipilih agar `efn_setup_supermarket` tidak bergantung pada modul online.
  - data: 13 `pos.category` (nama persis dari lead; `noupdate="0"` karena nama = kontrak situs), partner generik dan
    tim Super-App SMD.
  - demo: `channel_smd`, `user_online_smd`, `journal_titipan_smd` (TTPO), `pricelist_online_smd`,
    `cash_rounding_smd_idr_1`, kalender WIB/WITA, outlet `outlet_smd01..05` (kode `SMD01..SMD05`, gudang toko, prep 30
    menit, slot aktif).
  - 8 test `TransactionCase` (tag `efn`); test demo di-skip tanpa `--with-demo`. Termasuk katalog end-to-end lewat
    user teknis (kategori "Sayur", label PPN, 5 outlet, `fulfilment.scheduled`).
- Seed `scripts/dev/seed_demo_supermarket.py` tahap 15 (setelah tahap 2, semua mode, dilewati bila modul tidak ada):
  - mengisi `pos_categ_ids` sesuai kind;
  - menautkan produk ke kanal SMD dan mengisi `efn_online_description` bila kosong;
  - **kecuali alkohol** (belum ada verifikasi usia online; izin jual hanya outlet ber-capability). Alkohol yang sudah
    dipublikasikan manual tidak dicabut.
- `pos.category` tanpa `company_id` [V source 19.0]. POS memuat semua kategori kecuali `limit_categories` aktif [V].
  Nama baru tidak bentrok dengan kategori demo `efn_setup_pos` [V repo].

### Rekomendasi untuk efn-odoo-engineer / devsecops
1. **[Engineer] Pindahkan kebijakan W-11** (`group_online_channel.api_key_duration` 35 + `base.group_user` 0) dari
   data `efn_setup_online` ke `efn_online_order`. Sekarang kanal yang tidak memasang `efn_setup_online` (SMD) memakai
   batas 90 hari. Mitigasi saat ini: skrip rotasi membuat key 30 hari.
2. **[DevSecOps]** Tambahkan `efn_setup_supermarket_online` ke `EFN_TEST_MODULES` (`.github/workflows/ci.yml`).
3. **[BFF]** `ONLINE_CHANNELS` + secret `odoo_api_key_online_smd` untuk mengaktifkan kanal (bukan bagian modul ini).
4. Tidak ada yang perlu dihapus/disederhanakan: modul ini tidak menduplikasi fitur standar.

### Pertanyaan klien
Q-SMO1 (batas nominal/qty), Q-SMO2 (jam ambil), Q-SMO3 (prep/kapasitas/jeda/horizon slot), Q-SMO4 (metode bayar),
Q-SMO5 (label non-halal online), Q-SMO6 (alkohol online), Q-SM43 (konfirmasi kode `SMD01..05`). Rincian dan default
di README modul.

### Belum terverifikasi
- Install dan test runtime: tidak dijalankan (tanpa shell).
- `safe_eval` comprehension + `Command` di `attendance_ids` (pola sama sudah dipakai `efn_setup_supermarket`).
- Apakah POS 19 menampilkan kategori tanpa produk di POS brand lain.
- Kategori dari skrip brand-catalog di DB nyata (nama sama hanya menjadi duplikat label).
- Runbook `docs/runbooks/demo-supermarket-seed.md` belum menyebut tahap 15.

## 23 Nov 2026 — Fit-gap table management POS F&B (`pos_restaurant`), PR #155 C-11

Worktree `efn-platform-postable`, branch `fix/pos-table-management`. Pemicu: layar meja tidak muncul di POS PB karena
`pos_config_plan` (`efn_legacy_history/esb_import/mapping.py:245`) hanya mengisi name/company/picking_type/
payment_method_ids/active. Pertanyaan pemilik proyek: kenapa tidak memakai fitur meja bawaan Odoo?

### Jawaban singkat
Yang dipakai **sudah** fitur meja bawaan CE 19. C-11 tidak menambah model, field, atau layar. Ia membuat record
standar `restaurant.floor`/`restaurant.table` lalu menyalakan `module_pos_restaurant`. Satu-satunya bagian custom
adalah pembuat 10 meja placeholder (grid). Bagian itu bukan gap CE: CE sudah membuat lantai default, dan denah nyata
memang harus digambar admin di editor POS (Q-20).

### Fit-gap (V = terverifikasi source odoo/odoo 19.0 hari ini; B = belum terverifikasi)
| Kebutuhan | Standar CE 19 | Status |
|---|---|---|
| Sakelar mode restoran | `pos.config.module_pos_restaurant` "Is a Bar/Restaurant" (`point_of_sale/models/pos_config.py` ±163), di Settings sebagai `pos_module_pos_restaurant` related (`point_of_sale/models/res_config_settings.py` ±53) | V |
| Efek saat dinyalakan | `pos_restaurant/models/pos_config.py` `write` ±41–51 → `_setup_default_floor` ±53–67: bila POS belum punya lantai, buat lantai bernama `company_id.name` + 1 meja (no 1, 1 kursi, 130×130). `create` ±22–39: untuk config restoran juga set `iface_printbill=True` dan mematikan gambar produk/kategori, lalu `_setup_default_floor`. `write` **tidak** mengisi `iface_printbill` | V |
| Efek saat dimatikan | `write` mengirim `floor_ids = [(5,)]` (lantai lepas dari POS, record tetap) dan mematikan `set_tip_after_payment` | V |
| Kunci sesi | `module_pos_restaurant` ada di `_get_forbidden_change_fields` (`point_of_sale` ±754), `floor_ids` ditambah `pos_restaurant` (±17) → tidak bisa diubah saat sesi terbuka. `restaurant.floor.write` menolak ubah `pos_config_ids`/`active` bila sesi terbuka | V |
| `default_screen` | Selection `tables`/`register`, **default `tables`** (`pos_restaurant/models/pos_config.py` ±15) | V |
| Settings | `pos_restaurant/views/res_config_settings_views.xml`: *Floors & Tables Map* (`pos_floor_ids`, readonly saat sesi aktif, tombol *Floors*), *Early Receipt Printing*, *Allow Bill Splitting*, *Add tip after payment*, *Default Screen*; semua tersembunyi untuk kiosk / bila mode restoran mati | V |
| Backend denah | Menu `menu_restaurant_floor_all` di *Configuration* (`point_of_sale.menu_point_config_product`, seq 10, grup `group_pos_user`), action `action_restaurant_floor_form` "Floor Plans"; form lantai berisi daftar meja (nomor, kursi, bentuk, ukuran, warna); posisi/bentuk di form meja hanya mode developer (`base.group_no_one`) | V |
| Editor denah di POS | Navbar *Edit Plan* (`pos_restaurant/static/src/app/components/navbar/navbar.xml`) tampil di FloorScreen bila POS punya lantai; `showEditPlanButton` = true. Dengan `pos_hr`: `module_pos_restaurant && (!module_pos_hr \|\| employeeIsAdmin)` (`pos_hr_restaurant/.../navbar.js`, auto_install) | V |
| Fungsi editor | `floor_screen.js`: `addFloor`, `createTable`, `duplicateTable/Floor`, `renameTable/Floor`, `changeSeatsNum`, `changeShape`, `setTableColor`, `setFloorColor`, `deleteTable/Floor`, `uploadImage` (gambar latar), drag & resize (grid 10 px). Simpan lewat `pos.data.create/write` langsung ke `restaurant.floor/table` | V |
| Hak simpan denah | `pos_restaurant/security/ir.model.access.csv`: floor & table = baca untuk `group_pos_user`, CRUD untuk `group_pos_manager`; method model tanpa `sudo` | V |
| Gabung/pisah meja | Seret meja ke meja lain → `mergeTableOrders` + `set_parent_id`; seret keluar → `unMergeTable` (`floor_screen.js`); siklus dicegah di `restaurant.table.set_parent_id` | V |
| Pindah meja, split bill, open bill, jumlah tamu, course | Sudah diverifikasi 2026-10-07 (README `efn_setup_pos` "SOP restoran"); tidak diulang hari ini | V (07 Okt) |
| Status meja | Hitungan perubahan belum terkirim per meja/lantai (`getChangeCount`, `getFloorChangeCount`); warna meja = atribut desain (`color`), bukan status | V |
| Self-order per meja | `pos_self_order`: QR per meja hanya bila `self_ordering_mode='mobile'` + mode restoran + `service_mode='table'` (`_get_qr_code_data`); `identifier` per meja. Mode `mobile` **dikunci** SEC-75/ADR-032 → tidak relevan untuk pilot | V |
| Gabung meja oleh user terminal POS User | `set_parent_id`/`write parent_id` memakai hak user; ACL POS User baca saja | **B** — bisa jadi AccessError; uji PoC |
| Bulk enable untuk 27 POS impor | Tidak ada aksi massal standar; Settings per POS. Multi-edit list `pos.config` | **B** (tidak dicek) |

### Penilaian C-11
- Custom yang **perlu**: hanya mekanisme massal untuk POS impor (27+ POS, diulang di tiap DB baru efn-dev/stg/prod).
  Itu sejenis C-01..C-10 (wizard yang mengisi field standar), bukan logika fitur.
- Custom yang **tidak perlu**: membuat lantai `Dine-in <POS>` dan 10 meja placeholder sebelum menyalakan sakelar,
  `table_count`, dan menulis `default_screen` (sudah default `tables`). Jumlah dan tata letak meja adalah keputusan
  outlet (Q-20). Angka 10 adalah tebakan, dan kasir bisa memakai nomor meja yang tidak ada di outlet.
- Migrasi ulang aman: `pos_config_plan` tidak menyentuh `module_pos_restaurant` maupun lantai. Hanya `name` yang
  dimiliki importer, field lain `create_only`. Jadi impor ulang ke DB yang sama tidak menimpa mode restoran atau denah. Di DB baru, wizard
  memang dijalankan ulang (metode bayar dsb.), jadi sakelar massal di wizard yang sama cukup.

### Rekomendasi: (b) dengan sakelar massal tipis
Untuk efn-lead / efn-odoo-engineer (PR #155):
1. `_efn_fix_tables`: hapus pembuatan lantai/meja. Cukup `config.write({"module_pos_restaurant": True})` untuk POS
   terpilih yang mode restorannya mati. Opsional: ikut set `iface_printbill = True` agar sama dengan perilaku `create` CE.
   Jangan menulis `default_screen`. Pesan `fixed`: "Mode restoran aktif (lantai default CE). Atur denah lewat Edit Plan."
2. Hapus field `table_count`, konstanta `DEFAULT_TABLE_COUNT`/`MAX_TABLE_COUNT`/`TABLES_PER_ROW`, validasi ±129, dan
   field di view. Ganti label `opt_tables` jadi "Nyalakan mode restoran (Is a Bar/Restaurant)".
3. Status `ok` = `module_pos_restaurant` aktif (CE menjamin lantai). W-05 = company F&B dan mode restoran mati.
   Opsional: tambahkan info (bukan warning) bila POS hanya punya 1 meja, artinya denah default CE belum diatur.
4. Sesuaikan `tests/test_g54_pos_setup_wizard.py::test_tables_option_enables_floor_plan`: setelah apply ada tepat 1
   lantai bernama company dengan 1 meja (perilaku CE). Apply ulang tidak menambah lantai.
5. Tidak perlu modul data-only baru: `pos.config` hasil impor tidak punya xmlid, dan lantai per outlet adalah data
   operasional, bukan konfigurasi.
6. Alternatif tanpa kode (bila lead ingin nol Python): hapus C-11, pertahankan W-05 yang menunjuk ke langkah Settings.
   Biayanya 27 klik Settings per DB. Saya tidak merekomendasikan ini karena DB diulang di beberapa env.

### Data backfill efn-prod (27 lantai × 10 meja PB)
**Biarkan.** Itu record standar `restaurant.floor/table`, bisa diedit penuh lewat *Edit Plan*, dan tidak berbeda
fungsinya dari lantai default CE. Mengganti ke 1 meja hanya menambah kerja. Syarat: sebelum go-live outlet, admin
menyesuaikan denah ke kondisi nyata (Q-20). Hapus meja yang tidak ada di outlet saat sesi tertutup dan tanpa order
draft. Jangan mematikan `module_pos_restaurant` untuk "reset", karena tautan lantai akan dilepas.

### Langkah UI standar admin outlet
Ada di README `efn_setup_pos` bagian "Denah meja — langkah UI standar". Ringkasnya: Settings → *Is a Bar/Restaurant*
→ *Early Receipt Printing* / *Bill Splitting* / *Default Screen*. Lalu login POS sebagai user **POS Administrator**
(dengan `pos_hr`, juga karyawan manager) → layar meja → *Edit Plan* → gambar lantai/meja. Alternatif backend:
*Configuration → Floor Plans*.

### Pertanyaan untuk pemilik proyek
1. **Q-20 denah nyata per outlet PB:** jumlah lantai/area (indoor/outdoor/smoking), nomor dan kursi per meja. Default:
   admin outlet menggambar sendiri di *Edit Plan* saat persiapan go-live. Placeholder 10 meja hanya sementara.
2. Dari 27 POS café PB, mana yang benar-benar dine-in, dan mana yang takeaway (`default_screen = register`)? Default:
   semua `tables`, kecuali outlet yang dikonfirmasi takeaway.
3. Bila satu outlet punya lebih dari satu kasir/POS, apakah semua kasir melayani lantai yang sama? Default: ya, lantai
   outlet ditautkan ke semua POS outlet itu (`floor_ids` many2many), tidak dibagi lintas outlet.
4. Siapa yang menggambar denah: manajer outlet (perlu user POS Administrator) atau tim pusat? Default: tim pusat
   (POS Administrator) bersama manajer outlet, karena user terminal kasir hanya POS User.
5. Apakah gabung meja dan split bill dipakai di PB? (Menentukan uji PoC hak POS User pada gabung meja.)

### Belum terverifikasi
- Gabung meja dan simpan denah dari terminal ber-user POS User, termasuk saat karyawan manager login via PIN `pos_hr`
  (ACL menunjukkan tulis hanya untuk POS Manager; perlu uji runtime).
- Posisi persis menu *Edit Plan* di UI (hanya diverifikasi dari template navbar).
- Multi-edit `pos.config` di list view sebagai alternatif massal.
- Tidak ada test/instalasi yang dijalankan dalam tugas ini (dokumen saja).

## 24 Nov 2026 — G65 fit-gap migrasi pembelian & stok PB (dokumen saja)

Worktree `efn-platform-esbmig`, branch `feat/esb-migration-purchase-stock`. Keluaran:
`docs/fit-gap/G65_MIGRASI_PEMBELIAN_STOK.md` (addendum G43 untuk PB, cutover uji 2026-12-01, stok awal saja).

- **Histori pembelian 24 bln:** gap → model arsip baru `efn.legacy.purchase.line` di `efn_legacy_history` (pola
  sales line; read-only, record rule company, ACL `purchase.group_purchase_user` baca). Bukan `purchase.order` (stok,
  jurnal, nomor ganda). Tambah depends `purchase`. Menu di bawah `purchase.menu_purchase_root`, karena Purchase ›
  Reporting hanya untuk manager [V]. `bulk_replace_slice` perlu varian tanpa gudang (irisan company × bulan).
- **Harga beli:** standar `product.supplierinfo` (modul `product`, field `product_uom_id`, `discount` dalam %) [V],
  dari PO terakhir 12 bulan per PT × supplier × produk.
- **HPP:** standar `standard_price` (company-dependent) [V], dari Σ amountBalance/Σ qtyBalance baris Beginning
  stock-movement per PT. Fallback lastHpp BOM, lalu harga PO terakhir. PB = AVCO + periodik (G61 placeholder).
- **Stok awal:** standar `stock.quant` mode inventaris [V]. Temuan: `accounting_date`/`force_period_date` hanya
  menentukan tanggal jurnal, bukan `stock.move.date` → pakai `action_apply_inventory(date=…)`. Periodik = tanpa jurnal
  saat apply. Kliring lewat `valuation_account_id` lokasi Inventory adjustment + `action_close_stock_valuation(at_date)`.
- Audit duplikasi: tidak ada; langkah `cost`/`supplierinfo`/`stock` importer memakai API CE standar.
- Pertanyaan klien baru Q-G65-1..7; daftar [B] untuk engineer di §6 dokumen.

## 24 Nov 2026 — G65b karantina stok awal (dokumen saja)

Keputusan user Q-ESB25/Q-G65-7: 5 gudang damage PB (cabang ESB 3, 13, 23, 25, 37) → lokasi karantina. Tambahan
§4.6 di `docs/fit-gap/G65_MIGRASI_PEMBELIAN_STOK.md`. Standar CE, tanpa modul/model baru.
- Lokasi `internal` "Karantina ESB", induk `warehouse.view_location_id` (saudara Stock). Reservasi `_gather` memakai
  `child_of` lokasi sumber (= `lot_stock_id`) [V] → karantina tidak di-reserve/putaway. xmlid
  `efn_mig_esb.<brand>_<company>_branch_quarantine_<branch_id>`, dibuat di langkah `branch`; `replenish_location=False`.
- Koreksi brief: `scrap_location`/`return_location` **tidak ada** di `stock.location` 19.0 [V] → jangan ditulis.
- Bernilai (internal ber-company) → ikut periodik + kliring §4.5. Catatan: `qty_available` per gudang ikut menghitung
  karantina (domain `view_location_id`) [V]; orderpoint & reservasi tidak.
- Ops: transfer internal (→ Stock) atau `stock.scrap` standar. Record rule: tidak perlu tambahan.
- Kontrak docs/04 §27.13.4 perlu diubah oleh pemilik kontrak: `quarantine` menjadi didukung.

## 25 Nov 2026 — G66b: duplikasi login ESB ke Odoo (JIT shadow user), fit-gap + rancangan saja

Konteks: `/produksi` (G66, ADR-051 Proposed, docs/04 §30) pindah ke login per pengguna ESB Core. Pemilik proyek
meminta setiap login ESB yang berhasil diduplikasi ke Odoo agar pengguna + perannya sudah ada saat cutover ESB→Odoo.
Tanpa kode di gelombang ini. Tanda: **[V]** = diverifikasi dari source `odoo/odoo@19.0` (WebFetch 25 Nov 2026) atau
kode repo; **[B]** = belum terverifikasi.

### 1. Fit-gap modul standar CE 19

| Modul / fitur | Menutup? | Alasan |
|---|---|---|
| `base` `res.users` tanpa password | **Ya (sebagian)** | `_check_credentials`: password kosong langsung `AccessDenied`; hash NULL di-`COALESCE` ke `''` sehingga verifikasi gagal [V]. Tapi user aktif tanpa password masih bisa diberi password oleh admin / reset → bukan penghalang tunggal. |
| `base` `active=False` (arsip) | **Ya — mekanisme utama** | `_login` memakai `search(_get_login_domain)` tanpa `active_test=False` (default ORM menyaring arsip) [V kode; perilaku ORM default]; `_check_uid_passwd` menolak `not user.active` [V]; validasi API key SQL `u.active` [V]; `auth_signup._action_reset_password` menolak user arsip [V]; `auth_oauth._check_credentials` mensyaratkan `self.env.user.active` [V]. Satu bit menutup password, API key, reset, OAuth. |
| `base` tipe user / `share` | Ya | `share` = compute stored dari `all_group_ids ∋ base.group_user` [V]. Default `group_ids` = `base.group_user` + `implied_ids` dari `base.default_user_group` [V] → provisioning WAJIB menulis `group_ids` eksplisit (Command.set) agar grup default yang dikonfigurasi admin tidak ikut (least privilege). |
| `base` unik login | Ya | `_login_key UNIQUE(login)` [V] → butuh format login ber-namespace. |
| `auth_ldap` | **Tidak** (referensi desain) | Satu-satunya JIT provisioning standar: `_get_or_create_user` membuat user saat bind LDAP sukses bila `create_user`, menyalin "template user", tidak menyimpan password [V]. Tidak cocok: butuh server LDAP, login terjadi DI Odoo (Odoo harus bisa diakses pengguna), ESB bukan LDAP. Ide yang diambil: template grup tetap, cari dulu lalu buat, password tidak pernah disimpan. |
| `auth_oauth` | **Tidak** (sekarang); kandidat pasca-migrasi | Login terjadi di Odoo lewat provider OAuth; `_auth_oauth_signin` membuat user via signup dengan `active: True` [V] — bertentangan dengan "tidak bisa login". ESB bukan provider OIDC [B]. Field `oauth_uid` jangan dipakai ulang sebagai id eksternal (semantik lain). |
| `auth_signup` | **Tidak** untuk provisioning; **Ya** untuk aktivasi | Signup publik/undangan membuat user aktif (template `base.template_portal_user_id`) [V]. `create()` mengirim undangan bila user punya email kecuali context `no_reset_password` [V] → shadow user tanpa email + context itu. Saat migrasi: "Send Password Reset Instructions" standar = cara set password baru (butuh email + SMTP). |
| `auth_totp` | Tidak relevan saat shadow; **wajib** saat aktivasi | Kebijakan 2FA internal (CLAUDE.md) berlaku setelah unarchive; catatan memori: efn-prod 2FA OFF sampai SMTP. |
| `portal` | **Tidak direkomendasikan** | Grup `efn_insight` tanpa `implied base.group_user` secara teknis bisa dipegang portal, tetapi: target migrasi = karyawan internal, `efn_role._check_group_ids` menolak grup `share` di peran, `_internal_active` (penerima notifikasi) menyaring `share`, dan konversi portal→internal saat cutover = langkah ekstra. |

**Gap:** tidak ada mekanisme CE untuk "buat/perbarui user dari sistem lain lewat panggilan service-to-service, idempoten,
dengan kunci eksternal, tanpa memberi hak admin ke pemanggil". → butuh kode `efn_*` kecil (lihat §4).

### 2. Rancangan yang direkomendasikan

- **Tipe:** user internal (`group_ids = [base.group_user]` saja), **`active=False` sejak create**, tanpa password,
  tanpa email/telepon, context `no_reset_password=True`. Tidak bisa login dengan cara apa pun (tabel §1).
- **Login:** `esb:<akun>:<username_lower>` (akun = `pb|wtz|bacha|cup|imd`, sama dengan `ESB_BRAND_SELECTION`). Titik dua
  bukan format email → tidak bentrok dengan login Odoo asli (email) dan tidak memicu alur email. Username ESB hanya unik
  per akun ESB (pola `efn.insight.esb.branch`) → akun wajib di kunci. Saat aktivasi login diganti ke format final.
- **Penanda asal:** model baru `efn.esb.identity` (bukan field di `res.users`): `user_id` (m2o, unik, ondelete restrict),
  `company_id`, `esb_account`, `esb_username`, `esb_role_id` (int), `esb_pp_roles` (char/selection-many ⊆
  `PP_ROLES`), `esb_branch_ids` (m2m `efn.insight.esb.branch`), `first_login_at`, `last_login_at`,
  `state` (`shadow|revoked|activated`). Unik `(esb_account, esb_username)`. Record rule multi-company. Alasan model
  terpisah: res.users tidak disentuh, ACL bisa sempit, mudah dihapus/diarsip setelah migrasi.
- **Company:** diturunkan dari cabang login → `efn.insight.esb.branch (esb_brand, esb_branch_id).company_id`
  (sudah ada, divalidasi `BRAND_COMPANY_CODES`). Bacha bisa → BCF + BCR. `company_id` = PT pertama, `company_ids` =
  semua PT cabang. Tanpa cabang yang cocok → tolak (`esb_provision_no_company`); `companyCode` teks hanya
  pengecekan silang, bukan kunci (format nama PT tidak stabil [B]).
- **Peran (rekomendasi default):** izin ESB disalin ke `esb_pp_roles` (cermin data), **TIDAK** menjadi `res.groups`
  selama fase shadow. Alasan: `efn_role` SEC-228 menetapkan `group_prodplan_*` sensitif = **penetapan manual, bukan
  otomatis** (`SENSITIVE_GROUP_XMLIDS`, hanya diblok untuk `sync_from_job`, tetapi prinsipnya sama); user arsip tidak
  memakai grup itu (insight-web memakai sesi ESB, bukan `/efn/insight/open`); dan bila prodplan disusupi, dampaknya
  hanya user arsip tanpa hak. Saat cutover, admin Access Rights menetapkan peran lewat Penetapan Peran efn_role
  berdasarkan cermin (laporan siap pakai). Jangan isi `efn_insight_esb_branch_ids` (persona store → T9 membuang PP).
- **Perubahan izin ESB:** tiap login mengirim izin terkini → cermin ditimpa (tambah & kurang). Bila kelak grup sudah
  diberikan (pasca-aktivasi atau opsi B di §5): **turun otomatis, naik manual** (pencabutan boleh otomatis, penambahan
  tidak).
- **User ESB dinonaktifkan:** Odoo tidak bisa tahu dari login gagal (401 tidak membedakan password salah vs nonaktif,
  dan memberi sinyal pada kegagalan = enumerasi). Maka: cron harian menandai `last_login_at` > 90 hari
  (`STALE_LOGIN_DAYS`) sebagai kandidat `revoked`; rekonsiliasi penuh lewat daftar user ESB (esb-extract, GET-only)
  bila API-nya ada [B]. `revoked` = cermin dikosongkan, user tetap arsip, **tidak dihapus** (jejak audit + peta migrasi).
- **Aktivasi saat migrasi (Superadmin saja):** ganti login, isi email kerja, unarchive (standar), tetapkan peran via
  efn_role (manual), kirim reset password (standar `auth_signup`, butuh SMTP), TOTP wajib. Tambahan kode cukup
  tombol/server action yang memindah `state → activated` dan memeriksa prasyarat; selebihnya UI CE standar.
- **Jangan pernah menautkan otomatis** ke user Odoo yang sudah ada (nama/email sama) → risiko pengambilalihan akun;
  penautan hanya manual oleh Superadmin.

### 3. Titik masuk provisioning

`efn_insight` saat ini hanya punya route `GET /efn/insight/open` (`auth="user"`, Odoo → insight-web, token eit3) —
arah terbalik, tidak dipakai. Pola yang sudah ada untuk service → Odoo: user teknis + API key + `POST /json/2/<model>/<metode>`
(kanal online, `docs/runbooks/odoo-online-api-key.md`: key scope global, rotasi 30 hari). Usulan paling sederhana:

- `POST /json/2/efn.esb.identity/efn_esb_provision` dari `services/prodplan` (bukan browser) setelah login ESB sukses,
  lewat TLS verify-full CA internal; **tidak memblokir login** (timeout pendek, gagal = log + diulang otomatis di login
  berikutnya karena idempoten). Antrian RabbitMQ tidak perlu untuk tahap ini.
- Payload tertutup (kunci tak dikenal → tolak, termasuk `password`/`token`): `esb_account`, `username`
  (`[A-Za-z0-9._@-]{1,64}`), `full_name` (≤128), `company_code`, `role_id`, `pp_roles` (⊆ `PP_ROLES`), `branch_ids`
  (≤200 int). Upsert by `(esb_account, username)`; respons tanpa PII (`{"identity_id", "created": bool}`).
- User teknis `efn_esb_provisioner` (satu per instalasi; per PT tidak perlu karena cabang menentukan PT): pola
  persis user teknis kanal online [V `efn_setup_online/demo/efn_online_demo.xml`]: `Command.set([base.group_user,
  group_esb_provisioner])`, satu company, tanpa API key di data (key lewat runbook, secret
  `odoo_api_key_esb_provisioner`), lewat `odoo-rpc-gateway` yang sudah ada. ACL hanya `efn.esb.identity` read;
  metode memakai `sudo()` terbatas untuk membuat/menulis `res.users` dengan nilai yang dikunci kode. **Bukan**
  `base.group_erp_manager`. Grup ditambahkan ke `efn_role.TECHNICAL_GROUP_XMLIDS` (tidak bisa jadi peran).
- Log: `esb_provision uid=<odoo id> created=<bool> roles=<n>` tanpa username/nama (PDP). `efn_audit` CONTROL_SPECS
  `res.users` tetap mencatat create.

### 4. Data-only atau kode?

Butuh kode (`efn_setup_*` tidak cukup: perlu model, metode RPC, validasi). Lingkup minimal untuk efn-odoo-engineer:
1. Modul baru **`efn_esb_identity` 19.0.1.0.0** (LGPL-3, depends `efn_insight`), README menyebut ADR-051 + referensi
   desain `auth_ldap._get_or_create_user` (CE) — tanpa OCA/Cybrosys.
   - Model `efn.esb.identity` (field §2), constraint unik, record rule multi-company, ACL: provisioner read,
     `base.group_erp_manager` read, `base.group_system` write.
   - `@api.model efn_esb_provision(payload)`: cek grup provisioner, validasi ketat, upsert user
     (`active=False`, `group_ids=[Command.set([group_user])]`, tanpa password/email, `no_reset_password`), tolak bila
     login sudah dipakai user tanpa identity.
   - Cron stale 90 hari; tombol aktivasi (Superadmin) yang hanya memindah state + cek prasyarat.
   - Data: grup `group_esb_provisioner`, user teknis (tanpa API key; key dibuat runbook), cron (`noupdate=1`).
2. **`efn_role` 19.0.1.2.4 → 19.0.1.2.5**: tambah `efn_esb_identity.group_esb_provisioner` ke `TECHNICAL_GROUP_XMLIDS`.
3. Test (`TransactionCase`, tag `efn`): create → user arsip, `share=False`, grup persis `base.group_user`, tanpa grup
   PP; panggilan kedua idempoten + cermin peran diperbarui/dikurangi; payload berisi `password` ditolak; caller tanpa
   grup → AccessError; login bentrok dengan user non-ESB → ditolak, user asli tak berubah; tanpa cabang cocok →
   ditolak; `authenticate` dengan password apa pun → AccessDenied; provisioner tidak bisa ditambahkan ke `efn.role`;
   record rule multi-company.
Di luar Odoo (bukan wewenang agent ini): pemanggil di `services/prodplan`, revisi docs/04 §30 + amandemen ADR-051
(atau ADR baru) **sebelum** implementasi, entri `docs/compliance/PDP_DATA_INVENTORY.md`, runbook API key.

### 5. Risiko & keputusan pemilik proyek

| ID | Hal | Rekomendasi default |
|---|---|---|
| Q-ESBU1 | Peran ESB jadi grup Odoo otomatis (opsi B) atau cermin data saja sampai cutover (opsi A)? | **A** — sesuai SEC-228, blast radius minimal |
| Q-ESBU2 | Kunci identitas: ESB tidak memberi userID stabil di respons login [B]; username diganti di ESB → duplikat | Kunci `(akun, username)`; minta userID bila ada |
| Q-ESBU3 | Cakupan: JIT hanya menangkap pengguna `/produksi`, bukan semua user ESB | JIT sekarang + impor batch daftar user ESB saat cutover G43 |
| Q-ESBU4 | Retensi shadow user yang tidak pernah diaktifkan (PDP) | Arsip permanen; hapus identity + anonimkan nama 6 bulan pasca-cutover (keputusan DPO) |
| Q-ESBU5 | Simpan daftar cabang ESB per user? | Ya (m2m ke cabang yang sudah ada, bukan PII) |
| Q-ESBU6 | Password saat aktivasi: reset email (butuh SMTP + email kerja) | Reset email + TOTP; SMTP prasyarat |

Risiko: (1) prodplan disusupi → bisa membuat user arsip tanpa hak (diterima bila opsi A; batasi laju di prodplan);
(2) user arsip dengan grup sensitif menjadi "bom waktu" saat unarchive massal (dicegah opsi A + aktivasi manual);
(3) review akses efn_role mungkin melewati user arsip [B — cek filter review]; (4) arsip user ikut mengarsip partner
[B]; (5) nama lengkap = data pribadi, nomor HP/email tidak boleh ikut payload.

## G70 — 4 Des 2026: PT Oriental Kopi (kode `OK`) di `efn_setup_company`

Kontrak: `docs/agent-reports/g70-contract.md` §B (K-G70-1). Fit-gap lengkap: `docs/08_ODOO_FIT_GAP.md` §15.

### 1. Fit-gap (ringkas)

Menambah PT F&B baru = **konfigurasi murni**, pola persis G43 (IMD/CUP): `res.company` root + CoA l10n_id
(`try_loading('id')`), PB1 default + SC + FP dine-in/non-dine-in per company, label PPN, `round_globally`, akses admin,
blok `noupdate=0` bersyarat + skrip migrasi untuk DB lama. **Tidak ada model/field/logika baru.** Satu-satunya kode di
luar modul ini = konstanta kode `OK` di lapisan yang sudah ada (daftar §4). PPN barang kemasan/merchandise (kategori
ESB `MERCHANDISE`/`PACKAGING`) memakai PPN template l10n_id `tax_ST4` (11 % efektif, label "PPN 11%") di produk —
**tanpa record pajak baru**; FP F&B hanya memetakan PB1 default sehingga PPN tetap dan tidak mendapat SC (sesuai
konfirmasi pemilik proyek: kemasan & tas = PPN tanpa SC). Referensi OCA/Cybrosys: tidak relevan.

### 2. Yang diterapkan (`efn_setup_company` 19.0.1.9.0 → 19.0.1.10.0)

- `company_ok` "PT Oriental Kopi (placeholder)", sequence 10, `efn_brand_code = 'OK'`, IDR, `base.id`,
  `vat_check_vies=False`; tanpa NPWP/alamat (Q-OK1). Admin `company_ids` + `company_ok`.
- `tax_group_pb1_ok`, `tax_pb1_10_ok` (= `account_sale_tax_id`), `tax_group_service_charge_ok`,
  `tax_service_charge_5_ok`, `tax_pb1_dine_in_ok`, `tax_pb1_non_dine_in_ok` (0 %), `fiscal_position_ok_dine_in`,
  `fiscal_position_ok_non_dine_in`, `account_price_include = tax_excluded`. Tarif PB1 10 % / SC 5 % = PLACEHOLDER.
- `company_ok` ditambahkan ke daftar label pajak & pembulatan.
- DB lama: `try_loading` bersyarat (`chart_template` kosong) + PB1 default bila pajak default masih `tax_ST4`
  (blok `noupdate=0`), lalu `migrations/19.0.1.10.0/post-migrate.py` (`apply_g70_company_defaults`, idempoten, hanya OK).

### 3. Ketergantungan keras

`efn_setup_company` 19.0.1.10.0 **gagal install/upgrade** (ValueError Selection) sampai `efn_core` menerima nilai `OK`.
Keduanya wajib masuk PR yang sama; CI `--test-tags efn` akan merah bila hanya modul ini yang masuk.

### 4. Daftar untuk efn-odoo-engineer (JANGAN diimplementasikan oleh functional; lokasi diverifikasi di worktree)

| # | File (baris) | Perubahan |
|---|---|---|
| E1 | `efn_core/models/res_company.py:7-23` `EFN_BRAND_CODES` (CUP di :18) | tambah `("OK", "OK - PT Oriental Kopi (F&B, PB1)")` setelah CUP (urutan Selection = urutan test) |
| E2 | `efn_core/models/res_company.py:26-37` `EFN_BRAND_BUSINESS_TYPE` (CUP di :34) | `"OK": "fnb"`; komentar :25 |
| E3 | `efn_core/__manifest__.py:8` | `19.0.1.10.0` → `19.0.1.11.0` (Selection baru; tanpa migrasi data) |
| E4 | `efn_core/tests/test_res_company.py:27-38`, `:56`, `:61-73` | `"OK": "fnb"` di expected; daftar Selection `[..., "CUP", "OK", "SMD", "FARM"]`; uji unik untuk `OK` |
| E5 | `efn_insight/lib/insight_token.py:46` `ESB_CODES` | + `"OK"` (komentar :45) |
| E6 | `efn_insight/lib/insight_token.py:62` `MAX_CODES_V2` | `7` → `12` (identik `insight-web/lib/claims.ts:106`, sudah 12 di worktree). Catatan: `ESB_CODES ∪ SM_CODES` = 8 kode sah, jadi batas 12 hanya bisa diuji lewat konstanta + vektor; architect memastikan ukuran cookie (`MAX_PAYLOAD_B64 = 3000`, :66) |
| E7 | `efn_insight/lib/insight_token.py:75` `ESB_BRANDS` | + `"ok"` (claims.ts:191 sudah) |
| E8 | `efn_insight/lib/insight_token.py:76-82` `BRAND_COMPANY_CODES` | + `"ok": frozenset({"OK"})` |
| E9 | `efn_insight/lib/insight_token.py:90` `_BRS_RE` | `(bacha|cup|imd|ok|pb|wtz):...` (claims.ts:194 sudah) |
| E10 | `efn_insight/models/efn_insight_esb_branch.py:15-21` `ESB_BRAND_SELECTION` | + `("ok", "Oriental Kopi (OK)")` di antara `imd` dan `pb`; domain :36 dan cek :69 otomatis ikut konstanta |
| E11 | `efn_insight/__manifest__.py:14` | bump `19.0.3.1.0` → `19.0.3.2.0` |
| E12 | `efn_insight/tests/test_insight_sso.py:373`, `:381`; `test_insight_token.py:156` | daftar `codes` all_brands → `["BCF","BCR","CUP","IMD","OK","PB","WTZ"]`; cek `vectors_g52.json` bila memuat daftar kode; tambah vektor eit3 `brs` `ok:<id>` dan v2 `codes` berisi `OK` |
| E13 | `efn_esb_identity/models/efn_esb_identity.py:34-35, :98, :189` | **tanpa perubahan kode** (impor `ESB_BRANDS`/`ESB_BRAND_SELECTION`); bump `__manifest__.py:6` `19.0.1.0.1` → `19.0.1.0.2` agar metadata Selection `esb_account` ikut diperbarui saat upgrade [B — perilaku refresh Selection lintas modul belum diuji]; README :29 + `ok`; test provisioning akun `ok` dengan cabang company OK (pola `tests/test_esb_identity.py:286`) |
| E14 | `efn_legacy_history/esb_import/importer.py:90-96` `BRAND_COMPANIES` | + `"ok": frozenset({"OK"})` |
| E15 | `efn_legacy_history/esb_import/importer.py:118` `saldo_blocked` | rekomendasi + `"OK"` (PT placeholder, belum ada keputusan cutover; pola Q-ESB5) — wajib sama dengan `MigSettings.saldo_blocked` di `scripts/migration` (test layers :63). Manifest `:7` `19.0.1.1.0` → `19.0.1.1.1` |
| E16 | `efn_legacy_history/tests/test_esb_import.py:528-543` | tambah `default_targets("ok") == {"OK"}` + histori/cutover OK ditolak (saldo_blocked) |
| E17 | `scripts/migration/tests/test_company_codes_layers.py:22-24, :58, :63` | `G43_CODES`/`EXPECTED`/`ESB_COMPANIES` + `OK`; hitungan 9/10 → 10/11; saldo_blocked + `OK`. Lapisan non-Odoo yang diperiksa test ini (esb-extract `config.py`, etl `entities.py`, api-gateway `loyalty.service.ts` & `metrics.service.ts`, insight-web `claims.ts`, PG CHECK via migrasi baru, `deploy-validate.sh`, CH `08-g20-entities.sql`) = efn-lead/efn-bff/efn-data-ai |

Catatan dampak: modul yang beriterasi atas semua company ber-kode (mis. akrual poin harian `efn_loyalty_accounting`
→ BFF) akan ikut memproses OK; BFF harus mengenal `OK` (`loyalty.service.ts` `COMPANY_CODES`) sebelum flag terkait
dinyalakan — sama seperti catatan G43.

### 5. Pertanyaan klien

- **Q-OK1** nama legal, NPWP, alamat PT Oriental Kopi; tarif PB1 per kota outlet dan tarif SC (placeholder 10 % / 5 %);
  konfirmasi tertulis konsultan pajak untuk PPN barang kemasan dalam PT yang memungut PB1 (status PKP sudah dinyatakan
  pemilik proyek, belum ada bukti tertulis di repo).
- **Q-OK2** Apakah Oriental Kopi akan dimigrasikan penuh ke Odoo (stok/saldo) atau hanya Insight dulu? Default: hanya
  Insight; `saldo_blocked` memuat `OK`.

### 6. Verifikasi

- **Tidak dijalankan apa pun**: sesi agent ini tidak punya akses shell/Docker (hanya alat baca/tulis file). XML
  well-formed dan `py_compile` **belum** dijalankan; diperiksa manual (entitas `&amp;` konsisten dengan blok IMD/CUP,
  tidak ada `--` di komentar, ref hanya ke xmlid yang didefinisikan sebelumnya di urutan `data` manifest).
- Perintah untuk efn-lead (container, setelah E1–E4 masuk):
  - `python -c "import xml.dom.minidom,glob;[xml.dom.minidom.parse(f) for f in glob.glob('services/odoo/addons/efn_setup_company/data/*.xml')]"`
  - `python -m py_compile services/odoo/addons/efn_setup_company/migrations/19.0.1.10.0/post-migrate.py services/odoo/addons/efn_setup_company/tests/test_g70_company.py`
  - `ruff check services/odoo/addons/efn_setup_company && ruff format --check services/odoo/addons/efn_setup_company`
  - Odoo: `odoo -d <db_baru> -i efn_setup_company --test-enable --test-tags efn --stop-after-init` (CI memakai tag `efn`);
    uji upgrade DB salinan 19.0.1.9.0 → `-u efn_setup_company` sekali sebelum staging.

## 23 Nov 2026 — G64 fit-gap WMS supermarket SMD (`docs/fit-gap/G64_SMD_WMS.md`)

Worktree `efn-platform-wms`, branch `feat/smd-wms`. Dokumen saja, tanpa kode. Dasar: keputusan pemilik proyek 23 Nov
2026 (DC SMDDC berzona + bin, wave per cut-off per zona, assortment dipakai ulang, aplikasi scan sendiri, tanpa
OCA/Enterprise).

### Temuan
- **CE menutup:** auto-locate ke bin (`closest_location` + storage category; urutan bin = `complete_name`), wave per
  zona (`auto_batch` + `wave_group_by_location`), staging lane per outlet lewat rule rute resupply per outlet (rule
  B/A route-specific [V], efek runtime [B]), dan cycle count quant.
- **Jebakan [V]:** `max_weight = 0` menolak semua produk berbobot. Wajib diisi.
- **Gap:**
  - W-06: rilis wave saat cut-off + tidak mencampur tanggal kirim (`efn_wms`);
  - W-07: `efn_pick_sequence` (`stock.location` tidak punya sequence);
  - W-09/W-10: aplikasi scan `efn_wms_scan` (`stock_barcode` = Enterprise);
  - W-12: assortment outlet → outlet satu langkah tidak dicek [R];
  - W-14: filter reservasi DC untuk sisa umur minimum belum dibangun [R].
- Online SMD (W-13): tanpa kode di fase 1, karena cek `free_qty` outlet sudah menahan produk terlarang.

### Rekomendasi untuk efn-odoo-engineer
1. Modul baru `efn_wms` (backend: field move cut-off, key wave, cron rilis, `efn_pick_sequence`, RPC scan, grup) dan
   `efn_wms_scan` (OWL, 5 layar).
2. `efn_setup_supermarket` 19.0.4.0.0:
   - pakai `<record>` ber-xmlid (dibuat otomatis saat upgrade);
   - migrasi hanya untuk konfigurasi pick type DC, rule resupply → lane, dan rule putaway outlet lama tanpa xmlid.
3. `efn_assortment` W-12, `efn_expiry_monitor` W-14, hook `efn_replenishment._efn_supply_moves_created`.
4. Seed G48: isi `product.weight`, taruh quant DC di bin (bukan Stock induk), rule per produk untuk impor dingin/beku.

### Pertanyaan klien
Q-SM48..Q-SM58 (layout DC, kebijakan bin, QC, rilis wave, metode pick, short pick, kandang, perangkat, bin outlet,
cycle count, screenshot Levi's). Detail dan default ada di fit-gap §11.

### Belum terverifikasi
Runtime semuanya; `location_dest_from_rule` pada rule B yang diubah; nama metode internal wave/validate batch;
warisan frekuensi hitung ke bin; daftar modul OCA 19.0.
