import frappe
from shree_polymer_legacy_bridge.sync_api import sync_process_transaction
import json

def verify():
    # Real payload extracted from smartscreen.local
    payload = {
        "context": {
            "config": {
                "company": "SPP",
                "naming_series_prefix": "MFG-WO-",
                "operation": "Final Batch Mixing",
                "source_warehouse": "U3-Store - SPP INDIA",
                "target_warehouse": "U3-Store - SPP INDIA",
                "wip_warehouse": "U3-WIP - SPP INDIA",
                "workstation": "Two Roll Mixing Mill"
            },
            "stock_entry_data": {
                "fg_item": "MB_60103",
                "fg_qty": 17.182,
                "items": [
                    {
                        "batch_no": "26A03X01",
                        "is_finished_item": 0,
                        "item_code": "B_60103",
                        "mix_barcode": "26A03X01",
                        "qty": 17.182,
                        "s_warehouse": "U3-Store - SPP INDIA",
                        "spp_batch_number": "26A03X01"
                    }
                ],
                "posting_date": "2026-02-09",
                "posting_time": "12:43"
            }
        }
    }
    
    result = sync_process_transaction(
        payload=json.dumps(payload),
        process_type="MIXING_PROCESS",
        reference_id="FIX-REF-004"
    )
    
    print(f"Sync Result: {json.dumps(result, indent=4)}")
    
    latest_log = frappe.get_all("Legacy Bridge Log", order_by="creation desc", limit=1, fields=["*"])
    if latest_log:
        print("\n--- Latest Bridge Log Entry ---")
        print(json.dumps(latest_log[0], indent=4, default=str))
    
    if result.get("status") == "Success":
        dcr_name = result.get("reference_name")
        dcr = frappe.get_doc("Delivery Challan Receipt", dcr_name)
        print(f"Verified DCR {dcr_name} created with DocStatus: {dcr.docstatus}")
        print(f"Child Items Count: {len(dcr.dc_items)}")
        for item in dcr.dc_items:
            print(f"  - Item: {item.item_code}, Qty: {item.qty}, Barcode: {item.scan_barcode}")
    else:
        print("Verification Failed!")

if __name__ == "__main__":
    verify()
