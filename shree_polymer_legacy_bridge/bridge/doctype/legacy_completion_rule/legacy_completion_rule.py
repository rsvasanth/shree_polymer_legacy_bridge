# Copyright (c) 2026, Shree Polymer and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LegacyCompletionRule(Document):
	"""Child row on Legacy Completion Contract. One row per expected linked
	record class. See `completion_verifier.run_legacy_completion_verifier`
	for evaluation semantics.
	"""

	pass
