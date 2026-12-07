# G64 — Fit-gap Odoo CE 19: WMS kuat untuk Supermarket SMD (DC SMDDC + outlet)

Penulis: efn-odoo-functional, 23 Nov 2026. Dasar: keputusan pemilik proyek 23 Nov 2026 (butir 1–5 di bawah, **tidak
dibahas ulang**), fit-gap `G45_SUPERMARKET.md` (S-02, S-03, S-10, S-11, S-15, S-16), `docs/04` §28.4–§28.5a,
ADR-045 (Proposed), ADR-031 (tanpa modul pihak ketiga). Dokumen ini **tidak menulis kode**. Isinya keputusan
Standar vs Custom, desain konfigurasi, dan lingkup minimal untuk efn-odoo-engineer.

Penomoran **W-xx berlaku lokal di G64**. Nomor ini bukan W-xx di `docs/10`.

Legenda: **[V]** diverifikasi di source `odoo/odoo` branch 19.0 lewat WebFetch hari ini; **[R]** diverifikasi di
repo ini (worktree `efn-platform-wms`, dari `origin/main`); **[B]** belum terverifikasi (perilaku runtime, atau
source tidak terbaca utuh). Belum ada yang dijalankan di instance Odoo.

Keputusan pemilik proyek yang menjadi dasar:
1. Satu DC `SMDDC` (ADR-045 opsi A), dipecah menjadi zona dan bin per produk. Auto-locate memakai putaway + storage
   category CE. Outlet mendapat bin ringan di backroom.
2. Picking DC memakai wave per jadwal kirim (cut-off `efn.delivery.schedule`) dan per zona sumber, diurutkan per
   lokasi, lalu disortir ke staging per outlet. Sebanyak mungkin memakai `stock_picking_batch`.
3. Restriksi produk per unit operasi memakai ulang `efn_assortment`.
4. Aplikasi scan sendiri `efn_wms_scan` (client action OWL di backend, internal), karena `stock_barcode` adalah modul
   Enterprise.
5. Tidak ada dependency OCA/Cybrosys/Enterprise. Ketiganya hanya referensi.

---

## 0. Ringkasan temuan kunci

1. **Auto-locate ke bin = CE murni.**
   - `stock.putaway.rule` dengan `sublocation='closest_location'` + `storage_category_id` memilih anak
     `location_out_id` yang ber-storage-category sama. Bin yang sudah berisi produk itu dicoba lebih dulu, lalu bin
     lain. Setiap bin dicek dengan `_check_can_be_used` [V].
   - Urutan kandidat = `_order` lokasi `complete_name, id` [V]. Artinya **nama bin menentukan bin pertama yang
     dipilih**.
   - Rule **tidak** diwarisi dari lokasi induk. Yang dibaca hanya `putaway_rule_ids` lokasi tujuan (Stock) [V].
   - Jebakan [V]: cek berat **tidak** dijaga `max_weight > 0`. Storage category dengan `max_weight = 0` menolak setiap
     produk yang beratnya > 0. Jadi `max_weight` wajib diisi.
2. **Wave per zona = CE, tetapi cut-off tidak.**
   - Picking type punya `auto_batch` + `wave_group_by_location` + `wave_location_ids`. `_auto_wave` dipanggil di
     `stock.move._action_assign` dan memecah picking/move per zona sumber ke batch `is_wave=True` [V].
   - CE tidak punya logika waktu, cut-off, atau tanggal kirim di batching [V]. Wave terus menampung baris baru selama
     masih `draft`.
   - **Gap W-06**: rilis wave saat cut-off, dan wave tidak mencampur tanggal kirim.
3. **Urutan rute pick.**
   - `stock.location` **tidak punya** field `sequence`/`posx` [V]. `stock.move.line._order` =
     `result_package_id desc, id` [V].
   - Hanya laporan batch CE yang mengurutkan per `complete_name` lokasi sumber [V].
   - → Konvensi nama bin dipakai sebagai urutan default. Field `efn_pick_sequence` = gap kecil W-07.
4. **Staging per outlet kemungkinan cukup dengan konfigurasi CE.**
   - Rute resupply per outlet punya rule sendiri (bukan rule bersama gudang DC). Ada rule B Stock→Output (pick, MTS)
     dan rule A Output→transit (ship, MTO) [V].
   - Ubah rule B outlet N agar tujuannya `Output/STG-SMD0N` dan rule A agar sumbernya lane itu. Hasilnya, pick langsung
     ditujukan ke lane outlet.
   - Rule itu tidak ditulis ulang saat `delivery_steps` berganti antara `pick_ship` dan `pick_pack_ship`. Rule itu
     **ditulis ulang** bila DC beralih ke/dari `ship_only` [V].
   - Efek runtime `location_dest_from_rule` pada move pick belum terverifikasi [B]. Fallback: hook kecil di `efn_wms`.
5. **`stock_barcode` tidak ada di CE 19** [V, 404]. CE menyediakan service `barcode` (`addons/barcodes/static/src/
   barcode_service.js`) [V] dan parser GS1 server `barcode.nomenclature.gs1_decompose_extended` yang mengembalikan
   `rule/type/ai/value` per AI [V]. Itu cukup sebagai fondasi `efn_wms_scan`. Semua layar adalah custom.
6. **Celah assortment.**
   - Transfer **satu langkah outlet → outlet tidak dicek**, karena sumbernya gudang non-DC dan lokasinya bukan lokasi
     antara (`_efn_assortment_violations`) [R]. Transfer lewat transit sudah dicek.
   - Order online SMD diambil dari stok outlet dengan cek `free_qty`, tanpa assortment [R]. Risikonya rendah (W-13).
7. **Filter reservasi DC untuk sisa umur minimum outlet (G45 S-10 sisi DC) belum dibangun** di `efn_expiry_monitor`
   [R]. Akibatnya wave bisa memesan lot yang nanti ditolak outlet saat diterima (W-14).

## 1. Fakta CE 19 yang dipakai (ringkas)

| Objek | Field / perilaku | Status |
|---|---|---|
| `stock.storage.category` | `name`, `max_weight` (CHECK ≥ 0), `allow_new_product` `empty/same/mixed` (default `mixed`), `capacity_ids`, `product_capacity_ids`, `package_capacity_ids`, `location_ids`, `company_id` | [V] |
| `stock.storage.category.capacity` | `storage_category_id`, `product_id` **atau** `package_type_id`, `quantity` > 0, unik per kategori | [V] |
| `stock.putaway.rule` | `product_id`, `category_id`, `location_in_id`, `location_out_id`, `sequence`, `company_id`, `package_type_ids`, `storage_category_id` (dikosongkan bila `sublocation != 'closest_location'`), `sublocation` `no/last_used/closest_location`, `active`; `_order = 'sequence,product_id'` | [V] |
| `stock.location` | `barcode` (unik per company), `storage_category_id`, `cyclic_inventory_frequency`, `next_inventory_date`, `removal_strategy_id`, `is_empty`, `net_weight`; **tanpa** `sequence`/`posx`; `_order = 'complete_name, id'` | [V] |
| `_check_can_be_used` | `same`: tolak bila isi bin produk lain; `empty`: tolak bila ada quant positif; berat; kapasitas produk/paket | [V] |
| `stock.picking.type` (batch) | `auto_batch`, `batch_group_by_partner/destination/src_loc/dest_loc`, `wave_group_by_product/category/location`, `wave_category_ids`, `wave_location_ids`, `batch_max_lines` (menghitung **move**), `batch_max_pickings`, `batch_auto_confirm` (default True). Constraint: `auto_batch` wajib punya minimal satu group-by, dan wave key ikut dihitung | [V] |
| Batch otomatis | `_find_auto_batch` hanya bila ada `batch_group_by_*`. Tanpa key itu, hanya wave yang terbentuk. Wave yang ada dicocokkan pada state `draft` bila `batch_auto_confirm=False` | [V] |
| `stock.picking.batch` | `is_wave`, `user_id`, `scheduled_date`, `state` `draft/in_progress/done/cancel`, `description`, `properties`; laporan diurutkan per `location_id.complete_name`; `stock.picking.batch_sequence` | [V] |
| Picking type umum | `reservation_method` `at_confirm/manual/by_date`, `create_backorder` `ask/always/never`, `use_create_lots`, `use_existing_lots`, `barcode` | [V] |
| `stock.quant` hitung | `inventory_quantity`, `inventory_quantity_set`, `inventory_diff_quantity`, `inventory_date`, `user_id`, `is_outdated`, `action_set_inventory_quantity`, `action_apply_inventory` (konflik → wizard) | [V] |
| Grup | `stock.group_stock_multi_locations`, `group_adv_location`, `group_tracking_lot`, `group_stock_lot_print_gs1`. **Tidak ada** grup storage category atau grup wave di 19.0 | [V] |
| Odoo 19 | `procurement.group` diganti `stock.reference` (`stock.picking.reference_ids`), paket = `stock.package` | [V] |

## 2. Fit-gap per kebutuhan

| # | Kebutuhan | Fit CE 19 (konfigurasi persis) | Gap (modul, lingkup minimal) | Referensi desain (bukan dependency) | Status |
|---|---|---|---|---|---|
| W-01 | Zona + bin DC, auto-locate per kategori | §3: zona di bawah `SMDDC/Stock`, bin ber-`storage_category_id`, dua rule per kategori: seq 5–10 `closest_location` ke bin, seq 20 fallback ke zona tanpa storage category | — (`efn_setup_supermarket` data + demo) | OCA `stock_storage_type` (wms, 16.0; 19.0 belum terlihat) — ide aturan per tipe lokasi | [V] |
| W-02 | Bin ringan di backroom outlet | Bin di bawah Zona Dry/Chiller/Freezer outlet (`storage_category_smd_outlet_bin`, `mixed`). Rule outlet lama diberi `closest_location` + fallback zona | — (demo + migrasi) | — | [V] |
| W-03 | Receiving/QC DC | `two_steps` tetap: Input = zona RCV/QC (barcode `SMDDC-RCV`). Supplier → Input, lalu storage Input → Stock memicu putaway. `three_steps` (Input → QC → Stock) tersedia bila QC terpisah (Q-SM50) | — | — | [V] |
| W-04 | Staging/dispatch lane per outlet | `Output/STG-SMD0N`. Rule B rute resupply outlet N: `location_dest_id` = lane. Rule A: `location_src_id` = lane | Fallback bila [B] gagal: `efn_wms` mengisi `location_dest_id` move pick dari `location_final_id.warehouse_id` → lane (field `stock.warehouse.efn_staging_location_id`) | — | [V] struktur, [B] runtime |
| W-05 | Wave per zona sumber | Pick type DC: `auto_batch=True`, `wave_group_by_location=True`, `wave_location_ids` = 6 zona, semua `batch_group_by_*=False`, `batch_auto_confirm=False`, `batch_max_lines=0` (placeholder Q-SM52) | — | — | [V] |
| W-06 | Wave per jadwal kirim/cut-off | Konfirmasi manual wave draft oleh supervisor = rilis (CE) | `efn_wms`: `stock.move.efn_delivery_date` + `efn_cutoff_at` (diisi dari proposal); key wave tambahan tanggal kirim; cron 5 menit merilis wave `draft` bila `min(efn_cutoff_at) <= now` → `action_confirm`. Wave tanpa cut-off (transfer manual) tetap manual | OCA `stock_release_channel` + `_cutoff` (stock-logistics-release-channel, 18.0; lisensi belum dicek) — konsep kanal rilis dengan jam cut-off | [V] CE; desain gap |
| W-07 | Urutan rute pick | Konvensi nama `ZONA-LORONG-BAY-LEVEL` (urut leksikal = urut jalan) + laporan batch CE | `efn_wms`: `stock.location.efn_pick_sequence` (Integer, 0 = ikut `complete_name`), dipakai aplikasi scan dan laporan | — | [V] |
| W-08 | Sortir ke lane per outlet | Move line pick sudah per outlet (picking per outlet). Tujuannya lane (W-04) | `efn_wms_scan` layar Staging: scan lane = konfirmasi. Tidak ada model baru | — | desain |
| W-09 | Aplikasi scan mobile | Fondasi: service `barcode`, ORM, `button_validate`, `action_confirm` batch, quant inventory | `efn_wms_scan` (§6) | OCA `shopfloor` (stock-logistics-shopfloor; branch 19.0 belum dicek) — skenario per layar; UX Levi's (screenshot menyusul) | [V] fondasi |
| W-10 | Parse GS1 (01/10/17/3103) saat scan | `barcode.nomenclature.parse_barcode` → `gs1_decompose_extended` (nomenklatur company SMD = GS1, fallback EFN Retail sudah di data) [V][R] | RPC tipis `efn_wms` `efn_scan_resolve(barcode, context)` → lokasi / produk / lot / qty / ED | — | [V] |
| W-11 | Cycle count per bin | `cyclic_inventory_frequency` per zona/bin, `stock.quant.inventory_quantity` + `action_apply_inventory` | Layar Count di `efn_wms_scan`; apply hanya supervisor (SoD) | OCA `stock_cycle_count` (18.0) | [V] field; [B] warisan frekuensi ke bin |
| W-12 | Assortment outlet → outlet satu langkah | Transit → outlet sudah dicek [R] | `efn_assortment`: perluas `_efn_assortment_violations` ke sumber gudang non-DC → gudang lain non-DC di PT ber-DC | — | [R] gap |
| W-13 | Assortment pada order online SMD | `efn_online_order` cek `free_qty` outlet [R]. Produk terlarang praktis stoknya 0 di outlet | Fase 1: **tanpa kode**. Fase 2 (opsional): filter katalog dengan alasan `denied/not_listed/missing_capability` saja (`supplier_region`/`dsd_only` bukan alasan jual). Cek lunak tanpa depends wajib, agar F&B tidak terseret | — | [R] |
| W-14 | Wave tidak memesan lot di bawah sisa umur minimum outlet | FEFO kategori [V G45] | `efn_expiry_monitor` (sudah di-spesifikasi G45 S-10, belum dibangun [R]): saring reservasi move DC→outlet | — | desain gap |
| W-15 | Kandang Alkohol & Impor Premium | Zona terpisah ALC/IMP, wave terpisah per zona, `user_id` wave = picker berwenang | Opsional `efn_wms`: hanya grup `group_wms_cage` boleh di-assign/validasi wave zona bertanda `efn_restricted` | — | [V] CE |
| W-16 | Kapasitas bin | `max_weight` + `allow_new_product`. Kapasitas per produk/paket (`capacity_ids`) setelah seed | Seed G48 wajib mengisi `product.weight`, bila tidak cek berat tidak bermakna | — | [V] |
| W-17 | Label bin dan lot | `stock.location.barcode`; grup `group_stock_lot_print_gs1` untuk label lot GS1 [V]. Laporan label lokasi CE [B nama] | — | — | [V]/[B] |
| W-18 | Produk impor dingin/beku yang ada di kategori Impor Premium | Rule per **produk** (`product_id`, seq 1) ke CHL/FRZ, diisi seed | — | — | [V] |

**Di luar lingkup G64:** replenishment bin pick dari stok cadangan (reserve → pick face), packing/pallet ID,
penjadwalan dock, slotting otomatis berbasis laju jual, dan KPI WMS di Insight (ETL nanti).

## 3. Desain lokasi DC, storage category, putaway

**Pohon lokasi DC** (kode = awal nama dan barcode `SMDDC-<kode>`; jumlah bin = PLACEHOLDER Q-SM48):
```
SMDDC (view)
├── Input  = RCV/QC (penerimaan; tanpa bin; tidak dihitung siklus)
├── Stock  (lot_stock_id; rule putaway dipasang di sini)
│   ├── DRY  Dry         → DRY-A-01-01 … DRY-D-10-04   (storage_category_smd_dc_dry)
│   ├── CHL  Chiller     → CHL-A-01-01 … CHL-A-06-03   (storage_category_smd_dc_chill)
│   ├── FRZ  Freezer     → FRZ-A-01-01 … FRZ-A-04-03   (storage_category_smd_dc_frozen)
│   ├── FRS  Fresh       → FRS-A-01 … FRS-A-08         (storage_category_smd_dc_fresh)
│   ├── ALC  Alcohol cage→ ALC-A-01-01 …               (storage_category_smd_dc_cage)
│   └── IMP  Imported Premium cage → IMP-A-01-01 …     (storage_category_smd_dc_cage)
└── Output = Dispatch
    └── STG-SMD01 … STG-SMD05 (lane per outlet; tanpa storage category)
```
- Zona dan kandang di bawah **Stock** agar ikut reservasi/valuasi. Lane di bawah Output agar barang di lane tidak
  dipesan ulang (Output bukan anak Stock).
- Format bin `ZONA-LORONG-BAY-LEVEL`, dengan bay dinomori searah jalur jalan. Hasilnya, urutan leksikal
  `complete_name` = urutan pick (W-07).

**Storage category** (nilai berat = PLACEHOLDER kg, Q-SM49):

| xmlid (`efn_setup_supermarket.`) | Nama | `allow_new_product` | `max_weight` |
|---|---|---|---|
| `storage_category_smd_dc_dry` | DC Dry bin | `same` (satu SKU per bin, multi-lot boleh) | 500 |
| `storage_category_smd_dc_chill` | DC Chiller bin | `same` | 300 |
| `storage_category_smd_dc_frozen` | DC Freezer bin | `same` | 300 |
| `storage_category_smd_dc_fresh` | DC Fresh crate | `mixed` (perputaran harian) | 200 |
| `storage_category_smd_dc_cage` | DC Cage bin | `same` | 300 |
| `storage_category_smd_outlet_bin` | Outlet backroom bin | `mixed` | 100 |

**Matriks putaway DC** (`location_in_id` = `SMDDC/Stock`, `company_id` = SMD). Setiap baris punya dua rule: rule
**bin** (`sublocation='closest_location'`, `storage_category_id` sesuai zona) dan rule **fallback** seq 20 ke zona
(`sublocation='no'`). Bila zona belum punya bin (DB nyata sebelum layout diisi), barang tetap masuk zona.

| Kategori (`product_category_smd_*`) | Zona | Seq bin | Catatan |
|---|---|---|---|
| `root` | — (tanpa rule) | — | Tetap di `Stock`. Produk salah kategori jadi terlihat (daftar pengecualian) |
| `fresh` (induk) | FRS | 10 | menangkap anak yang tidak punya rule sendiri |
| `fresh_vegetable`, `fresh_fruit` | FRS | 5 | |
| `fresh_meat`, `fresh_fish` | **CHL** | 5 | rantai dingin. Asumsi, Q-SM48 |
| `fresh_bakery` | FRS | 5 | |
| `dairy_chilled` | CHL | 10 | |
| `frozen` | FRZ | 10 | |
| `dry_grocery`, `beverage`, `snack`, `personal_care`, `household` | DRY | 10 | |
| `alcohol` | ALC | 10 | kandang |
| `imported_premium` | IMP | 10 | produk dingin/beku impor: rule per produk seq 1 (W-18) |

Seq 5 vs 10 memastikan rule kategori anak menang atas induk. Pencocokan kategori menelusuri induk [V G45]. Sumber
urutan adalah `_order` rule, bukan kedalaman kategori.

**Outlet (demo):** bin `RAK-D-01..02` di Zona Dry, `RAK-C-01` di Chiller, `RAK-F-01` di Freezer (SMD05 tanpa
Freezer; diperkecil saat implementasi 19.0.4.0.0 agar demo ringan, angka tetap Q-SM56). Zona Fresh tanpa bin. Rule lama outlet (Dry/Chiller/Freezer) diberi `closest_location` +
`storage_category_smd_outlet_bin`, ditambah fallback seq 20 ke zona. Bin mewarisi frekuensi hitung zonanya (diisi
eksplisit karena warisan belum terverifikasi). POS tetap menjual dari `child_of Stock` [R G45].

## 4. Konfigurasi CE persis (di luar §3)

| Objek | Field = nilai | Modul / file |
|---|---|---|
| `ir.module.module` | depends `stock_picking_batch` (menu Batch/Wave muncul tanpa grup tambahan [V]) | manifest `efn_setup_supermarket` |
| `SMDDC.pick_type_id` | `auto_batch=True`, `wave_group_by_location=True`, `wave_location_ids=[DRY,CHL,FRZ,FRS,ALC,IMP]`, `batch_group_by_partner/destination/src_loc/dest_loc=False`, `batch_auto_confirm=False`, `batch_max_lines=0`, `batch_max_pickings=0`, `create_backorder='always'` (PLACEHOLDER Q-SM53), `reservation_method='at_confirm'` (default) | `data/stock_wms_data.xml` (`<function write>`; perlu migrasi) |
| `SMDDC.out_type_id` (ship) | dibiarkan default (pengiriman per outlet = satu picking per outlet) | — |
| Rute resupply outlet N | rule B `location_dest_id` = `STG-SMD0N`; rule A `location_src_id` = `STG-SMD0N` (rule dicari lewat `route.supplied_wh_id`, `supplier_wh_id`, `picking_type_id`) | demo + migrasi |
| `stock.location` zona/bin/lane | `barcode`, `storage_category_id`, `cyclic_inventory_frequency` (Fresh 7, CHL 14, FRZ 30, DRY/ALC/IMP 30; PLACEHOLDER Q-SM10) | zona = data, bin/lane = demo |
| Nomenklatur | tetap GS1 + fallback (sudah di data) [R] | — |

**Prinsip data vs demo.**
- `data/`: struktur yang sudah diputuskan pemilik, yaitu storage category, 6 zona DC, putaway DC, dan konfigurasi wave.
- `demo/`: semua yang bergantung pada layout fisik atau outlet, yaitu bin DC, lane per outlet, bin outlet, rule
  rute resupply, dan rule outlet.
- DB nyata mengisi bin dari CSV import (runbook) setelah Q-SM48.
- Gunakan `<record>` ber-xmlid, bukan `<function create>`. Record noupdate yang xmlid-nya belum ada **dibuat** saat
  upgrade, sedangkan `<function>` tidak dijalankan.

## 5. Wave & cut-off: alur dan batas CE

```
approve proposal (efn_replenishment, sebelum cut-off)
  └─ action_replenish → move pick DC (Stock→STG-SMD0N) + ship (STG→transit)
       └─ _action_assign (FEFO, bin) → _auto_wave → wave DRAFT per zona [CE]
cut-off schedule tercapai
  └─ cron efn_wms: wave draft dengan min(efn_cutoff_at) ≤ now → action_confirm (in_progress) [GAP W-06]
       └─ baris yang di-reserve setelahnya masuk wave draft BARU (CE: hanya wave draft yang dicocokkan)
picker: wave per zona di efn_wms_scan → lane per outlet → validate wave
ship per outlet (STG-SMD0N→transit) → outlet receipt (Input) → storage (putaway bin outlet)
```
- **Yang ditutup CE:** pemecahan per zona, split picking/move otomatis (`_add_to_wave`), wave draft yang
  terakumulasi, dan laporan per lokasi [V].
- **Gap `efn_wms` (W-06), minimal:**
  1. `efn_replenishment._efn_create_supply_document` mengisi `efn_delivery_date` / `efn_cutoff_at` pada move DC yang
     baru dibuat. Metode itu sudah mencari move-nya [R]. Tambahkan hook kecil `_efn_supply_moves_created(moves)`.
  2. Override pengelompokan wave agar baris dengan `efn_delivery_date` berbeda tidak masuk wave yang sama. Titik
     override yang mungkin: `_auto_wave_lines_into_existing_waves` / `_auto_wave_lines_into_new_waves` [B; nama dari
     ringkasan source].
  3. Cron rilis.
- **Kenapa perlu:** cut-off berbeda per outlet. SMD05 punya lead 2 hari, jadi cut-off Dry SMD05 jatuh sehari lebih
  awal [R demo]. Tanpa W-06, rilis manual mencampur kiriman dua hari.
- **Fase 1 tanpa kode (bisa didemokan):** supervisor mengonfirmasi wave draft per zona pada jam cut-off.

## 6. `efn_wms_scan`: kebutuhan dari CE vs custom

Prinsip:
- Client action OWL (`ir.actions.client`, tag `efn_wms_scan.*`), menu di Inventory, hanya grup internal
  `efn_wms.group_wms_operator`.
- Hanya online (LAN outlet/DC, ERP internal). Tidak terekspos ke internet. TLS mengikuti ADR-022.
- Semua tulis lewat ORM dengan hak user, tanpa `sudo` di jalur operator.
- Logika bisnis di server (`efn_wms`). Klien hanya UI + service `barcode` CE.
- UX: satu tugas per layar, input scan-first, tombol besar, umpan balik suara/getar. Pola daftar tugas → langkah
  sesuai referensi Levi's (screenshot menyusul, Q-SM58).

| Layar | Data/aksi CE yang dipakai | Custom (server `efn_wms` / klien) |
|---|---|---|
| Receive (DC & outlet) | picking `incoming` `assigned`, `stock.move.line` (`lot_name`, `quantity`, `picked`), `button_validate` (bisa mengembalikan wizard backorder / `product_expiry.confirm_expiry_view` [V G45]) | `efn_scan_resolve` (GS1 01/10/17/3103 → produk, lot, ED, qty), penulis move line, adaptor hasil wizard → pilihan sederhana. Cek sisa umur minimum outlet tetap di `efn_expiry_monitor` [R] |
| Putaway | picking storage Input→Stock. `location_dest_id` move line = saran putaway CE | Scan bin = konfirmasi. Bila bin lain discan: validasi `child_of` Stock + `_check_can_be_used` sebelum menulis `location_dest_id` |
| Wave Pick per zona | `stock.picking.batch` `is_wave`, `in_progress`, `user_id`; `move_line_ids` | Urutan `efn_pick_sequence`, lalu `complete_name`. Agregasi per (bin, produk, lot) lintas outlet. Langkah scan lokasi → produk/lot GS1 → qty. Ganti lot di bin yang sama hanya bila tersedia dan lolos W-14. Short pick → qty kurang + alasan (`mail.message` di wave) |
| Staging | move line per outlet, tujuan lane (W-04) | Scan lane per outlet → tandai `picked`. Validasi wave (metode selesai batch CE [B nama]) |
| Cycle Count | `stock.quant` (`inventory_quantity`, `inventory_quantity_set`, `user_id`, `inventory_date`), `action_apply_inventory` | Daftar quant jatuh tempo per zona/bin, scan bin → produk/lot → qty (opsi blind count, Q-SM57). Apply hanya `stock.group_stock_manager` (SoD) |

Tidak perlu model baru untuk layar. Log scan (opsional) memakai chatter. Test UI = `HttpCase` tour.

## 7. Usulan pembagian modul

| Modul | Jenis | Depends | Isi | Urutan |
|---|---|---|---|---|
| `efn_setup_supermarket` 19.0.4.0.0 | data-only | + `stock_picking_batch`, `efn_wms` | §3–§4: storage category, zona DC, putaway DC (data); bin DC, lane, bin outlet, rule resupply, rule outlet (demo); migrasi §8 | 3 |
| **`efn_wms`** (baru, gap) | Python | `stock`, `stock_picking_batch`, `product_expiry`, `barcodes_gs1_nomenclature`, `efn_core`, `efn_replenishment` | `stock.move.efn_delivery_date`/`efn_cutoff_at`, key wave tanggal kirim, cron rilis (W-06); `stock.location.efn_pick_sequence` (W-07); fallback lane `stock.warehouse.efn_staging_location_id` hanya bila W-04 [B] gagal; RPC scan (`efn_scan_resolve`, `efn_scan_*` per layar); grup `group_wms_operator` / `group_wms_supervisor` (+ `group_wms_cage` opsional). Tanpa model ber-`company_id` baru (field menempel di model CE ber-company) | 1 |
| **`efn_wms_scan`** (baru, gap) | OWL | `efn_wms`, `web`, `barcodes` | 5 client action + menu + aset; tanpa model | 2 |
| `efn_assortment` 19.0.1.4.0 | perluasan | tetap | W-12 outlet → outlet | paralel |
| `efn_expiry_monitor` | perluasan | tetap | W-14 filter reservasi DC (G45 S-10) | paralel, sebelum pilot |
| `efn_replenishment` | perluasan kecil | tetap | hook `_efn_supply_moves_created` | dengan `efn_wms` |

**Kenapa dua modul baru, bukan satu:**
- Backend (`efn_wms`) bisa diuji dengan `TransactionCase` dan dipakai juga oleh laporan/cron tanpa aset UI.
- UI (`efn_wms_scan`) berubah cepat mengikuti UX Levi's.
- Konfigurasi tetap di `efn_setup_supermarket` karena khusus SMD. Tidak perlu `efn_setup_wms`.

`efn_wms` tidak boleh bergantung pada modul brand lama (SMD independen).

## 8. Migrasi (`efn_setup_supermarket/migrations/19.0.4.0.0/post-migrate.py`)

Semua file `noupdate`. Record ber-xmlid baru dibuat otomatis saat upgrade. Migrasi hanya menangani penulisan ke
record lama dan record tanpa xmlid:
1. Tulis konfigurasi wave di `SMDDC.pick_type_id`, hanya bila `auto_batch` masih False (jangan menimpa ubahan user).
2. DB demo:
   - rule rute resupply outlet → lane, hanya bila tujuan rule B masih `Output`;
   - rule putaway outlet lama (tanpa xmlid; cari per `location_in_id` + `category_id` + seq 10) → `closest_location`
     + storage category, dan buat fallback seq 20 bila belum ada.
3. Stok lama di `SMDDC/Stock` (seed G48 menaruh quant di Stock [R README]) **tidak dipindah otomatis**. Runbook:
   transfer internal Stock → Stock agar putaway menempatkannya ke bin, atau seed ulang. Seed harus diubah untuk menaruh
   quant di bin.
4. Idempoten. Hanya ORM `write`/`create`, tanpa SQL.

## 9. Daftar test (tag `efn`)

`efn_setup_supermarket` (`TransactionCase`):
- 6 zona DC + 6 storage category, dengan `max_weight > 0` di setiap category;
- setiap kategori SMD (kecuali root) punya rule bin + fallback, dengan zona sesuai matriks;
- putaway runtime:
  - produk Dairy → bin CHL pertama menurut nama;
  - bin `same` berisi produk lain dilewati;
  - zona tanpa bin → fallback zona;
  - Meat → CHL (seq 5 menang atas Fresh seq 10);
- pick type DC: flag wave persis, tanpa `batch_group_by_*`;
- demo:
  - rantai DC→SMD01: move pick bertujuan `STG-SMD01`, ship bersumber lane [menguji W-04 B];
  - outlet putaway → bin `RAK-*`;
  - SMD05 tanpa bin Freezer;
- migrasi 19.0.4.0.0 idempoten (jalan dua kali tanpa duplikat rule).

`efn_wms` (`TransactionCase`):
- dua proposal outlet berbeda di zona yang sama → satu wave draft; tanggal kirim beda → dua wave;
- cron sebelum cut-off tidak merilis, sesudahnya `in_progress`;
- baris setelah rilis masuk wave baru;
- `efn_scan_resolve`: GS1 (01)(10)(17), EAN-13, barcode lokasi, barcode tak dikenal → error netral;
- operator tanpa grup → AccessError;
- multi-company: operator PT lain tidak melihat wave SMD.

`efn_wms_scan` (`HttpCase` tour): receive → putaway → wave pick (short pick) → staging → validate; cycle count
tanpa hak apply.

`efn_assortment`: transfer outlet A → outlet B satu langkah berisi produk alkohol ke outlet tanpa izin → `blocked`,
tanpa override.

## 10. Risiko

| ID | Risiko | Mitigasi |
|---|---|---|
| R-O15 (usulan, belum di register `docs/01`) | Master lokasi/bin salah (nama tidak urut jalan, storage category atau berat kosong) → putaway jatuh ke fallback, rute pick acak | Test `max_weight > 0`; konvensi nama; fallback zona; laporan quant di `Stock` induk sebagai pengecualian |
| R-O14 (ada) | Restriksi bocor lewat outlet → outlet | W-12 sebelum pilot |
| R-L07 (ada) | Lot di bawah sisa umur minimum dikirim, atau rantai dingin putus (meat/fish di FRS) | W-14; meat/fish ke CHL; FEFO |
| R-T (usulan) | Override pengelompokan wave CE rapuh terhadap upgrade minor 19.0 | Override sesempit mungkin + test runtime W-06; fase 1 manual tetap tersedia |
| R-O16 (usulan) | Ketergantungan pada perangkat scan (FNC1/GS, wedge) | Q-SM55; uji katalog barcode (G45 §2) |

## 11. Pertanyaan klien (lanjut dari Q-SM47)

- **Q-SM48** Layout fisik DC: jumlah lorong/bay/level per zona, arah jalur jalan, bin rak vs palet. Meat/fish di
  Chiller atau ruang Fresh berpendingin? Default: angka placeholder §3, meat/fish → CHL.
- **Q-SM49** Kebijakan bin: satu SKU per bin (`same`) untuk Dry/Chiller/Freezer/kandang, dan berat maksimum per bin.
  Default: §3.
- **Q-SM50** QC penerimaan DC: satu zona RCV/QC (`two_steps`) atau lokasi QC terpisah (`three_steps`)? Siapa
  pemeriksanya? Default: `two_steps`.
- **Q-SM51** Rilis wave: otomatis tepat di cut-off, atau dengan offset (mis. +30 menit)? Atau manual supervisor?
  Default: otomatis di cut-off (setelah W-06). Fase 1 manual.
- **Q-SM52** Metode pick: pick per SKU lintas outlet lalu sortir (pick-and-sort), atau put-to-tote per outlet di
  troli? Batas baris per wave? Default: pick-and-sort, tanpa batas.
- **Q-SM53** Short pick: sisa jadi backorder ke wave berikutnya (`always`) atau dibatalkan (`never`), khusus fresh?
  Default: `always`, fresh ditinjau.
- **Q-SM54** Kandang Alkohol/Impor: siapa yang berwenang, dan perlu dual control? Default: grup khusus, tanpa dual
  control.
- **Q-SM55** Perangkat: model pemindai Android (wedge, dukungan FNC1→GS, ukuran layar) dan printer label bin (ZPL vs
  PDF). Default: wedge + PDF A4 label.
- **Q-SM56** Bin backroom outlet: zona mana dan berapa bin per outlet. Default: §3 demo.
- **Q-SM57** Cycle count: blind count? Siapa yang apply, dan toleransi selisih untuk auto-apply? Default: blind, apply
  supervisor, tanpa auto-apply.
- **Q-SM58** Screenshot WMS Levi's: alur/layar yang disukai (daftar tugas, konfirmasi lokasi, umpan balik). Dibutuhkan
  sebelum desain UI `efn_wms_scan`.

Q-SM7 (transfer antar outlet satu langkah vs transit) masih terbuka. W-12 menutup kedua jalur.

## 12. Belum terverifikasi

- Runtime semuanya (tidak ada Odoo yang dijalankan).
- Efek `location_dest_from_rule` pada move pick hasil rule B yang diubah (W-04). Field ini dikirim saat rute dibuat,
  tetapi definisinya tidak terbaca.
- Nama persis metode internal wave yang akan di-override, dan metode "validate" batch CE. Keduanya berasal dari
  ringkasan source, bukan kutipan utuh.
- Apakah `stock.quant.inventory_date` bin mewarisi frekuensi zona induk. Desain mengisi frekuensi di setiap bin.
- Laporan label barcode lokasi CE 19 (nama action).
- `_auto_wave` saat picking `partially_available`, dan perilakunya saat reservasi ulang setelah backorder.
- Referensi OCA: `stock_release_channel(_cutoff)` terlihat di 18.0; `stock_storage_type` dan `shopfloor` hanya dari
  pengetahuan versi lama (OCA/wms 18.0 dan 19.0 ada, tetapi daftar modulnya tidak terbaca). Lisensi tidak dicek.
  Cybrosys: tidak ada referensi yang diverifikasi. Tidak ada kode yang disalin.
