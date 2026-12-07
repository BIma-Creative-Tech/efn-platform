# ruff: noqa: F821, E501
# Jalankan (efn-prod gladi lokal; lihat docs/runbooks/demo-supermarket-seed.md §9 G64):
#   $DC exec -T odoo odoo shell -c /etc/odoo/odoo.conf -d efn_odoo --no-http < scripts/dev/seed_demo_wms.py
# Uji tanpa menyimpan apa pun (semua tahap jalan, lalu rollback):
#   $DC exec -T -e SMD_WMS_DRY_RUN=1 odoo odoo shell -c /etc/odoo/odoo.conf -d efn_odoo --no-http < scripts/dev/seed_demo_wms.py
"""G64 seed demo WMS PT Supermarket Demo (SMD). Idempoten, tanpa PII, HANYA data SMD.

Fit-gap docs/fit-gap/G64_SMD_WMS.md, ADR-052 (Proposed), ADR-045 (Proposed). Tidak memakai modul/data migrasi brand
lama atau ESB (keputusan pemilik proyek 20 Nov 2026): semua record dicari lewat xmlid demo efn_setup_supermarket dan
produk ``default_code`` berprefiks ``SMD-`` hasil scripts/dev/seed_demo_supermarket.py.

Prasyarat: efn_setup_supermarket >= 19.0.4.0.0 DENGAN demo (zona DC, bin DRY-A-01-01.., lane STG-SMD01..05, putaway,
wave per zona di Pick DC) + efn_wms terpasang; seed G48 (produk SMD-, stok DC) sudah dijalankan.

Tahap (setiap tahap di-commit; gagal di tengah -> perbaiki, jalankan ulang; yang sudah selesai dilewati):
  1 berat produk     : product.product SMD- dengan weight 0 -> berat sintetis (ukuran di nama "5 kg"/"600 ml", selain
                       itu per kelompok kode SKU, pola KIND_BASE seed G48). Maks 25 kg/satuan (< max_weight storage
                       category terkecil 100 kg).
  2 relokasi ke bin  : quant SMD yang berada LANGSUNG di SMDDC/Stock -> satu transfer internal DC Stock -> Stock per
                       produk (origin DEMO-SMD-WMS-RELOCATE), tujuan baris = putaway CE (_get_putaway_strategy: bin
                       closest_location + storage category; penuh -> fallback zona). Lot dipertahankan per baris (FEFO
                       tetap berlaku saat pick). Produk diurutkan dari total berat teringan agar bin "same" terisi
                       sebanyak mungkin produk. Idempoten: hanya quant di Stock root yang diproses.
  3 wave             : pick DC terbuka (<= 3 hari) tanpa wave -> action_assign (auto-wave CE per zona + tanggal kirim
                       efn_wms). Bila tidak ada pick DC terbuka: usulan replenishment untuk 2 jadwal kirim (SMD01 Dry
                       Grocery, SMD02 Frozen) x 2 tanggal kirim berikutnya -> disetujui lewat action_efn_approve sebagai
                       kepala toko outlet (jalur efn_wms mengisi efn_delivery_date/efn_cutoff_at). Lalu maks 2 wave
                       ditandai selesai (confirm -> semua baris picked + di lane -> action_done batch), minimal 2 wave
                       dibiarkan terbuka. Waktu wave selesai: create_date wave & batas (scheduled_date) di-UPDATE SQL agar
                       lead time & on-time di mart punya variasi (satu tepat waktu, satu terlambat). Penanda:
                       ir.config_parameter efn_seed_smd.g64_waves_done (id wave).
  4 grup WMS         : efn_setup_supermarket.user_smd_supervisor_ops -> efn_wms.group_wms_supervisor;
                       efn_setup_supermarket.user_smd_buyer_dc -> efn_wms.group_wms_operator (lihat catatan SoD runbook).

Parameter env: SMD_WMS_DRY_RUN=1 -> tanpa commit, rollback di akhir (urutan sequence Odoo tetap maju).

Fakta Odoo 19.0 yang dipakai (source github.com/odoo/odoo/tree/19.0, dibaca 23 Nov 2026):
- stock.location._get_putaway_strategy(product, quantity=0, package=None, packaging=None, additional_qty=None):
  tanpa rule cocok -> lokasi itu sendiri; _check_can_be_used: "same" menolak bin berisi/menunggu produk lain, berat
  max_weight < forecast_weight + product.weight * qty ditolak.
- stock.move.line.create: location_dest_id yang diberikan dipertahankan; baris ber-move dengan quantity > 0
  mereservasi quant (lokasi/lot/paket/pemilik baris) kecuali move bypass reservasi.
- stock_picking_batch: stock.move._action_assign -> move_line_ids._auto_wave(); baris eligible bila picking
  'assigned', qty > 0, belum di wave, picking type _is_auto_wave_grouped; batch_auto_confirm=False -> hanya wave draft
  yang dicocokkan. stock.picking.batch.action_done -> pickings.button_validate (picking kosong dilepas dari wave).
- product.product.weight: Float tersimpan (bukan compute).
"""

import math
import os
import re
from datetime import timedelta
from time import monotonic

from odoo import Command, fields

TAG = "[DEMO SUPERMARKET] G64"
MODULE = "efn_setup_supermarket"
REQUIRED_MODULES = ("efn_setup_supermarket", "efn_wms")
RELOCATE_ORIGIN = "DEMO-SMD-WMS-RELOCATE"
WAVES_DONE_PARAM = "efn_seed_smd.g64_waves_done"
COMMIT_EVERY = 20  # produk per commit di tahap 2
MAX_UNIT_WEIGHT = 25.0  # kg per satuan; storage category terkecil (bin outlet) 100 kg
# Kelompok kode SKU seed G48 (SMD-<KODE>-NNNN) -> berat per satuan (kg) bila ukuran tidak terbaca dari nama.
KIND_WEIGHT = {
    "VEG": 0.25,
    "FRU": 0.5,
    "MEA": 1.0,
    "FIS": 1.0,
    "BAK": 0.3,
    "DAI": 0.4,
    "FRZ": 0.6,
    "DRY": 0.8,
    "BEV": 0.5,
    "SNK": 0.15,
    "PER": 0.3,
    "HOU": 0.8,
    "ALC": 0.6,
    "IMP": 0.4,
}
DEFAULT_WEIGHT = 0.5
SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", re.IGNORECASE)
SIZE_TO_KG = {"kg": 1.0, "g": 0.001, "l": 1.0, "ml": 0.001}
PACKAGING_FACTOR = 1.05
# Tahap 3: (xmlid outlet, sufiks xmlid kategori jadwal) -> zona DC berbeda (DRY, FRZ) agar wave per zona terlihat.
WAVE_SCHEDULES = (("warehouse_smd01", "dry_grocery"), ("warehouse_smd02", "frozen"))
DATES_PER_SCHEDULE = 2
LINES_PER_PROPOSAL = 6
OPEN_PICK_DAYS = 3
WAVES_TO_FINISH = 2
MIN_OPEN_WAVES = 2
# Wave selesai ke-i: (lead time menit dari wave dibuat, terlambat?) -> variasi metrik lead time / on-time.
DONE_PROFILE = ((95, False), (210, True))
VALIDATE_CTX = {"skip_backorder": True, "skip_expired": True, "skip_sms": True, "tracking_disable": True}

summary = {}


def say(msg):
    print("SEED", msg, flush=True)


def abort(msg):
    print("SEED ABORT", msg, flush=True)
    raise SystemExit(2)


DRY_RUN = (os.environ.get("SMD_WMS_DRY_RUN") or "").strip() in ("1", "true", "yes")


def checkpoint():
    if not DRY_RUN:
        env.cr.commit()


def run_stage(label, func, *args):
    started = monotonic()
    say(f"== {label}: mulai")
    result = func(*args)
    checkpoint()
    say(f"== {label}: selesai ({monotonic() - started:.1f} s){'' if DRY_RUN else ', commit'}")
    return result


# ---------------------------------------------------------------- prasyarat
_installed = set(
    env["ir.module.module"]
    .sudo()
    .search([("name", "in", list(REQUIRED_MODULES)), ("state", "=", "installed")])
    .mapped("name")
)
_missing = [m for m in REQUIRED_MODULES if m not in _installed]
if _missing:
    abort(f"modul belum terpasang: {', '.join(_missing)}")
if not env.ref(f"{MODULE}.location_smd_dc_bin_dry_a_01_01", raise_if_not_found=False):
    abort(f"bin demo DC tidak ada: {MODULE} harus >= 19.0.4.0.0 DENGAN demo data (upgrade -u {MODULE})")

_admin = env.ref("base.user_admin")
_company = env.ref(f"{MODULE}.company_smd")
if _company not in _admin.company_ids:
    _admin.sudo().write({"company_ids": [Command.link(_company.id)]})
# Admin (bukan OdooBot) dengan company SMD saja, pola seed G48.
env = env(user=_admin.id, context=dict(env.context, allowed_company_ids=[_company.id], tz="Asia/Jakarta"))
company = env.ref(f"{MODULE}.company_smd")
dc = env.ref(f"{MODULE}.warehouse_smd_dc")
stock = dc.lot_stock_id
pick_type = dc.pick_type_id
if not (pick_type.auto_batch and pick_type.wave_group_by_location and pick_type.wave_location_ids):
    abort(f"Pick DC {pick_type.display_name} belum dikonfigurasi wave per zona (migrasi {MODULE} 19.0.4.0.0)")
if not dc.int_type_id:
    abort("DC tanpa picking type internal (int_type_id)")
kg = env.ref("uom.product_uom_kgm")
say(f"company {company.name} id={company.id}; DC {dc.code}; dry_run={'ya' if DRY_RUN else 'tidak'}")


def smd_products(extra_domain=None):
    domain = [("default_code", "=like", "SMD-%"), ("company_id", "=", company.id)]
    return env["product.product"].search(domain + (extra_domain or []), order="default_code")


def zone_of(location):
    """(zona, is_bin): zona = anak langsung Stock DC yang memuat ``location``; (False, False) bila Stock root/di luar."""
    ids = [int(x) for x in (location.parent_path or "").strip("/").split("/") if x]
    if stock.id not in ids or ids[-1] == stock.id:
        return env["stock.location"], False
    pos = ids.index(stock.id)
    return env["stock.location"].browse(ids[pos + 1]), len(ids) > pos + 2


def zone_code(zone):
    return (zone.name or "?").split(" ")[0] if zone else "Stock"


# ---------------------------------------------------------------- tahap 1: berat produk
def unit_weight(product):
    if product.uom_id == kg:
        return 1.0
    match = SIZE_RE.search(product.name or "")
    if match:
        value = float(match.group(1).replace(",", ".")) * SIZE_TO_KG[match.group(2).lower()] * PACKAGING_FACTOR
    else:
        parts = (product.default_code or "").split("-")
        value = KIND_WEIGHT.get(parts[1] if len(parts) > 2 else "", DEFAULT_WEIGHT)
    return round(min(max(value, 0.01), MAX_UNIT_WEIGHT), 2)


def stage_weights():
    products = smd_products([("weight", "=", 0)])
    by_weight = {}
    for product in products:
        weight = unit_weight(product)
        by_weight[weight] = by_weight.get(weight, env["product.product"]) | product
    for weight, group in by_weight.items():
        group.write({"weight": weight})
    total = len(smd_products())
    summary["berat"] = f"{len(products)} produk diberi berat (dari {total} SKU SMD), {len(by_weight)} nilai berbeda"
    say(summary["berat"])


# ---------------------------------------------------------------- tahap 2: relokasi Stock root -> bin/zona
def root_quants():
    quants = env["stock.quant"].search(
        [
            ("location_id", "=", stock.id),
            ("quantity", ">", 0),
            ("product_id.default_code", "=like", "SMD-%"),
            ("company_id", "=", company.id),
        ]
    )
    by_product = {}
    for quant in quants:
        free = quant.quantity - quant.reserved_quantity
        if free > 1e-6:
            by_product.setdefault(quant.product_id, []).append((quant, free))
    return by_product


def relocate_product(product, rows):
    """Satu transfer internal Stock -> Stock; baris per quant (lot) ke tujuan putaway CE. Mengembalikan tujuan."""
    total = sum(free for _quant, free in rows)
    dest = stock._get_putaway_strategy(product, quantity=total)
    if dest == stock:
        return dest  # tanpa rule putaway (kategori di luar matriks) -> biarkan di Stock
    picking = (
        env["stock.picking"]
        .with_context(tracking_disable=True, mail_create_nolog=True)
        .create(
            {
                "picking_type_id": dc.int_type_id.id,
                "location_id": stock.id,
                "location_dest_id": stock.id,
                "company_id": company.id,
                "origin": RELOCATE_ORIGIN,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": total,
                            "product_uom": product.uom_id.id,
                            "location_id": stock.id,
                            "location_dest_id": stock.id,
                            "company_id": company.id,
                        }
                    )
                ],
            }
        )
    )
    picking.action_confirm()
    if picking.move_line_ids:
        # Reservasi otomatis (at_confirm) bisa mengambil quant di bin; yang dipindah hanya quant Stock root.
        picking.do_unreserve()
    move = picking.move_ids
    env["stock.move.line"].create(
        [
            {
                "move_id": move.id,
                "picking_id": picking.id,
                "company_id": company.id,
                "product_id": product.id,
                "product_uom_id": product.uom_id.id,
                "location_id": stock.id,
                "location_dest_id": dest.id,
                "lot_id": quant.lot_id.id,
                "package_id": quant.package_id.id,
                "owner_id": quant.owner_id.id,
                "quantity": free,
                "picked": True,
            }
            for quant, free in rows
        ]
    )
    result = picking.with_context(**VALIDATE_CTX, picking_ids_not_to_backorder=picking.ids).button_validate()
    if isinstance(result, dict) or picking.state != "done":
        raise ValueError(f"transfer {picking.name} tidak selesai (state {picking.state})")
    return picking.move_line_ids[:1].location_dest_id or dest


def stage_relocate():
    by_product = root_quants()
    order = sorted(by_product, key=lambda p: (sum(f for _q, f in by_product[p]) * p.weight, p.default_code))
    stats = {}
    skipped = failed = done = 0
    for n, product in enumerate(order, start=1):
        try:
            with env.cr.savepoint():
                dest = relocate_product(product, by_product[product])
        except Exception as exc:  # satu produk gagal tidak menghentikan relokasi lain
            failed += 1
            say(f"PERINGATAN relokasi {product.default_code}: {type(exc).__name__}: {exc}")
            continue
        if dest == stock:
            skipped += 1
            continue
        done += 1
        zone, is_bin = zone_of(dest)
        entry = stats.setdefault(zone_code(zone), {"bin": 0, "zona": 0})
        entry["bin" if is_bin else "zona"] += 1
        if n % COMMIT_EVERY == 0:
            checkpoint()
            say(f"relokasi: {n}/{len(order)} produk")
    per_zone = ", ".join(f"{z}: bin {v['bin']} / zona {v['zona']}" for z, v in sorted(stats.items())) or "-"
    summary["relokasi"] = (
        f"{done} produk dipindah ({per_zone}); tanpa rule putaway {skipped}; gagal {failed}; "
        f"quant Stock root tersisa {len(root_quants())} produk"
    )
    say(summary["relokasi"])
    stock_summary()


def stock_summary():
    quants = env["stock.quant"].search(
        [
            ("location_id", "child_of", stock.id),
            ("quantity", ">", 0),
            ("product_id.default_code", "=like", "SMD-%"),
            ("company_id", "=", company.id),
        ]
    )
    stats = {}
    for quant in quants:
        zone, is_bin = zone_of(quant.location_id)
        entry = stats.setdefault(zone_code(zone), {"bin": set(), "zona": set()})
        entry["bin" if is_bin else "zona"].add(quant.product_id.id)
    text = ", ".join(f"{z}: {len(v['bin'])} SKU di bin, {len(v['zona'])} SKU di zona" for z, v in sorted(stats.items()))
    summary["stok_dc_per_zona"] = text or "-"
    say(f"stok DC per zona: {summary['stok_dc_per_zona']}")


# ---------------------------------------------------------------- tahap 3: wave
def open_dc_picks():
    since = fields.Datetime.now() - timedelta(days=OPEN_PICK_DAYS)
    return env["stock.picking"].search(
        [
            ("picking_type_id", "=", pick_type.id),
            ("company_id", "=", company.id),
            ("state", "in", ("confirmed", "waiting", "assigned")),
            ("scheduled_date", ">=", since),
        ]
    )


def next_delivery_dates(schedule, count):
    """Tanggal kirim berikutnya yang cut-off-nya masih >= 1 jam di depan (approval tidak langsung expired)."""
    limit = fields.Datetime.now() + timedelta(hours=1)
    start = (fields.Datetime.now() + timedelta(hours=7)).date()
    days = []
    for offset in range(0, 21):
        day = start + timedelta(days=offset)
        if schedule._efn_runs_on(day) and schedule._efn_cutoff_at(day) > limit:
            days.append(day)
            if len(days) == count:
                break
    return days


def proposal_lines(schedule, index):
    """Baris usulan sintetis: SKU SMD kategori jadwal yang lolos assortment outlet dan punya stok bebas di DC."""
    outlet = schedule.warehouse_id
    Assortment = env["efn.assortment.line"]
    candidates = smd_products([("categ_id", "child_of", schedule.product_group.id)]).with_context(location=stock.id)
    usable = []
    for product in candidates:
        if product.free_qty < 4 or not Assortment._efn_assortment_allowed(product, outlet)[0]:
            continue
        usable.append(product)
    if not usable:
        return []
    start = (index * LINES_PER_PROPOSAL) % len(usable)
    chosen = (usable[start:] + usable[:start])[:LINES_PER_PROPOSAL]
    lines = []
    for product in chosen:
        if product.uom_id == kg:
            qty = max(0.5, math.floor(min(product.free_qty * 0.15, 10.0) * 2) / 2.0)
        else:
            qty = float(max(1, min(int(product.free_qty * 0.15), 24)))
        lines.append({"product_id": product.id, "qty": qty})
    return lines


def ensure_proposals():
    """Usulan untuk WAVE_SCHEDULES x DATES_PER_SCHEDULE; 'proposed' yang sudah ada (mis. dari forecast-worker)
    disetujui apa adanya, yang belum ada dibuat sintetis lalu disetujui sebagai kepala toko outlet."""
    Proposal = env["efn.replenishment.proposal"].sudo().with_company(company).with_context(tracking_disable=True)
    Line = env["efn.replenishment.proposal.line"].sudo()
    counts = {"dibuat": 0, "disetujui": 0, "sudah_ada": 0, "gagal": 0}
    for outlet_xmlid, categ_suffix in WAVE_SCHEDULES:
        outlet = env.ref(f"{MODULE}.{outlet_xmlid}")
        categ = env.ref(f"{MODULE}.product_category_smd_{categ_suffix}")
        schedule = (
            env["efn.delivery.schedule"]
            .sudo()
            .search(
                [
                    ("company_id", "=", company.id),
                    ("warehouse_id", "=", outlet.id),
                    ("product_group", "=", categ.id),
                    ("active", "=", True),
                ],
                limit=1,
            )
        )
        head = env.ref(f"{MODULE}.user_{outlet.code.lower()}_store_head", raise_if_not_found=False)
        if not schedule or not head:
            say(f"PERINGATAN jadwal/kepala toko {outlet.code} {categ_suffix} tidak ada -> dilewati")
            continue
        for index, day in enumerate(next_delivery_dates(schedule, DATES_PER_SCHEDULE)):
            rec = Proposal.search([("schedule_id", "=", schedule.id), ("delivery_date", "=", day)], limit=1)
            if rec and rec.state != "proposed":
                counts["sudah_ada"] += 1
                say(f"usulan {rec.name}: sudah ada (state {rec.state}) -> dilewati")
                continue
            try:
                with env.cr.savepoint():
                    if not rec:
                        lines = proposal_lines(schedule, index)
                        if not lines:
                            raise ValueError("tidak ada SKU dengan stok bebas DC yang lolos assortment")
                        rec = Proposal.create(
                            {
                                "company_id": company.id,
                                "warehouse_id": outlet.id,
                                "supply_warehouse_id": dc.id,
                                "schedule_id": schedule.id,
                                "delivery_date": day,
                                "cutoff_at": schedule._efn_cutoff_at(day),
                                "state": "proposed",
                                "note": f"{TAG} usulan demo WMS (seed)",
                            }
                        )
                        Line.create(
                            [
                                {
                                    "proposal_id": rec.id,
                                    "product_id": ln["product_id"],
                                    "forecast_qty": ln["qty"],
                                    "qty_need": ln["qty"],
                                    "on_hand": 0.0,
                                    "in_transit": 0.0,
                                    "qty_proposed": ln["qty"],
                                    "qty_approved": ln["qty"],
                                    "reason_codes": "",
                                }
                                for ln in lines
                            ]
                        )
                        counts["dibuat"] += 1
                    result = rec.with_user(head).action_efn_approve()
                    if isinstance(result, dict) or rec.state != "approved":
                        raise ValueError(f"tidak disetujui (state {rec.state}; lewat cut-off?)")
                counts["disetujui"] += 1
                say(f"usulan {rec.name}: disetujui sebagai {head.name}, pick {rec.picking_id.name or '-'}")
            except Exception as exc:
                counts["gagal"] += 1
                say(f"PERINGATAN usulan {outlet.code} {categ_suffix} {day}: {type(exc).__name__}: {exc}")
    summary["usulan"] = ", ".join(f"{k} {v}" for k, v in counts.items())


def assign_unwaved(pickings):
    """action_assign untuk pick DC tanpa wave: stock.move._action_assign -> _auto_wave CE (juga untuk picking yang sudah
    'assigned'). Picking yang tidak punya move terbuka dilewati (action_assign 19.0 melempar UserError)."""
    todo = pickings.filtered(
        lambda p: not p.batch_id.is_wave and p.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
    )
    if todo:
        todo.action_assign()
    return todo


def dc_waves(states):
    return env["stock.picking.batch"].search(
        [
            ("is_wave", "=", True),
            ("picking_type_id", "=", pick_type.id),
            ("company_id", "=", company.id),
            ("state", "in", states),
        ]
    )


def finish_wave(wave, profile):
    if wave.state == "draft":
        wave.action_confirm()
    lines = wave.move_line_ids.filtered(lambda ml: ml.state not in ("done", "cancel") and ml.quantity > 0)
    if not lines:
        raise ValueError("wave tanpa baris ter-reservasi")
    lines.write({"picked": True, "efn_staged": True})
    ctx = dict(VALIDATE_CTX, picking_ids_not_to_backorder=wave.picking_ids.ids)
    result = wave.with_context(**ctx).action_done()
    if isinstance(result, dict) or wave.state != "done":
        raise ValueError(f"wave tidak selesai (state {wave.state})")
    done_at = max(p.date_done for p in wave.picking_ids if p.state == "done" and p.date_done)
    lead_min, late = profile
    deadline = done_at - timedelta(minutes=30) if late else done_at + timedelta(minutes=45)
    env.flush_all()
    # Sintetis untuk demo metrik mart (fact_sm_wms_picking): created_at = create_date wave, batas = scheduled_date.
    env.cr.execute(
        "UPDATE stock_picking_batch SET create_date = %s, scheduled_date = %s WHERE id = %s",
        (done_at - timedelta(minutes=lead_min), deadline, wave.id),
    )
    env.cr.execute("UPDATE stock_picking SET scheduled_date = %s WHERE batch_id = %s", (deadline, wave.id))
    env.invalidate_all()


def stage_waves():
    opened = open_dc_picks()
    if not opened:
        say("tidak ada pick DC terbuka -> usulan replenishment demo")
        ensure_proposals()
        opened = open_dc_picks()
    assigned = assign_unwaved(opened)
    say(f"pick DC terbuka: {len(opened)}, action_assign: {len(assigned)}")
    unwaved = open_dc_picks().filtered(lambda p: not p.batch_id.is_wave)
    no_date = opened.move_ids.filtered(lambda m: m.state not in ("done", "cancel") and not m.efn_delivery_date)
    if unwaved:
        say(f"pick DC tanpa wave (stok belum ter-reservasi / di luar zona): {len(unwaved)}")
    if no_date:
        say(f"PERINGATAN {len(no_date)} move pick DC tanpa efn_delivery_date (bukan dari usulan; wave tanpa tanggal)")

    param = env["ir.config_parameter"].sudo()
    done_ids = [int(x) for x in (param.get_param(WAVES_DONE_PARAM) or "").split(",") if x.strip().isdigit()]
    open_waves = dc_waves(("draft", "in_progress")).sorted(lambda w: (w.efn_delivery_date or fields.Date.today(), w.id))
    todo = min(WAVES_TO_FINISH - len(done_ids), len(open_waves) - MIN_OPEN_WAVES)
    finished = 0
    for wave in open_waves[: max(todo, 0)]:
        profile = DONE_PROFILE[len(done_ids) % len(DONE_PROFILE)]
        try:
            with env.cr.savepoint():
                finish_wave(wave, profile)
        except Exception as exc:
            say(f"PERINGATAN wave {wave.name}: {type(exc).__name__}: {exc}")
            continue
        done_ids.append(wave.id)
        param.set_param(WAVES_DONE_PARAM, ",".join(str(i) for i in done_ids))
        finished += 1
        say(
            f"wave {wave.name} ({wave.description or '-'}) selesai; profil lead {profile[0]} menit, terlambat={profile[1]}"
        )
    states = {}
    for wave in dc_waves(("draft", "in_progress", "done")):
        states[wave.state] = states.get(wave.state, 0) + 1
    summary["wave"] = (
        f"diselesaikan sekarang {finished}, total diselesaikan seed {len(done_ids)}; wave Pick DC per state {states}"
    )
    say(summary["wave"])
    for wave in dc_waves(("draft", "in_progress")):
        say(f"  wave terbuka {wave.name}: {wave.state}, {wave.description or '-'}, {len(wave.move_line_ids)} baris")


# ---------------------------------------------------------------- tahap 4: grup WMS
def stage_groups():
    result = []
    for user_xmlid, group_xmlid in (
        ("user_smd_supervisor_ops", "efn_wms.group_wms_supervisor"),
        ("user_smd_buyer_dc", "efn_wms.group_wms_operator"),
    ):
        user = env.ref(f"{MODULE}.{user_xmlid}", raise_if_not_found=False)
        if not user:
            result.append(f"{user_xmlid}: TIDAK ADA")
            continue
        user = user.sudo()
        if user.has_group(group_xmlid):
            result.append(f"{user_xmlid}: sudah {group_xmlid}")
            continue
        user.write({"group_ids": [Command.link(env.ref(group_xmlid).id)]})
        result.append(f"{user_xmlid}: + {group_xmlid}")
    summary["grup"] = "; ".join(result)
    say(summary["grup"])


# ---------------------------------------------------------------- eksekusi
_started = monotonic()
run_stage("1 berat produk", stage_weights)
run_stage("2 relokasi stok DC ke bin", stage_relocate)
run_stage("3 wave", stage_waves)
run_stage("4 grup WMS", stage_groups)
say(f"== RINGKASAN ({monotonic() - _started:.1f} s)")
for _key, _value in summary.items():
    say(f"  {_key}: {_value}")
if DRY_RUN:
    env.cr.rollback()
    print("SEED_DONE (DRY_RUN: semua perubahan di-rollback)", flush=True)
else:
    print("SEED_DONE", flush=True)
