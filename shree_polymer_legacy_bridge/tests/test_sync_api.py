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

from shree_polymer_legacy_bridge.sync_api import _apply_compound_header_to_doc


class MockDoc(dict):
    """Minimal stand-in for a Frappe Document.

    Implements get/set/has-key the way a Frappe Document does — falsy
    values count as "empty" so the populate helper's idempotency guard
    (`if not doc.get(field):`) is exercised correctly.
    """

    def get(self, key, default=None):
        return super().get(key, default)

    def set(self, key, value):
        self[key] = value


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


if __name__ == "__main__":
    unittest.main()
