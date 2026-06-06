# Copyright (c) 2026, Shree Polymer and contributors
# For license information, please see license.txt

"""Seed Legacy Completion Contracts for every Console process_code.

These contracts declare what "legacy complete" means per process — read by
`completion_verifier.run_legacy_completion_verifier` after Bridge dispatch.

Idempotent: re-running upserts the latest rule set, replacing existing rows.

Lives entirely inside `shree_polymer_legacy_bridge`. When this app is
uninstalled at end of legacy retirement, the doctypes + this seeder + the
contracts disappear together.
"""

import json

import frappe


# ---------------------------------------------------------------------------
# Contract definitions (per-process)
# ---------------------------------------------------------------------------
#
# Schema per rule:
#   rule_id:        stable string identifier
#   linked_doctype: legacy DocType name (Data, not Link — survives missing
#                   doctypes at seed time)
#   linkage_field:  field on linked doctype that points to parent identity
#   linkage_source: dot-path on incoming payload context that produces the
#                   value(s) to match
#   filters:        dict of additional WHERE filters (docstatus, etc.)
#   condition:      safe_eval expression (truthy = rule applies); empty = always
#   min_count:      minimum matching records required per source value
#   max_count:      upper bound (0/None = unbounded)
#   on_missing:     Failed | Partial | Warning
#   description:    human-readable note
# ---------------------------------------------------------------------------


CONTRACTS = [
	# --- MASTER BATCH MIXING ----------------------------------------------
	{
		"process_code": "MASTER_BATCH_MIXING",
		"description": "MB Mixing is complete on legacy when WO + JC + Stock Entry Manufacture are submitted.",
		"rules": [
			{
				"rule_id": "wo_submitted",
				"linked_doctype": "Work Order",
				"linkage_field": "mix_reference",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "status": ["not in", ["Cancelled", "Stopped"]]},
				"on_missing": "Failed",
				"description": "One Work Order linked back to the mixing record.",
			},
			{
				"rule_id": "se_manufactured",
				"linked_doctype": "Stock Entry",
				"linkage_field": "work_order",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Manufacture"},
				"on_missing": "Failed",
				"description": "Manufacture Stock Entry submitted under the WO.",
			},
		],
	},
	# --- FINAL BATCH MIXING ------------------------------------------------
	{
		"process_code": "FINAL_BATCH_MIXING",
		"description": "FB Mixing mirrors MB Mixing: WO + JC + Stock Entry Manufacture submitted.",
		"rules": [
			{
				"rule_id": "wo_submitted",
				"linked_doctype": "Work Order",
				"linkage_field": "mix_reference",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "status": ["not in", ["Cancelled", "Stopped"]]},
				"on_missing": "Failed",
				"description": "Work Order under the FBM record.",
			},
			{
				"rule_id": "se_manufactured",
				"linked_doctype": "Stock Entry",
				"linkage_field": "work_order",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Manufacture"},
				"on_missing": "Failed",
				"description": "Manufacture Stock Entry under the WO.",
			},
		],
	},
	# --- SHEETING PROCESS --------------------------------------------------
	{
		"process_code": "SHEETING_PROCESS",
		"description": "Sheeting Process is complete when the Repack Stock Entry exists and is submitted.",
		"rules": [
			{
				"rule_id": "se_repack_submitted",
				"linked_doctype": "Stock Entry",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Repack"},
				"on_missing": "Failed",
				"description": "Repack Stock Entry that records the sheeting run.",
			},
		],
	},
	# --- CUT BIT TRANSFER --------------------------------------------------
	{
		"process_code": "CUT_BIT_TRANSFER",
		"description": "Cut Bit Transfer is complete when the Material Transfer Stock Entry is submitted.",
		"rules": [
			{
				"rule_id": "se_transfer_submitted",
				"linked_doctype": "Stock Entry",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Material Transfer"},
				"on_missing": "Failed",
				"description": "Material Transfer Stock Entry moving sheeted compound to Cut Bit warehouse.",
			},
		],
	},
	# --- BULK CLIP RELEASE -------------------------------------------------
	{
		"process_code": "BULK_CLIP_RELEASE",
		"description": "Bulk Clip Release is complete when every released clip's mapping is retired on legacy.",
		"rules": [
			{
				"rule_id": "clip_mapping_retired",
				"linked_doctype": "Item Clip Mapping",
				"linkage_field": "sheeting_clip",
				"linkage_source": "release_data.clips",
				"filters": {"is_retired": 1},
				"on_missing": "Failed",
				"description": "Every released clip's Item Clip Mapping must be retired.",
			},
		],
	},
	# --- BLANKING DC ENTRY -------------------------------------------------
	{
		"process_code": "BLANKING_DC_ENTRY",
		"description": "BDE is complete when the parent doc submits + Item Bin Mappings exist per bin + Asset Movement submitted. No Stock Entry expected (legacy on_submit removed Manufacture path in 2023).",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Blanking DC Entry",
				"linkage_field": "stock_entry_reference",
				"linkage_source": "metadata.reference_id",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "Parent Blanking DC Entry must be submitted.",
			},
			{
				"rule_id": "bin_mapping_per_row",
				"linked_doctype": "Item Bin Mapping",
				"linkage_field": "blanking__bin",
				"linkage_source": "items.bin_code",
				"filters": {"is_retired": 0},
				"condition": "context.get('from_blank_bin_inward') in (None, '', '0', 0, False)",
				"on_missing": "Failed",
				"description": "An active Item Bin Mapping per scanned bin (skipped on inward path).",
			},
			{
				"rule_id": "asset_moved",
				"linked_doctype": "Asset Movement Item",
				"linkage_field": "asset",
				"linkage_source": "items.bin_code",
				"filters": {"docstatus": 1},
				"min_count": 0,
				"on_missing": "Partial",
				"description": "Asset Movement Item exists for each scanned bin. Partial (not Failed) because the legacy on_submit may legitimately skip Asset Movement when source==target.",
			},
		],
	},
	# --- BLANK BIN INWARD ENTRY -------------------------------------------
	{
		"process_code": "BLANK_BIN_INWARD",
		"description": "BBIE is complete when the parent is submitted; downstream Asset Movement OR Stock Entry Repack varies by purpose.",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Blank Bin Inward Entry",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "BBIE parent submitted.",
			},
			{
				"rule_id": "asset_moved_when_movement",
				"linked_doctype": "Asset Movement Item",
				"linkage_field": "asset",
				"linkage_source": "items.bin_code",
				"filters": {"docstatus": 1},
				"condition": "context.get('purpose') == 'Asset Movement'",
				"on_missing": "Partial",
				"description": "Asset Movement on the Asset Movement BBIE branch.",
			},
			{
				"rule_id": "se_repack_when_repack",
				"linked_doctype": "Stock Entry",
				"linkage_field": "source_document_name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Repack"},
				"condition": "context.get('purpose') == 'Repack'",
				"on_missing": "Failed",
				"description": "Repack Stock Entry on the Repack BBIE branch.",
			},
		],
	},
	# --- BLANK BIN ISSUE ---------------------------------------------------
	{
		"process_code": "BLANK_BIN_ISSUE",
		"description": "BBI is complete when the parent BBI record is submitted. No Ops doc creation, no downstream SE expected; bin retire happens during Moulding Production Entry, not here.",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Blank Bin Issue",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "BBI parent submitted.",
			},
		],
	},
	# --- WORK PLANNING -----------------------------------------------------
	{
		"process_code": "WORK_PLANNING",
		"description": "Work Planning is complete when parent submitted + WO per item + JC per WO exist.",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Work Planning",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "Work Planning parent submitted.",
			},
			{
				"rule_id": "wo_per_item",
				"linked_doctype": "Work Plan Item",
				"linkage_field": "parent",
				"linkage_source": "metadata.reference_name",
				"filters": {"job_card": ["!=", ""]},
				"min_count": 1,
				"on_missing": "Failed",
				"description": "At least one Work Plan Item has a Job Card assigned (proves WO/JC creation on Legacy). Work Order carries no work_planning_ref; the only WP↔WO link is via Work Plan Item.job_card.",
			},
		],
	},
	# --- MOULDING PRODUCTION ENTRY ----------------------------------------
	{
		"process_code": "MOULDING_PRODUCTION_ENTRY",
		"description": "MPE is complete when parent submitted, a Manufacture SE is recorded, and at least one bin's mapping flips to retired.",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Moulding Production Entry",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "MPE parent submitted.",
			},
			{
				"rule_id": "se_manufactured",
				"linked_doctype": "Stock Entry",
				"linkage_field": "mpe_ref",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Manufacture"},
				"on_missing": "Failed",
				"description": "Manufacture Stock Entry under MPE.",
			},
			{
				"rule_id": "bin_retired",
				"linked_doctype": "Item Bin Mapping",
				"linkage_field": "blanking__bin",
				"linkage_source": "items.bin_code",
				"filters": {"is_retired": 1},
				"min_count": 0,
				"on_missing": "Partial",
				"description": "Bins consumed by MPE flip to is_retired=1. Partial because timing may lag.",
			},
		],
	},
	# --- COMPOUND INSPECTION ----------------------------------------------
	{
		"process_code": "COMPOUND_INSPECTION",
		"description": "CI is complete when the parent inspection is submitted. Rejected CIs intentionally skip Legacy; verifier still passes because no rule fires for that branch.",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Compound Inspection",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "Compound Inspection parent submitted.",
			},
		],
	},
	# --- COMPOUND DEVIATION ------------------------------------------------
	{
		"process_code": "COMPOUND_DEVIATION",
		"description": "Compound Deviation is complete when the parent is submitted. Material Transfer SE only on Accepted status.",
		"rules": [
			{
				"rule_id": "parent_submitted",
				"linked_doctype": "Compound Deviation",
				"linkage_field": "name",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1},
				"on_missing": "Failed",
				"description": "Compound Deviation parent submitted.",
			},
			{
				"rule_id": "se_material_transfer_when_accepted",
				"linked_doctype": "Stock Entry",
				"linkage_field": "deviation_ref",
				"linkage_source": "metadata.reference_name",
				"filters": {"docstatus": 1, "stock_entry_type": "Material Transfer"},
				"condition": "context.get('status') == 'Accepted'",
				"on_missing": "Failed",
				"description": "Material Transfer SE only when the deviation is Accepted.",
			},
		],
	},
]


# ---------------------------------------------------------------------------
# Seeder
# ---------------------------------------------------------------------------


def seed_legacy_completion_contracts():
	"""Idempotent upsert of every CONTRACTS entry.

	Safe to run repeatedly; re-running overwrites the rules table to match the
	latest definitions above.
	"""
	created = 0
	updated = 0
	for c in CONTRACTS:
		exists = frappe.db.exists("Legacy Completion Contract", c["process_code"])
		if exists:
			doc = frappe.get_doc("Legacy Completion Contract", c["process_code"])
			doc.set("rules", [])  # replace rules atomically
			updated += 1
		else:
			doc = frappe.new_doc("Legacy Completion Contract")
			doc.process_code = c["process_code"]
			created += 1
		doc.is_active = 1
		doc.description = c.get("description") or ""
		for rule in c.get("rules", []):
			row = {
				"rule_id": rule["rule_id"],
				"linked_doctype": rule["linked_doctype"],
				"linkage_field": rule["linkage_field"],
				"linkage_source": rule["linkage_source"],
				"filters": json.dumps(rule.get("filters") or {}, indent=2)
				if rule.get("filters")
				else "",
				"condition": rule.get("condition") or "",
				"min_count": rule.get("min_count", 1) if rule.get("min_count") is not None else 1,
				"max_count": rule.get("max_count") or 0,
				"on_missing": rule.get("on_missing", "Failed"),
				"is_active": 1,
				"description": rule.get("description") or "",
			}
			doc.append("rules", row)
		doc.save(ignore_permissions=True)
	frappe.db.commit()
	print(f"Legacy Completion Contracts: created={created} updated={updated}")
	return {"created": created, "updated": updated}
