# scripts/migration — mesin migrasi ESB → Odoo (G43, sisi data)

Tujuan: memindahkan data induk + histori ESB (via ClickHouse `efn_dwh`, hasil `esb-extract`) ke Odoo CE 19 dengan
bundel terenkripsi yang bisa divalidasi, diulang tanpa duplikasi, dan direkonsiliasi. Acuan: **ADR-042 (Accepted
18 Nov 2026)** + amandemen §0b (G65), `docs/04` §27 (v19.1) + §27.13 (G65), fit-gap
`docs/fit-gap/G43_MIGRASI_ESB_ODOO.md` + `docs/fit-gap/G65_MIGRASI_PEMBELIAN_STOK.md`. Risiko: R-O02, R-O12, R-O13,
R-L01 (PDP), R-L12. **Dokumen ini = kontrak bersama export (efn-data-ai-engineer) ↔ importer `odoo_import_esb.py`
(efn-odoo-engineer).** Bila bertentangan dengan `docs/04` §27, §27 menang — laporkan ke efn-lead.

| Berkas | Isi |
|---|---|
| `esb_to_odoo.py` | CLI `export` / `writeback` / `reconcile` (container `esb-migrate`) |
| `validate_import.py` | validator `--source esb-bundle` (§27.7); mode `templates` (docs/08 §6.4) **belum dibangun** |
| `efn_mig/bundle.py`, `efn_mig/xmlid.py` | format bundel & xmlid — **stdlib + `cryptography` saja**, boleh di-import importer Odoo |
| `efn_mig/mapping.py`, `segments.py`, `export.py` | pemetaan baris ClickHouse → JSONL, rentang & segmen histori |
| `efn_mig/validate.py`, `reconcile.py`, `results.py` | aturan validator, laporan rekonsiliasi, writeback |
| `efn_mig/source.py`, `settings.py` | I/O ClickHouse (user `efn_mig`, HTTPS 8443 + CA internal), env/secret |
| `tests/` | pytest, fixture sintetis (tanpa data klien) |
| `odoo_import_esb.py`, `run-import.sh` | importer sisi Odoo (efn-odoo-engineer, W2b): payload `odoo shell` + pembungkus host; inti di `services/odoo/addons/efn_legacy_history/esb_import/` (README modul). Argumen `EFN_MIG_ARGV` = header `odoo_import_esb.py` |

## Alur
```
esb-extract snapshot (E1/E2/E4/E5) ─► ClickHouse efn_dwh ─► export (bundel .efnmig) ─► validate_import (validation_<run>.json)
   ─► odoo_import_esb.py (odoo shell; dry-run = rollback) ─► <run>.result.efnmig ─► writeback (map_esb_odoo) + reconcile
```
Tidak ada jalur jaringan Odoo ↔ ClickHouse (L-129): pertukaran lewat berkas di `${MIG_EXCHANGE_DIR}`.

Impor lewat pembungkus host: `scripts/migration/run-import.sh <bundel> --validation validation_<run>.json [--apply]
[--company PB] [--step master|history|<langkah>] [--confirm-brand pb]` — **default DRY-RUN** (`--apply` = run nyata).
Hasil: `<run_id>.result.efnmig` (nyata) / `<run_id>.dryrun.result.efnmig` (dry-run; `writeback` menolaknya).

Perilaku importer yang perlu diketahui operator: (1) produk & menu dibuat **tanpa `responsible_id`** (default stok =
user pelaku akan salah/menimbulkan inkonsistensi company); (2) user `efn_migration` wajib **anggota semua company
target** (gudang/`pos.config` memeriksa konsistensi company terhadap pelaku); (3) kategori induk brand `<BRAND>` dibuat
sebagai kategori **tingkat atas** — Odoo 19 tidak memasang kategori "All"; (4) `pos.config` dibuat tanpa metode bayar.

## Env / secret (`esb-migrate`)
`CH_HOST`=`clickhouse`, `CH_PORT`=`8443`, `CH_USER`=`efn_mig`, `CH_PASSWORD_FILE`=`/run/secrets/clickhouse_password_mig`,
`CH_SECURE`=`true`, `CH_CA_FILE`=`/run/secrets/efn_ca_crt`, `MIG_BUNDLE_KEY_FILE`=`/run/secrets/migration_bundle_key`,
`MIG_WORKDIR`=`/work` (tmpfs ≥ 768 MB), `MIG_OUT_DIR`=`/out`, `APP_ENV`, `EFN_MIG_SALDO_BLOCKED`=`IMD,CUP,OK`,
`EFN_MIG_LEGACY_DAYS`=`400` (1..730), `EFN_MIG_SALES_LINE_MONTHS`=`24` (0..24), `EFN_MIG_SEGMENT_MAX_ROWS`=`500000`
(1000..5000000), `EFN_MIG_MAX_BUNDLE_BYTES`=`1073741824` (SEC-200; juga berlaku di importer Odoo),
`EFN_ALLOW_PLAINTEXT`=`false`, `EFN_GIT_SHA` (opsional, masuk manifest). Production (APP_ENV kosong =
production) wajib `*_FILE` untuk secret. Dependency: `requirements.txt` (`clickhouse-connect==0.8.9`,
`certifi==2026.10.19`, `cryptography==50.0.2`, di-pin, gate pip-audit CI). Image **`esb-migrate` sendiri** (`Dockerfile`
di folder ini; bukan image `esb-extract`); kode di-COPY (bukan mount), test tidak ikut image (`.dockerignore`).
Sisi Odoo (overlay `docker-compose.migration.yml`): `EFN_MIG_BUNDLE_KEY_FILE`, `EFN_MIG_EXCHANGE_DIR`=`/mnt/efn-mig`,
`EFN_MIG_CODE_DIR`=`/opt/efn-migration`, `EFN_MIG_USER_LOGIN`; `APP_ENV` kosong/tidak dikenal = production (gerbang
`--confirm-brand`, fail closed).

## CLI
```
python esb_to_odoo.py export --brand pb --step master --maps /maps --out /out [--cutover-date D]
python esb_to_odoo.py export --brand pb --step history --cutover-date D --maps /maps --out /out \
       [--months 2025-01,2025-02] [--legacy-days N] [--sales-line-months N]
python esb_to_odoo.py export --brand pb --step cutover --cutover-date D --maps /maps --out /out
python esb_to_odoo.py export --brand pb --step supplierinfo --step cost --cutover-date D --maps /maps --out /out \
       [--purchase-statuses Authorized,Receiving,Finished,Closed] [--purchase-discount-mode nominal|percent]
python esb_to_odoo.py export --brand pb --step stock --cutover-date D --maps /maps --out /out        # G65
python esb_to_odoo.py export --brand pb --step legacy_purchase_line --cutover-date D --maps /maps --out /out [--months ...]
python validate_import.py --source esb-bundle /out/<bundel>.efnmig [/out/<part2>.efnmig ...] --out /out
python esb_to_odoo.py writeback --result /out/<run_id>.result.efnmig
python esb_to_odoo.py reconcile --bundle <b1> --bundle <b2> --result <r1> --result <r2> --out /out [--with-source]
python esb_to_odoo.py reconcile --final --parent-run-id <X> --bundle <semua segmen> --result <hasil totals> --out /out
```
**Pengecualian eksplisit export master** (dry-run data nyata PB 18 Nov 2026; default MATI = ketat, fail closed). Opsi
tercatat di manifest `export_options` (ditandatangani bersama manifest); validator membaca manifest, bukan flag sendiri,
dan ringkasan `.md` laporan menampilkan "DRY-RUN DENGAN PENGECUALIAN" (wajib disebut di berita acara):
| Flag | Efek export | Validator |
|---|---|---|
| `--default-uom <xmlid>` | produk tanpa UoM terpetakan (setelah fallback satuan BoM) → `uom_xmlid=<xmlid>`, `data.uom_source="default"` (kunci hanya pada baris itu) | `PRODUCT_UOM_DEFAULT` = peringatan; `uom_source=default` tanpa opsi yang cocok = error `PRODUCT_UOM` |
| `--skip-unlinked-menu-boms` | BoM tipe `Menu` / tanpa produk hasil yang tidak tertaut menu (`menu_keys` kosong) tidak diekspor; `manifest.skipped.unlinked_menu_boms = {count, bom_ids}` | `BOM_MENU_UNLINKED_SKIPPED` = peringatan |
| `--allow-default-ratio` | (data sama) BoM normal FIN tanpa `bom_ratio` tetap `product_qty=1`, `ratio_source="default_1"` | `BOM_DEFAULT_RATIO` = peringatan, bukan `BOM_NO_RATIO` |
| `--drop-zero-qty-components` | komponen qty ≤ 0 dibuang; `manifest.skipped.zero_qty_components = {count, items:[{bom_id, product_code}]}` | `BOM_QTY_DROPPED` = peringatan; tanpa opsi tetap `BOM_QTY` error |
**Menu aktif dari histori (L-166, bukan pengecualian):** `--recent-menu-days N` (default 30, 0..365; 0 = semua menu
yang hanya ada di histori diarsip seperti G43). `/menu/browse` ESB Core tidak memuat sebagian besar menu POS (uji data
nyata 19 Nov 2026: sebagian besar kode menu terjual tidak ada), jadi menu yang terjual dalam N hari sebelum cutover dibuat aktif.

Pembuangan tercatat di `skipped` tanpa opsi yang cocok = error `BOM_SKIPPED_WITHOUT_OPTION`. Importer Odoo
mengabaikan kunci data master tambahan (`data.uom_source`) dan kunci manifest baru (`export_options`, `skipped`; ikut
HMAC manifest) — terverifikasi pada impor master dry-run PB 18 Nov 2026.

Langkah: `branch uom category product menu partner bom supplierinfo cost` (grup `master`), `legacy_flow
legacy_sales_daily legacy_sales_line legacy_purchase_line` (grup `history`), `cutover` = histori + `stock` +
`cutover-param`. `opening` → exit 2 "belum dibangun" (neraca pembukaan/AR-AP ditunda, Q-ESB21).
Exit: 0 OK · 1 data/selisih rekonsiliasi · 2 argumen/konfigurasi · 3 integritas · 4 gerbang (company diblokir, hasil dry-run).

**G65 (docs/04 §27.13.4, ADR-042 §0b; PB, gladi cutover 2026-12-01):** sumber = tabel W-A `efn_dwh.fact_esb_purchase_line`
dan `efn_dwh.fact_esb_stock_opening` (kolom = kontrak §27.13.2, hanya versi slice ber-checkpoint `extract_checkpoint`
entitas `purchase_line` scope `*` / `stock_opening` scope `<branch_id>`).
- `supplierinfo`: PO `[ref − 12 bulan, ref)` (`ref` = `--cutover-date`, selain itu hari ini WIB), status di
  `--purchase-statuses` (default `Authorized,Receiving,Finished,Closed`, Q-ESB28), `map_source ≠ none`, supplier ada,
  qty > 0, price > 0, IDR. Baris terbaru per company × supplier × produk (seri: `purchase_num` lalu `line_no` terbesar);
  `sequence` per produk = PO terbaru 1..n; `discount` % dari `--purchase-discount-mode nominal` (default:
  `discount / (price × qty) × 100`, 2 desimal, 0..100) atau `percent` (apa adanya). Supplier/produk tanpa master atau
  satuan beli tanpa `uom_map.csv` → dilewati, `manifest.skipped.supplierinfo_unmapped` (alasan per kunci).
- `cost`: sumber pertama yang > 0: `stock_opening` (hanya dengan `--cutover-date`: Σ amount / Σ qty baris qty > 0 semua
  cabang **yang dimuat langkah stock** (non-skip, lokasi `stock`; QA P3), qty dikonversi ke satuan produk; satuan tak
  terkonversi → dilewati, `manifest.cost_mixed_uom`) → `bom_last_hpp` → `purchase_last`. Semua sumber dikonversi ke
  UoM produk lewat `mapping.uom_ratio` (teks sama = 1; `uom_xmlid` sama → `ea_factor`; berat G/KG/TON → faktor Odoo);
  tanpa faktor → sumber dilewati, `skipped.cost_uom_unconvertible` + peringatan `COST_UOM_UNCONVERTIBLE`; `source_uom`
  selalu = UoM produk. Supplierinfo sama: harga + `uom_*` dalam UoM produk, tanpa faktor → `supplierinfo_unmapped`
  alasan `uom_unconvertible`; xmlid = `supplierinfo_xmlid` dari esb_key `<sup>|<prod>` (hash kode utuh, tidak ambigu;
  importer wajib menghitung sama). `as_of` = cutover atau tanggal export WIB (`manifest.cost_as_of`). Mata uang IDR =
  `""`, `IDR`, `Rp`. Validator: `DUPLICATE_XMLID` (xmlid ganda dalam satu bundel).
- `stock` (bundel tunggal, wajib `--cutover-date`; company di `EFN_MIG_SALDO_BLOCKED` → exit 4): cabang non-`skip` di
  `branch_map` tanpa checkpoint `stock_opening` pada cutover → bundel tetap ditulis (`manifest.stock_opening_missing_
  branches`) lalu exit 1; validator menolaknya. **Qty dikonversi export ke satuan produk** (temuan W-C): satuan baris =
  satuan produk → apa adanya; beda → hanya bila keduanya di `uom_map.csv` dengan `uom_xmlid` sama (qty × ea_factor
  baris / ea_factor produk, mis. PACK=6 → ×6); selain itu baris ditolak (`skipped.uom_unconvertible`, error validator
  `STOCK_UOM_UNCONVERTIBLE`). `quant.uom_esb`/`uom_xmlid` = UoM produk; `stock_by_branch` tetap dalam satuan ESB baris.
  **G65b (gladi 24 Nov 2026):** produk tanpa satuan ESB (`dim_esb_product.uom` + fallback BOM kosong; semua produk PB)
  memakai satuan dasar dari baris `fact_esb_stock_opening` (`mapping.opening_uoms`; extract `unitToShow=Base Unit`) untuk
  `quant` dan HPP `stock_opening`; >1 satuan di snapshot → produk ditolak (`skipped.uom_conflict`, error validator
  `STOCK_UOM_CONFLICT`). Produk yang satuannya terisi tidak berubah. Item `cost_uom_unconvertible` sumber
  `stock_opening` kini membawa satuan baris sebenarnya (dipisah koma), bukan `''`.
- `legacy_purchase_line`: rentang = sales.daily (24 bulan s.d. cutover − 1), semua status; **hanya di part 1** segmen
  company × bulan (tidak ikut pembagian part per gudang); currency ≠ IDR tidak diekspor (`stats.legacy_purchase_line.
  rows_skipped_currency`, `manifest.skipped.currency`).
- Manifest tambahan: `purchase_statuses`, `purchase_discount_mode`, `source.snapshot.fact_esb_purchase_line =
  {max_version, last_checkpoint_day}`, `source.snapshot.fact_esb_stock_opening = {opening_date, max_version,
  branches_checkpointed}`, `stock_without_cost` (`<PT>|<kode>`), `stock_by_branch` (`{branch_id: {source_qty,
  exported_qty, skipped_qty}}`), `quarantine_rows` (baris saldo awal yang dimuat ke lokasi karantina), `skipped.{negative_stock,
  uom_unconvertible, uom_conflict, non_storable, product_unmapped, branch_unmapped, location_skip, location_unmapped,
  location_suspect, supplierinfo_unmapped, currency}` (`{count[, items]}`).

## Tabel pemetaan (`--maps`, data klien — di luar repo; ikut bundel `maps/*.csv`, hash di manifest)
- `branch_map.csv`: `brand,branch_id,type,warehouse_code,display_name,parent_branch_id`; `type` ∈ `store` (gudang +
  `pos.config`), `ck`, `warehouse`, `location` (lokasi internal di bawah gudang `parent_branch_id`), `skip`.
  `warehouse_code` 1..5 karakter unik per company. Cabang aktif tanpa baris → `manifest.unmapped_branches` → error.
- `uom_map.csv`: `esb_uom,uom_xmlid,ea_factor` — teks satuan ESB (dinormalisasi huruf besar) → xmlid UoM Odoo;
  `ea_factor` = jumlah EA per 1 satuan itu (kosong = 1), dipakai mengonversi histori aliran (EA) ke UoM produk.
- `coa_map.csv`, `payment_map.csv`: opsional, ikut bundel apa adanya (dipakai langkah `opening`, belum dibangun).
- `location_map.csv` (G65, opsional): `brand,branch_id,esb_location_name,action`, `action` ∈ `stock` (default bila tidak
  ada entri: dijumlahkan ke stok gudang + peringatan `LOCATION_UNMAPPED`), `skip` (tidak dimigrasi), `quarantine`
  (G65b, keputusan user 24 Nov 2026: quant terpisah dengan `location_key` = xmlid `branch_quarantine` cabang +
  `quarantine_of` = xmlid `branch_wh` induk; qty/HPP sama seperti stok biasa, ikut rata-rata HPP `stock_opening`).
  Nama dicocokkan huruf besar, spasi dinormalisasi.
- **Lokasi (E5):** gudang/lokasi Odoo berasal dari `branch_map.csv` (`type` + `parent_branch_id`), **bukan** dari
  `efn_dwh.dim_esb_location`. `dim_esb_location` (sub-lokasi ESB per cabang: dapur, gudang kering, …) hanya referensi
  untuk menyusun `branch_map.csv` dan opname (E6); tidak diekspor ke bundel.

## Format bundel `efn-mig-esb/1` (§27.3, §27.3a)
```
<header JSON kanonik>\n  ‖  nonce 12 byte  ‖  AES-256-GCM(tar, AAD = byte header termasuk \n)  (tag 16 byte di akhir)
header = {"brand":"pb","format":"efn-mig-esb/1","kind":"bundle"|"result","run_id":"<uuid>"}   (sort_keys, tanpa spasi)
```
- Kunci: `migration_bundle_key` = hex ≥ 64 karakter → `bytes.fromhex` → HKDF-SHA256 (salt kosong, panjang 32)
  `info=b"efn:mig-esb:enc:v1"` (AES), `info=b"efn:mig-esb:mac:v1"` (HMAC manifest), `info=b"efn:mig-esb:val:v1"`
  (HMAC laporan validator, SEC-201). Lihat `bundle.derive_keys` (`Keys.enc/mac/val`).
- **Ukuran (SEC-200):** pembaca (`bundle.read_bundle`) membuka berkas `O_NOFOLLOW` dan memeriksa ukuran via `fstat`
  **sebelum** membaca; > `EFN_MIG_MAX_BUNDLE_BYTES` (default 1 GiB, rentang 1024..8 GiB) → integritas (exit 3).
  `open_bundle(blob)` juga menolak blob > batas.
- **Penulisan (SEC-202):** semua berkas (bundel, hasil, laporan validator/rekonsiliasi, gzip sementara) ditulis lewat
  `bundle.write_secure` / `open_secure_write`: `<nama>.part` dengan `O_CREAT|O_EXCL|O_NOFOLLOW` mode 0600 → fsync →
  `os.replace` atomik. `.part` yang sudah ada (sisa run gagal atau symlink tanaman) → `FileExistsError`, tidak pernah
  diikuti; operator menghapus sisa `.part` secara manual.
- Tar tanpa kompresi, deterministik (urut nama, mtime 0, mode 0600, uid/gid 0). Anggota hanya berkas reguler bernama
  `^(maps/)?[a-z0-9_]+(\.jsonl|\.jsonl\.gz|\.json|\.csv)$` + `manifest.json`; lainnya → integritas.
- `manifest.json` = §27.3 (+ kunci tambahan di bawah); `sig` = HMAC-SHA256(mac_key, canonical JSON manifest tanpa
  `sig`); canonical = `sort_keys`, separator `(",", ":")`, UTF-8, `allow_nan=False`.
- Per berkas: `sha256` atas byte yang disimpan di tar (terkompresi untuk `.gz`); `rows` = jumlah baris JSONL
  terdekompresi (CSV: tanpa header). gzip deterministik (mtime 0). Batas dekompresi: ≤ 512 MB dan rasio ≤ 50× (rasio
  diperiksa setelah > 1 MiB terdekompresi, agar berkas kecil tidak salah tolak).
- Urutan verifikasi pembaca (`bundle.open_bundle`): header kanonik → dekripsi/tag → struktur tar → HMAC → `format/run_id/
  brand/kind` manifest = header → sha256 + rows setiap berkas & daftar berkas persis. Semua sebelum DB disentuh.
- Satu bundel dienkripsi sekaligus di memori. **Bundel histori dipecah per company × bulan** (dan per gudang bila baris
  > `EFN_MIG_SEGMENT_MAX_ROWS`; satu gudang tidak terbelah) → nama `<parent_run_id>_<CODE>_<YYYYMM>[_pN].efnmig`.
  Bundel master: `<run_id>.efnmig`.

Kunci manifest tambahan (export): `unmapped_branches` (master), `notes`, `branch_ids` (cabang ESB yang dibaca untuk
part ini — informasi), `target_warehouses`, `company_warehouses` (histori, lihat kontrak 1 di bawah),
`stats.<entitas>.{rows_exported, rows_skipped_unmapped}` (histori), `files[].range` = `[mulai, akhir)` tanggal (histori).

### Kontrak 1 — segmentasi per GUDANG TUJUAN (SEC-197)
- Unit pemecahan part = **gudang tujuan** (xmlid `branch_wh`), bukan cabang ESB. Cabang `location` dipetakan ke gudang
  induknya (harus PT yang sama; induk PT lain → histori lokasi tidak dipetakan, dihitung `rows_skipped_unmapped`).
  Satu gudang tujuan berada di **tepat satu** part per (parent_run_id, company, bulan).
- `company_warehouses` = SEMUA gudang tujuan milik company (dari `branch_map.csv`), sama di setiap part bulan itu.
  `target_warehouses` = gudang milik part ini. Gabungan `target_warehouses` semua part = `company_warehouses`, saling
  lepas. Gudang **tanpa baris** tetap terdaftar (di part 1) → importer **wajib** mengganti irisan gudang itu juga
  (DELETE tanpa INSERT = membersihkan sisa impor lama). Bulan tanpa baris sama sekali tetap menghasilkan satu bundel
  (berkas histori kosong) agar irisan lama bulan itu dibersihkan.
- Importer: ganti irisan (company × gudang × bulan × model) HANYA untuk gudang di `target_warehouses`, untuk setiap
  berkas histori yang ada di bundel (rentang `files[].range`). Baris dengan `branch_key` di luar `target_warehouses`
  = integritas (validator sudah menolak; importer menolak lagi, exit 3).
- Export sudah **menjumlahkan** baris `legacy_flow_daily` per `(day, branch_key, product_key)` dan `legacy_sales_daily`
  per `(day, branch_key, menu_key, is_takeaway)` (beberapa cabang → satu gudang); kolom non-jumlah (`esb_branch_id`,
  `esb_*_code`, nama) = baris pertama, `pos_key` = yang pertama tidak null. Duplikat kunci itu = error validator
  `HISTORY_KEY_DUP`. `legacy_sales_line` tidak dijumlahkan (duplikat `(branch_key, date, sales_num, line_no)` = error).
- Validator wajib menerima **semua part** satu company × bulan sekaligus
  (`validate_import.py --source esb-bundle <p1> <p2> …`): gudang di > 1 part → exit 3; part tidak lengkap → error
  `PARTS_INCOMPLETE` (laporan `errors > 0`, importer menolak). Fungsi: `efn_mig.validate.check_segment_set`.

## Baris JSONL master — `{"entity","company_code","esb_key","xmlid","data"}` (§27.3)
`xmlid` = `efn_mig_esb.<brand>_<company huruf kecil>_<entitas xmlid>_<key>`, `key` = `xmlid.xmlid_key(esb_key)`
(§27.4: normalisasi `[^a-z0-9_]`→`_`, potong 48, `+ "_" + sha256[:8]` bila kode tidak cocok `^[A-Z0-9_]{1,48}$`).
Importer **wajib menghitung ulang** (beda → exit 3). Produk/menu/partner/BoM **kembar per company** brand (Bacha:
BCF + BCR). Referensi antar-entitas = `*_key` (xmlid lengkap). Angka = angka JSON (int bila bulat), Rupiah exclude
pajak, tanggal ISO `YYYY-MM-DD`.

| Berkas | entitas xmlid | `esb_key` | `data` (whitelist; validator menolak kunci lain) |
|---|---|---|---|
| `branch.jsonl` | `branch_wh` (store/ck/warehouse) atau `branch_loc` (location) | `branch_id` | `branch_id, name, warehouse_code, type, is_central_kitchen, active, pos_xmlid` (xmlid `branch_pos`, hanya store) / lokasi: `branch_id, name, type="location", parent_key, active` |
| `uom.jsonl` | `uom` | teks satuan ESB | `esb_uom, uom_xmlid` (null = tak terpetakan → error), `ea_factor` |
| `category.jsonl` | `category` | path kategori target G61 (`Persediaan / Bahan Baku / Impor`; satu baris per simpul, urut kedalaman) | `name` (simpul terakhir), `parent_key` (xmlid simpul induk; null = tingkat atas, tanpa induk brand). Sumber = `efn_mig/category_roles.csv`; kategori ESB tidak terpetakan → export gagal (exit 2) |
| `pos_category.jsonl` | `pos_category` | `kategori` atau `kategori/detail` | `name, parent_key` |
| `product.jsonl` | `product` | `product_code` | `default_code, name, categ_key, uom_esb, uom_xmlid, ea_factor, type, is_storable, purchase_ok, sale_ok, is_fin, active, batch_to_ea_ratio` — `categ_key`/`type`/`is_storable`/`sale_ok`/`purchase_ok` dari peran kategori (`category_roles.csv`, G61); FIN selalu `purchase_ok=false` |
| `menu.jsonl` | `menu` | `menu_code` | `menu_code, name, pos_categ_key, list_price, available_in_pos, sale_ok, type="consu", active, bom_name, alias_of, is_takeaway` — takeaway `" T"` dengan menu dasar: `alias_of` = xmlid menu dasar → importer **tidak** membuat produk baru, hanya menambah xmlid kedua ke record dasar. Menu arsip (hanya di histori 24 bulan / nonaktif): `active=false` → importer membuat produk arsip |
| `supplier.jsonl` | `supplier` | kode | `ref, name, is_company, supplier_rank, active` |
| `customer.jsonl` | `customer` | kode | `ref, name, is_company, customer_rank, category_name, payment_term_key, active` (tanpa alamat/PIC/telepon/NPWP) |
| `payment_term.jsonl` | `payment_term` | `net_<hari>` | `days, name` |
| `bom.jsonl` | `bom` | `bom_id` | `code, name, type` (`phantom` bila ditautkan menu lewat `bomName`, selain itu `normal`), `bom_type_id, bom_type_name, product_code, product_key` (normal), `menu_keys` (phantom: BoM kit per menu), `product_qty` (rasio BATCH→EA bila `ratio_source="bom_ratio"`, selain itu 1), `uom_esb, uom_xmlid, ratio_source, lines:[{product_key, product_code, qty, uom_esb, uom_xmlid, yield_percent}]` |
| `cost.jsonl` | — (`xmlid` null) | `product_code` | `product_key, product_code, standard_price` (per satuan `source_uom`, 4 desimal), `source_uom` (satuan ESB; importer mengonversi bila ≠ UoM produk [B]), `source` ∈ `stock_opening`\|`bom_last_hpp`\|`purchase_last`, `as_of` (ISO; = cutover untuk `stock_opening`) |
| `supplierinfo.jsonl` (G65) | `supplierinfo` dari esb_key `<supplier_code>\|<product_code>` (`supplierinfo_xmlid`) | `<supplier_code>\|<product_code>` | `partner_key` (xmlid `supplier`), `product_key`, `supplier_code, product_code, price` (harga satuan PO terakhir, per `uom_xmlid`), `discount` (%), `currency="IDR"`, `min_qty=0`, `sequence` (1..n per PT × produk), `date_start` (tanggal PO), `uom_esb, uom_xmlid` (= UoM produk; harga sudah dikonversi export → `product_uom_id`), `source_purchase_num` |
| `quant.jsonl` (G65, bundel `stock`) | — (`xmlid` null) | `<branch_id>\|<product_code>` | `location_key` (xmlid `branch_wh` untuk store/ck/warehouse → importer memakai `lot_stock_id`; xmlid `branch_loc` untuk cabang `location`), `product_key, product_code, quantity` (Σ qty > 0, satuan `uom_esb`), `uom_esb, uom_xmlid` (= UoM produk; qty sudah dikonversi export), `esb_branch_id, esb_locations` (nama lokasi ESB yang dijumlah), `amount` (Σ amount_balance ESB, untuk rekonsiliasi), `accounting_date` (= cutover − 1) |

## Baris JSONL histori (objek datar, company = `segment.company_code`, berkas `.jsonl.gz`)
| Berkas → model | Kunci wajib (+ opsional `mapping.HISTORY_OPTIONAL_KEYS`; lain = error PII) | Satuan |
|---|---|---|
| `legacy_flow_daily` → `efn.legacy.flow.daily` | `day, branch_key, product_key, esb_branch_id, esb_product_code, sold, ck_prod, store_prod, ck_out, in_ck, in_other, st_in, st_out, outflow` | qty dalam **UoM produk** (= EA / `ea_factor`), 3 desimal; `outflow = sold + st_out + ck_out` (sudah dihitung); kunci **opsional** `esb_product_name` (≤ 128 karakter atau null; export selalu mengisi) |
| `legacy_sales_daily` → `efn.legacy.sales.daily` | `day, branch_key, pos_key, menu_key, esb_branch_id, esb_menu_code, is_takeaway, qty, gross, discount, net, cogs, trx_count` | Rupiah; `net = gross − discount` (sudah dihitung); `menu_key` takeaway = menu dasar; kunci **opsional** `menu_name`, `menu_category` (teks ESB ≤ 128 atau null; export selalu mengisi) |
| `legacy_sales_line` → `efn.legacy.sales.line` | `sales_num, line_no, date, branch_key, menu_key, esb_menu_code, qty, price, total, discount, cogs, row_type, is_takeaway` | Rupiah; `menu_key` boleh null (baris tetap disimpan, §27.8); tanpa `run_id` per baris |
| `legacy_purchase_line` → `efn.legacy.purchase.line` (G65) | `purchase_num, line_no, date, date_required, branch_key, branch_name, supplier_key, supplier_name, product_key, esb_branch_id, esb_supplier_code, esb_product_code, uom_name, qty, receipt_qty, pricelist_price, price_unit, discount, vat_value, total, status, map_source` + opsional `product_name, category_name, sub_category_name` | Rupiah; qty dalam `uom_name` ESB (tidak dikonversi); `*_key` boleh null (HO/cabang skip/tak terpetakan, gudang PT lain); teks dipotong ke ukuran field model; irisan ganti = **company × bulan** (bukan per gudang), berkas hanya di part 1 |
`branch_key` = xmlid `branch_wh` (cabang `location` → gudang induk). Baris dengan cabang/produk tak terpetakan **tidak
diekspor** (dihitung di `stats`). Idempotensi impor = ganti irisan company × gudang × bulan (`DELETE`+`INSERT`, §27.8a);
satu bundel segmen = irisan bulan penuh untuk gudang di `target_warehouses` (bulan cutover: hari < cutover).

## Bundel hasil impor (`kind="result"`, dibuat importer dengan `bundle.build_bundle(..., kind="result")`)
Manifest: `run_id` = run_id bundel sumber, `brand`, `company_codes`, `parent_run_id`, `files` (`rows` hanya dicek untuk
`.jsonl`). Berkas:
- `import_report.json`: `{"dry_run": bool, "entities": {"<entitas>": {"created","updated","skipped","conflict","failed",
  "missing_in_source", "dangling_xmlid"}}, "slices": [{"model","company_code","branch_key","month","rows_deleted",
  "rows_inserted","rows_skipped_unmapped","seconds"}], "table_bytes": {"<tabel>": n}}`. `writeback` menolak
  `dry_run` ≠ `false` (exit 4).
- `odoo_totals.json` (histori): `{"legacy_flow_daily": [{"month":"YYYY-MM","branch_key","product_key", <8 kolom>,
  "outflow"}], "legacy_sales_daily": [{"month","branch_key","menu_key","is_takeaway", "qty","gross","discount","net",
  "cogs","trx_count"}], "legacy_sales_line": [{"month","branch_key","rows","qty","total","discount","cogs"}],
  "bulk_check": {"wrong_company_rows": 0, "foreign_product_rows": 0}}` — agregat **dari tabel Odoo setelah tulis**
  (sebelum rollback pada dry-run), bukan dari bundel. G65 menambah (kunci W-B ↔ W-C):
  `"legacy_purchase_line": [{"month","company_code","branch_name","rows","qty","total"}]` (per PT × bulan × teks
  `branch_name`; `branch_name` null = `""`) dan, untuk bundel `stock`, `"quant": [{"company_code","location_key",
  "product_key","quantity","value"}]` — `quantity` dalam **UoM produk** (= satuan baris bundel, export sudah
  mengonversi), `value` = qty Odoo × `standard_price` setelah apply.
- `map.jsonl` (master): `{"entity","company_code","esb_key","odoo_model","xmlid","odoo_id"}` per xmlid → `writeback`
  ke `efn_dwh.map_esb_odoo` (ReplacingMergeTree, ulang = idempoten).

### Kontrak 2 — laporan validator bertanda tangan (SEC-201)
`validation_<run_id>.json` = objek JSON (indentasi bebas) dengan kunci wajib `format="efn-mig-esb-validation/1"`,
`run_id`, `bundle_sha256` (sha256 hex berkas `.efnmig` utuh seperti di disk), `manifest_sha256` (sha256 byte
`manifest.json` di dalam tar), `errors` (int), `warnings`, `findings`, opsional `segment_set`, dan
`sig` = hex HMAC-SHA256(`Keys.val`, canonical JSON objek tanpa `sig`). Importer **wajib** memanggil
`efn_mig.bundle.verify_validation(report, keys, bundle)` setelah `read_bundle` (bundel yang sama): tanda tangan
salah / run_id / bundle_sha256 / manifest_sha256 beda → `IntegrityError` (exit 3); `errors != 0` → `ValueError`
(gerbang, exit 4). Laporan tanpa `sig` (format lama) ditolak.

### Kontrak 5 — hasil importer mode `totals` + rekonsiliasi final (SEC-197 rek. 3)
Setelah SEMUA part satu ekspor histori dimuat, importer menjalankan mode `totals` (tanpa menulis) dan membuat bundel
hasil `kind="result"` dengan manifest: `run_id` = uuid baru, `brand`, `company_codes`, `parent_run_id` = induk ekspor,
`steps = ["totals"]`, berkas tunggal `odoo_totals.json` dengan format SAMA seperti di atas (baris per company × bulan ×
gudang × produk/menu; `branch_key` = xmlid gudang), dihitung dari **tabel Odoo saat itu** untuk semua gudang/bulan
dalam `company_warehouses` × bulan segmen ekspor itu, plus opsional `"sales_line_months_effective": <int>` (nilai
efektif parameter `efn_mig_esb.sales_line_months`; bulan segmen sebelum `awal bulan(cutover) − N` tidak dihitung di
sisi sumber, `N = 0` → tanpa sales.line). Lebih dari satu hasil totals boleh (mis. per company) asal kuncinya tidak
tumpang tindih. Perintah: `esb_to_odoo.py reconcile --final --parent-run-id X --bundle <semua segmen> --result
<hasil totals> --out /out` → `reconcile_final_<X>.md/.csv`: `5_kelengkapan_part` (part hilang = selisih),
5a/5b/5c (Σ semua segmen vs totals), 5d `bulk_check`, baris tak terpetakan (info). Fungsi:
`efn_mig.reconcile.reconcile_final`.

## Rekonsiliasi (§27.5) — `reconcile_<parent_run_id>.md/.csv` (per pasangan) dan `reconcile_final_<parent>` (kontrak 5)
Rekonsiliasi per pasangan menjumlahkan `odoo_totals` per part dan **tidak** mendeteksi part yang saling menimpa
(SEC-197); berita acara histori wajib memakai `reconcile --final`.
1 jumlah per entitas (selisih bila gagal > 0 atau total status ≠ baris bundel; konflik = peringatan) · 1a (G65) jumlah
`cost` per `source` (info) · 2 (G65, bila ada `quant.jsonl`): `2_stok_qty` Σ qty per PT × lokasi × produk vs
`odoo_totals.quant` (pemblokir), `2_stok_sumber` neraca export per cabang `source_qty = exported_qty + skipped_qty`
(pemblokir), `2_stok_nilai` per lokasi (info) dan `2_stok_nilai_pt` (peringatan bila selisih > 1 %) · 3–4 "tidak
dijalankan" (`opening` NOT_BUILT; butir 4 tetap pemblokir cutover production) · 5a/5b/5c Σ per bulan × gudang ×
produk/menu vs `odoo_totals` (toleransi qty 0,001, uang 0,01) · 5e (G65) Σ rows/qty/total pembelian per PT × bulan ×
`branch_name` (pemblokir) + info `5e_map_source` (baris `map_source ≠ header`) dan `5e_mata_uang_dilewati` · 5d
`bulk_check` = 0 · baris tak terpetakan (info) · 6 rasio net/pembayaran per cabang-bulan (`--with-source`, peringatan di
luar 0,80–0,98) · 7 snapshot `v_esb_data_quality` (`--with-source`). Butir 2b (opname ESB vs saldo awal) belum dibangun.

## PDP & retensi
Bundel tanpa kunci identitas orang (whitelist per entitas + pola terlarang `address|pic|phone|email|creator|editor|
authorizer|npwp|…`). `customer.name` bisa nama orang untuk pelanggan perorangan → data pribadi, ikut inventaris PDP.
Bundel/hasil dihapus ≤ 90 hari setelah berita acara (Q-ESB24); tidak boleh di repo/tiket/chat. Plaintext hanya di tmpfs
(`MIG_WORKDIR`); berkas sementara dihapus setelah dimasukkan ke bundel.

## Belum / belum diverifikasi
- Tidak dijalankan terhadap ClickHouse/Odoo nyata (penulis tanpa shell). SQL `source.py` (`query_row_block_stream`,
  `has({ids:Array(UInt32)}, …)`) perlu uji di ClickHouse 24.8.
- Langkah `opening`, `combo` (Q-ESB12) belum diekspor. `validate_import.py --source templates` belum dibangun.
  Pemeriksaan "company ada di Odoo target" & pajak lintas PT = tugas importer.
- G65 (24 Nov 2026) belum dijalankan terhadap ClickHouse/Odoo nyata: SQL `fact_esb_purchase_line`/`fact_esb_stock_opening`
  ditulis dari kontrak §27.13.2 sebelum DDL W-A ada; `currency` IDR diasumsikan `""`/`"IDR"` (nilai `currencyID` [B]);
  arti `discount` (nominal/persen) dan PPN di `total` [B] (Q-G65-2, Q-ESB26); `purchase_ok` produk belum diturunkan
  dari supplierinfo (tetap aturan G61 `recategorize_pb.py`).
- **Q-ESB25 (ESB/Ops, terbuka):** di data nyata PB `bomName` pada `/menu/browse-for-product` KOSONG dan kode BoM ≠
  kode menu (988 BoM tipe Menu tanpa `bom_code`), sehingga tautan menu ↔ resep via nama tidak berfungsi
  (1.156 `BOM_PRODUCT_MISSING`). Pertanyaan: dari endpoint/field ESB mana tautan menu ↔ BoM resep dibaca
  (mis. `/menu/{id}`, `/product/bom/{id}` `bomReplacements`/menu mapping, ekspor ESB)? Sampai terjawab, BoM menu hanya
  bisa dilewati eksplisit (`--skip-unlinked-menu-boms`) dan stok menu tidak terpotong lewat kit di Odoo.
- Dry-run PB nyata (7 hari, 18 Nov 2026): 2.479 `PRODUCT_UOM` (`/product` tanpa satuan), 170 `BOM_NO_RATIO`, 1 `BOM_QTY`
  → opsi pengecualian di atas; nilai default UoM & rasio wajib disetujui CK/Finance sebelum run nyata.
- Penentuan `phantom` vs `normal` dari tautan `bomName` menu dan arti `bomTypeID` = asumsi [B] (Q-ESB17);
  `standard_price` dari `lastHpp` dalam satuan komponen [B]; satuan produk ESB tidak ada di `/product` (fallback satuan
  BOM).
- Ukuran segmen: perkiraan 500 rb baris ≈ 125 MB JSONL ≈ 15–25 MB gzip; ukur di dry-run PB.
