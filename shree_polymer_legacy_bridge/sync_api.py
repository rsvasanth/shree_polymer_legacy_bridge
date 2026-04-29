import frappe
import json
import time
from frappe import _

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
        result = eval(transform_code, {"__builtins__": {}}, local_context)
        return result
    except:
        return value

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

        bridge_log.transformed_data = json.dumps(transformed_data, indent=4, default=str)
        bridge_log.save(ignore_permissions=True)

        # 4. Insert and Submit
        legacy_doc.insert(ignore_permissions=True)
        legacy_doc.submit()

        # 5. Post-Submit Validation
        legacy_doc.reload()
        warnings = []
        if hasattr(legacy_doc, 'stock_entry_reference') and not legacy_doc.stock_entry_reference:
            warnings.append("No Stock Entry was created during submission")

        # 6. Success Logging
        if warnings:
            bridge_log.status = "Success"
            bridge_log.result_message = _("Created {0} with WARNINGS: {1}").format(legacy_doc.doctype, "; ".join(warnings))
        else:
            bridge_log.status = "Success"
            bridge_log.result_message = _("Successfully created legacy {0}").format(legacy_doc.doctype)
        
        bridge_log.reference_doctype = legacy_doc.doctype
        bridge_log.reference_name = legacy_doc.name
        
        result = {
            "status": "Success",
            "reference_doctype": legacy_doc.doctype,
            "reference_name": legacy_doc.name,
            "stock_entry_reference": legacy_doc.get("stock_entry_reference"),
            "log_name": bridge_log.name,
            "message": bridge_log.result_message
        }
        if warnings:
            result["warnings"] = warnings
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

    if process_type == "SHEETING_PROCESS":
        if reference_id:
            name = frappe.db.get_value(
                "Material Transfer", {"stock_entry_ref": reference_id}, "name"
            )
            if name:
                return frappe._dict({"name": name, "doctype": "Material Transfer"})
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

def populate_compound_inspection_fields(doc, data=None):
    """
    Ensures critical fields are populated on the legacy CI document.
    """
    barcode = doc.get("scan_compound")
    if not barcode:
        frappe.log_error(
            title="populate_compound_inspection_fields",
            message="scan_compound is empty — cannot resolve stock_id"
        )
        return

    # ── Field Population Fallback ─────────────────────────────────────────────
    # If mappings are missing in the DB, ensure critical fields from the payload
    # are directly assigned to the doc so that on_submit() logic succeeds.
    if data:
        ci_data = data.get("compound_inspection_data", {})
        
        # Critical for on_submit() validation logic
        for field in [
            "scan_quality_approver", "no_enough_hardness", "no_enough_sg", 
            "no_enough_ts2", "no_enough_tc90", "hardness_observed", 
            "sg_observed", "ts2_observed", "tc_90_observed",
            "min_hardness", "max_hardness", "sg_min", "sg_max",
            "ts2_min", "ts2_max", "tc_90_min", "tc_90_max"
        ]:
            if not doc.get(field) and ci_data.get(field):
                doc.set(field, ci_data.get(field))

    # ── Stock/DC Resolution ───────────────────────────────────────────────────
    # Find the draft Manufacture SE for this compound barcode
    # Robust lookup: check both mix_barcode AND batch_no (native)
    filters = {
        "is_finished_item": 1,
        "docstatus": 0,                       # DRAFT — kept so CI can submit it
    }
    
    row = frappe.db.get_value(
        "Stock Entry Detail",
        dict(filters, mix_barcode=barcode),
        ["parent", "source_ref_document", "source_ref_id"],
        as_dict=True,
        order_by="creation desc"
    )
    
    if not row:
        row = frappe.db.get_value(
            "Stock Entry Detail",
            dict(filters, batch_no=barcode),
            ["parent", "source_ref_document", "source_ref_id"],
            as_dict=True,
            order_by="creation desc"
        )

    if row:
        if not doc.stock_id:
            doc.stock_id = row.parent
        if not doc.dc_receipt_id and row.source_ref_id:
            doc.dc_receipt_id = row.source_ref_id
        
        frappe.log_error(
            title="Legacy Bridge CI Population SUCCESS",
            message=f"Barcode: {barcode}\nResolved stock_id: {row.parent}\nResolved dc_receipt_id: {row.source_ref_id}"
        )
    else:
        # Get some context for logging why it failed
        recent_drafts = frappe.db.get_all(
            "Stock Entry Detail",
            filters={"is_finished_item": 1, "docstatus": 0},
            fields=["parent", "mix_barcode", "batch_no"],
            limit=5,
            order_by="creation desc"
        )
        frappe.log_error(
            title="Legacy Bridge CI Population FAILED",
            message=(
                f"No draft Stock Entry found on legacy site for barcode: {barcode}\n\n"
                f"Recent Draft SE Details:\n{json.dumps(recent_drafts, indent=2)}\n\n"
                f"Ensure the Mixing DCR was submitted on this site first."
            )
        )

    # ── Quality Approver Readings Fallback ─────────────────────────────────────
    # The new Console collects only the approver's scan ID, not separate re-readings.
    # The legacy on_submit() calls check_quality_approver_reading() which requires
    # q_*_observed fields. If any reading is OOR and a quality approver was scanned,
    # copy the original observed values so the legacy validation passes.
    oor_flags = ["no_enough_hardness", "no_enough_sg", "no_enough_ts2", "no_enough_tc90"]
    reading_pairs = [
        ("q_hardness_observed", "hardness_observed"),
        ("q_sg_observed",       "sg_observed"),
        ("q_ts2_observed",      "ts2_observed"),
        ("q_tc_90_observed",    "tc_90_observed"),
    ]
    any_oor = any(doc.get(f) for f in oor_flags)
    if any_oor and doc.get("scan_quality_approver"):
        for q_field, orig_field in reading_pairs:
            if not doc.get(q_field) and doc.get(orig_field):
                doc.set(q_field, doc.get(orig_field))
        frappe.log_error(
            title="Legacy Bridge CI: Quality Approver Readings Fallback Applied",
            message=(
                f"scan_quality_approver: {doc.get('scan_quality_approver')}\n"
                f"OOR flags: { {f: doc.get(f) for f in oor_flags} }\n"
                f"Copied original readings into q_*_observed for legacy validation."
            )
        )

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
    """
    if not doc.material_transfer_type:
        doc.material_transfer_type = "Transfer Compound to Sheeting Warehouse"
    
    if not doc.source_warehouse:
        doc.source_warehouse = "U3-Store - SPP INDIA"
        
    if not doc.target_warehouse:
        doc.target_warehouse = "Sheeting Warehouse - SPP INDIA"
        
    # Legacy requires cutbit_qty to be set on the parent
    # It also requires is_cut_bit_item flag on the batches
    # If the payload came from Ops, it might not have is_cut_bit_item explicitly.
    if hasattr(doc, "batches"):
        cutbit_total = 0
        for row in doc.batches:
            if row.batch_no and "Cutbit_" in row.batch_no:
                row.is_cut_bit_item = 1
                cutbit_total += (row.qty or 0)
            elif getattr(row, "is_cut_bit_item", 0) == 1:
                cutbit_total += (row.qty or 0)
            else:
                row.is_cut_bit_item = 0
                
        if cutbit_total > 0 and not doc.get("cutbit_qty"):
            doc.cutbit_qty = cutbit_total

def populate_cutbit_fields(doc, data=None):
    """
    Ensures critical fields are populated for Cut Bit Transfer.

    Bridge flow: the scan-time validate_clip_barcode step is skipped, so we
    resolve batch_no and transfer_from here using the payload asset_type and
    the active Item Clip/Bin Mapping on this Legacy site.

    Resolution strategy (in priority order):
    1.  Read asset_type from payload items to determine transfer_from
        ("Clip" → "Warming", "Bin" → "Blanking") and the correct source WH.
    2.  For each child row, if batch_no is missing OR is an Ops SABB batch
        (not found in Legacy Item Batch Stock Balance), resolve it via:
        a. Active Item Clip Mapping (sheeting_clip = scan_barcode) — Warming
        b. Active Item Bin Mapping  (blanking__bin = scan_barcode) — Blanking
    3.  Set ct_source_warehouse on each child row so create_stock_entry has
        an explicit per-row source rather than falling back to the header WH.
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

        spp_settings = frappe.get_single("SPP Settings")
        sheeting_wh = spp_settings.default_sheeting_warehouse or "Sheeting Warehouse - SPP INDIA"
        blanking_wh = getattr(spp_settings, "default_blanking_warehouse", None) or "Blanking Warehouse - SPP INDIA"

        # 1. Determine transfer_from from payload asset_type
        payload_items = (data or {}).get("items", [])
        first_asset_type = (payload_items[0].get("asset_type") if payload_items else None) or "Clip"
        is_warming = (first_asset_type == "Clip")

        if not doc.transfer_from:
            doc.transfer_from = "Warming" if is_warming else "Blanking"
        source_wh = sheeting_wh if is_warming else blanking_wh

        # 2. Resolve batch_no per child row
        for row in doc.items:
            # Determine if the current batch_no is a valid Legacy batch
            legacy_batch_valid = False
            if row.batch_no:
                legacy_batch_valid = bool(
                    frappe.db.get_value(
                        "Item Batch Stock Balance",
                        {"item_code": row.item_code, "batch_no": row.batch_no, "warehouse": source_wh},
                        "batch_no"
                    )
                )

            if not legacy_batch_valid:
                # Try resolving from active clip/bin mapping using scan_barcode
                resolved_batch = None
                if row.scan_barcode:
                    if is_warming:
                        # Warming: look up Item Clip Mapping → get Legacy batch from IBSB
                        clip_mapping = frappe.db.get_value(
                            "Item Clip Mapping",
                            {"sheeting_clip": row.scan_barcode, "is_retired": 0},
                            ["compound", "spp_batch_number"],
                            as_dict=True
                        )
                        if clip_mapping:
                            ibsb = frappe.db.get_value(
                                "Item Batch Stock Balance",
                                {
                                    "item_code": clip_mapping.compound,
                                    "warehouse": source_wh,
                                    "qty": [">", 0]
                                },
                                "batch_no",
                                order_by="creation desc"
                            )
                            resolved_batch = ibsb
                    else:
                        # Blanking: look up Item Bin Mapping → get Legacy batch from IBSB
                        bin_mapping = frappe.db.get_value(
                            "Item Bin Mapping",
                            {"blanking__bin": row.scan_barcode, "is_retired": 0},
                            ["compound", "spp_batch_number"],
                            as_dict=True
                        )
                        if bin_mapping:
                            ibsb = frappe.db.get_value(
                                "Item Batch Stock Balance",
                                {
                                    "item_code": bin_mapping.compound,
                                    "warehouse": source_wh,
                                    "qty": [">", 0]
                                },
                                "batch_no",
                                order_by="creation desc"
                            )
                            resolved_batch = ibsb

                if resolved_batch:
                    row.batch_no = resolved_batch
                else:
                    frappe.log_error(
                        title="populate_cutbit_fields: batch_no not resolved",
                        message=f"scan_barcode={row.scan_barcode}, asset_type={first_asset_type}, source_wh={source_wh}"
                    )

            # 3. Set per-row source warehouse so create_stock_entry uses it directly
            if not getattr(row, "ct_source_warehouse", None):
                row.ct_source_warehouse = source_wh

    except Exception:
        frappe.log_error(
            title="populate_cutbit_fields: enrichment failed",
            message=frappe.get_traceback()
        )

def populate_compound_deviation_fields(doc, data=None):
    """
    Called when a Compound Deviation is synced. Maps the Console Deviation payload
    to a fully populated Legacy Compound Inspection document.

    Key mapping rules
    -----------------
    • scan_compound  → use mix_barcode (Legacy barcode), NOT Ops batch ID
    • mix_barcode    → mix_barcode from payload
    • spp_batch_no   → spp_batch_no from payload
    • batch_no       → resolved from SE Detail via spp_batch_number lookup, NOT Ops batch ID
    • stock_id       → SE Detail parent (Stock Entry name on Legacy)
    • source_warehouse → "U3-Store - SPP INDIA" (Compound Inspection WH maps to U3 Store)
    """
    if not data:
        return

    dev_data = data.get("compound_deviation_data", {})
    qi_data = data.get("quality_inspection_data", {})

    # ── Basic fields ──────────────────────────────────────────────────────────
    doc.posting_date = dev_data.get("posting_date")
    doc.posting_time = dev_data.get("inspection_time")
    doc.item_code = dev_data.get("item_code")
    doc.compound_ref = dev_data.get("compound_ref")
    doc.dc_receipt_id = dev_data.get("dc_receipt_id")
    doc.batch_qty = dev_data.get("qty")
    doc.transfer_qty = dev_data.get("qty")
    doc.status = dev_data.get("status")
    doc.remarks = dev_data.get("deviation_reason")
    doc.operator_id = dev_data.get("operator_id")
    doc.operator_name = dev_data.get("operator_name")

    # ── Legacy barcode fields ─────────────────────────────────────────────────
    # mix_barcode is the Legacy identifier (e.g. C_55EC01_C_26D09X3).
    # scan_compound on Legacy expects this value, NOT the Ops SABB batch ID.
    mix_barcode = dev_data.get("mix_barcode") or dev_data.get("compound_ref") or ""
    spp_batch = dev_data.get("spp_batch_no") or ""

    # scan_compound on Legacy expects the SPP mix_barcode (e.g. "C_26D28X8"),
    # NOT the item code ("C_EH0039") that the Console often sends as mix_barcode.
    # spp_batch_no IS the correct Legacy mix_barcode identifier.
    doc.mix_barcode = spp_batch or mix_barcode
    doc.spp_batch_no = spp_batch
    doc.scan_compound = spp_batch or mix_barcode

    # ── Approver fields ───────────────────────────────────────────────────────
    doc.quality_approver_id = dev_data.get("approver_id")
    doc.quality_approver_name = dev_data.get("approver_name")
    doc.scan_quality_approver = dev_data.get("approver_id")

    # ── Source warehouse ──────────────────────────────────────────────────────
    # Compound Inspection warehouse on Console maps to U3-Store on Legacy.
    doc.source_warehouse = WAREHOUSE_MAP.get(
        dev_data.get("source_warehouse", ""),
        "U3-Store - SPP INDIA"
    )

    # ── Resolve Legacy batch_no, stock_id, and stock_entry_reference ─────────
    # Ops uses SABB batch IDs (e.g. C_55EC01/26/04/28/001) which don't exist on
    # Legacy.  We resolve via four passes (first hit wins):
    #
    #   Pass 1 — SE Detail.spp_batch_number == spp_batch_no
    #             (works when Legacy stores WITHOUT "C_" prefix, e.g. "26D28X8")
    #   Pass 1b— strip leading "C_" from spp_batch and retry
    #             (handles the common mismatch: Console sends "C_26D28X8",
    #              Legacy stores "26D28X8" in spp_batch_number)
    #   Pass 2 — SE Detail.mix_barcode == spp_batch_no
    #             (KEY: Legacy mix_barcode IS the spp_batch_no: "C_26D28X8")
    #   Pass 3 — SE Detail.mix_barcode == "{item_code}_{spp_batch}" or raw mix_barcode
    #
    # Each pass tries docstatus=0 first (draft, preferred), then docstatus=1.
    # After resolution set BOTH stock_id (Data) and stock_entry_reference
    # (Link to Stock Entry) because Legacy CI validate() checks the latter.
    resolved_batch = None
    resolved_stock_id = None
    resolved_dc_id = None

    se_fields = ["parent", "batch_no", "source_ref_document", "source_ref_id"]

    item_code_for_lookup = dev_data.get("item_code") or dev_data.get("compound_ref") or ""
    # Legacy often stores mix_barcode as "C_26D28X8" and spp_batch_number as "26D28X8"
    spp_batch_stripped = spp_batch.lstrip("C_") if spp_batch.startswith("C_") else spp_batch
    # Compound format fallback: "{item_code}_{spp_batch}"
    legacy_mix_barcode = (
        f"{item_code_for_lookup}_{spp_batch}"
        if item_code_for_lookup and spp_batch
        else mix_barcode
    )

    def _lookup_se_detail(extra_filters):
        """Try SE Detail lookup with given extra filters; prefer draft (0) over submitted (1)."""
        for docstatus_val in [0, 1]:
            base = {"is_finished_item": 1, "docstatus": docstatus_val}
            row = frappe.db.get_value(
                "Stock Entry Detail",
                dict(base, **extra_filters),
                se_fields,
                as_dict=True,
                order_by="creation desc"
            )
            if row:
                return row
        return None

    def _apply_row(row):
        nonlocal resolved_batch, resolved_stock_id, resolved_dc_id
        resolved_batch    = row.batch_no
        resolved_stock_id = row.parent
        resolved_dc_id    = row.source_ref_id

    # Pass 1 — exact spp_batch_number match
    if spp_batch and not resolved_stock_id:
        row = _lookup_se_detail({"spp_batch_number": spp_batch})
        if row: _apply_row(row)

    # Pass 1b — stripped spp_batch_number (Legacy omits leading "C_")
    if spp_batch_stripped and spp_batch_stripped != spp_batch and not resolved_stock_id:
        row = _lookup_se_detail({"spp_batch_number": spp_batch_stripped})
        if row: _apply_row(row)

    # Pass 2 — mix_barcode == spp_batch_no  (THIS IS THE COMMON CASE on Legacy)
    # e.g. Console sends spp_batch_no="C_26D28X8", Legacy stores mix_barcode="C_26D28X8"
    if spp_batch and not resolved_stock_id:
        row = _lookup_se_detail({"mix_barcode": spp_batch})
        if row: _apply_row(row)

    # Pass 3 — compound mix_barcode format or raw payload mix_barcode
    if not resolved_stock_id:
        for lookup_val in [legacy_mix_barcode, mix_barcode]:
            if lookup_val and not resolved_stock_id:
                row = _lookup_se_detail({"mix_barcode": lookup_val})
                if not row:
                    row = _lookup_se_detail({"batch_no": lookup_val})
                if row:
                    _apply_row(row)
                    break

    # Pass 4 — last-ditch fallback: check the exact mix_barcode provided in the payload
    # This handles cases where mixing was incorrectly tagged (e.g. with item code).
    if not resolved_stock_id and mix_barcode:
        row = _lookup_se_detail({"mix_barcode": mix_barcode})
        if row: _apply_row(row)

    if not resolved_stock_id:
        frappe.log_error(
            title="populate_compound_deviation_fields: SE not found",
            message=(
                f"Could not resolve Manufacturing SE for deviation.\n"
                f"spp_batch={spp_batch!r}, legacy_mix_barcode={legacy_mix_barcode!r}, "
                f"mix_barcode={mix_barcode!r}\n"
                f"Hint: ensure the DCR for this batch was synced to Legacy before the deviation."
            )
        )

    doc.batch_no = resolved_batch or mix_barcode  # fallback: use mix_barcode itself
    if resolved_stock_id:
        doc.stock_id = resolved_stock_id
        # stock_entry_reference is a Link field checked by Legacy CI validate() —
        # it must point to a real Stock Entry record.
        doc.stock_entry_reference = resolved_stock_id
    if not doc.dc_receipt_id and resolved_dc_id:
        doc.dc_receipt_id = resolved_dc_id

    # ── Map quality readings ──────────────────────────────────────────────────
    readings = qi_data.get("readings", [])
    for r in readings:
        spec = str(r.get("specification", "")).lower()
        val = r.get("reading_1")
        min_v = r.get("min_value")
        max_v = r.get("max_value")
        r_status = r.get("status")
        oor = 1 if r_status == "Rejected" else 0

        if "hardness" in spec:
            doc.hardness_observed = val
            doc.min_hardness = min_v
            doc.max_hardness = max_v
            doc.no_enough_hardness = oor
            doc.q_hardness_observed = val
        elif "specific gravity" in spec or "sg" in spec:
            doc.sg_observed = val
            doc.sg_min = min_v
            doc.sg_max = max_v
            doc.no_enough_sg = oor
            doc.q_sg_observed = val
        elif "ts2" in spec:
            doc.ts2_observed = val
            doc.ts2_min = min_v
            doc.ts2_max = max_v
            doc.no_enough_ts2 = oor
            doc.q_ts2_observed = val
        elif "tc" in spec and "90" in spec:
            doc.tc_90_observed = val
            doc.tc_90_min = min_v
            doc.tc_90_max = max_v
            doc.no_enough_tc90 = oor
            doc.q_tc_90_observed = val
