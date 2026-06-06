import frappe
import json
import time
from frappe import _
from frappe.utils import flt

# Warehouse mapping for transformation
WAREHOUSE_MAP = {
    # Console warehouse → Legacy warehouse
    "Compound Inspection - SPP": "U3-Store - SPP INDIA",
    "Compound Inspection - SPP INDIA": "U3-Store - SPP INDIA",
}


def _transform_value(value, value_map_json, field_name):
    """Apply value transformations from JSON map."""
    if not value or not value_map_json:
        return value
    
    try:
        value_map = json.loads(value_map_json)
        return value_map.get(str(value), value_map.get(value, value))
    except:
        return value


def _eval_condition(condition, context):
    """Evaluate a condition against the payload context."""
    if not condition:
        return True
    
    try:
        # Safe eval with limited globals
        return eval(condition, {"__builtins__": {}}, context)
    except:
        return True  # Fail safe: include if condition can't be evaluated


def _compute_transform(transform_code, value, context):
    """Compute a value using Python code."""
    if not transform_code:
        return value
    
    try:
        local_context = dict(context)
        local_context['_value'] = value
        safe_globals = {
            "__builtins__": {
                "isinstance": isinstance, "str": str, "list": list, "dict": dict,
                "len": len, "float": float, "int": int, "bool": bool,
            },
            "json": json,
        }
        result = eval(transform_code, safe_globals, local_context)
        return result
    except Exception:
        return value

@frappe.whitelist()
def get_item_target_and_actual_weight(item_code, shift_time):
    """
    Given an item and legacy shift time, returns the target_qty
    and the calculated actual_weight based on SPP Settings target multiplier.
    Supports intelligent prefix fallbacks (e.g. t.T3411 vs T3411) and shift time format normalization.
    """
    from frappe.utils import flt
    
    # 1. Fetch SPP Settings target_qty (multiplier)
    multiplier = flt(frappe.db.get_single_value("SPP Settings", "target_qty"), 3) or 3.0
    
    # 2. Fetch Work Plan Item Target target_qty
    target_qty = 0.0
    
    # Normalize shift_time candidates
    shift_candidates = [shift_time]
    if shift_time and ":" in shift_time:
        parts = shift_time.split(":")
        if len(parts) == 3:
            hr, mn, sc = parts
            if hr.startswith("0") and len(hr) > 1:
                shift_candidates.append(f"{hr[1:]}:{mn}:{sc}")
            elif not hr.startswith("0") and len(hr) == 1:
                shift_candidates.append(f"0{hr}:{mn}:{sc}")

    if frappe.db.exists("DocType", "Work Plan Item Target"):
        target_val = None
        for shift_cand in shift_candidates:
            # Try exact match first
            target_val = frappe.db.get_value(
                "Work Plan Item Target",
                {"item": item_code, "shift_type": shift_cand},
                "target_qty"
            )
            
            # Fallback 1: Try with 't.' prefix (e.g. t.T3411)
            if not target_val and not item_code.startswith("t."):
                target_val = frappe.db.get_value(
                    "Work Plan Item Target",
                    {"item": f"t.{item_code}", "shift_type": shift_cand},
                    "target_qty"
                )
                
            # Fallback 2: Try with 'dev.' prefix (e.g. dev.T3411)
            if not target_val and not item_code.startswith("dev."):
                target_val = frappe.db.get_value(
                    "Work Plan Item Target",
                    {"item": f"dev.{item_code}", "shift_type": shift_cand},
                    "target_qty"
                )
                
            # Fallback 3: Try stripping prefix if any (e.g. t.T3411 -> T3411)
            if not target_val and "." in item_code:
                stripped = item_code.split(".", 1)[1]
                target_val = frappe.db.get_value(
                    "Work Plan Item Target",
                    {"item": stripped, "shift_type": shift_cand},
                    "target_qty"
                )
            
            if target_val:
                break
                
        if target_val:
            target_qty = flt(target_val, 3)
            
    actual_weight = target_qty * multiplier
    
    return {
        "target_qty": target_qty,
        "multiplier": multiplier,
        "actual_weight": actual_weight
    }

@frappe.whitelist()
def validate_cut_bit_asset(barcode):
    """
    Validates an asset barcode (Clip or Bin) on the legacy system.
    """
    try:
        # 1. Resolve Asset
        asset_type = "Clip"
        mapping = None
        asset_id = None
        
        # Check Sheeting Clip (by barcode_text)
        clip = frappe.get_all("Sheeting Clip", filters={"barcode_text": barcode}, fields=["name", "clip_name"], limit=1)
        if not clip:
            # Fallback to name
            if frappe.db.exists("Sheeting Clip", barcode):
                clip = [{"name": barcode, "clip_name": barcode}]
        
        if clip:
            clip = clip[0]
            mapping = frappe.get_all("Item Clip Mapping",
                filters={"sheeting_clip": clip.name, "is_retired": 0},
                fields=["name", "compound as item_code", "spp_batch_number", "qty"],
                limit=1
            )
            if mapping:
                asset_id = clip.name
                mapping = mapping[0]

        # 2. Fallback to Blanking Bin
        if not mapping:
            bin_ = frappe.get_all("Blanking Bin", filters={"barcode_text": barcode}, fields=["name", "bin_name"], limit=1)
            if not bin_:
                if frappe.db.exists("Blanking Bin", barcode):
                    bin_ = [{"name": barcode, "bin_name": barcode}]
            
            if bin_:
                bin_ = bin_[0]
                mapping = frappe.get_all("Item Bin Mapping",
                    filters={"blanking__bin": bin_.name, "is_retired": 0},
                    fields=["name", "compound as item_code", "spp_batch_number", "qty"],
                    limit=1
                )
                if mapping:
                    asset_type = "Bin"
                    asset_id = bin_.name
                    mapping = mapping[0]

        if not mapping:
            return {"status": "Failed", "message": f"Barcode {barcode} is not occupied or invalid (Legacy)."}

        # 3. Resolve Warehouse
        # Legacy sheeting clips are usually in Sheeting Warehouse
        # Legacy bins are usually in Blanking Warehouse
        source_warehouse = "Sheeting Warehouse - SPP INDIA" if asset_type == "Clip" else "Blanking Warehouse - SPP INDIA"

        return {
            "status": "Success",
            "asset_type": asset_type,
            "asset_id": asset_id,
            "mapping_name": mapping.name,
            "item_code": mapping.item_code,
            "item_name": frappe.db.get_value("Item", mapping.item_code, "item_name"),
            "spp_batch_number": mapping.spp_batch_number,
            "qty": mapping.qty,
            "available_qty": mapping.qty,
            "source_warehouse": source_warehouse,
            "native_batch_no": "" 
        }

    except Exception as e:
        return {"status": "Failed", "message": str(e)}

def _allows_draft_stock_entry(doc, process_type):
    if process_type == "FINAL_BATCH_MIXING":
        return True
    if process_type in ("LINE_INSPECTION", "PATROL_INSPECTION"):
        return True
    if process_type == "INSPECTION_ENTRY":
        inspection_type = (doc.get("inspection_type") or "").strip()
        return inspection_type in ("Line Inspection", "Patrol Inspection")
    return False


def run_operational_verification(doc, process_type):
    errors = []
    draft_stock_entry_allowed = _allows_draft_stock_entry(doc, process_type)

    # BLANKING_DC_ENTRY produces an Asset Movement + Item Bin Mapping, not a Stock
    # Entry — the Stock Entry / Delivery Note paths are disabled in the legacy
    # on_submit, so stock_entry_reference stays empty and the generic check below
    # would fail every BDC sync. Verify the real side-effect instead: each scanned
    # bin must have an un-retired Item Bin Mapping created during on_submit. Bins
    # sourced from a Blank Bin Inward skip mapping creation, so exempt that path.
    if process_type == "BLANKING_DC_ENTRY":
        if doc.get("from_blank_bin_inward"):
            return errors
        for row in (doc.get("items") or []):
            if not row.bin_code:
                continue
            if not frappe.db.exists("Item Bin Mapping", {
                "blanking__bin": row.bin_code,
                "spp_batch_number": row.spp_batch_number,
                "is_retired": 0,
            }):
                errors.append(
                    "No Item Bin Mapping created for bin '{0}' (batch '{1}').".format(
                        row.bin_code, row.spp_batch_number)
                )
        return errors

    # 1. Verify Stock Entry Link
    stock_fields = ["stock_entry_reference", "stock_entry_ref", "stock_id"]
    has_se_field = False
    se_name = None
    for field in stock_fields:
        # Check if the doctype has this field in its schema
        if doc.meta.has_field(field):
            has_se_field = True
            se_val = getattr(doc, field, None)
            if se_val:
                se_name = se_val
                break
                
    if has_se_field:
        if not se_name:
            errors.append("No Stock Entry reference was generated during submission.")
        else:
            # Check if there are multiple comma-separated references (e.g. in some DCRs)
            se_names = [s.strip() for s in str(se_name).split(",") if s.strip()]
            if not se_names:
                errors.append("Stock Entry reference field is empty.")
            for name in se_names:
                se_status = frappe.db.get_value("Stock Entry", name, "docstatus")
                if se_status is None:
                    errors.append(f"Linked Stock Entry '{name}' does not exist.")
                elif se_status != 1 and not (draft_stock_entry_allowed and se_status == 0):
                    errors.append(f"Linked Stock Entry '{name}' is not submitted (docstatus={se_status}).")

    # 2. Verify Quality Inspection Link
    qc_fields = ["qc_inspection_ref", "qc_inspection_reference", "quality_inspection"]
    has_qc_field = False
    qc_name = None
    for field in qc_fields:
        if doc.meta.has_field(field):
            has_qc_field = True
            qc_val = getattr(doc, field, None)
            if qc_val:
                qc_name = qc_val
                break
                
    if has_qc_field:
        if not qc_name:
            errors.append("No Quality Inspection reference was generated during submission.")
        else:
            qc_names = [q.strip() for q in str(qc_name).split(",") if q.strip()]
            if not qc_names:
                errors.append("Quality Inspection reference field is empty.")
            for name in qc_names:
                qc_status = frappe.db.get_value("Quality Inspection", name, "docstatus")
                if qc_status is None:
                    errors.append(f"Linked Quality Inspection '{name}' does not exist.")
                elif qc_status != 1:
                    errors.append(f"Linked Quality Inspection '{name}' is not submitted (docstatus={qc_status}).")

    return errors

@frappe.whitelist()
def sync_process_transaction(payload, process_type, reference_id=None):
    """
    Metadata-driven sync engine with end-to-end traceability logging.
    """
    start_time = time.time()
    raw_payload_str = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    
    # 0. Initialize Log
    bridge_log = frappe.get_doc({
        "doctype": "Legacy Bridge Log",
        "reference_id": reference_id or f"GEN-{process_type}-{int(start_time)}",
        "process_type": process_type,
        "incoming_payload": raw_payload_str,
        "status": "Pending"
    })
    bridge_log.insert(ignore_permissions=True)
    frappe.db.commit()

    try:
        if isinstance(payload, str):
            payload = json.loads(payload)

        # 1. Check Idempotency — G14/G15 fix: generic lookup (legacy doctype has no reference_id)
        existing = find_existing_record(reference_id, payload=payload, process_type=process_type)
        if existing:
            # Determine the actual legacy doctype for the log
            _legacy_dt = existing.get("doctype") or _get_legacy_doctype(process_type)
            bridge_log.status = "Success"
            bridge_log.result_message = _("Transaction already processed (Idempotent)")
            bridge_log.reference_name = existing.name
            bridge_log.reference_doctype = _legacy_dt
            bridge_log.execution_time = time.time() - start_time
            bridge_log.save(ignore_permissions=True)
            frappe.db.commit()
            return {
                "status": "Success",
                "reference_name": existing.name,
                "message": bridge_log.result_message
            }

        # 2. Get Mapping
        mapping = frappe.get_doc("Legacy Sync Mapping", process_type)
        if not mapping.is_active:
            raise frappe.ValidationError("Mapping is inactive")

        # 3. Build Document
        legacy_doc = frappe.new_doc(mapping.legacy_doctype)
        legacy_doc.reference_id = reference_id
        
        payload_data = payload.get("context", payload)
        
        # EXTRACT ITEMS: Flatten payload for mapping engine
        if process_type in ("SHEETING_PROCESS", "CUT_BIT_TRANSFER"):
            source = None
            if payload.get("items"):
                source = payload
            elif payload.get("sequence") and payload["sequence"][0].get("params", {}).get("kwargs", {}).get("payload", {}).get("items"):
                source = payload["sequence"][0]["params"]["kwargs"]["payload"]
            elif payload.get("context", {}).get("legacy_payload", {}).get("items"):
                source = payload["context"]["legacy_payload"]
                
            if source and source.get("items"):
                payload_data = dict(payload_data)
                payload_data["items"] = source.get("items", [])
                payload_data["operator"] = source.get("operator")
                
                if process_type == "SHEETING_PROCESS":
                    payload_data["sheeting_clip"] = source.get("sheeting_clip", [])
                    # Legacy barcode format: [ItemCode]_[OriginalBatch]
                    for it in payload_data["items"]:
                        if not it.get("mix_barcode") and it.get("spp_batch_number"):
                            batch_no = it.get("spp_batch_number")
                            original_batch = batch_no.rsplit("-", 1)[0] if "-" in batch_no else batch_no
                            it["mix_barcode"] = f"{it.get('item_code', '')}_{original_batch}"
                
                elif process_type == "CUT_BIT_TRANSFER":
                    for it in payload_data["items"]:
                        if not it.get("scan_barcode") and it.get("clip_name"):
                            it["scan_barcode"] = it["clip_name"]
                            it["sheeting_clip"] = it["clip_name"]
        
        # Inject reference_id into payload_data so mapping engine can use it (e.g. for dc_no)
        payload_data["reference_id"] = reference_id or bridge_log.reference_id
        payload_data["target_system"] = "Legacy"
        
        # Backward compat: if stock_entry_data.consumption_items is missing,
        # auto-generate it from stock_entry_data.items (filtering out finished goods)
        se_data = payload_data.get("stock_entry_data", {})
        if isinstance(se_data, dict) and not se_data.get("consumption_items"):
            items = se_data.get("items", [])
            if items:
                se_data["consumption_items"] = [
                    it for it in items if not it.get("is_finished_item")
                ]
        
        transformed_data = {}
        
        for map_row in mapping.field_mappings:
            # Check condition first
            if not _eval_condition(map_row.condition, payload_data):
                continue
                
            if not map_row.is_child_table:
                value = get_nested_value(payload_data, map_row.console_field)
                if value is None:
                    value = map_row.default_value
                
                # Apply value transformation (e.g., warehouse mapping)
                value = _transform_value(value, map_row.value_map, map_row.legacy_field)
                
                # Apply compute transformation
                value = _compute_transform(map_row.transform, value, payload_data)
                
                legacy_doc.set(map_row.legacy_field, value)
                transformed_data[map_row.legacy_field] = value
            else:
                # Handle Child Table replication Generic
                rows = None
                field_name = None
                if map_row.console_field:
                    child_path_parts = map_row.console_field.split('.')
                    if len(child_path_parts) > 1:
                        parent_path = ".".join(child_path_parts[:-1])
                        field_name = child_path_parts[-1]
                        rows = get_nested_value(payload_data, parent_path)
                    else:
                        # Console field IS the list (e.g. mapping "items" directly)
                        rows = get_nested_value(payload_data, map_row.console_field)
                        field_name = None # Row is the value itself
                
                if isinstance(rows, list):
                    # Standard list-based replication
                    if map_row.child_table_fieldname not in transformed_data:
                        transformed_data[map_row.child_table_fieldname] = []
                    
                    for i, row_data in enumerate(rows):
                        # Skip if row doesn't meet condition
                        if not _eval_condition(map_row.condition, row_data):
                            continue
                            
                        # Find or create child row
                        if i >= len(legacy_doc.get(map_row.child_table_fieldname)):
                            child_row = legacy_doc.append(map_row.child_table_fieldname, {})
                            transformed_data[map_row.child_table_fieldname].append({})
                        else:
                            child_row = legacy_doc.get(map_row.child_table_fieldname)[i]
                        
                        val = None
                        if field_name:
                            if isinstance(row_data, dict):
                                val = row_data.get(field_name)
                            else:
                                # Row is the value, but mapping has a field_name?
                                # This usually means the row data is unexpected
                                val = row_data
                        else:
                            # Scalar row data (e.g. mapping from list of strings)
                            val = row_data

                        if val is None:
                            val = map_row.default_value
                        
                        # Apply transformations
                        val = _transform_value(val, map_row.value_map, map_row.legacy_field)
                        val = _compute_transform(map_row.transform, val, row_data)
                        
                        child_row.set(map_row.legacy_field, val)
                        transformed_data[map_row.child_table_fieldname][i][map_row.legacy_field] = val
                else:
                    # Scalar to Child replication (apply same value to all rows)
                    # This handles: header values (e.g. fg_item) AND default-only rows (console_field=None)
                    val = None
                    if map_row.console_field:
                        val = get_nested_value(payload_data, map_row.console_field)
                    if val is None:
                        val = map_row.default_value
                    
                    if val is not None:
                        existing_rows = legacy_doc.get(map_row.child_table_fieldname)
                        if existing_rows:
                            if map_row.child_table_fieldname not in transformed_data:
                                transformed_data[map_row.child_table_fieldname] = [{} for _ in range(len(existing_rows))]

                            for i, child_row in enumerate(existing_rows):
                                child_row.set(map_row.legacy_field, val)
                                # Ensure transformed_data is updated correctly
                                if i < len(transformed_data[map_row.child_table_fieldname]):
                                    transformed_data[map_row.child_table_fieldname][i][map_row.legacy_field] = val

        # Process-specific pre-insert enrichment
        # (mirrors populate_dc_receipt_fields for DCR)
        if process_type == "COMPOUND_INSPECTION":
            populate_compound_inspection_fields(legacy_doc, payload_data)
        elif process_type == "SHEETING_PROCESS":
            populate_sheeting_fields(legacy_doc, payload_data)
        elif process_type == "CUT_BIT_TRANSFER":
            populate_cutbit_fields(legacy_doc, payload_data)
        elif process_type == "COMPOUND_DEVIATION":
            populate_compound_deviation_fields(legacy_doc, payload_data)
        elif process_type == "BLANKING_DC_ENTRY":
            populate_blanking_dc_fields(legacy_doc, payload_data)
        elif process_type == "BULK_CLIP_RELEASE":
            # Header fields are mapped via the engine; any extra enrichment goes here
            pass
        elif process_type == "WORK_PLANNING":
            populate_work_planning_fields(legacy_doc, payload_data)
        elif process_type == "BLANK_BIN_ISSUE":
            populate_blank_bin_issue_fields(legacy_doc, payload_data)
        elif process_type == "DEFLASH_DISPATCH":
            populate_deflash_dispatch_fields(legacy_doc, payload_data)

        bridge_log.transformed_data = json.dumps(transformed_data, indent=4, default=str)
        bridge_log.save(ignore_permissions=True)

        # 4. Insert and Submit
        legacy_doc.insert(ignore_permissions=True)
        
        # Trigger Legacy-specific logic (Work Order/Job Card/Serial No)
        # We do this here because we cannot modify the legacy app itself
        if process_type == "WORK_PLANNING":
            wp_ctx = payload_data.get("context", payload_data) if isinstance(payload_data, dict) else {}
            console_lots = [r.get("lot_number") for r in wp_ctx.get("items", [])]
            legacy_doc.run_method("on_submit_value")
            legacy_doc.reload()
            _restore_console_lot_numbers(legacy_doc, console_lots)
            legacy_doc.reload()

        legacy_doc.submit()

        # 5. Post-Submit Active Operational Verification
        legacy_doc.reload()
        verification_errors = run_operational_verification(legacy_doc, process_type)

        # 6. Operational Validation Check
        if verification_errors:
            bridge_log.status = "Failed"
            bridge_log.result_message = _("Operational validation failed: {0}").format("; ".join(verification_errors))
            bridge_log.reference_doctype = legacy_doc.doctype
            bridge_log.reference_name = legacy_doc.name
            bridge_log.save(ignore_permissions=True)
            frappe.db.commit()
            return {
                "status": "Failed",
                "message": bridge_log.result_message,
                "log_name": bridge_log.name,
                "verification_errors": verification_errors
            }

        # 7. Success Logging
        bridge_log.status = "Success"
        bridge_log.result_message = _("Successfully created legacy {0}").format(legacy_doc.doctype)
        bridge_log.reference_doctype = legacy_doc.doctype
        bridge_log.reference_name = legacy_doc.name
        
        # 8. Extract Generated Batch Number (Process-specific)
        legacy_spp_batch_no = None
        if process_type == "SHEETING_PROCESS":
            # Material Transfer in legacy sets stock_entry_ref or stock_entry_reference
            se_name = legacy_doc.get("stock_entry_ref") or legacy_doc.get("stock_entry_reference")
            if se_name:
                legacy_spp_batch_no = frappe.db.get_value(
                    "Stock Entry Detail",
                    {"parent": se_name, "is_finished_item": 1},
                    "spp_batch_number"
                )

        result = {
            "status": "Success",
            "reference_doctype": legacy_doc.doctype,
            "reference_name": legacy_doc.name,
            "stock_entry_reference": legacy_doc.get("stock_entry_reference"),
            "legacy_spp_batch_no": legacy_spp_batch_no,
            "log_name": bridge_log.name,
            "message": bridge_log.result_message
        }
        return result

    except Exception as e:
        import traceback
        bridge_log.status = "Error" if isinstance(e, (ConnectionError, RuntimeError)) else "Failed"
        bridge_log.result_message = str(e)
        bridge_log.traceback = traceback.format_exc()
        frappe.log_error(title=f"Bridge Sync Error: {process_type}", message=bridge_log.traceback)
        return {
            "status": "Failed", 
            "message": str(e),
            "log_name": bridge_log.name
        }
    
    finally:
        bridge_log.execution_time = time.time() - start_time
        bridge_log.save(ignore_permissions=True)
        frappe.db.commit()


def _get_legacy_doctype(process_type):
    """Utility: look up legacy_doctype for a process_type from Legacy Sync Mapping."""
    try:
        return frappe.db.get_value("Legacy Sync Mapping", process_type, "legacy_doctype") or "Unknown"
    except Exception:
        return "Unknown"


def find_existing_record(reference_id, payload=None, process_type=None):
    """
    Generic idempotency check.

    MIXING_PROCESS (and others with reference_id):
        → looks up Delivery Challan Receipt by reference_id field.

    COMPOUND_INSPECTION:
        → legacy doctype has no reference_id; fall back to
          scan_compound + posting_date composite key.

    Returns a dict with at least {'name': ..., 'doctype': ...} or None.
    """
    if process_type == "COMPOUND_INSPECTION":
        if payload:
            ctx = payload.get("context", payload) if isinstance(payload, dict) else {}
            scan_compound = ctx.get("scan_compound")
            posting_date  = ctx.get("posting_date")
            if scan_compound and posting_date:
                name = frappe.db.get_value(
                    "Compound Inspection",
                    {"scan_compound": scan_compound, "posting_date": posting_date},
                    "name"
                )
                if name:
                    return frappe._dict({"name": name, "doctype": "Compound Inspection"})
        return None  # no composite key available → allow insert

    if process_type == "COMPOUND_DEVIATION":
        # Legacy Compound Inspection (deviation variant) has no reference_id field.
        # Idempotency key: stock_id (= Ops Stock Entry name) + posting_date.
        # The Console payload sends the SE name as compound_deviation_data.stock_entry_ref.
        if payload:
            ctx = payload.get("context", payload) if isinstance(payload, dict) else {}
            dev_data = ctx.get("compound_deviation_data") or {}
            stock_entry_ref = (
                dev_data.get("stock_entry_ref")
                or dev_data.get("stock_id")
                or ctx.get("stock_entry_ref")
            )
            posting_date = (
                dev_data.get("posting_date")
                or ctx.get("compound_inspection_data", {}).get("posting_date")
                or frappe.utils.today()
            )
            if stock_entry_ref:
                name = frappe.db.get_value(
                    "Compound Inspection",
                    {"stock_id": stock_entry_ref, "posting_date": posting_date},
                    "name"
                )
                if name:
                    return frappe._dict({"name": name, "doctype": "Compound Inspection"})
        return None  # no composite key — allow insert

    if process_type == "SHEETING_PROCESS":
        if reference_id:
            name = frappe.db.get_value(
                "Material Transfer", {"stock_entry_ref": reference_id}, "name"
            )
            if name:
                return frappe._dict({"name": name, "doctype": "Material Transfer"})
        return None

    if process_type == "BLANKING_DC_ENTRY":
        # Legacy Blanking DC Entry only makes an Asset Movement (the Stock Entry
        # path is disabled), so stock_entry_reference is empty ~98% of the time and
        # the old reference_id key never matched — retries duplicated the entry and
        # its Asset Movement. Dedupe on the natural key of the first scanned bin:
        # resolved bin Asset + spp_batch + clip, keyed off the same resolved Asset
        # the populate uses so "BLB 3" and "BLB 003" map to one record.
        if payload:
            ctx = payload.get("context", payload) if isinstance(payload, dict) else {}
            rows = ctx.get("items", []) or []
            first = rows[0] if rows else {}
            bin_asset = _resolve_blank_bin_asset_name(first.get("bin_code"))
            spp_batch = first.get("spp_batch_number")
            clip = first.get("sheeting_clip") or ""
            if bin_asset and spp_batch:
                name = frappe.db.get_value(
                    "Blanking DC Entry",
                    {"bin_code": bin_asset, "spp_batch_number": spp_batch,
                     "sheeting_clip": clip, "docstatus": 1},
                    "name",
                )
                if name:
                    return frappe._dict({"name": name, "doctype": "Blanking DC Entry"})
        return None

    if process_type == "WORK_PLANNING":
        # Legacy Work Planning uses date + shift_series as idempotency key
        # (same uniqueness constraint as validate_shift_mould() on legacy side)
        if payload:
            ctx = payload.get("context", payload) if isinstance(payload, dict) else {}
            wp_date = ctx.get("date")
            shift_series = ctx.get("shift_series")
            if wp_date and shift_series:
                name = frappe.db.get_value(
                    "Work Planning",
                    {"date": wp_date, "shift_series": shift_series},
                    "name"
                )
                if name:
                    return frappe._dict({"name": name, "doctype": "Work Planning"})
        return None

    if process_type == "BLANK_BIN_ISSUE":
        # Legacy Blank Bin Issue has no reference_id column. Dedupe on the
        # natural key (scanned production lot + resolved bin Asset), matching
        # the legacy app's own 'already issued' guard. Keying off the resolved
        # Asset name (not the raw scan) makes a retry stable regardless of
        # whether Console sends "BLB 3" or "BLB 003".
        if payload:
            ctx = payload.get("context", payload) if isinstance(payload, dict) else {}
            scan_lot = ctx.get("scan_production_lot")
            asset_name = _resolve_blank_bin_asset_name(ctx.get("scan_bin") or ctx.get("bin"))
            if scan_lot and asset_name:
                name = frappe.db.get_value(
                    "Blank Bin Issue",
                    {"scan_production_lot": scan_lot, "bin": asset_name, "docstatus": 1},
                    "name",
                )
                if name:
                    return frappe._dict({"name": name, "doctype": "Blank Bin Issue"})
        return None

    if process_type == "CUT_BIT_TRANSFER":
        # Legacy Cut Bit Transfer has no reference_id field.
        # Idempotency key: scan_clip__bin (barcode of first item) + creation within 10 min.
        # A legitimate retry always arrives within seconds; the same clip reused legitimately
        # on a new CBT would be at least minutes/hours later in real operations.
        if payload:
            ctx = payload.get("context", payload) if isinstance(payload, dict) else {}
            items = ctx.get("items", [])
            first_item = items[0] if items else {}
            scan_barcode = first_item.get("clip_name") or first_item.get("asset_id", "")
            if scan_barcode:
                from frappe.utils import add_to_date, now_datetime
                ten_min_ago = str(add_to_date(now_datetime(), minutes=-10))
                name = frappe.db.get_value(
                    "Cut Bit Transfer",
                    [["scan_clip__bin", "=", scan_barcode], ["creation", ">", ten_min_ago]],
                    "name"
                )
                if name:
                    return frappe._dict({"name": name, "doctype": "Cut Bit Transfer"})
        return None

    # Default: MIXING_PROCESS and any other process with reference_id
    if not reference_id:
        return None
    name = frappe.db.get_value(
        "Delivery Challan Receipt", {"reference_id": reference_id}, "name"
    )
    if name:
        return frappe._dict({"name": name, "doctype": "Delivery Challan Receipt"})
    return None

def get_nested_value(data, path):
    if not path:
        return None
    parts = path.split('.')
    for part in parts:
        if isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


@frappe.whitelist()
def sync_process_template(template_data, mapping_data=None):
    """
    Upsert a Console Process Template and its associated Legacy Sync Mapping.
    Called from the Console site.
    """
    try:
        if isinstance(template_data, str):
            template_data = json.loads(template_data)
        if isinstance(mapping_data, str) and mapping_data:
            mapping_data = json.loads(mapping_data)

        # 1. Upsert Console Process Template (simplified metadata)
        process_code = template_data.get("process_code")
        if not process_code:
            frappe.throw(_("Missing process_code in template data"))

        if frappe.db.exists("Console Process Template", process_code):
            doc = frappe.get_doc("Console Process Template", process_code)
        else:
            doc = frappe.new_doc("Console Process Template")
            doc.process_code = process_code
        
        doc.template_name = template_data.get("template_name")
        doc.description = template_data.get("description")
        doc.save(ignore_permissions=True)

        # 2. Upsert Legacy Sync Mapping if provided
        if mapping_data:
            legacy_doctype = mapping_data.get("legacy_doctype")
            if not legacy_doctype:
                frappe.throw(_("Missing legacy_doctype in mapping data"))

            if frappe.db.exists("Legacy Sync Mapping", process_code):
                mapping = frappe.get_doc("Legacy Sync Mapping", process_code)
            else:
                mapping = frappe.new_doc("Legacy Sync Mapping")
                mapping.console_process_code = process_code
            
            mapping.legacy_doctype = legacy_doctype
            mapping.is_active = mapping_data.get("is_active", 1)
            
            # Update Field Mappings
            mapping.set("field_mappings", [])
            for row in mapping_data.get("field_mappings", []):
                mapping.append("field_mappings", {
                    "console_field": row.get("console_field"),
                    "legacy_field": row.get("legacy_field"),
                    "is_child_table": row.get("is_child_table"),
                    "child_table_fieldname": row.get("child_table_fieldname"),
                    "default_value": row.get("default_value")
                })
            
            mapping.save(ignore_permissions=True)

        frappe.db.commit()
        return {"status": "Success", "message": _("Template and Mapping for {0} synced").format(process_code)}

    except Exception as e:
        frappe.log_error(title="sync_process_template", message=frappe.get_traceback())
        return {"status": "Failed", "message": str(e)}


@frappe.whitelist()
def get_doctype_metadata(doctype_name):
    """
    Returns field metadata for a given DocType.
    Used by the Console site to build sync mappings.
    """
    if not frappe.db.exists("DocType", doctype_name):
        frappe.throw(_("DocType {0} not found").format(doctype_name))
    
    meta = frappe.get_meta(doctype_name)
    fields = []
    for f in meta.fields:
        if f.fieldtype not in ["Section Break", "Column Break", "Button"]:
            fields.append({
                "fieldname": f.fieldname,
                "label": f.label,
                "fieldtype": f.fieldtype,
                "options": f.options,
                "reqd": f.reqd
            })
    
    return {
        "doctype": doctype_name,
        "fields": fields
    }


def bootstrap_bridge():
    """Ensure bridge DocTypes exist on the site."""
    if not frappe.db.exists("DocType", "Legacy Sync Mapping"):
        pass

def populate_dc_receipt_fields(doc, method):
    """
    Called before_submit on Delivery Challan Receipt from the Legacy Bridge.
    This populates the derived fields required by `on_submit` that the bridge
    payload normally lacks.
    We call the `validate_barcode` logic that the legacy UI normally calls.
    """
    if not hasattr(doc, 'dc_items'):
        return
        
    for row in doc.dc_items:
        if row.scan_barcode and row.item_code and (not row.dc_no or not row.operation or row.is_batch_item is None):
            barcode_details = frappe.call(
                "shree_polymer_custom_app.shree_polymer_custom_app.doctype.delivery_challan_receipt.delivery_challan_receipt.validate_barcode",
                **{"batch_no": row.scan_barcode, "warehouse": "U3-Store - SPP INDIA", "is_internal_mixing": 0}
            )
            
            if barcode_details and barcode_details.get("status") == "success" or barcode_details.get("status") == "Success":
                st_details = barcode_details.get("stock", [])
                if st_details and len(st_details) > 0:
                    st_detail = st_details[0]
                    
                    if not row.dc_no:
                        row.dc_no = st_detail.get('dc_no')
                    if not row.operation:
                        row.operation = st_detail.get('operation')
                    if not row.item_to_manufacture:
                        row.item_to_manufacture = st_detail.get('bom_item')
                    if row.is_batch_item is None or str(row.is_batch_item) == "None":
                        row.is_batch_item = st_detail.get('is_batch_item')

# ════════════════════════════════════════════════════════════════════════════
# Shared helpers for Compound Inspection / Compound Deviation population.
#
# Architecture: from Legacy's perspective, a Compound Deviation IS a Compound
# Inspection — both create the same legacy doctype ("Compound Inspection").
# The only difference is that a Deviation has scan_quality_approver populated
# (driving Legacy's check_quality_approver_reading() path) and a deviation
# reason captured as remarks.
#
# These helpers are the SINGLE source of truth for:
#   1. Resolving the canonical compound identity from the Console payload
#      (regardless of which payload block the identity lives in)
#   2. Looking up the existing draft Stock Entry on Legacy by barcode
#   3. Writing identity + SE-resolved fields onto the legacy doc
#   4. Applying QC readings + spec ranges + OOR flags + q_*_observed fallbacks
#
# Both populate_compound_inspection_fields and populate_compound_deviation_fields
# delegate to these helpers, eliminating ~200 lines of duplicated SE lookup logic.
# ════════════════════════════════════════════════════════════════════════════

def _resolve_compound_identity(payload_data):
    """Extract canonical compound identity from a payload regardless of block.

    Console payload may carry identity in:
      • compound_inspection_data.<field>   (preferred — post-refactor canonical)
      • compound_deviation_data.<field>    (pre-refactor backward compat)
      • top-level payload.<field>          (older / Sheeting flows)

    First non-empty wins per field.

    Returns: dict with mix_barcode, spp_batch_no, item_code, batch_no,
             compound_ref, dc_receipt_id (always strings, never None).
    """
    ci_data = payload_data.get("compound_inspection_data") or {}
    dev_data = payload_data.get("compound_deviation_data") or {}

    def _pick(key):
        return (
            ci_data.get(key)
            or dev_data.get(key)
            or payload_data.get(key)
            or ""
        )

    return {
        "mix_barcode":   _pick("mix_barcode"),
        "spp_batch_no":  _pick("spp_batch_no"),
        "item_code":     _pick("item_code"),
        "batch_no":      _pick("batch_no"),
        "compound_ref":  _pick("compound_ref"),
        "dc_receipt_id": _pick("dc_receipt_id"),
    }


def _lookup_legacy_stock_entry(identity):
    """Find the manufacturing draft Stock Entry on Legacy for a compound batch.

    Legacy Compound Inspection.validate() requires self.stock_id to be set.
    The SE was created upstream by the DCR / Master Batch Mixing flow; this
    function locates it by barcode and returns its name.

    Strategies tried in priority order (first hit wins, prefers draft over
    submitted):
      1. mix_barcode == spp_batch_no                      (most common)
      2. spp_batch_number == stripped spp_batch_no        (Legacy without "C_")
      3. spp_batch_number == spp_batch_no                 (direct match)
      4. mix_barcode == payload mix_barcode               (when different)
      5. mix_barcode == "{item_code}_{spp_batch_no}"      (compound format)
      6. batch_no == payload mix_barcode                  (last-ditch fallback)

    Returns: dict {stock_id, dc_receipt_id, batch_no, _strategy} or None.

    On miss: emits a structured frappe.log_error with all attempted strategies
    and the 5 most-recent draft SEs on Legacy — so ops can identify the root
    cause (DCR not synced upstream, mix_barcode mismatch, etc.).
    """
    spp_batch    = identity["spp_batch_no"]
    mix_barcode  = identity["mix_barcode"]
    item_code    = identity["item_code"]
    compound_ref = identity["compound_ref"]

    se_fields = ["parent", "batch_no", "source_ref_document", "source_ref_id"]

    def _query(filters):
        for docstatus_val in (0, 1):  # prefer draft (legacy CI submits it)
            row = frappe.db.get_value(
                "Stock Entry Detail",
                {**filters, "is_finished_item": 1, "docstatus": docstatus_val},
                se_fields,
                as_dict=True,
                order_by="creation desc",
            )
            if row:
                return row
        return None

    # Build strategies in priority order
    strategies = []
    if spp_batch:
        strategies.append(("mix_barcode == spp_batch_no", {"mix_barcode": spp_batch}))
        if spp_batch.startswith("C_"):
            stripped = spp_batch[2:]
            strategies.append(
                (f"spp_batch_number stripped ({stripped})",
                 {"spp_batch_number": stripped})
            )
        strategies.append(("spp_batch_number direct", {"spp_batch_number": spp_batch}))

    if mix_barcode and mix_barcode != spp_batch:
        strategies.append(("payload mix_barcode", {"mix_barcode": mix_barcode}))

    if item_code and spp_batch:
        compound_format = f"{item_code}_{spp_batch}"
        strategies.append(
            (f"compound format ({compound_format})", {"mix_barcode": compound_format})
        )

    if mix_barcode:
        strategies.append(("batch_no fallback", {"batch_no": mix_barcode}))

    for name, filters in strategies:
        row = _query(filters)
        if row:
            return {
                "stock_id":      row.parent,
                "dc_receipt_id": row.source_ref_id,
                "batch_no":      row.batch_no,
                "_strategy":     name,
            }

    # All strategies missed — emit structured diagnostic log for ops
    recent_drafts = frappe.db.get_all(
        "Stock Entry Detail",
        filters={"is_finished_item": 1, "docstatus": 0},
        fields=["parent", "mix_barcode", "spp_batch_number", "batch_no"],
        limit=5,
        order_by="creation desc",
    )
    frappe.log_error(
        title="Bridge SE Lookup FAILED — DCR may not be synced",
        message=(
            "Could not resolve Stock Entry for compound batch.\n\n"
            f"Identity attempted:\n"
            f"  spp_batch_no:  {spp_batch!r}\n"
            f"  mix_barcode:   {mix_barcode!r}\n"
            f"  item_code:     {item_code!r}\n"
            f"  compound_ref:  {compound_ref!r}\n\n"
            f"Strategies tried (in order):\n"
            + "\n".join(f"  • {name}: {filters}" for name, filters in strategies)
            + f"\n\nRecent draft SE Details on legacy (last 5):\n"
            f"{json.dumps(recent_drafts, indent=2, default=str)}\n\n"
            "Most likely cause: the upstream Master Batch Mixing or DCR for "
            "this batch was not synced to Legacy. Check Console Transaction "
            "Log for the original mixing entry."
        ),
    )
    return None


def _apply_compound_identity_to_doc(doc, identity, se_lookup):
    """Write resolved compound identity onto the legacy Compound Inspection doc.

    SINGLE place that sets stock_id, stock_entry_reference, dc_receipt_id,
    batch_no, mix_barcode, spp_batch_no, scan_compound, compound_ref, item_code.

    Idempotent: only sets a field if currently empty (so any prior population
    via mapping engine takes precedence).
    """
    legacy_barcode = identity["spp_batch_no"] or identity["mix_barcode"]

    # Identity fields (from canonical resolved identity)
    if not doc.get("scan_compound"):
        doc.scan_compound = legacy_barcode
    if not doc.get("mix_barcode"):
        doc.mix_barcode = legacy_barcode
    if not doc.get("spp_batch_no"):
        doc.spp_batch_no = identity["spp_batch_no"]
    if not doc.get("compound_ref"):
        doc.compound_ref = identity["compound_ref"] or identity["item_code"]
    if not doc.get("item_code"):
        doc.item_code = identity["item_code"] or identity["compound_ref"]

    # SE-resolved fields (from the lookup result)
    if se_lookup:
        if not doc.get("stock_id"):
            doc.stock_id = se_lookup["stock_id"]
        # stock_entry_reference is the Link field that Legacy validate()
        # checks in some installs. Always populate alongside stock_id.
        if hasattr(doc, "stock_entry_reference") and not doc.get("stock_entry_reference"):
            doc.stock_entry_reference = se_lookup["stock_id"]
        if not doc.get("dc_receipt_id"):
            doc.dc_receipt_id = se_lookup["dc_receipt_id"] or identity["dc_receipt_id"]
        # Use legacy's batch_no (different format from Ops)
        if se_lookup["batch_no"] and not doc.get("batch_no"):
            doc.batch_no = se_lookup["batch_no"]
    else:
        # SE not found — fall back to whatever identity gave us. log_error
        # was already emitted by _lookup_legacy_stock_entry.
        if not doc.get("dc_receipt_id"):
            doc.dc_receipt_id = identity["dc_receipt_id"]
        if not doc.get("batch_no"):
            doc.batch_no = identity["mix_barcode"]


def _apply_compound_header_to_doc(doc, payload_data):
    """Copy legacy-mandatory header fields from compound_inspection_data.

    Legacy Compound Inspection.validate() throws MandatoryError on:
        scan_employee, operator_id, operator_name, batch_no, posting_date,
        posting_time, qty (from batch_qty), cavity_no

    For COMPOUND_INSPECTION these are populated by the mapping engine
    (legacy_bridge_seeder.seed_compound_inspection_mapping). For
    COMPOUND_DEVIATION the mapping is intentionally empty
    (seed_compound_deviation_mapping leaves field_mappings = []), so the
    populate function is the ONLY thing that can write them.

    This shared helper covers BOTH paths so a Deviation gets the same
    header coverage as a regular CI, and the Inspection path picks up a
    safety-net write in case the mapping engine misses anything.

    Idempotent: each field is only set if currently empty, so prior writes
    by the mapping engine (or by other helpers) always take precedence.

    Bug ref: Reference ID 1777721078171 — Compound Deviation sync to
    Legacy failed with `MandatoryError: scan_employee, batch_no, qty,
    posting_date, cavity_no` because the unification refactor (commit
    1df2de8) replaced the deviation populate's per-field copies with the
    shared helpers, but the shared helpers only covered identity / SE /
    readings — not these legacy-mandatory header fields.
    """
    ci_data = payload_data.get("compound_inspection_data") or {}
    if not ci_data:
        return

    # (source key in compound_inspection_data, target field on legacy CI doc)
    field_pairs = [
        ("operator_id",   "scan_employee"),
        ("operator_id",   "operator_id"),
        ("operator_name", "operator_name"),
        ("batch_no",      "batch_no"),
        ("posting_date",  "posting_date"),
        ("posting_time",  "posting_time"),
        ("batch_qty",     "qty"),
        ("cavity_no",     "cavity_no"),
    ]
    for src_key, legacy_field in field_pairs:
        if not doc.get(legacy_field) and ci_data.get(src_key) is not None:
            doc.set(legacy_field, ci_data[src_key])


def _apply_compound_readings_to_doc(doc, payload_data):
    """Write QC readings + spec ranges + OOR flags onto the legacy doc.

    Accepts two payload shapes:
      1. Flat keys in compound_inspection_data (preferred):
            hardness_observed, no_enough_hardness, min_hardness, ...
      2. readings[] array in quality_inspection_data (fallback):
            [{specification, reading_1, min_value, max_value, status}, ...]

    Also handles the Quality Approver readings fallback: when readings are
    OOR + scan_quality_approver is set, copies <x>_observed → q_<x>_observed
    so Legacy's check_quality_approver_reading() doesn't throw.
    """
    ci_data = payload_data.get("compound_inspection_data") or {}
    qi_data = payload_data.get("quality_inspection_data") or {}

    # Path 1 — flat field copy (preferred; Console refactor canonical)
    flat_fields = [
        "scan_quality_approver",
        "hardness_observed", "no_enough_hardness", "min_hardness", "max_hardness",
        "sg_observed",       "no_enough_sg",       "sg_min",       "sg_max",
        "ts2_observed",      "no_enough_ts2",      "ts2_min",      "ts2_max",
        "tc_90_observed",    "no_enough_tc90",     "tc_90_min",    "tc_90_max",
    ]
    for field in flat_fields:
        if not doc.get(field) and ci_data.get(field) is not None:
            doc.set(field, ci_data[field])

    # Path 2 — readings[] array fallback (older payload shape)
    spec_dispatch = {
        "hardness":         ("hardness_observed", "min_hardness", "max_hardness", "no_enough_hardness"),
        "specific gravity": ("sg_observed",       "sg_min",        "sg_max",       "no_enough_sg"),
        "sg":               ("sg_observed",       "sg_min",        "sg_max",       "no_enough_sg"),
        "ts2":              ("ts2_observed",      "ts2_min",       "ts2_max",      "no_enough_ts2"),
    }
    for r in qi_data.get("readings", []) or []:
        spec_lc = str(r.get("specification", "")).lower().strip()
        if "tc" in spec_lc and "90" in spec_lc:
            obs_f, min_f, max_f, oor_f = (
                "tc_90_observed", "tc_90_min", "tc_90_max", "no_enough_tc90"
            )
        elif spec_lc in spec_dispatch:
            obs_f, min_f, max_f, oor_f = spec_dispatch[spec_lc]
        else:
            continue

        oor = 1 if r.get("status") == "Rejected" else 0
        if not doc.get(obs_f):
            doc.set(obs_f, r.get("reading_1"))
        if not doc.get(min_f):
            doc.set(min_f, r.get("min_value"))
        if not doc.get(max_f):
            doc.set(max_f, r.get("max_value"))
        if doc.get(oor_f) is None:
            doc.set(oor_f, oor)

    # Path 3 — Quality Approver readings fallback
    # Legacy's check_quality_approver_reading() throws if any q_<x>_observed
    # is empty when readings are OOR + scan_quality_approver is set.
    oor_flags = ["no_enough_hardness", "no_enough_sg", "no_enough_ts2", "no_enough_tc90"]
    pairs = [
        ("q_hardness_observed", "hardness_observed"),
        ("q_sg_observed",       "sg_observed"),
        ("q_ts2_observed",      "ts2_observed"),
        ("q_tc_90_observed",    "tc_90_observed"),
    ]
    if any(doc.get(f) for f in oor_flags) and doc.get("scan_quality_approver"):
        for q_field, orig_field in pairs:
            if not doc.get(q_field) and doc.get(orig_field):
                doc.set(q_field, doc.get(orig_field))


def _apply_deviation_extras(doc, payload_data):
    """Apply Compound Deviation-specific extras on top of a populated CI doc.

    Called AFTER the shared identity/SE/readings helpers have populated
    the CI body. Adds the things that distinguish a Deviation from a
    regular Compound Inspection:

      • status              (QM's decision: Accepted / Rejected / Rework)
      • scan_quality_approver + quality_approver_id + quality_approver_name
      • remarks             (deviation_reason)
      • posting_date / posting_time  (deviation event time)
      • cavity_no fallback  (see comment below)
    """
    dev_data = payload_data.get("compound_deviation_data") or {}

    if dev_data.get("status"):
        doc.status = dev_data["status"]

    if dev_data.get("approver_id"):
        doc.scan_quality_approver = dev_data["approver_id"]
        doc.quality_approver_id   = dev_data["approver_id"]
        doc.quality_approver_name = dev_data.get("approver_name") or ""

    if dev_data.get("deviation_reason"):
        doc.remarks = dev_data["deviation_reason"]

    if dev_data.get("posting_date"):
        doc.posting_date = dev_data["posting_date"]
    if dev_data.get("inspection_time"):
        doc.posting_time = dev_data["inspection_time"]

    # ── cavity_no fallback (TEMPORARY — track follow-up task) ─────────
    # cavity_no was declared in the Console Process Template + Bridge
    # mapping (`compound_inspection_data.cavity_no` → `cavity_no`) but
    # never wired through end-to-end on Console: no field on the
    # Console Inspection doctype, no input on the Dash UI. So the
    # Compound Deviation payload never carries cavity_no, and Legacy
    # Compound Inspection.validate() rejects with MandatoryError.
    #
    # Until cavity_no is wired through Console (doctype field + Dash
    # input + payload include), default to 1 here so Deviations can
    # submit. Most compounds run on a single cavity, so 1 is the right
    # statistical default — but log every fallback so ops can spot any
    # production runs that genuinely had multi-cavity moulds.
    #
    # Bug ref: Reference ID 1777721078171 (staging, 2026-05-02).
    if not doc.get("cavity_no"):
        try:
            frappe.log_error(
                title="Bridge: Deviation cavity_no defaulted to 1",
                message=(
                    "compound_inspection_data.cavity_no missing from "
                    "Compound Deviation payload — defaulted to 1 on the "
                    "Legacy Compound Inspection. Track Console wiring "
                    "(doctype field + Dash UI input + payload include) "
                    "as a follow-up task.\n\n"
                    f"scan_compound: {doc.get('scan_compound')!r}\n"
                    f"batch_no:      {doc.get('batch_no')!r}\n"
                    f"reference_id:  {payload_data.get('reference_id')!r}\n"
                ),
            )
        except Exception:
            # log_error itself can fail in test contexts; never block
            # the actual sync because of a logging failure.
            pass
        doc.cavity_no = 1


# ════════════════════════════════════════════════════════════════════════════
# Public populate functions — thin orchestrators over the shared helpers.
# ════════════════════════════════════════════════════════════════════════════

def populate_compound_inspection_fields(doc, data=None):
    """Populate a legacy Compound Inspection from a Console CI payload.

    Pipeline: identity → SE lookup → identity write → readings.
    Each step lives in a shared helper, ensuring single source of truth.
    """
    if not data:
        return

    identity  = _resolve_compound_identity(data)
    se_lookup = _lookup_legacy_stock_entry(identity)
    _apply_compound_identity_to_doc(doc, identity, se_lookup)
    _apply_compound_header_to_doc(doc, data)
    _apply_compound_readings_to_doc(doc, data)

@frappe.whitelist()
def bulk_release_clips(barcodes):
    """
    Clears clip occupancy in legacy site by retiring the mappings.
    Called from Console site during Bulk Clip Release.
    """
    if isinstance(barcodes, str):
        barcodes = json.loads(barcodes)
    
    if not barcodes:
        return {"status": "Success", "message": "No barcodes provided"}

    # Find active mappings for these clips
    targets = frappe.db.get_all(
        "Item Clip Mapping",
        filters={
            "sheeting_clip": ["in", barcodes],
            "is_retired": 0
        },
        pluck="name"
    )

    count = 0
    for name in targets:
        frappe.db.set_value("Item Clip Mapping", name, "is_retired", 1, update_modified=True)
        count += 1

    frappe.db.commit()
    
    return {
        "status": "Success",
        "message": f"Retired {count} clip mappings in legacy site",
        "barcodes_processed": barcodes
    }

def populate_sheeting_fields(doc, data=None):
    """
    Ensures critical fields are populated on the legacy Material Transfer for Sheeting.

    Gap fixes applied here:
    GAP-1: Use the persisted mix_barcode from payload items[] directly; only fall back
           to reconstruction (item_code + "_" + batch.rsplit("-",1)[0]) when the field
           is absent.  This prevents the bridge from computing the wrong key when the
           batch already carries a sheeting suffix (e.g. "C_26D28X6-1").
    GAP-3: Compute cutbit_qty from Item.cut_bit_percentage when the doc arrives
           without it already set, mirroring the legacy MaterialTransfer.validate() logic.
    """
    if not doc.material_transfer_type:
        doc.material_transfer_type = "Transfer Compound to Sheeting Warehouse"

    if not doc.source_warehouse:
        doc.source_warehouse = "U3-Store - SPP INDIA"

    if not doc.target_warehouse:
        doc.target_warehouse = "Sheeting Warehouse - SPP INDIA"

    # GAP-1: Reconcile mix_barcode on each batch row.
    # The payload arrives with mix_barcode already correct (item_code + "_" + original_batch)
    # from the Console normaliser fix. If for any reason it is absent, reconstruct it.
    payload_items = {
        it.get("spp_batch_number"): it.get("mix_barcode")
        for it in ((data or {}).get("items") or [])
        if it.get("spp_batch_number") and it.get("mix_barcode")
    }

    if hasattr(doc, "batches"):
        cutbit_total = 0.0
        fresh_item_code = None
        fresh_qty = 0.0

        for row in doc.batches:
            # Reconcile mix_barcode: use payload value first, then reconstruct
            if not getattr(row, "mix_barcode", None):
                persisted = payload_items.get(row.spp_batch_no or "")
                if persisted:
                    row.mix_barcode = persisted
                elif row.spp_batch_no:
                    parts = (row.spp_batch_no or "").rsplit("-", 1)
                    original = parts[0] if len(parts) == 2 and parts[1].isdigit() else row.spp_batch_no
                    row.mix_barcode = f"{row.item_code}_{original}" if original else row.spp_batch_no

            if row.batch_no and "Cutbit_" in row.batch_no:
                row.is_cut_bit_item = 1
                cutbit_total += (row.qty or 0)
            elif getattr(row, "is_cut_bit_item", 0) == 1:
                cutbit_total += (row.qty or 0)
            else:
                row.is_cut_bit_item = 0
                fresh_item_code = row.item_code
                fresh_qty = flt(row.qty or 0)

        # GAP-3: Compute cutbit_qty from Item.cut_bit_percentage when not already set,
        # mirroring MaterialTransfer.validate() in the legacy app.
        if not doc.get("cutbit_qty"):
            if cutbit_total > 0:
                doc.cutbit_qty = cutbit_total
            elif fresh_item_code and fresh_qty > 0:
                try:
                    cut_pct = frappe.db.get_value("Item", fresh_item_code, "cut_bit_percentage") or 0
                    if cut_pct:
                        doc.cutbit_qty = flt(fresh_qty * cut_pct / 100, 3)
                except Exception:
                    pass  # Non-critical; legacy will recalculate on validate()



def populate_cutbit_fields(doc, data=None):
    """
    Ensures critical fields are populated for Cut Bit Transfer.

    Bridge flow: the scan-time validate_clip_barcode step is skipped, so we
    resolve batch_no and transfer_from here using the payload asset_type and
    the active Item Clip/Bin Mapping on this Legacy site.

    Resolution strategy (in priority order):
    1.  Read asset_type from payload items to determine transfer_from
        ("Clip" → "Warming", "Bin" → "Blanking").
    2.  Per-row warehouse routing via item_group (3-way):
        - item_group == "Compound"       → default_sheeting_warehouse  (Sheeting Clips)
        - item_group == blanking_item_group → unit_2_warehouse           (Blanking Bins)
        - else                           → default_blanking_warehouse   (fallback)
    3.  For each child row, if batch_no is missing OR not found in Legacy IBSB,
        resolve it via the same lookup as legacy validate_clip_barcode:
        a. Clip path: JOIN tabSheeting Clip ON barcode_text = scan_barcode
           → derive mix_barcode key (compound + "_" + spp_batch_no.split('-')[0])
           → query Stock Entry Detail WHERE mix_barcode = key AND t_warehouse = row_source_wh
           → fallback: latest IBSB row by creation desc
        b. Bin path: Item Bin Mapping WHERE blanking__bin = scan_barcode
           → same SE Detail lookup via mix_barcode key
           → fallback: latest IBSB row
    4.  Raise frappe.throw on unresolved batch — no silent failures.
    """
    # Note: Cut Bit Transfer doctype does NOT have material_transfer_type —
    # that field belongs to Material Transfer. Do not set it here.

    try:
        # ── Console-flow header corrections ──────────────────────────────────
        # The Console parallel architecture sends reference_id = "CBT-<timestamp>"
        # which is not a real Stock Entry.  Clear it so Frappe's Link validator
        # doesn't reject the insert; the Legacy CBT on_submit() sets the real
        # stock_entry_reference after creating the SE.
        doc.flags.ignore_links = True
        if doc.get("stock_entry_reference"):
            se_ref = doc.stock_entry_reference
            if se_ref and not frappe.db.exists("Stock Entry", se_ref):
                doc.stock_entry_reference = None

        # employee: the Console flow uses run_as/operator_id — fall back gracefully
        if not doc.get("employee"):
            doc.employee = (
                (data or {}).get("operator")
                or (data or {}).get("run_as")
                or (data or {}).get("operator_id")
                or frappe.session.user
            )

        # cut_bit_item: derive from first item if not set by mapping engine
        if not doc.get("cut_bit_item") and (data or {}).get("items"):
            doc.cut_bit_item = (data or {})["items"][0].get("item_code")

        # B1 — 3-way warehouse routing (item_group, not header asset_type)
        # Legacy create_stock_entry uses item_group to pick source warehouse:
        #   Compound       → default_sheeting_warehouse
        #   blanking_ig    → unit_2_warehouse
        #   else           → default_blanking_warehouse
        spp_settings = frappe.get_single("SPP Settings")
        sheeting_wh = spp_settings.default_sheeting_warehouse or "Sheeting Warehouse - SPP INDIA"
        unit2_wh    = getattr(spp_settings, "unit_2_warehouse", None) or "Unit-2 Warehouse - SPP INDIA"
        blanking_wh = getattr(spp_settings, "default_blanking_warehouse", None) or "Blanking Warehouse - SPP INDIA"
        blanking_ig = getattr(spp_settings, "blanking_item_group", "") or ""

        def _source_wh_for_item(item_code):
            ig = frappe.db.get_value("Item", item_code, "item_group") or ""
            if ig == "Compound":
                return sheeting_wh
            elif blanking_ig and ig == blanking_ig:
                return unit2_wh
            else:
                return blanking_wh

        # 1. Determine transfer_from from payload asset_type (header field only)
        payload_items = (data or {}).get("items", [])
        first_asset_type = (payload_items[0].get("asset_type") if payload_items else None) or "Clip"
        if not doc.transfer_from:
            doc.transfer_from = "Warming" if first_asset_type == "Clip" else "Blanking"

        # 2. Resolve batch_no per child row
        for row in doc.items:
            # B1: per-row warehouse from item_group (not a shared header value)
            row_source_wh = _source_wh_for_item(row.item_code)

            # Check if the existing batch_no is valid in Legacy IBSB
            legacy_batch_valid = False
            if row.batch_no:
                legacy_batch_valid = bool(
                    frappe.db.get_value(
                        "Item Batch Stock Balance",
                        {"item_code": row.item_code, "batch_no": row.batch_no, "warehouse": row_source_wh},
                        "batch_no"
                    )
                )

            if not legacy_batch_valid:
                resolved_batch = None
                if row.scan_barcode:
                    asset_type = (
                        next(
                            (it.get("asset_type") for it in payload_items
                             if it.get("clip_name") == row.scan_barcode
                             or it.get("asset_id") == row.scan_barcode),
                            None
                        ) or first_asset_type
                    )

                    if asset_type == "Clip":
                        # B2 — Clip path: JOIN tabSheeting Clip on barcode_text
                        # scan_barcode = physical barcode (e.g. "LAZTZ9A2"), NOT the
                        # Sheeting Clip doc name. Must JOIN to resolve compound + spp_batch_number.
                        clip_rows = frappe.db.sql("""
                            SELECT CM.compound, CM.spp_batch_number
                            FROM `tabItem Clip Mapping` CM
                            JOIN `tabSheeting Clip` SC ON SC.name = CM.sheeting_clip
                            WHERE SC.barcode_text = %s AND CM.is_retired = 0
                            ORDER BY CM.creation DESC LIMIT 1
                        """, (row.scan_barcode,), as_dict=True)
                        clip_mapping = clip_rows[0] if clip_rows else None

                        if clip_mapping:
                            # Derive mix_barcode key — same as legacy validate_clip_barcode:
                            # compound + "_" + spp_batch_number.split('-')[0]
                            spp_stripped = (clip_mapping.spp_batch_number or "").split("-")[0]
                            mix_key = f"{clip_mapping.compound}_{spp_stripped}"

                            # Priority 1: exact SE Detail match via mix_barcode + warehouse
                            se_row = frappe.db.get_value(
                                "Stock Entry Detail",
                                {"mix_barcode": mix_key, "t_warehouse": row_source_wh},
                                "batch_no",
                                order_by="creation desc"
                            )
                            resolved_batch = se_row

                            # Priority 2: fallback to latest IBSB row
                            if not resolved_batch:
                                resolved_batch = frappe.db.get_value(
                                    "Item Batch Stock Balance",
                                    {"item_code": clip_mapping.compound, "warehouse": row_source_wh, "qty": [">", 0]},
                                    "batch_no",
                                    order_by="creation desc"
                                )
                    else:
                        # B2 — Bin path: blanking__bin stores the barcode directly
                        bin_mapping = frappe.db.get_value(
                            "Item Bin Mapping",
                            {"blanking__bin": row.scan_barcode, "is_retired": 0},
                            ["compound", "spp_batch_number"],
                            as_dict=True
                        )
                        if bin_mapping:
                            spp_stripped = (bin_mapping.spp_batch_number or "").split("-")[0]
                            mix_key = f"{bin_mapping.compound}_{spp_stripped}"

                            # Priority 1: exact SE Detail match
                            se_row = frappe.db.get_value(
                                "Stock Entry Detail",
                                {"mix_barcode": mix_key, "t_warehouse": row_source_wh},
                                "batch_no",
                                order_by="creation desc"
                            )
                            resolved_batch = se_row

                            # Priority 2: fallback to latest IBSB row
                            if not resolved_batch:
                                resolved_batch = frappe.db.get_value(
                                    "Item Batch Stock Balance",
                                    {"item_code": bin_mapping.compound, "warehouse": row_source_wh, "qty": [">", 0]},
                                    "batch_no",
                                    order_by="creation desc"
                                )

                if resolved_batch:
                    row.batch_no = resolved_batch
                else:
                    # B3 — Raise on unresolved batch — no silent failures
                    frappe.throw(
                        f"Cut Bit Transfer: cannot resolve Legacy batch for {row.item_code} "
                        f"(scan_barcode={row.scan_barcode}, asset_type={first_asset_type}, "
                        f"source_wh={row_source_wh}). "
                        "Ensure an active Item Clip/Bin Mapping exists on the Legacy site."
                    )

            # 3. Set per-row source warehouse so create_stock_entry uses it directly
            if not getattr(row, "ct_source_warehouse", None):
                row.ct_source_warehouse = row_source_wh

    except Exception:
        frappe.log_error(
            title="populate_cutbit_fields: enrichment failed",
            message=frappe.get_traceback()
        )
        raise

def populate_compound_deviation_fields(doc, data=None):
    """Populate a legacy Compound Inspection from a Console Deviation payload.

    Architectural note: from Legacy's perspective, a Compound Deviation IS a
    Compound Inspection — both create the same legacy doctype. This function
    delegates ALL identity/SE/readings logic to the same helpers as
    populate_compound_inspection_fields, then layers on the deviation-specific
    extras (QM signoff, status override, deviation reason).

    The previous implementation had ~200 lines of duplicated SE lookup logic
    that drifted out of sync with the Console payload shape (resulting in the
    "Stock Entry reference not found" bug when identity moved from
    compound_deviation_data into compound_inspection_data). This thin wrapper
    eliminates the drift surface.
    """
    if not data:
        return

    # ── Step 1: SAME identity + SE + readings pipeline as Compound Inspection ──
    identity  = _resolve_compound_identity(data)
    se_lookup = _lookup_legacy_stock_entry(identity)
    _apply_compound_identity_to_doc(doc, identity, se_lookup)
    _apply_compound_header_to_doc(doc, data)
    _apply_compound_readings_to_doc(doc, data)

    # ── Step 2: Source warehouse mapping (Compound Inspection WH → U3 Store) ──
    dev_data = data.get("compound_deviation_data") or {}
    if not doc.get("source_warehouse"):
        doc.source_warehouse = WAREHOUSE_MAP.get(
            dev_data.get("source_warehouse", ""),
            "U3-Store - SPP INDIA"
        )

    # ── Step 3: Quantity fields (Deviation-specific shape: dev_data.qty) ──────
    if dev_data.get("qty") is not None:
        if not doc.get("batch_qty"):
            doc.batch_qty = dev_data["qty"]
        if not doc.get("transfer_qty"):
            doc.transfer_qty = dev_data["qty"]

    if dev_data.get("operator_id") and not doc.get("operator_id"):
        doc.operator_id = dev_data["operator_id"]
    if dev_data.get("operator_name") and not doc.get("operator_name"):
        doc.operator_name = dev_data["operator_name"]

    # ── Step 4: Apply Deviation-specific extras (the only thing that ─────────
    #           distinguishes a Deviation from a regular CI on Legacy) ────────
    _apply_deviation_extras(doc, data)


def _canonical_blanking_bin_asset_name(bin_code):
    """Map a scanned bin barcode ("BLB 3") to its legacy Asset name ("BLB -00003").

    Legacy blanking-bin Assets are named "BLB -<n.zfill(5)>" while their
    barcode_text is the 3-digit "BLB 003" form, so a Console scan of "BLB 3"
    matches neither the stored barcode_text nor the Asset name directly. This
    mirrors Console's own _canonical_blanking_bin_asset_name used on the Ops leg.
    """
    parts = (bin_code or "").strip().split()
    if len(parts) == 2 and parts[0].upper() == "BLB" and parts[1].isdigit():
        return "BLB -{0}".format(parts[1].zfill(5))
    return None


def populate_blanking_dc_fields(doc, data=None):
    """Pre-insert enrichment for a legacy Blanking DC Entry created via Bridge.

    The generic mapping engine sets a few scalar header fields via the seeder
    mapping, but cannot handle:
      - bin_code (Link to Asset — needs barcode → Asset resolution on spp15)
      - child table rows (one row per clip+bin pair)
      - legacy Item Clip Mapping retirement when clip is fully consumed

    This function clears any partial child rows from the mapping engine and
    rebuilds them cleanly from the Console payload.
    """
    if not data:
        return

    ctx = data.get("context", data)
    items = ctx.get("items", [])
    if not items:
        frappe.throw("populate_blanking_dc_fields: no items in payload")

    metadata = ctx.get("metadata", {})

    # ── Header fields ──────────────────────────────────────────────────────────
    doc.employee     = ctx.get("operator_id") or metadata.get("run_as", "")
    doc.item_to_produce = ctx.get("item_to_produce") or metadata.get("produced_item", "")
    doc.posting_date = ctx.get("posting_date") or frappe.utils.today()

    # Use first item to populate parent-level clip / batch summary fields
    first = items[0]
    doc.sheeting_clip    = first.get("sheeting_clip", "")
    doc.scan_clip        = first.get("sheeting_clip", "")   # display barcode
    doc.spp_batch_number = first.get("spp_batch_number", "")

    # ── Child rows — clear engine-generated rows, rebuild from payload ─────────
    doc.set("items", [])

    for row in items:
        bin_barcode   = row.get("bin_code", "")   # Console bin_code = barcode_text
        gross_weight  = flt(row.get("gross_weight", 0))
        bin_weight    = flt(row.get("bin_weight", 0))
        net_weight    = flt(row.get("net_weight")) or max(0.0, gross_weight - bin_weight)
        compound      = row.get("compound") or row.get("item_code", "")
        spp_batch     = row.get("spp_batch_number", "")
        clip_name     = row.get("sheeting_clip", "")

        # Resolve barcode → legacy Asset name (blanking bins are Assets in v14).
        # Order: stored barcode_text → canonical "BLB -00000" name → exact name →
        # raw fallback. The canonical step is required because Console scans send
        # "BLB 3" while the Asset is named "BLB -00003" (barcode_text is the
        # 3-digit "BLB 003" form, which misses for low bin numbers). Without it
        # the raw fallback yields an invalid Asset link, and the legacy on_submit
        # throws while building Item Bin Mapping / Asset Movement.
        asset_name = None
        if bin_barcode:
            asset_name = frappe.db.get_value("Asset", {"barcode_text": bin_barcode}, "name")
            if not asset_name:
                canonical = _canonical_blanking_bin_asset_name(bin_barcode)
                if canonical and frappe.db.exists("Asset", canonical):
                    asset_name = canonical
            if not asset_name and frappe.db.exists("Asset", bin_barcode):
                asset_name = bin_barcode

        doc.append("items", {
            "scanned_item":      compound,
            "spp_batch_number":  spp_batch,
            "bin_code":          asset_name or bin_barcode,  # Link to Asset; fall back to barcode
            "asset_name":        bin_barcode,                # Data — store raw barcode for reference
            "bin_weight":        bin_weight,
            "gross_weight":      gross_weight,
            "net_weight":        net_weight,
            "t_item_to_produce": doc.item_to_produce,
            "sheeting_clip":     clip_name,
            "mix_barcode":       row.get("mix_barcode", ""),
        })

        # ── Retire legacy Item Clip Mapping when clip is fully consumed ─────────
        if clip_name and net_weight > 0:
            legacy_mapping = frappe.db.get_value(
                "Item Clip Mapping",
                {"sheeting_clip": clip_name, "is_retired": 0},
                ["name", "qty"],
                as_dict=True,
            )
            if legacy_mapping:
                new_qty = max(0.0, flt(legacy_mapping.qty) - net_weight)
                update_vals = {"qty": new_qty}
                if new_qty == 0:
                    update_vals["is_retired"] = 1
                frappe.db.set_value("Item Clip Mapping", legacy_mapping.name, update_vals)

    # ── Parent-level bin summary (first bin for single-bin entries) ────────────
    if doc.items:
        first_row = doc.items[0]
        doc.bin_code        = first_row.bin_code
        doc.bin_weight      = first_row.bin_weight
        doc.gross_weight_kgs = sum(flt(r.gross_weight) for r in doc.items)
        doc.net_weight_kgs   = sum(flt(r.net_weight)   for r in doc.items)


def populate_work_planning_fields(doc, data):
    """
    Enriches Legacy Work Planning document from Console payload.
    Ensures Lot Numbers and Reference IDs are correctly mapped.
    """
    if not data:
        return

    ctx = data.get("context", data)
    items = ctx.get("items", [])
    
    # Header fields
    doc.date = ctx.get("date")
    doc.shift_type = ctx.get("shift_type")
    doc.shift_series = ctx.get("shift_series")
    doc.shift_time = ctx.get("shift_time")
    doc.scan_supervisor = ctx.get("scan_supervisor")
    doc.reference_id = ctx.get("reference_id") or ctx.get("metadata", {}).get("reference_id")
    
    # Child rows
    doc.set("items", [])
    for row in items:
        # Resolve mould value to legacy Asset Name to pass Link Validation
        mould_val = row.get("mould")
        if mould_val:
            mould_ref = frappe.db.get_value("Mould Specification", mould_val, "mould_ref")
            if mould_ref:
                mould_asset = mould_ref
            else:
                mould_asset = frappe.db.get_value("Asset", {"item_code": mould_val}, "name") or mould_val
        else:
            mould_asset = mould_val

        doc.append("items", {
            "item": row.get("item"),
            "work_station": row.get("work_station"),
            "mould": mould_asset,
            "bom": row.get("bom"),
            "lot_number": row.get("lot_number"),
            "ops_job_card": row.get("job_card")
        })


def _restore_console_lot_numbers(doc, console_lots):
    """Restore Console's lot number onto each Job Card / Work Plan Item.

    Legacy ``on_submit_value`` regenerates every Job Card's ``batch_code`` from the
    legacy Moulding Serial No counter (work_planning.update_job_cards), overwriting
    the Console lot the bridge wrote. Console and legacy keep independent serial
    counters, so the two diverge in the serial suffix — breaking the lot↔Job Card
    link that downstream scans (e.g. Blank Bin Issue: Job Card where
    batch_code == scan_production_lot) depend on. Console is the source of truth for
    the lot, so write it back, regenerating the printed barcode to stay consistent.
    Rows map to Console lots by order, which the populate above preserves.
    """
    from shree_polymer_custom_app.shree_polymer_custom_app.doctype.work_planning.work_planning import (
        generate_barcode,
    )
    for row, console_lot in zip(doc.items, console_lots):
        if not console_lot or not row.job_card:
            continue
        if frappe.db.get_value("Job Card", row.job_card, "batch_code") == console_lot:
            continue
        updates = {"batch_code": console_lot}
        barcode = generate_barcode(console_lot)
        if barcode:
            updates["barcode_text"] = barcode.get("barcode_text")
            updates["barcode_image_url"] = barcode.get("barcode")
        frappe.db.set_value("Job Card", row.job_card, updates)
        frappe.db.set_value("Work Plan Item", row.name, "lot_number", console_lot)


def _resolve_blank_bin_asset_name(bin_candidate):
    """Resolve a scanned bin barcode to its legacy Asset name.

    Order: stored barcode_text ("BLB 003") → canonical "BLB -00000" name →
    exact name. Returns None if unresolvable. Shared by the Blank Bin Issue
    populate and idempotency paths so both key off the same resolved Asset.
    """
    if not bin_candidate:
        return None
    name = frappe.db.get_value("Asset", {"barcode_text": bin_candidate}, "name")
    if name:
        return name
    canonical = _canonical_blanking_bin_asset_name(bin_candidate)
    if canonical and frappe.db.exists("Asset", canonical):
        return canonical
    if frappe.db.exists("Asset", bin_candidate):
        return bin_candidate
    return None


def populate_deflash_dispatch_fields(doc, data=None):
    """Resolve each item's per-vendor warehouse from the DFxxx vendor code.

    Console (Ops model) sends only the vendor CODE (warehouse_code, e.g. 'DF147')
    — the per-vendor warehouse exists only on Legacy. Match the legacy Warehouse
    whose name starts with the code ('DF147:  Vijayalakshmi M - SPP INDIA'), so
    the legacy create_stock_entry moves to the right vendor warehouse.
    """
    for row in doc.get("items") or []:
        code = str(row.get("warehouse_code") or row.get("warehouse_id") or "").split(":")[0].strip()
        if not code:
            continue
        wh = (frappe.db.get_value("Warehouse", {"name": ["like", f"{code}:%"]}, "name")
              or frappe.db.get_value("Warehouse", {"name": ["like", f"{code}%"]}, "name"))
        if wh:
            row.warehouse_id = wh
            row.warehouse = wh
            row.warehouse_code = code


def populate_blank_bin_issue_fields(doc, data=None):
    """Pre-insert enrichment for a legacy Blank Bin Issue created via Bridge.

    Blank Bin Issue is a scan-and-record doc (no downstream Stock Entry / Asset
    Movement). Its Link fields must resolve to *legacy* records or the insert
    fails link validation:
      - bin       (Link→Asset)    : Console sends a bin barcode; resolve to the
                                    legacy Asset name ("BLB -00003").
      - job_card  (Link→Job Card) : Console sends the *Ops* job card, which does
                                    not exist on Legacy. The legacy Job Card is
                                    the one whose batch_code equals the scanned
                                    production lot (created by the legacy Work
                                    Planning mirror).
      - mould     (Link→Asset)    : resolve via Mould Specification.mould_ref
                                    (same approach as populate_work_planning_fields).

    scan_bin (barcode_text form "BLB 003") and asset_name ("Bin BLB 003") are
    derived from the resolved Asset to match native legacy records. The legacy
    validate() rebuilds the single child row from these header fields.
    """
    if not data:
        return

    ctx = data.get("context", data)
    scan_lot = ctx.get("scan_production_lot", "")
    bin_candidate = ctx.get("scan_bin") or ctx.get("bin", "")

    # bin → legacy Asset; derive barcode_text + asset_name from the resolved Asset
    asset_name = _resolve_blank_bin_asset_name(bin_candidate)
    barcode_text = (frappe.db.get_value("Asset", asset_name, "barcode_text")
                    if asset_name else None) or ctx.get("scan_bin", "")

    # job_card → legacy Job Card via batch_code == scanned production lot
    legacy_job_card = None
    if scan_lot:
        legacy_job_card = frappe.db.get_value("Job Card", {"batch_code": scan_lot}, "name")

    # mould → legacy Asset / mould_ref
    mould_val = ctx.get("mould")
    if mould_val:
        mould_ref = frappe.db.get_value("Mould Specification", mould_val, "mould_ref")
        if mould_ref:
            mould_resolved = mould_ref
        else:
            mould_resolved = frappe.db.get_value("Asset", {"item_code": mould_val}, "name") or mould_val
    else:
        mould_resolved = mould_val

    doc.scan_production_lot = scan_lot
    doc.scan_bin            = barcode_text
    doc.bin                 = asset_name or bin_candidate
    doc.asset_name          = "Bin {0}".format(barcode_text) if barcode_text else ctx.get("asset_name", "")
    doc.job_card            = legacy_job_card or ctx.get("job_card")
    doc.production_item     = ctx.get("production_item")
    doc.qty_to_manufacture  = flt(ctx.get("qty_to_manufacture"))
    doc.press               = ctx.get("press")
    doc.mould               = mould_resolved
    doc.bin_weight          = flt(ctx.get("bin_weight"))
    doc.compound            = ctx.get("compound")
    doc.spp_batch_number    = ctx.get("spp_batch_number", "")
    doc.qty                 = flt(ctx.get("qty"))
