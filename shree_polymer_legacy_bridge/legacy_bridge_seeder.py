"""
Legacy Bridge Seeder

Creates the Legacy Sync Mapping DocType with transformation fields,
and seeds mappings for MIXING_PROCESS, MASTER_BATCH_MIXING, FINAL_BATCH_MIXING
and COMPOUND_INSPECTION, COMPOUND_DEVIATION, BLANKING_DC_ENTRY, and WORK_PLANNING.

Run: bench --site [site] execute shree_polymer_legacy_bridge.legacy_bridge_seeder.run
"""

import frappe
import json


def run():
    print("🔧 Setting up Legacy Bridge...")

    # 1. Create transformation custom fields on Legacy Sync Mapping Field
    create_transformation_fields()

    # 2. Seed mappings
    seed_mixing_process_mapping("MIXING_PROCESS")
    seed_mixing_process_mapping("MASTER_BATCH_MIXING")
    seed_mixing_process_mapping("FINAL_BATCH_MIXING")
    seed_compound_inspection_mapping()
    seed_compound_deviation_mapping()
    seed_sheeting_process_mapping()
    seed_cut_bit_transfer_mapping()
    seed_blanking_dc_entry_mapping()
    seed_work_planning_mapping()
    seed_inspection_entry_mappings()
    seed_blank_bin_issue_mapping()
    seed_moulding_production_entry_mapping()
    seed_deflash_dispatch_mapping()
    seed_deflash_receiving_mapping()

    frappe.db.commit()
    print("✅ Legacy Bridge setup complete!")


def create_transformation_fields():
    """Add value_map, condition, transform fields to mapping child table."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field

    fields = [
        ("Legacy Sync Mapping Field", "value_map", "Code",
         "JSON: {'old_value': 'new_value'} for value transformations"),
        ("Legacy Sync Mapping Field", "condition", "Small Text",
         "Python expression to evaluate (context available)"),
        ("Legacy Sync Mapping Field", "transform", "Code",
         "Python code to compute value, use 'context' dict"),
    ]

    for parent, fieldname, fieldtype, description in fields:
        if not frappe.db.exists("Custom Field", f"{parent}-{fieldname}"):
            create_custom_field(parent, {
                "fieldname": fieldname,
                "label": fieldname.replace("_", " ").title(),
                "fieldtype": fieldtype,
                "description": description
            })
            print(f"  ✅ Added {fieldname} field")
        else:
            print(f"  ⚠️  {fieldname} already exists")


def seed_mixing_process_mapping(process_code="MIXING_PROCESS"):
    """Seed MIXING_PROCESS/MASTER_BATCH_MIXING/FINAL_BATCH_MIXING → Delivery Challan Receipt mapping."""

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": process_code,
            "console_process_code": process_code,
            "legacy_doctype": "Delivery Challan Receipt",
            "is_active": 1
        })
        is_new_mixing = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.set("field_mappings", [])

    # Header field mappings
    header_mappings = [
        {"console_field": "reference_id", "legacy_field": "reference_id"},
        {"console_field": "mix_barcode", "legacy_field": "bridge_mix_barcode"},
        {"console_field": "stock_entry_data.posting_date", "legacy_field": "dc_receipt_date"},
        {"console_field": "stock_entry_data.posting_time", "legacy_field": "mixing_time"},
        {"console_field": "config.source_warehouse", "legacy_field": "source_warehouse"},

        # inward_material_type: Use metadata.item_group directly to avoid "Master Batch Mixing" rejected value
        {"console_field": "metadata.item_group", "legacy_field": "inward_material_type",
         "default_value": "Compound"},
    ]

    # Child table mappings
    child_mappings = [
        {"console_field": "stock_entry_data.consumption_items.item_code", "legacy_field": "item_code",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},

        # scan_barcode: use mix_barcode; fall back to batch_no when mix_barcode is absent
        # (e.g. MB items received from Ops inventory without a physical SPP barcode scan)
        {"console_field": "stock_entry_data.consumption_items.mix_barcode", "legacy_field": "scan_barcode",
         "is_child_table": 1, "child_table_fieldname": "dc_items",
         "transform": "_value or batch_no or ''"},

        {"console_field": "stock_entry_data.consumption_items.qty", "legacy_field": "qty",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},
        {"console_field": "stock_entry_data.consumption_items.batch_no", "legacy_field": "batch_no",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},
        {"console_field": "stock_entry_data.consumption_items.spp_batch_number", "legacy_field": "spp_batch_number",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},
        {"console_field": "stock_entry_data.fg_item", "legacy_field": "item_to_manufacture",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},
        {"console_field": "config.operation", "legacy_field": "operation",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},
        {"console_field": None, "legacy_field": "dc_no", "default_value": "",
         "is_child_table": 1, "child_table_fieldname": "dc_items"},
    ]

    for m in header_mappings + child_mappings:
        mapping.append("field_mappings", m)

    if locals().get("is_new_mixing"):
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print(f"  ✅ {process_code} mapping seeded")


def seed_moulding_production_entry_mapping():
    """Seed MOULDING_PRODUCTION_ENTRY → legacy Moulding Production Entry mapping.

    The Console MPE payload mirrors the legacy MPE field names almost 1:1, so the
    mapping is mostly pass-through. The legacy controller then re-runs the full
    moulding transaction (inspection-qty check, real warehouse-stock check,
    make_stock_entry) — i.e. it requires a live legacy upstream (Line Inspection +
    real compound stock + un-consumed bins) for the lot, exactly like the legacy
    screen does today.
    """
    code = "MOULDING_PRODUCTION_ENTRY"
    if not frappe.db.exists("Legacy Sync Mapping", code):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": code,
            "console_process_code": code,
            "legacy_doctype": "Moulding Production Entry",
            "is_active": 1,
        })
        is_new = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", code)
        mapping.set("field_mappings", [])
        is_new = False

    header_mappings = [
        {"console_field": "reference_id", "legacy_field": "reference_id"},
        {"console_field": "scan_lot_number", "legacy_field": "scan_lot_number"},
        {"console_field": "operator", "legacy_field": "operator"},
        {"console_field": "employee", "legacy_field": "employee"},
        {"console_field": "weight", "legacy_field": "weight"},
        {"console_field": "purged_compound", "legacy_field": "purged_compound", "default_value": 0},
        {"console_field": "compound_leakage", "legacy_field": "compound_leakage", "default_value": 0},
        {"console_field": "number_of_lifts", "legacy_field": "number_of_lifts"},
        {"console_field": "no_of_running_cavities", "legacy_field": "no_of_running_cavities"},
        {"console_field": "curing_time", "legacy_field": "curing_time", "default_value": 60},
        {"console_field": "production_item", "legacy_field": "item_to_produce"},
        {"console_field": "mould_reference", "legacy_field": "mould_reference"},
        {"console_field": "compound", "legacy_field": "compound"},
        {"console_field": "spp_batch_number", "legacy_field": "spp_batch_number"},
        {"console_field": "batch_no", "legacy_field": "batch_no"},
        {"console_field": "moulding_date", "legacy_field": "moulding_date"},
        {"console_field": "job_card", "legacy_field": "job_card"},
        {"console_field": "batch_details", "legacy_field": "batch_details",
         # legacy batch_details is a Long Text the controller json.loads(); the
         # Console payload carries it as a list, so serialise it here.
         "transform": "_value if isinstance(_value, str) else json.dumps(_value)"},
    ]

    # Balance-bin child table (legacy validate requires at least one).
    ct = {"is_child_table": 1, "child_table_fieldname": "balance_bins"}
    child_mappings = [
        {"console_field": "balance_bins.bin_code", "legacy_field": "bin_code", **ct},
        {"console_field": "balance_bins.bin_barcode", "legacy_field": "bin_barcode", **ct},
        {"console_field": "balance_bins.bin_name", "legacy_field": "bin_name", **ct},
        {"console_field": "balance_bins.weight_of_balance_bin", "legacy_field": "weight_of_balance_bin", **ct},
        {"console_field": "balance_bins.bin_weight", "legacy_field": "bin_weight", **ct},
        {"console_field": "balance_bins.net_weight", "legacy_field": "net_weight", **ct},
        {"console_field": "balance_bins.compound_consumed", "legacy_field": "compound_consumed", **ct},
    ]

    for m in header_mappings + child_mappings:
        mapping.append("field_mappings", m)

    if is_new:
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print(f"  ✅ {code} mapping seeded")


def seed_deflash_dispatch_mapping():
    """Seed DEFLASH_DISPATCH → legacy Deflashing Despatch Entry mapping.

    Console is single-lot, so the flat payload maps to ONE legacy child row in
    the `items` table. The legacy leg keeps the per-vendor warehouse (warehouse_id
    = the scanned vendor); Ops uses the single warehouse + dimension instead.
    """
    code = "DEFLASH_DISPATCH"
    if not frappe.db.exists("Legacy Sync Mapping", code):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": code,
            "console_process_code": code,
            "legacy_doctype": "Deflashing Despatch Entry",
            "is_active": 1,
        })
        is_new = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", code)
        mapping.set("field_mappings", [])
        is_new = False

    header_mappings = [
        {"console_field": "reference_id", "legacy_field": "reference_id"},
        {"console_field": "posting_date", "legacy_field": "posting_date"},
    ]
    ct = {"is_child_table": 1, "child_table_fieldname": "items"}
    child_mappings = [
        {"console_field": "legacy_dispatch_items.lot_number", "legacy_field": "lot_number", **ct},
        {"console_field": "legacy_dispatch_items.item", "legacy_field": "item", **ct},
        {"console_field": "legacy_dispatch_items.qty", "legacy_field": "qty", **ct},
        {"console_field": "legacy_dispatch_items.batch_no", "legacy_field": "batch_no", **ct},
        {"console_field": "legacy_dispatch_items.spp_batch_no", "legacy_field": "spp_batch_no", **ct},
        {"console_field": "legacy_dispatch_items.source_warehouse_id", "legacy_field": "source_warehouse_id", **ct},
        {"console_field": "legacy_dispatch_items.warehouse_id", "legacy_field": "warehouse_id", **ct},
        {"console_field": "legacy_dispatch_items.warehouse_code", "legacy_field": "warehouse_code", **ct},
    ]

    for m in header_mappings + child_mappings:
        mapping.append("field_mappings", m)

    if is_new:
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print(f"  ✅ {code} mapping seeded")


def seed_deflash_receiving_mapping():
    """Seed DEFLASH_RECEIVING → legacy Deflashing Receipt Entry mapping.

    Flat single-lot doc; the legacy controller re-runs create_work_order +
    make_stock_entry (Manufacture + scrap), so it needs a live legacy upstream
    (BOM, vendor stock) — same isolation caveat as the other Manufacture legs.
    """
    code = "DEFLASH_RECEIVING"
    if not frappe.db.exists("Legacy Sync Mapping", code):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": code,
            "console_process_code": code,
            "legacy_doctype": "Deflashing Receipt Entry",
            "is_active": 1,
        })
        is_new = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", code)
        mapping.set("field_mappings", [])
        is_new = False

    header_mappings = [
        {"console_field": "reference_id", "legacy_field": "reference_id"},
        {"console_field": "posting_date", "legacy_field": "posting_date"},
        {"console_field": "scan_deflashing_vendor", "legacy_field": "scan_deflashing_vendor"},
        {"console_field": "scan_lot_number", "legacy_field": "scan_lot_number"},
        {"console_field": "lot_number", "legacy_field": "lot_number"},
        {"console_field": "item", "legacy_field": "item"},
        {"console_field": "batch_no", "legacy_field": "batch_no"},
        {"console_field": "spp_batch_no", "legacy_field": "spp_batch_number"},
        {"console_field": "product_weight", "legacy_field": "product_weight"},
        {"console_field": "scrap_weight", "legacy_field": "scrap_weight"},
        {"console_field": "qty", "legacy_field": "qty"},
    ]
    for m in header_mappings:
        mapping.append("field_mappings", m)

    if is_new:
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print(f"  ✅ {code} mapping seeded")


def seed_compound_inspection_mapping():
    """Seed COMPOUND_INSPECTION → Compound Inspection mapping with transformations."""

    if not frappe.db.exists("Legacy Sync Mapping", "COMPOUND_INSPECTION"):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": "COMPOUND_INSPECTION",
            "console_process_code": "COMPOUND_INSPECTION",
            "legacy_doctype": "Compound Inspection",
            "is_active": 1
        })
        is_new_compound = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", "COMPOUND_INSPECTION")
        mapping.set("field_mappings", [])

    # Warehouse transformation: Console warehouse → Legacy warehouse
    warehouse_map = json.dumps({
        "Compound Inspection - SPP INDIA": "U3-Store - SPP INDIA"
    })

    # Header field mappings
    header_mappings = [
        {"console_field": "compound_inspection_data.scan_compound", "legacy_field": "scan_compound"},
        # Operator mapping - console sends operator_id
        {"console_field": "compound_inspection_data.operator_id", "legacy_field": "scan_employee"},
        {"console_field": "compound_inspection_data.operator_id", "legacy_field": "operator_id"},
        {"console_field": "compound_inspection_data.operator_name", "legacy_field": "operator_name"},
        {"console_field": "compound_inspection_data.batch_no", "legacy_field": "batch_no"},
        {"console_field": "compound_inspection_data.compound_ref", "legacy_field": "compound_ref"},
        {"console_field": "compound_inspection_data.posting_date", "legacy_field": "posting_date"},
        {"console_field": "compound_inspection_data.batch_qty", "legacy_field": "qty"},
        {"console_field": "compound_inspection_data.cavity_no", "legacy_field": "cavity_no"},
        {"console_field": "compound_inspection_data.dc_receipt_id", "legacy_field": "dc_receipt_id"},
        # Warehouse transformation
        {"console_field": "compound_inspection_data.source_warehouse", "legacy_field": "source_warehouse",
         "value_map": warehouse_map},
        {"console_field": "compound_inspection_data.scan_approver", "legacy_field": "scan_approver"},
    ]

    # QC readings - observed values, OOR flags, AND spec ranges (min/max required by legacy CI validation)
    qc_mappings = [
        {"console_field": "compound_inspection_data.hardness_observed", "legacy_field": "hardness_observed"},
        {"console_field": "compound_inspection_data.no_enough_hardness", "legacy_field": "no_enough_hardness"},
        {"console_field": "compound_inspection_data.min_hardness",       "legacy_field": "min_hardness"},
        {"console_field": "compound_inspection_data.max_hardness",       "legacy_field": "max_hardness"},

        {"console_field": "compound_inspection_data.sg_observed",        "legacy_field": "sg_observed"},
        {"console_field": "compound_inspection_data.no_enough_sg",       "legacy_field": "no_enough_sg"},
        {"console_field": "compound_inspection_data.sg_min",             "legacy_field": "sg_min"},
        {"console_field": "compound_inspection_data.sg_max",             "legacy_field": "sg_max"},

        {"console_field": "compound_inspection_data.ts2_observed",       "legacy_field": "ts2_observed"},
        {"console_field": "compound_inspection_data.no_enough_ts2",      "legacy_field": "no_enough_ts2"},
        {"console_field": "compound_inspection_data.ts2_min",            "legacy_field": "ts2_min"},
        {"console_field": "compound_inspection_data.ts2_max",            "legacy_field": "ts2_max"},

        {"console_field": "compound_inspection_data.tc_90_observed",     "legacy_field": "tc_90_observed"},
        {"console_field": "compound_inspection_data.no_enough_tc90",     "legacy_field": "no_enough_tc90"},
        {"console_field": "compound_inspection_data.tc_90_min",          "legacy_field": "tc_90_min"},
        {"console_field": "compound_inspection_data.tc_90_max",          "legacy_field": "tc_90_max"},
    ]

    # Quality approver (only when Accepted)
    approver_mappings = [
        {"console_field": "compound_inspection_data.status", "legacy_field": "quality_approver_readings",
         "condition": "compound_inspection_data.get('status') == 'Accepted'"},
        {"console_field": "compound_inspection_data.quality_approver_id", "legacy_field": "scan_quality_approver",
         "condition": "compound_inspection_data.get('status') == 'Accepted'"},
    ]

    for m in header_mappings + qc_mappings + approver_mappings:
        mapping.append("field_mappings", m)

    if locals().get("is_new_compound"):
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print("  ✅ COMPOUND_INSPECTION mapping seeded")


def seed_compound_deviation_mapping():
    """Seed COMPOUND_DEVIATION → Compound Inspection mapping on the Bridge site.

    Field population is entirely handled by populate_compound_deviation_fields()
    which is called after the mapping engine runs.  The mapping record only needs
    to declare the correct legacy_doctype so the bridge creates the right doc type.

    Mapping rules (enforced in populate function, NOT via field_mappings):
      • scan_compound  ← payload.compound_deviation_data.mix_barcode
      • batch_no       ← resolved via Stock Entry Detail (spp_batch_number → mix_barcode fallback)
      • stock_id       ← SE parent name
      • source_warehouse ← U3-Store - SPP INDIA (via WAREHOUSE_MAP)
      • scan_quality_approver / quality_approver_name ← approver_id / approver_name
      • All QC readings  ← quality_inspection_data.readings[]
    """
    process_code = "COMPOUND_DEVIATION"

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.new_doc("Legacy Sync Mapping")
        mapping.name = process_code
        mapping.console_process_code = process_code
        mapping.legacy_doctype = "Compound Inspection"
        mapping.is_active = 1
        mapping.insert(ignore_permissions=True)
        print(f"  🆕 {process_code} mapping created")
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.legacy_doctype = "Compound Inspection"
        mapping.is_active = 1
        # field_mappings intentionally empty — populate function handles everything
        mapping.set("field_mappings", [])
        mapping.save(ignore_permissions=True)
        print(f"  ✅ {process_code} mapping updated")


def seed_sheeting_process_mapping():
    """Seed SHEETING_PROCESS → Material Transfer mapping."""
    process_code = "SHEETING_PROCESS"

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": process_code,
            "console_process_code": process_code,
            "legacy_doctype": "Material Transfer",
            "is_active": 1
        })
        is_new = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.set("field_mappings", [])
        is_new = False

    # Header field mappings
    mappings = [
        {"console_field": "operator", "legacy_field": "employee"},
        {"console_field": "stock_entry_data.posting_date", "legacy_field": "transfer_date"},
        {"console_field": None, "legacy_field": "material_transfer_type",
         "default_value": "Transfer Compound to Sheeting Warehouse"},
        {"console_field": "config.legacy_source_warehouse", "legacy_field": "source_warehouse",
         "value_map": json.dumps({"Compound - SPP": "U3-Store - SPP INDIA"}),
         "default_value": "U3-Store - SPP INDIA"},
        {"console_field": "config.legacy_target_warehouse", "legacy_field": "target_warehouse",
         "default_value": "Sheeting Warehouse - SPP INDIA"},

        # Child Table: batches
        {"console_field": "items.mix_barcode", "legacy_field": "scan_barcode",
         "is_child_table": 1, "child_table_fieldname": "batches"},
        {"console_field": "items.item_code", "legacy_field": "item_code",
         "is_child_table": 1, "child_table_fieldname": "batches"},
        {"console_field": "items.qty", "legacy_field": "qty",
         "is_child_table": 1, "child_table_fieldname": "batches"},
        {"console_field": "items.spp_batch_number", "legacy_field": "spp_batch_no",
         "is_child_table": 1, "child_table_fieldname": "batches"},

        # Child Table: sheeting_clip
        {"console_field": "sheeting_clip.sheeting_clip", "legacy_field": "sheeting_clip",
         "is_child_table": 1, "child_table_fieldname": "sheeting_clip"},
    ]

    for m in mappings:
        mapping.append("field_mappings", m)

    if is_new:
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print("  ✅ SHEETING_PROCESS mapping seeded")


def seed_cut_bit_transfer_mapping():
    """Seed CUT_BIT_TRANSFER → Cut Bit Transfer mapping."""
    process_code = "CUT_BIT_TRANSFER"

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "name": process_code,
            "console_process_code": process_code,
            "legacy_doctype": "Cut Bit Transfer",
            "is_active": 1
        })
        is_new = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.set("field_mappings", [])
        is_new = False

    # Header mappings
    mappings = [
        {"console_field": "reference_id", "legacy_field": "stock_entry_reference"},
        {"console_field": "operator", "legacy_field": "employee"},
        {"console_field": "cut_bit_item", "legacy_field": "cut_bit_item"},
        {"console_field": None, "legacy_field": "transfer_from", "default_value": "Blanking"},

        # Child Table: items
        {"console_field": "items.item_code", "legacy_field": "item_code",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.qty", "legacy_field": "qty",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.batch_no", "legacy_field": "batch_no",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.spp_batch_number", "legacy_field": "spp_batch_no",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.clip_name", "legacy_field": "scan_barcode",
         "is_child_table": 1, "child_table_fieldname": "items"},
    ]

    for m in mappings:
        mapping.append("field_mappings", m)

    if is_new:
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)
    print("  ✅ CUT_BIT_TRANSFER mapping seeded")


def seed_blanking_dc_entry_mapping():
    """Seed BLANKING_DC_ENTRY → Blanking DC Entry mapping.

    Field population is entirely handled by populate_blanking_dc_fields()
    which is called after the mapping engine runs.  The mapping record only
    needs to declare the correct legacy_doctype so the bridge routes the doc
    correctly.  No field_mappings rows are needed here.
    """
    process_code = "BLANKING_DC_ENTRY"

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.new_doc("Legacy Sync Mapping")
        mapping.name = process_code
        mapping.console_process_code = process_code
        mapping.legacy_doctype = "Blanking DC Entry"
        mapping.is_active = 1
        mapping.insert(ignore_permissions=True)
        print(f"  ✅ {process_code} mapping created → Blanking DC Entry")
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.legacy_doctype = "Blanking DC Entry"
        mapping.is_active = 1
        mapping.set("field_mappings", [])  # populate function handles all fields
        mapping.save(ignore_permissions=True)
        print(f"  ✅ {process_code} mapping updated")


def seed_work_planning_mapping():
    """Seed WORK_PLANNING → Work Planning (legacy doctype on spp15.local).

    Work Planning is submitted on Console (creating WO + JC on Ops).
    The bridge creates a mirror Work Planning record on the Legacy site for
    audit trail and historical consolidation.

    Key points:
    - Legacy Work Planning uses date + shift_series as idempotency key
      (validated via validate_shift_mould() on the legacy side)
    - Items child table maps Console Work Plan Items → Legacy Work Plan Items
    - job_card_wo, is_add_on on Console have no equivalent on Legacy
      (Legacy WP tracks job cards differently via its own child table)
    - The Legacy site does NOT create Work Orders or Job Cards — that
      happens on the Ops site. Legacy WP is a consolidated record.
    """
    process_code = "WORK_PLANNING"

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.new_doc("Legacy Sync Mapping")
        mapping.name = process_code
        mapping.console_process_code = process_code
        mapping.legacy_doctype = "Work Planning"
        mapping.is_active = 1
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.legacy_doctype = "Work Planning"
        mapping.is_active = 1
        mapping.set("field_mappings", [])

    # Header field mappings — Console fields → Legacy Work Planning fields
    header_mappings = [
        {"console_field": "date",              "legacy_field": "date"},
        {"console_field": "shift_type",         "legacy_field": "shift_type"},
        {"console_field": "shift_series",       "legacy_field": "shift_series"},
        {"console_field": "shift_time",         "legacy_field": "shift_time"},
        {"console_field": "scan_supervisor",    "legacy_field": "scan_supervisor"},
        {"console_field": "supervisor_id",      "legacy_field": "supervisor_id"},
        {"console_field": "supervisor_name",    "legacy_field": "supervisor_name"},
    ]

    # Child table: Console Work Plan Items → Legacy Work Plan Items
    # Legacy Work Plan Item has: item, work_station, mould, bom, job_card, lot_number
    child_mappings = [
        {"console_field": "items.item",          "legacy_field": "item",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.work_station",   "legacy_field": "work_station",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.mould",          "legacy_field": "mould",
         "is_child_table": 1, "child_table_fieldname": "items"},
        {"console_field": "items.bom",            "legacy_field": "bom",
         "is_child_table": 1, "child_table_fieldname": "items"},
    ]

    for m in header_mappings + child_mappings:
        mapping.append("field_mappings", m)

    mapping.save(ignore_permissions=True)
    print(f"  ✅ {process_code} mapping seeded → Work Planning")


def seed_inspection_entry_mappings():
    """Seed production inspection mappings to the legacy Inspection Entry doctype.

    Console normally routes Line/Patrol/Lot inspections through the canonical
    INSPECTION_ENTRY bridge process. The specific process-code aliases are also
    seeded for backward compatibility with older Console builds that posted the
    UI process code directly to the bridge.
    """
    for process_code in (
        "INSPECTION_ENTRY",
        "LINE_INSPECTION",
        "PATROL_INSPECTION",
        "LOT_INSPECTION",
        "INCOMING_INSPECTION",
    ):
        _seed_inspection_entry_mapping(process_code)


def _seed_inspection_entry_mapping(process_code):
    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.new_doc("Legacy Sync Mapping")
        mapping.name = process_code
        mapping.console_process_code = process_code
        is_new = True
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        is_new = False

    mapping.legacy_doctype = "Inspection Entry"
    mapping.is_active = 1
    mapping.set("field_mappings", [])

    field_mappings = [
        {"console_field": "reference_id", "legacy_field": "reference_id"},
        {"console_field": "lot_no", "legacy_field": "lot_no"},
        {"console_field": "inspection_type", "legacy_field": "inspection_type"},
        {"console_field": "posting_date", "legacy_field": "posting_date"},
        {"console_field": "inspector_id", "legacy_field": "inspector_id"},
        {"console_field": "inspector_name", "legacy_field": "inspector_name"},
        {"console_field": "quality_approver_id", "legacy_field": "quality_approver_id"},
        {"console_field": "quality_approver_name", "legacy_field": "quality_approver_name"},
        {"console_field": "total_inspected_qty", "legacy_field": "inspected_qty_nos"},
        {"console_field": "total_rejected_qty", "legacy_field": "total_rejected_qty"},
        {"console_field": "total_rejected_qty", "legacy_field": "total_rejected_qty_kg"},
        {"console_field": "status", "legacy_field": "status"},
        {"console_field": "remarks", "legacy_field": "remarks"},
        {"console_field": "cavity_no", "legacy_field": "cavity_no"},
        {"console_field": "job_card", "legacy_field": "job_card"},
        {"console_field": "mould", "legacy_field": "mould"},
        {"console_field": "item_code", "legacy_field": "item_code"},
        {"console_field": "batch_no", "legacy_field": "batch_no"},
        {"is_child_table": 1, "child_table_fieldname": "items",
         "console_field": "readings.specification", "legacy_field": "defect_type"},
        {"is_child_table": 1, "child_table_fieldname": "items",
         "console_field": "readings.reading_value", "legacy_field": "rejected_nos"},
        {"is_child_table": 1, "child_table_fieldname": "items",
         "console_field": "readings.status", "legacy_field": "defect_status"},
        {"is_child_table": 1, "child_table_fieldname": "items",
         "console_field": "readings.unit", "legacy_field": "unit"},
    ]

    for row in field_mappings:
        mapping.append("field_mappings", row)

    if is_new:
        mapping.insert(ignore_permissions=True)
    else:
        mapping.save(ignore_permissions=True)

    print(f"  ✅ {process_code} mapping seeded → Inspection Entry")


def seed_blank_bin_issue_mapping():
    """Seed BLANK_BIN_ISSUE → Blank Bin Issue mapping.

    All field population (bin/job_card/mould resolution + header pass-through)
    is handled by populate_blank_bin_issue_fields() after the mapping engine
    runs, so the mapping record only declares the legacy_doctype. No
    field_mappings rows are needed — mirrors seed_blanking_dc_entry_mapping().
    """
    process_code = "BLANK_BIN_ISSUE"

    if not frappe.db.exists("Legacy Sync Mapping", process_code):
        mapping = frappe.new_doc("Legacy Sync Mapping")
        mapping.name = process_code
        mapping.console_process_code = process_code
        mapping.legacy_doctype = "Blank Bin Issue"
        mapping.is_active = 1
        mapping.insert(ignore_permissions=True)
        print(f"  ✅ {process_code} mapping created → Blank Bin Issue")
    else:
        mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
        mapping.legacy_doctype = "Blank Bin Issue"
        mapping.is_active = 1
        mapping.set("field_mappings", [])  # populate function handles all fields
        mapping.save(ignore_permissions=True)
        print(f"  ✅ {process_code} mapping updated")


if __name__ == "__main__":
    run()
