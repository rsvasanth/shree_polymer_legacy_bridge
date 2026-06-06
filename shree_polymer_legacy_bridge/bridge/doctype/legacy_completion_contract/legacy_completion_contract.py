# Copyright (c) 2026, Shree Polymer and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LegacyCompletionContract(Document):
	"""Declarative contract that describes what 'legacy complete' looks like
	for a given Console process_code.

	Read by `completion_verifier.verify_legacy_completion` after the Bridge
	dispatches a payload. When this app (shree_polymer_legacy_bridge) is
	uninstalled at the end of porting, this doctype goes with it.
	"""

	pass
