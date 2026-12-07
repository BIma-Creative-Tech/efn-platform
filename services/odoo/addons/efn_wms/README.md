# efn_wms — WMS backend SMD (wave per tanggal kirim, urutan pick, resolver scan)

**Tujuan.** Gap backend fit-gap `docs/fit-gap/G64_SMD_WMS.md` (efn-odoo-functional) untuk DC supermarket SMD:
W-06 (wave per jadwal kirim + rilis saat cut-off), W-07 (urutan rute pick), W-10 (resolver scan barcode/GS1 untuk
aplikasi `efn_wms_scan` yang menyusul). Konfigurasi zona/bin/putaway/wave CE ada di `efn_setup_supermarket`, bukan di
sini. Modul ini generik (tidak bergantung pada data/modul brand lama).

**ADR.** ADR-052 (*Proposed*, belum disetujui klien), ADR-031 (tanpa modul pihak ketiga/Enterprise), ADR-045 (DC satu
PT). Lisensi LGPL-3.

## Isi

| Bagian | Model / metode | Catatan |
|---|---|---|
| W-06 tanggal kirim | `stock.move.efn_delivery_date`, `efn_cutoff_at` | Diisi dari `efn.replenishment.proposal` (`delivery_date`, `cutoff_at`): konteks `efn_wms_delivery_date`/`efn_wms_cutoff_at` saat `_efn_create_supply_document` (nilai ada sejak move dibuat, sebelum `_auto_wave` CE) + hook `_efn_supply_moves_created` (penulis otoritatif). Move beda tanggal tidak di-merge (`_prepare_merge_moves_distinct_fields`) |
| W-06 key wave | `stock.move.line._is_potential_existing_wave_extra`, `_is_new_potential_line_extra` | Hook ekstensi CE `stock_picking_batch` 19.0: baris hanya masuk wave dengan tanggal kirim yang sama. Deskripsi wave + "Kirim YYYY-MM-DD" |
| W-06 rilis | cron `EFN WMS: rilis wave draft saat cut-off` (5 menit) → `stock.picking.batch._cron_efn_release_waves` | Wave `draft` yang cut-off paling awal ≤ sekarang → `action_confirm` CE (`in_progress`). Wave tanpa cut-off tidak disentuh (rilis manual). Field tampilan `efn_delivery_date`/`efn_cutoff_at` di form wave |
| W-07 urutan pick | `stock.location.efn_pick_sequence` | Default dari nama `ZONA-LORONG-BAY[-LEVEL]`: lorong (A=1.., atau angka) × 1.000.000 + bay × 1.000 + level; 0 = ikut `complete_name`. Bisa diubah manual; dihitung ulang saat nama berubah. `stock.picking.batch._efn_pick_lines()` / `stock.move.line._efn_sorted_for_pick()` |
| W-10 scan | `stock.location.efn_scan_resolve(barcode)` (RPC, allowlist SEC-58 di `efn_core/tests/test_rpc_surface.py`) | Urutan: barcode lokasi → nama paket → barcode produk persis → GS1 (01/02, 10/21, 17, 30/37/310x, 414/410/413, 00) via `barcode.nomenclature.parse_barcode` company → nama lot unik. Hasil `{type, location, package, product, lot, lot_name, quantity, expiration_date}` |
| Grup | `efn_wms.group_wms_operator` (implies Inventory User), `efn_wms.group_wms_supervisor` (implies Operator) | Satu privilege "EFN WMS" (widget hak akses Odoo 19) |
| W-09 RPC layar (19.0.1.1.0) | `efn_scan_*` di model CE (tabel di bawah) | Untuk `efn_wms_scan` (spesifikasi `docs/design/efn-wms-scan.md` §6) |
| Alasan operator | `efn.wms.reason` (`kind` putaway/short_pick/skip/count/receive_over, `code`, `needs_note`, `company_id` kosong = semua PT) | Data `data/efn_wms_scan_data.xml`; Inventory > Configuration > Alasan WMS Scan (Inventory Administrator) |
| Kebijakan | `ir.config_parameter` `efn_wms.backorder_default` (`backorder`, Q-SM53), `efn_wms.lot_change_allowed` (`false`, W-14), `efn_wms.over_receipt_tolerance_pct` (`0`), `efn_wms.blind_count` (`true`, Q-SM57; hanya `false`/`0` mematikan) | Dikirim ke klien sebagai `config` |

Field menempel di model CE ber-company, sehingga ACL dan record rule multi-company CE berlaku
(`stock_picking_batch_multicompany_rule`, rule `stock.move`/`stock.location`). Satu-satunya model baru,
`efn.wms.reason`, punya `ir.model.access.csv` (Operator baca, Inventory Administrator penuh) + rule "bersama atau PT
sendiri". `efn_scan_resolve` mencari dengan hak user pemanggil (tanpa `sudo`) **dan** membatasi ke `env.company`;
barcode PT lain atau tak dikenal → `{"type": "unknown"}` netral.

### RPC layar scan (W-09)

Semua: grup WMS Operator (review/apply hitung: `stock.group_stock_manager`), hak user tanpa sudo untuk data bisnis
(sudo hanya membaca `ir.config_parameter`), record dibatasi `company_id = env.company` (PT lain → `not_found` netral),
galat `UserError`/`AccessError` berawalan `efn_wms:<kode> — `, respons berisi `server_time`. Keputusan yang butuh
pilihan operator dikembalikan sebagai `{ok: False, code: ...}` (bukan galat). Semua terdaftar di allowlist SEC-58
`efn_core/tests/test_rpc_surface.py`.

| Model | RPC | Logika CE yang dipakai |
|---|---|---|
| `stock.location` | `efn_scan_home()`, `efn_scan_override_reasons(kind)` | penghitung per tugas, hak, `config` |
| `stock.picking` | `efn_scan_receive_list(limit, offset, search)`, `efn_scan_receive_open(picking_id=None, barcode=None)`, `efn_scan_receive_set(picking_id, product_id, quantity, move_id=None, lot_name=None, expiration_date=None, mode='set'\|'add')`, `efn_scan_receive_validate(picking_id, backorder=None\|'create'\|'none', accept_expired=False)` | move line `lot_id`/`lot_name`/`expiration_date`/`quantity`/`picked`; `button_validate` + `skip_backorder` + `picking_ids_not_to_backorder`; wizard ED product_expiry → `pending_choice` (`skip_expired` setelah diterima); toleransi terima lebih; penolakan assortment |
| `stock.move.line` | `efn_scan_putaway_list(picking_id=None)`, `efn_scan_putaway_confirm(move_line_id, location_id, quantity=None, reason_code=None, note=None, version=None)` | baris internal Input → Stock; saran = `location_dest_id` (putaway CE); bin lain: `child_of` tujuan move + `_check_can_be_used` → `override_required` sampai alasan; simpan sebagian = baris sisa baru; validasi otomatis bila semua baris disimpan |
| `stock.picking.batch` | `efn_scan_pick_waves(zone=None)`, `efn_scan_pick_claim(batch_id)`, `efn_scan_pick_next(batch_id)`, `efn_scan_pick_confirm(batch_id, step_id, location_id, product_id, quantity, lot_id=None, lot_name=None, short_reason_code=None, note=None, lot_override=False, version=None)`, `efn_scan_pick_skip(batch_id, step_id, reason_code, note=None)`, `efn_scan_stage_list(batch_id)`, `efn_scan_stage_confirm(batch_id, move_line_ids, lane_id)`, `efn_scan_stage_close(batch_id)` | langkah = (lokasi, produk, lot) urut `efn_pick_sequence` (lewati → `efn_pick_skip_seq` ke akhir); lot = reservasi CE (FEFO bila strategi kategori FEFO); short = qty baris dikurangi + alasan di chatter wave; staging = `efn_staged` + lane `child_of` tujuan baris; tutup = `action_done` CE + backorder per tipe operasi/kebijakan |
| `stock.quant` | `efn_scan_count_list(zone=None)`, `efn_scan_count_submit(location_id, lines, empty=False)`, `efn_scan_count_review(location_id)`, `efn_scan_count_apply(location_id)` | `create` mode inventaris CE (`inventory_quantity`, tanpa apply), quant tak terhitung = 0; apply = `action_apply_inventory` hanya Inventory Administrator yang bukan pengirim hitungan (`efn_wms:sod_self_apply`) |

Field tambahan `stock.move.line`: `efn_pick_skip_seq` (Integer), `efn_staged` (Boolean).

`efn_replenishment` 19.0.1.2.2 menambah hook kosong `_efn_supply_moves_created(moves)` (perubahan minimal).

## Risiko yang dimitigasi / dicatat

- Kiriman dua tanggal tercampur dalam satu wave saat rilis (fit-gap §5, SMD05 lead 2 hari) → key wave + cron.
- R-O15 (usulan): rute pick acak bila nama bin tidak urut → `efn_pick_sequence` + konvensi nama.
- **R-T (usulan) override CE rapuh**: dua hook `_is_*_extra` dan `_get_auto_wave_description` adalah titik ekstensi
  di `stock_picking_batch/models/stock_move_line.py` 19.0 (diverifikasi di source 23 Nov 2026). Bila upgrade minor
  mengubahnya, `tests/test_wave.py` gagal. Fase 1 manual (supervisor mengonfirmasi wave draft) tetap tersedia.
- Kebocoran data antar-PT lewat scan → company-scoped, tanpa sudo, hasil netral.
- **SEC-G64-02 (19.0.1.1.1)** fraud stok (usulan R-F): `efn_scan_count_apply` menolak bila ada quant di bin yang
  `user_id`-nya (pengirim hitungan, diisi `efn_scan_count_submit`) = user yang menerapkan → `efn_wms:sod_self_apply`;
  supervisor lain boleh. Catatan: blind count adalah kontrol UX, bukan batas keamanan — operator yang memegang
  `stock.group_stock_user` tetap bisa membaca `stock.quant.quantity` lewat RPC CE standar.
- **SEC-G64-06 (19.0.1.1.1)** wave dirilis lebih awal karena cut-off disuntik user (R-T, usulan): `efn_delivery_date` /
  `efn_cutoff_at` hanya diisi jalur server. Penanda `efn_wms.supply_dates` di `cr.cache` (tidak bisa dikirim lewat RPC)
  dipasang hanya di `efn.replenishment.proposal._efn_create_supply_document` + hook `_efn_supply_moves_created`.
  Konteks `efn_wms_*` tanpa penanda diabaikan; `write` yang mengubah nilai tanpa penanda/sudo →
  `efn_wms:readonly_field`; `create` dengan nilai eksplisit oleh user biasa hanya menerima pasangan (tanggal kirim,
  cut-off) yang sudah ada di move company yang sama (jalur salinan CE: backorder `_split`/`copy_data`, retur,
  duplikat — CE membuat move itu sebagai user, bukan sudo). Stock Manager **tidak** dikecualikan (koreksi tanggal
  lewat usulan replenishment atau shell sudo).

## Cara uji manual

1. Pasang modul; Inventory > Configuration > Operation Types > pick DC: *Automatic Batches* + *Wave: Location* (zona),
   *Auto-confirm* mati (atau pakai data `efn_setup_supermarket`).
2. Setujui dua usulan replenishment outlet dengan tanggal kirim berbeda (atau buat transfer pick dengan field
   tanggal kirim lewat shell) → *Check Availability* → Inventory > Operations > Wave Transfers: dua wave draft, deskripsi
   memuat "Kirim <tanggal>".
3. Settings > Technical > Scheduled Actions > "EFN WMS: rilis wave draft saat cut-off" → *Run Manually* setelah cut-off
   → wave menjadi *In progress*; transfer baru tanggal sama masuk wave draft baru.
4. Lokasi `DRY-A-01-02` → field *Urutan pick (EFN)* = 1001002.
5. Sebagai user grup WMS Operator, panggil `stock.location.efn_scan_resolve` (mis. dari shell) dengan barcode lokasi,
   EAN-13, dan string GS1 `01<GTIN14>17<YYMMDD>10<LOT>`.

## Batasan / belum

- Belum dijalankan di Odoo 19 nyata oleh penulis (tanpa shell); test ada di `tests/`.
- Wave yang sudah terbentuk sebelum tanggal kirim terisi (konteks hilang di jalur procurement) tidak dipecah ulang;
  hanya log WARNING.
- Cron tidak memakai offset cut-off (Q-SM51) dan tidak menunggu baris yang belum dipesan (stok kurang) — baris itu
  masuk wave draft berikutnya setelah tersedia.
- Fallback lane staging `stock.warehouse.efn_staging_location_id` (W-04 [B]) **tidak** dibangun; menunggu hasil uji
  `efn_setup_supermarket` atas rule resupply ke `STG-SMD0N`.
- Grup kandang alkohol/impor `group_wms_cage` (W-15, opsional) belum dibangun.
- RPC layar (19.0.1.1.0) belum dijalankan di Odoo 19 nyata oleh penulis; perilaku runtime yang diasumsikan dari source
  19.0: `stock.move.line.create` mereservasi qty (simpan sebagian), batch `action_done` meneruskan context backorder ke
  `button_validate`, backorder wave tidak tetap di wave yang divalidasi.
- `_compute_next_inventory_date` CE 19 menggeser tanggal lewat ke besok saat dihitung ulang; keterlambatan bin dihitung
  dari `last_inventory_date` + frekuensi.
- Short pick tidak memecah baris; baris yang dikurangi bisa direservasi ulang oleh scheduler CE (langkah baru di rute).
- Hitung stok: quant berpaket di bin yang sama dengan produk terhitung tanpa paket tidak dinolkan (v1).
- `recount_needed` selalu `false` (ambang hitung ulang belum diputuskan, Q-SM57); staging parsial belum.
- W-14 (filter sisa umur minimum outlet) belum: ganti lot hanya cek `removal_date` + stok bebas di bin, dan default
  dimatikan. Supervisor belum punya hak khusus selain implied Operator (tutup wave = Operator, sesuai hak CE).
- Urutan pick tidak mengubah `_order` CE `stock.move.line` (sengaja, agar tidak memengaruhi modul lain); hanya
  dipakai lewat `_efn_pick_lines`.

## Referensi desain (ADR-031)

OCA `stock_release_channel` / `stock_release_channel_cutoff` (stock-logistics-release-channel, 18.0) — konsep kanal
rilis dengan jam cut-off; OCA `shopfloor` — konsep resolver scan per layar. Lisensi tidak dicek; tidak ada kode yang
disalin, tidak ada dependency.
