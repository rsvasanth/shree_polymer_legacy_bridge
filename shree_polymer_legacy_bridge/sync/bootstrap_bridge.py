import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

def run():
    # 0. HARD RESET - DROP EVERYTHING
    print("Dropping existing tables and metadata...")
    for table in ["tabLegacy Sync Mapping", "tabLegacy Sync Mapping Field", "tabConsole Process Template", "tabLegacy Bridge Log"]:
        frappe.db.sql(f"DROP TABLE IF EXISTS `{table}`")
    
    for dt in ["Legacy Sync Mapping", "Legacy Sync Mapping Field", "Console Process Template", "Legacy Bridge Log"]:
        frappe.db.sql("DELETE FROM `tabDocType` WHERE `name` = %s", dt)
        frappe.db.sql("DELETE FROM `tabDocField` WHERE `parent` = %s", dt)
        frappe.db.sql("DELETE FROM `tabCustom Field` WHERE `dt` = %s", dt)
    
    frappe.db.sql("DELETE FROM `tabModule Def` WHERE `name` IN ('Sync', 'Shree Polymer Legacy Bridge')")
    frappe.db.commit()
    frappe.clear_cache()

    # 1. Create Module Def
    print("Creating Module Def...")
    module = frappe.get_doc({
        "doctype": "Module Def",
        "module_name": "Sync",
        "app_name": "shree_polymer_legacy_bridge"
    })
    module.insert(ignore_permissions=True)

    # 2. Create DocTypes
    print("Creating DocTypes...")
    
    # Console Process Template
    ct = frappe.get_doc({
        "doctype": "DocType",
        "name": "Console Process Template",
        "module": "Sync",
        "custom": 1,
        "autoname": "field:process_code",
        "fields": [
            {"fieldname": "process_code", "label": "Process Code", "fieldtype": "Data", "reqd": 1, "unique": 1},
            {"fieldname": "template_name", "label": "Template Name", "fieldtype": "Data", "reqd": 1},
            {"fieldname": "description", "label": "Description", "fieldtype": "Text"}
        ],
        "permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}]
    })
    ct.insert(ignore_permissions=True)

    # Legacy Sync Mapping Field
    mf = frappe.get_doc({
        "doctype": "DocType",
        "name": "Legacy Sync Mapping Field",
        "module": "Sync",
        "custom": 1,
        "istable": 1,
        "fields": [
            {"fieldname": "is_child_table", "label": "Is Child Table", "fieldtype": "Check"},
            {"fieldname": "child_table_fieldname", "label": "Child Table Fieldname", "fieldtype": "Data"},
            {"fieldname": "console_field", "label": "Console Field Key", "fieldtype": "Data", "reqd": 0},
            {"fieldname": "legacy_field", "label": "Legacy Field Name", "fieldtype": "Data", "reqd": 1},
            {"fieldname": "default_value", "label": "Default Value", "fieldtype": "Data"}
        ]
    })
    mf.insert(ignore_permissions=True)

    # Legacy Sync Mapping
    sm = frappe.get_doc({
        "doctype": "DocType",
        "name": "Legacy Sync Mapping",
        "module": "Sync",
        "custom": 1,
        "autoname": "field:console_process_code",
        "fields": [
            {"fieldname": "console_process_code", "label": "Console Process Code", "fieldtype": "Data", "reqd": 1, "unique": 1},
            {"fieldname": "legacy_doctype", "label": "Legacy DocType", "fieldtype": "Link", "options": "DocType", "reqd": 1},
            {"fieldname": "is_active", "label": "Is Active", "fieldtype": "Check", "default": 1},
            {"fieldname": "field_mappings", "label": "Field Mappings", "fieldtype": "Table", "options": "Legacy Sync Mapping Field"}
        ],
        "permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}]
    })
    sm.insert(ignore_permissions=True)

    # Legacy Bridge Log
    lbl = frappe.get_doc({
        "doctype": "DocType",
        "name": "Legacy Bridge Log",
        "module": "Sync",
        "custom": 1,
        "fields": [
            {"fieldname": "reference_id", "label": "Console Reference ID", "fieldtype": "Data", "reqd": 1, "in_list_view": 1},
            {"fieldname": "process_type", "label": "Process Type", "fieldtype": "Data", "in_list_view": 1},
            {"fieldname": "status", "label": "Sync Status", "fieldtype": "Select", "options": "Pending\nSuccess\nFailed\nError", "in_list_view": 1},
            {"fieldname": "incoming_payload", "label": "Incoming Payload", "fieldtype": "Code", "options": "JSON"},
            {"fieldname": "transformed_data", "label": "Transformed Data", "fieldtype": "Code", "options": "JSON"},
            {"fieldname": "result_message", "label": "Result Message", "fieldtype": "Text"},
            {"fieldname": "reference_doctype", "label": "Reference DocType", "fieldtype": "Data"},
            {"fieldname": "reference_name", "label": "Reference Name", "fieldtype": "Data"},
            {"fieldname": "execution_time", "label": "Execution Time (s)", "fieldtype": "Float"},
            {"fieldname": "traceback", "label": "Error Traceback", "fieldtype": "Code"}
        ],
        "permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}]
    })
    lbl.insert(ignore_permissions=True)

    # 3. Add custom field to Delivery Challan Receipt
    print("Adding reference_id to Delivery Challan Receipt...")
    if not frappe.db.exists("Custom Field", "Delivery Challan Receipt-reference_id"):
        create_custom_field("Delivery Challan Receipt", dict(
            fieldname="reference_id",
            label="Console Reference ID",
            fieldtype="Data",
            insert_after="naming_series"
        ))

    # 4. Seed MIXING_PROCESS
    print("Seeding MIXING_PROCESS...")
    mapping = frappe.get_doc({
        "doctype": "Legacy Sync Mapping",
        "console_process_code": "MIXING_PROCESS",
        "legacy_doctype": "Delivery Challan Receipt",
        "is_active": 1,
        "field_mappings": [
            {"console_field": None, "legacy_field": "inward_material_type", "default_value": "Compound"},
            {"console_field": "stock_entry_data.posting_date", "legacy_field": "dc_receipt_date"},
            {"console_field": "stock_entry_data.posting_time", "legacy_field": "mixing_time"},
            {"console_field": "config.source_warehouse", "legacy_field": "source_warehouse"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "stock_entry_data.items.item_code", "legacy_field": "item_code"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "stock_entry_data.items.mix_barcode", "legacy_field": "scan_barcode"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "stock_entry_data.items.qty", "legacy_field": "qty"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "stock_entry_data.items.batch_no", "legacy_field": "batch_no"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "stock_entry_data.fg_item", "legacy_field": "item_to_manufacture"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "config.operation", "legacy_field": "operation"},
            {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "reference_id", "legacy_field": "dc_no"}
        ]
    })
    mapping.insert(ignore_permissions=True)

    frappe.db.commit()
    print("HARD RESET and Bootstrap completed successfully.")

if __name__ == "__main__":
    run()
