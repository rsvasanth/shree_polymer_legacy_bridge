# Copyright (c) 2026, Shree Polymer and contributors
# For license information, please see license.txt
"""Unit tests for sync_api populate helpers.

These tests are pure-Python — they exercise the populate helpers against
a small MockDoc that mimics a Frappe Document's get/set/has interface,
without touching the database. This keeps them fast (<1s for the suite)
and runnable on any machine without needing the Legacy Compound
Inspection doctype seeded on the local test site.

Bug ref: Reference ID 1777721078171 — Compound Deviation sync to
Legacy was failing with `MandatoryError: scan_employee, batch_no, qty,
posting_date, cavity_no` because the unification refactor (commit
1df2de8) lost coverage of these legacy-mandatory header fields when
the COMPOUND_DEVIATION mapping is empty.

Run with:
    bench --site sppconsole-dev.local run-tests \\
        --module shree_polymer_legacy_bridge.tests.test_sync_api
"""

import unittest
from unittest.mock import patch

from shree_polymer_legacy_bridge.sync_api import (
    _apply_compound_header_to_doc,
    _apply_deviation_extras,
    run_operational_verification,
)


class MockDoc(dict):
    """Minimal stand-in for a Frappe Document.

    Bridges attribute-style access (`doc.x = 1`, `doc.x`) and the
    Document API (`doc.get`, `doc.set`) to a single dict store — same
    way real Frappe Documents do. This is needed because the populate
    helpers mix both styles: `_apply_compound_header_to_doc` uses
    `doc.set(...)`, but `_apply_deviation_extras` uses `doc.attr = ...`.

    Falsy values count as "empty" so the helpers' idempotency guards
    (`if not doc.get(field):`) are exercised correctly.
    """

    def __setattr__(self, key, value):
        self[key] = value

    def __getattr__(self, key):
        # __getattr__ only fires when normal lookup fails, so dict's
        # own dunders (__class__, __dict__, ...) keep working.
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)

    def get(self, key, default=None):
        return super().get(key, default)

    def set(self, key, value):
        self[key] = value


class MockMeta:
    def __init__(self, fields):
        self.fields = set(fields)

    def has_field(self, fieldname):
        return fieldname in self.fields


class VerifiableMockDoc(MockDoc):
    def __init__(self, fields, values):
        super().__init__(values)
        self.meta = MockMeta(fields)


class TestOperationalVerification(unittest.TestCase):
    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_final_batch_mixing_allows_draft_stock_entry(self, mock_frappe):
        doc = VerifiableMockDoc(
            fields=["stock_entry_reference"],
            values={"stock_entry_reference": "CE-2026-02326"},
        )
        mock_frappe.db.get_value.return_value = 0

        errors = run_operational_verification(doc, "FINAL_BATCH_MIXING")

        self.assertEqual(errors, [])
        mock_frappe.db.get_value.assert_called_once_with(
            "Stock Entry", "CE-2026-02326", "docstatus"
        )

    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_other_processes_still_require_submitted_stock_entry(self, mock_frappe):
        doc = VerifiableMockDoc(
            fields=["stock_entry_reference"],
            values={"stock_entry_reference": "CE-2026-02326"},
        )
        mock_frappe.db.get_value.return_value = 0

        errors = run_operational_verification(doc, "MASTER_BATCH_MIXING")

        self.assertEqual(
            errors,
            ["Linked Stock Entry 'CE-2026-02326' is not submitted (docstatus=0)."],
        )

    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_line_and_patrol_inspections_allow_draft_stock_entry(self, mock_frappe):
        mock_frappe.db.get_value.return_value = 0

        for process_type in ("LINE_INSPECTION", "PATROL_INSPECTION"):
            with self.subTest(process_type=process_type):
                doc = VerifiableMockDoc(
                    fields=["stock_entry_reference"],
                    values={"stock_entry_reference": "SE-DRAFT"},
                )
                self.assertEqual(run_operational_verification(doc, process_type), [])

    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_generic_inspection_entry_allows_draft_only_for_line_or_patrol(self, mock_frappe):
        mock_frappe.db.get_value.return_value = 0

        for inspection_type in ("Line Inspection", "Patrol Inspection"):
            with self.subTest(inspection_type=inspection_type):
                doc = VerifiableMockDoc(
                    fields=["stock_entry_reference"],
                    values={
                        "stock_entry_reference": "SE-DRAFT",
                        "inspection_type": inspection_type,
                    },
                )
                self.assertEqual(run_operational_verification(doc, "INSPECTION_ENTRY"), [])

        lot_doc = VerifiableMockDoc(
            fields=["stock_entry_reference"],
            values={
                "stock_entry_reference": "SE-DRAFT",
                "inspection_type": "Lot Inspection",
            },
        )
        self.assertEqual(
            run_operational_verification(lot_doc, "INSPECTION_ENTRY"),
            ["Linked Stock Entry 'SE-DRAFT' is not submitted (docstatus=0)."],
        )


class TestApplyCompoundHeaderToDoc(unittest.TestCase):
    """Unit tests for _apply_compound_header_to_doc.

    This helper is the fix for Reference ID 1777721078171. Before this
    helper existed, COMPOUND_DEVIATION sync to Legacy never populated
    scan_employee / batch_no / qty / posting_date / cavity_no on the
    Legacy Compound Inspection doc, because the COMPOUND_DEVIATION
    mapping engine has empty field_mappings and the populate function
    only delegated to identity / SE / readings helpers.
    """

    def _real_payload_from_bug_report(self):
        """Reproduces the exact compound_inspection_data block from the
        staging Reference ID 1777721078171 bug report."""
        return {
            "compound_inspection_data": {
                "scan_compound":         "c_26D27X17",
                "spp_batch_no":          "c_26D27X17",
                "operator_id":           "hr-emp-00114",
                "operator_name":         "Test Operator",
                "batch_no":              "C_EH0039/26/04/27/005",
                "batch_qty":             18.205,
                "posting_date":          "2026-05-02",
                "cavity_no":             4,
                "quality_approver_id":   "hr-emp-00114",
                "scan_quality_approver": "hr-emp-00114",
            },
            "compound_deviation_data": {
                "status":           "Accepted",
                "deviation_reason": "test reason",
            },
        }

    # ─────────────────────────────────────────────────────────────────
    # 1. Headline regression test — exact bug payload populates all
    #    five legacy-mandatory fields the staging error called out.
    # ─────────────────────────────────────────────────────────────────
    def test_compound_deviation_populates_legacy_mandatory_fields(self):
        """Every field flagged by `MandatoryError: scan_employee,
        batch_no, qty, posting_date, cavity_no` must end up populated
        on the legacy doc by this helper."""
        doc = MockDoc()
        payload = self._real_payload_from_bug_report()

        _apply_compound_header_to_doc(doc, payload)

        # The five fields the staging MandatoryError called out
        self.assertEqual(doc.get("scan_employee"), "hr-emp-00114")
        self.assertEqual(doc.get("batch_no"),      "C_EH0039/26/04/27/005")
        self.assertEqual(doc.get("qty"),           18.205)
        self.assertEqual(doc.get("posting_date"),  "2026-05-02")
        self.assertEqual(doc.get("cavity_no"),     4)

        # Plus: operator_id and operator_name (also required by Legacy)
        self.assertEqual(doc.get("operator_id"),   "hr-emp-00114")
        self.assertEqual(doc.get("operator_name"), "Test Operator")

    # ─────────────────────────────────────────────────────────────────
    # 2. Idempotency — must NOT overwrite values pre-set by the
    #    mapping engine (or by other helpers earlier in the pipeline).
    # ─────────────────────────────────────────────────────────────────
    def test_helper_is_idempotent_when_mapping_engine_already_wrote_fields(self):
        """For COMPOUND_INSPECTION the mapping engine writes these
        fields BEFORE populate runs. The helper must respect existing
        values and not stomp them."""
        doc = MockDoc({
            "scan_employee": "PRE-SET-BY-MAPPING",
            "batch_no":      "PRE-SET-BATCH",
            "qty":           99.99,
            "posting_date":  "2024-01-01",
            "cavity_no":     1,
            "operator_id":   "PRE-SET-OP",
            "operator_name": "PRE-SET-NAME",
        })
        payload = self._real_payload_from_bug_report()

        _apply_compound_header_to_doc(doc, payload)

        # Every pre-existing value must survive untouched
        self.assertEqual(doc.get("scan_employee"), "PRE-SET-BY-MAPPING")
        self.assertEqual(doc.get("batch_no"),      "PRE-SET-BATCH")
        self.assertEqual(doc.get("qty"),           99.99)
        self.assertEqual(doc.get("posting_date"),  "2024-01-01")
        self.assertEqual(doc.get("cavity_no"),     1)
        self.assertEqual(doc.get("operator_id"),   "PRE-SET-OP")
        self.assertEqual(doc.get("operator_name"), "PRE-SET-NAME")

    # ─────────────────────────────────────────────────────────────────
    # 3. Defensive — payload without compound_inspection_data must not
    #    crash. (Older Sheeting / top-level payload shapes still
    #    occasionally arrive without a compound_inspection_data block.)
    # ─────────────────────────────────────────────────────────────────
    def test_missing_compound_inspection_data_block_is_safe(self):
        """No compound_inspection_data → helper is a no-op, no
        AttributeError, no KeyError, doc untouched."""
        doc = MockDoc()
        payload_a = {}                                        # entirely empty
        payload_b = {"compound_inspection_data": None}        # explicit None
        payload_c = {"compound_deviation_data": {"x": 1}}     # only dev block

        for payload in (payload_a, payload_b, payload_c):
            _apply_compound_header_to_doc(doc, payload)
            self.assertEqual(doc, {},
                msg=f"Helper should be a no-op for payload: {payload!r}")

    # ─────────────────────────────────────────────────────────────────
    # 4. Partial pre-population — fields the mapping engine missed
    #    must still be filled in by this helper.
    # ─────────────────────────────────────────────────────────────────
    def test_helper_fills_only_missing_fields(self):
        """If mapping engine populated some but not all fields, the
        helper must fill in only the gaps without disturbing the rest."""
        doc = MockDoc({
            "scan_employee": "PRE-SET-OP",   # mapping engine got this
            # batch_no, qty, posting_date, cavity_no all missing
        })
        payload = self._real_payload_from_bug_report()

        _apply_compound_header_to_doc(doc, payload)

        # Pre-set value preserved
        self.assertEqual(doc.get("scan_employee"), "PRE-SET-OP")
        # Missing fields filled in from payload
        self.assertEqual(doc.get("batch_no"),     "C_EH0039/26/04/27/005")
        self.assertEqual(doc.get("qty"),          18.205)
        self.assertEqual(doc.get("posting_date"), "2026-05-02")
        self.assertEqual(doc.get("cavity_no"),    4)


class TestApplyDeviationExtrasCavityFallback(unittest.TestCase):
    """Tests for _apply_deviation_extras' cavity_no fallback.

    Bug ref: Reference ID 1777721078171 (follow-up) — after fixing the
    five-field MandatoryError via _apply_compound_header_to_doc, staging
    surfaced a remaining cavity_no MandatoryError on Legacy. cavity_no
    is declared in the Console Process Template + Bridge mapping but
    never wired through on Console (no doctype field, no Dash UI input).
    Until that's wired, default to 1 here so Deviations can submit, and
    log every fallback for traceability.
    """

    def _deviation_payload(self, with_cavity=False):
        """Minimal Compound Deviation payload — mirrors the staging shape.

        Set with_cavity=True to simulate a future state where cavity_no
        IS being captured on Console and arrives in the payload.
        """
        ci_data = {
            "scan_compound": "c_26D27X17",
            "spp_batch_no":  "c_26D27X17",
            "operator_id":   "hr-emp-00114",
            "batch_no":      "C_EH0039/26/04/27/005",
            "batch_qty":     18.205,
            "posting_date":  "2026-05-02",
        }
        if with_cavity:
            ci_data["cavity_no"] = 4

        return {
            "reference_id": "1777721078171",
            "compound_inspection_data": ci_data,
            "compound_deviation_data": {
                "status":           "Accepted",
                "approver_id":      "hr-emp-00114",
                "approver_name":    "Sundararajan Vijayaraghavan",
                "deviation_reason": "QM accepted on review",
            },
        }

    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_cavity_no_defaults_to_1_when_missing_from_payload(self, mock_frappe):
        """The exact staging scenario: payload has no cavity_no anywhere.
        After _apply_deviation_extras, doc.cavity_no must be 1 and
        log_error must have been called once for traceability."""
        doc = MockDoc({
            "scan_compound": "c_26D27X17",
            "batch_no":      "C_EH0039/26/04/27/005",
        })
        payload = self._deviation_payload(with_cavity=False)

        _apply_deviation_extras(doc, payload)

        self.assertEqual(
            doc.get("cavity_no"), 1,
            "cavity_no must default to 1 when missing — Legacy CI rejects None",
        )
        # Audit trail: log_error fired exactly once with traceable context
        mock_frappe.log_error.assert_called_once()
        log_kwargs = mock_frappe.log_error.call_args.kwargs
        self.assertIn("cavity_no defaulted", log_kwargs.get("title", ""))
        self.assertIn("c_26D27X17", log_kwargs.get("message", ""))
        self.assertIn("1777721078171", log_kwargs.get("message", ""))

    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_cavity_no_preserved_when_already_set_on_doc(self, mock_frappe):
        """If the mapping engine, _apply_compound_header_to_doc, or any
        other prior step already set cavity_no, the fallback must NOT
        overwrite it and must NOT log."""
        doc = MockDoc({
            "scan_compound": "c_26D27X17",
            "cavity_no":     4,   # set by header helper from payload
        })
        payload = self._deviation_payload(with_cavity=True)

        _apply_deviation_extras(doc, payload)

        self.assertEqual(doc.get("cavity_no"), 4,
            "cavity_no must be preserved when already populated upstream")
        mock_frappe.log_error.assert_not_called()

    @patch("shree_polymer_legacy_bridge.sync_api.frappe")
    def test_log_error_failure_does_not_block_cavity_default(self, mock_frappe):
        """If frappe.log_error itself raises (e.g. transient DB hiccup),
        the cavity_no default must still get applied — a logging failure
        must never block the actual sync."""
        mock_frappe.log_error.side_effect = RuntimeError("DB hiccup")
        doc = MockDoc({"scan_compound": "c_26D27X17"})
        payload = self._deviation_payload(with_cavity=False)

        # Must NOT raise
        _apply_deviation_extras(doc, payload)

        self.assertEqual(doc.get("cavity_no"), 1,
            "cavity_no default must apply even when log_error fails")


if __name__ == "__main__":
    unittest.main()
