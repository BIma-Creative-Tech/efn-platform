"""Upgrade efn_setup_supermarket 19.0.3.x -> 19.0.4.0.0 (G64 WMS, fit-gap docs/fit-gap/G64_SMD_WMS.md §8).

Record ber-xmlid baru (storage category, zona DC, putaway DC; demo: bin DC, lane, bin outlet) DIBUAT otomatis saat
upgrade karena xmlid-nya belum ada (tools/convert.py, noupdate). Migrasi ini hanya menangani yang tidak bisa ditangani
record ber-xmlid, karena ``<function>`` di file ``noupdate`` hanya dijalankan saat install:

1. Picking type Pick DC (tanpa xmlid): konfigurasi wave per zona, hanya bila ``auto_batch`` masih False (ubahan pengguna
   tidak ditimpa). Nilai sama dengan ``<function>`` di ``data/stock_wms_data.xml``.
2. Hanya DB demo:
   - rule rute resupply outlet N (tanpa xmlid) -> lane ``STG-SMD0N``, hanya rule yang masih bertujuan/bersumber
     Output DC;
   - rule putaway outlet lama (tanpa xmlid, seq 10, ke Zona Dry/Chiller/Freezer): ``sublocation='no'`` ->
     ``closest_location`` + storage category bin outlet; fallback seq 20 ke zona dibuat bila belum ada.
3. Stok lama di ``SMDDC/Stock`` TIDAK dipindah (runbook: transfer internal Stock -> Stock agar putaway menaruhnya
   ke bin).

Idempoten: hanya ORM ``write``/``create`` dengan pengecekan kondisi, tanpa SQL. Aman dijalankan dua kali
(test ``test_g64_migration_idempotent``).
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

MODULE = "efn_setup_supermarket"
DC_ZONE_XMLIDS = tuple(f"location_smd_dc_{code}" for code in ("dry", "chl", "frz", "frs", "alc", "imp"))
OUTLET_CODES = tuple(f"smd0{i}" for i in range(1, 6))
OUTLET_BIN_ZONES = ("dry", "chiller", "freezer")

# Sama dengan <function> di data/stock_wms_data.xml (ubah keduanya bersamaan). wave_location_ids diisi saat jalan.
PICK_TYPE_WAVE_VALUES = {
    "auto_batch": True,
    "wave_group_by_location": True,
    "wave_group_by_product": False,
    "wave_group_by_category": False,
    "batch_group_by_partner": False,
    "batch_group_by_destination": False,
    "batch_group_by_src_loc": False,
    "batch_group_by_dest_loc": False,
    "batch_auto_confirm": False,
    "batch_max_lines": 0,
    "batch_max_pickings": 0,
}


def _ref(env, name):
    return env.ref(f"{MODULE}.{name}", raise_if_not_found=False)


def _configure_dc_pick_type(env, dc):
    pick_type = dc.pick_type_id
    if not pick_type or pick_type.auto_batch:
        return
    zones = env["stock.location"]
    for xmlid in DC_ZONE_XMLIDS:
        zones |= _ref(env, xmlid) or env["stock.location"]
    if len(zones) != len(DC_ZONE_XMLIDS):
        _logger.warning("efn_setup_supermarket 19.0.4.0.0: zona DC tidak lengkap, wave DC tidak dikonfigurasi")
        return
    pick_type.write({**PICK_TYPE_WAVE_VALUES, "wave_location_ids": [(6, 0, zones.ids)]})
    _logger.info("efn_setup_supermarket 19.0.4.0.0: wave per zona di picking type %s", pick_type.display_name)


def _route_rules_to_lanes(env, dc):
    output = dc.wh_output_stock_loc_id
    for code in OUTLET_CODES:
        outlet = _ref(env, f"warehouse_{code}")
        lane = _ref(env, f"location_smd_dc_stg_{code}")
        if not outlet or not lane:
            continue
        route = outlet.resupply_route_ids.filtered(lambda r: r.supplier_wh_id == dc)
        pick_rules = route.rule_ids.filtered(
            lambda r: r.picking_type_id == dc.pick_type_id and r.location_dest_id == output
        )
        ship_rules = route.rule_ids.filtered(
            lambda r: r.picking_type_id == dc.out_type_id and r.location_src_id == output
        )
        if pick_rules:
            pick_rules.write({"location_dest_id": lane.id, "location_dest_from_rule": True})
        if ship_rules:
            ship_rules.write({"location_src_id": lane.id})
        if pick_rules or ship_rules:
            _logger.info("efn_setup_supermarket 19.0.4.0.0: rute resupply %s -> lane %s", code, lane.name)


def _outlet_putaway_to_bins(env):
    Rule = env["stock.putaway.rule"]
    bin_category = _ref(env, "storage_category_smd_outlet_bin")
    if not bin_category:
        return
    for code in OUTLET_CODES:
        outlet = _ref(env, f"warehouse_{code}")
        if not outlet:
            continue
        for zone_key in OUTLET_BIN_ZONES:
            zone = _ref(env, f"location_{code}_{zone_key}")
            if not zone:
                continue
            rules = Rule.search(
                [
                    ("location_in_id", "=", outlet.lot_stock_id.id),
                    ("location_out_id", "=", zone.id),
                    ("category_id", "!=", False),
                    ("sequence", "=", 10),
                ]
            )
            legacy = rules.filtered(lambda r: r.sublocation == "no")
            if legacy:
                legacy.write({"sublocation": "closest_location", "storage_category_id": bin_category.id})
            for rule in rules:
                has_fallback = Rule.search_count(
                    [
                        ("location_in_id", "=", outlet.lot_stock_id.id),
                        ("location_out_id", "=", zone.id),
                        ("category_id", "=", rule.category_id.id),
                        ("sequence", "=", 20),
                    ]
                )
                if not has_fallback:
                    Rule.create(
                        {
                            "location_in_id": outlet.lot_stock_id.id,
                            "location_out_id": zone.id,
                            "category_id": rule.category_id.id,
                            "company_id": rule.company_id.id,
                            "sequence": 20,
                            "sublocation": "no",
                        }
                    )


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    dc = _ref(env, "warehouse_smd_dc")
    if not dc:
        return
    _configure_dc_pick_type(env, dc)

    module = env["ir.module.module"].search([("name", "=", MODULE)], limit=1)
    if not module.demo:
        return
    _route_rules_to_lanes(env, dc)
    _outlet_putaway_to_bins(env)
