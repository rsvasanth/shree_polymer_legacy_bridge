import frappe
import json

@frappe.whitelist()
def investigate():
    dcr_name = "MTDCR-2026-02-17-00001"
    try:
        dcr = frappe.get_doc("Delivery Challan Receipt", dcr_name)
    except frappe.DoesNotExistError:
        print(f"Error: Delivery Challan Receipt {dcr_name} not found.")
        return

    print(f"--- Delivery Challan Receipt: {dcr_name} ---")
    print(f"Reference ID: {dcr.get('reference_id')}")
    print(f"Stock Entry Reference: {dcr.get('stock_entry_reference')}")
    print(f"DocStatus: {dcr.docstatus}")
    
    # Try to find a Stock Entry with the same reference_id
    se_name = frappe.db.get_value("Stock Entry", {"reference_id": dcr.get("reference_id")}, "name")
    if se_name:
        print(f"\nFound Stock Entry with matching reference_id: {se_name}")
    else:
        print("\nNo Stock Entry found with matching reference_id.")

    # Try to find a Stock Entry created at the same time
    # creation is a datetime object in get_doc
    nearby_se = frappe.get_all("Stock Entry", filters={
        "creation": (">", frappe.utils.add_to_date(dcr.creation, seconds=-600)),
        "creation": ("<", frappe.utils.add_to_date(dcr.creation, seconds=600))
    }, fields=["name", "creation", "stock_entry_type"])
    
    if nearby_se:
        print("\nNearby Stock Entries (created within 10 mins):")
        for s in nearby_se:
            print(f" - {s.name} at {s.creation} ({s.stock_entry_type})")
    else:
        print("\nNo nearby Stock Entries found.")

    # Check for any Stock Entry linked to this DCR via any field
    linked_se = frappe.get_all("Stock Entry", filters={"delivery_challan_receipt": dcr_name}, fields=["name"])
    if linked_se:
        print(f"\nFound Stock Entry linked via 'delivery_challan_receipt' field: {linked_se[0].name}")
