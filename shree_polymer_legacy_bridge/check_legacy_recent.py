import frappe


def run():
    # Check MIXING_PROCESS and FINAL_BATCH_MIXING sync mappings
    for code in ["MIXING_PROCESS", "FINAL_BATCH_MIXING", "CUT_BIT_TRANSFER"]:
        try:
            m = frappe.get_doc("Legacy Sync Mapping", code)
            print(f"\n=== {code} → {m.legacy_doctype} ===")
            for fm in m.field_mappings:
                print(f"  {fm.console_field or '(none)'} → {fm.legacy_field} | child={fm.is_child_table} | default={fm.default_value}")
        except Exception as e:
            print(f"\n{code}: NOT FOUND — {e}")

    # Check bridge_mix_barcode field in DCR/Material Transfer
    print("\n=== bridge_mix_barcode field in Material Transfer ===")
    try:
        meta = frappe.get_meta("Material Transfer")
        field = meta.get_field("bridge_mix_barcode")
        print(f"  field exists: {field is not None}")
    except Exception as e:
        print(f"  error: {e}")

    print("\n=== bridge_mix_barcode field in Cut Bit Transfer ===")
    try:
        meta = frappe.get_meta("Cut Bit Transfer")
        field = meta.get_field("bridge_mix_barcode")
        has_ref = meta.get_field("reference_id")
        print(f"  bridge_mix_barcode exists: {field is not None}")
        print(f"  reference_id exists: {has_ref is not None}")
        # List all fields
        print(f"  all fields: {[f.fieldname for f in meta.fields]}")
    except Exception as e:
        print(f"  error: {e}")
