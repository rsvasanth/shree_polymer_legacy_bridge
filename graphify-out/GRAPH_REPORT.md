# Graph Report - shree_polymer_legacy_bridge  (2026-05-05)

## Corpus Check
- 20 files · ~8,758 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 124 nodes · 183 edges · 16 communities detected
- Extraction: 81% EXTRACTED · 19% INFERRED · 0% AMBIGUOUS · INFERRED: 35 edges (avg confidence: 0.8)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- [[_COMMUNITY_Community 0|Community 0]]
- [[_COMMUNITY_Community 1|Community 1]]
- [[_COMMUNITY_Community 2|Community 2]]
- [[_COMMUNITY_Community 3|Community 3]]
- [[_COMMUNITY_Community 4|Community 4]]
- [[_COMMUNITY_Community 5|Community 5]]
- [[_COMMUNITY_Community 6|Community 6]]
- [[_COMMUNITY_Community 7|Community 7]]
- [[_COMMUNITY_Community 18|Community 18]]
- [[_COMMUNITY_Community 19|Community 19]]
- [[_COMMUNITY_Community 20|Community 20]]
- [[_COMMUNITY_Community 21|Community 21]]
- [[_COMMUNITY_Community 22|Community 22]]
- [[_COMMUNITY_Community 23|Community 23]]
- [[_COMMUNITY_Community 24|Community 24]]
- [[_COMMUNITY_Community 25|Community 25]]

## God Nodes (most connected - your core abstractions)
1. `sync_process_transaction()` - 15 edges
2. `MockDoc` - 14 edges
3. `_apply_compound_header_to_doc()` - 10 edges
4. `populate_compound_deviation_fields()` - 10 edges
5. `populate_compound_inspection_fields()` - 8 edges
6. `_apply_deviation_extras()` - 7 edges
7. `run()` - 7 edges
8. `TestApplyCompoundHeaderToDoc` - 7 edges
9. `_apply_compound_readings_to_doc()` - 6 edges
10. `_resolve_compound_identity()` - 5 edges

## Surprising Connections (you probably didn't know these)
- `test_cavity_no_defaults_to_1_when_missing_from_payload()` --calls--> `_apply_deviation_extras()`  [INFERRED]
  shree_polymer_legacy_bridge/tests/test_sync_api.py → shree_polymer_legacy_bridge/sync_api.py
- `test_cavity_no_preserved_when_already_set_on_doc()` --calls--> `_apply_deviation_extras()`  [INFERRED]
  shree_polymer_legacy_bridge/tests/test_sync_api.py → shree_polymer_legacy_bridge/sync_api.py
- `test_log_error_failure_does_not_block_cavity_default()` --calls--> `_apply_deviation_extras()`  [INFERRED]
  shree_polymer_legacy_bridge/tests/test_sync_api.py → shree_polymer_legacy_bridge/sync_api.py

## Communities

### Community 0 - "Community 0"
Cohesion: 0.11
Nodes (25): bootstrap_bridge(), bulk_release_clips(), _eval_condition(), find_existing_record(), get_doctype_metadata(), _get_legacy_doctype(), get_nested_value(), populate_cutbit_fields() (+17 more)

### Community 1 - "Community 1"
Cohesion: 0.21
Nodes (14): create_transformation_fields(), Legacy Bridge Seeder  Creates the Legacy Sync Mapping DocType with transformatio, Seed COMPOUND_INSPECTION → Compound Inspection mapping with transformations., Seed COMPOUND_DEVIATION → Compound Inspection mapping on the Bridge site.      F, Seed SHEETING_PROCESS → Material Transfer mapping., Seed CUT_BIT_TRANSFER → Cut Bit Transfer mapping., Add value_map, condition, transform fields to mapping child table., Seed MIXING_PROCESS/MASTER_BATCH_MIXING/FINAL_BATCH_MIXING → Delivery Challan Re (+6 more)

### Community 2 - "Community 2"
Cohesion: 0.23
Nodes (10): _apply_deviation_extras(), Apply Compound Deviation-specific extras on top of a populated CI doc.      Call, MockDoc, Tests for _apply_deviation_extras' cavity_no fallback.      Bug ref: Reference I, Minimal Compound Deviation payload — mirrors the staging shape.          Set wit, Minimal stand-in for a Frappe Document.      Bridges attribute-style access (`do, test_cavity_no_defaults_to_1_when_missing_from_payload(), test_cavity_no_preserved_when_already_set_on_doc() (+2 more)

### Community 3 - "Community 3"
Cohesion: 0.21
Nodes (9): _apply_compound_header_to_doc(), Copy legacy-mandatory header fields from compound_inspection_data.      Legacy C, Every field flagged by `MandatoryError: scan_employee,         batch_no, qty, po, For COMPOUND_INSPECTION the mapping engine writes these         fields BEFORE po, No compound_inspection_data → helper is a no-op, no         AttributeError, no K, If mapping engine populated some but not all fields, the         helper must fil, Unit tests for _apply_compound_header_to_doc.      This helper is the fix for Re, Reproduces the exact compound_inspection_data block from the         staging Ref (+1 more)

### Community 4 - "Community 4"
Cohesion: 0.21
Nodes (12): _apply_compound_identity_to_doc(), _apply_compound_readings_to_doc(), _lookup_legacy_stock_entry(), populate_compound_deviation_fields(), populate_compound_inspection_fields(), Populate a legacy Compound Inspection from a Console Deviation payload.      Arc, Extract canonical compound identity from a payload regardless of block.      Con, Find the manufacturing draft Stock Entry on Legacy for a compound batch.      Le (+4 more)

### Community 5 - "Community 5"
Cohesion: 0.24
Nodes (9): dict, after_install(), create_custom_fields(), Add reference_id to Delivery Challan Receipt., Seed the initial MIXING_PROCESS mapping on fresh install.     For updates to exi, Logic to run after the app is installed., seed_mappings(), _compute_transform() (+1 more)

### Community 6 - "Community 6"
Cohesion: 0.22
Nodes (5): ConsoleProcessTemplate, Document, LegacyBridgeLog, LegacySyncMappingField, LegacySyncMapping

### Community 7 - "Community 7"
Cohesion: 0.67
Nodes (1): json_serial()

### Community 18 - "Community 18"
Cohesion: 1.0
Nodes (1): The exact staging scenario: payload has no cavity_no anywhere.         After _ap

### Community 19 - "Community 19"
Cohesion: 1.0
Nodes (1): If the mapping engine, _apply_compound_header_to_doc, or any         other prior

### Community 20 - "Community 20"
Cohesion: 1.0
Nodes (1): If frappe.log_error itself raises (e.g. transient DB hiccup),         the cavity

### Community 21 - "Community 21"
Cohesion: 1.0
Nodes (1): Ensures critical fields are populated on the legacy CI document.

### Community 22 - "Community 22"
Cohesion: 1.0
Nodes (1): Clears clip occupancy in legacy site by retiring the mappings.     Called from C

### Community 23 - "Community 23"
Cohesion: 1.0
Nodes (1): Ensures critical fields are populated on the legacy Material Transfer for Sheeti

### Community 24 - "Community 24"
Cohesion: 1.0
Nodes (1): Ensures critical fields are populated for Cut Bit Transfer.      Bridge flow: th

### Community 25 - "Community 25"
Cohesion: 1.0
Nodes (1): Called when a Compound Deviation is synced. Maps the Console Deviation payload

## Knowledge Gaps
- **48 isolated node(s):** `Apply value transformations from JSON map.`, `Evaluate a condition against the payload context.`, `Compute a value using Python code.`, `Metadata-driven sync engine with end-to-end traceability logging.`, `Utility: look up legacy_doctype for a process_type from Legacy Sync Mapping.` (+43 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **Thin community `Community 7`** (3 nodes): `fetch_ci_data.py`, `json_serial()`, `fetch_ci_data.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 18`** (1 nodes): `The exact staging scenario: payload has no cavity_no anywhere.         After _ap`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 19`** (1 nodes): `If the mapping engine, _apply_compound_header_to_doc, or any         other prior`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 20`** (1 nodes): `If frappe.log_error itself raises (e.g. transient DB hiccup),         the cavity`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 21`** (1 nodes): `Ensures critical fields are populated on the legacy CI document.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 22`** (1 nodes): `Clears clip occupancy in legacy site by retiring the mappings.     Called from C`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 23`** (1 nodes): `Ensures critical fields are populated on the legacy Material Transfer for Sheeti`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 24`** (1 nodes): `Ensures critical fields are populated for Cut Bit Transfer.      Bridge flow: th`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 25`** (1 nodes): `Called when a Compound Deviation is synced. Maps the Console Deviation payload`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `MockDoc` connect `Community 2` to `Community 0`, `Community 1`, `Community 3`, `Community 5`?**
  _High betweenness centrality (0.102) - this node is a cross-community bridge._
- **Why does `sync_process_transaction()` connect `Community 0` to `Community 1`, `Community 4`, `Community 5`?**
  _High betweenness centrality (0.100) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `sync_process_transaction()` (e.g. with `.get()` and `dict`) actually correct?**
  _`sync_process_transaction()` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Are the 6 inferred relationships involving `_apply_compound_header_to_doc()` (e.g. with `.get()` and `.set()`) actually correct?**
  _`_apply_compound_header_to_doc()` has 6 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Apply value transformations from JSON map.`, `Evaluate a condition against the payload context.`, `Compute a value using Python code.` to the rest of the system?**
  _48 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Community 0` be split into smaller, more focused modules?**
  _Cohesion score 0.11 - nodes in this community are weakly interconnected._