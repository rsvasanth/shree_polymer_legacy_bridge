import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

def create_doctypes():
    # 1. Console Process Template
    if not frappe.db.exists("DocType", "Console Process Template"):
        doc = frappe.get_doc({
            "doctype": "DocType",
            "name": "Console Process Template",
            "module": "Shree Polymer Legacy Bridge",
            "custom": 1,
            "autoname": "field:process_code",
            "fields": [
                {"fieldname": "process_code", "label": "Process Code", "fieldtype": "Data", "reqd": 1, "unique": 1},
                {"fieldname": "template_name", "label": "Template Name", "fieldtype": "Data", "reqd": 1},
                {"fieldname": "description", "label": "Description", "fieldtype": "Text"}
            ],
            "permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}]
        })
        doc.insert()
    
    # 2. Legacy Sync Mapping Field (Child Table)
    if not frappe.db.exists("DocType", "Legacy Sync Mapping Field"):
        doc = frappe.get_doc({
            "doctype": "DocType",
            "name": "Legacy Sync Mapping Field",
            "module": "Shree Polymer Legacy Bridge",
            "custom": 1,
            "istable": 1,
            "fields": [
                {"fieldname": "is_child_table", "label": "Is Child Table", "fieldtype": "Check"},
                {"fieldname": "child_table_fieldname", "label": "Child Table Fieldname", "fieldtype": "Data"},
                {"fieldname": "console_field", "label": "Console Field Key", "fieldtype": "Data", "reqd": 1},
                {"fieldname": "legacy_field", "label": "Legacy Field Name", "fieldtype": "Data", "reqd": 1},
                {"fieldname": "default_value", "label": "Default Value", "fieldtype": "Data"}
            ]
        })
        doc.insert()

    # 3. Legacy Sync Mapping (Header)
    if not frappe.db.exists("DocType", "Legacy Sync Mapping"):
        doc = frappe.get_doc({
            "doctype": "DocType",
            "name": "Legacy Sync Mapping",
            "module": "Shree Polymer Legacy Bridge",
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
        doc.insert()
    
    frappe.db.commit()

def seed_mixing_mapping():
    if not frappe.db.exists("Legacy Sync Mapping", "MIXING_PROCESS"):
        mapping = frappe.get_doc({
            "doctype": "Legacy Sync Mapping",
            "console_process_code": "MIXING_PROCESS",
            "legacy_doctype": "Delivery Challan Receipt",
            "is_active": 1,
            "field_mappings": [
                {"console_field": "metadata.mixing_date", "legacy_field": "dc_receipt_date"},
                {"console_field": "metadata.mixing_time", "legacy_field": "mixing_time"},
                {"console_field": "metadata.material_type", "legacy_field": "inward_material_type"},
                {"console_field": "metadata.warehouse", "legacy_field": "source_warehouse"},
                # Child Table: dc_items
                {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "consumed_batches.item_code", "legacy_field": "item_code"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "consumed_batches.barcode", "legacy_field": "scan_barcode"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "consumed_batches.qty", "legacy_field": "qty"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "consumed_batches.batch_no", "legacy_field": "batch_no"},
                {"is_child_table": 1, "child_table_fieldname": "dc_items", "console_field": "consumed_batches.produced_item", "legacy_field": "item_to_manufacture"}
            ]
        })
        mapping.insert()
        frappe.db.commit()

if __name__ == "__main__":
    create_doctypes()
    seed_mixing_mapping()
