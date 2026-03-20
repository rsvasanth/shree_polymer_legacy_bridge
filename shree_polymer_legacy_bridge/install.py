import frappe
import json
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

def after_install():
    """Logic to run after the app is installed."""
    create_custom_fields()
    seed_mappings()

def create_custom_fields():
    """Add reference_id to Delivery Challan Receipt."""
    doctype = "Delivery Challan Receipt"
    fieldname = "reference_id"
    
    # Check if field already exists in the doctype metadata or as a custom field
    if not frappe.db.exists("Custom Field", f"{doctype}-{fieldname}"):
        meta = frappe.get_meta(doctype)
        if not meta.has_field(fieldname):
            create_custom_field(doctype, dict(
                fieldname=fieldname,
                label="Console Reference ID",
                fieldtype="Data",
                insert_after="naming_series"
            ))

def seed_mappings():
    """Seed the initial MIXING_PROCESS mapping on fresh install.
    For updates to existing sites, run legacy_bridge_seeder.run() instead.
    """
    if not frappe.db.exists("Legacy Sync Mapping", "MIXING_PROCESS"):
        # Translate config.operation → Delivery Challan Receipt inward_material_type
        inward_material_map = json.dumps({
            "Master Batch Mixing": "Master Batch",
            "Final Batch Mixing":  "Compound",
        })
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "console_process_code": "MIXING_PROCESS",
            "legacy_doctype": "Delivery Challan Receipt",
            "is_active": 1,
            "field_mappings": [
                # Derive inward_material_type from operation — matches legacy_bridge_seeder.py
                {"console_field": "config.operation", "legacy_field": "inward_material_type",
                 "value_map": inward_material_map, "default_value": "Compound"},
                {"console_field": "stock_entry_data.posting_date", "legacy_field": "dc_receipt_date"},
                {"console_field": "stock_entry_data.posting_time", "legacy_field": "mixing_time"},
                {"console_field": "config.source_warehouse", "legacy_field": "source_warehouse"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "stock_entry_data.consumption_items.item_code", "legacy_field": "item_code"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "stock_entry_data.consumption_items.mix_barcode", "legacy_field": "scan_barcode"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "stock_entry_data.consumption_items.qty", "legacy_field": "qty"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "stock_entry_data.consumption_items.batch_no", "legacy_field": "batch_no"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "stock_entry_data.consumption_items.spp_batch_number", "legacy_field": "spp_batch_number"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "stock_entry_data.fg_item", "legacy_field": "item_to_manufacture"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "config.operation", "legacy_field": "operation"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items",
                 "console_field": "reference_id", "legacy_field": "dc_no"}
            ]
        })
        mapping.insert(ignore_permissions=True)
        frappe.db.commit()
