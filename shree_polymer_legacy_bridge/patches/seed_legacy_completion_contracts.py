# Copyright (c) 2026, Shree Polymer and contributors
# For license information, please see license.txt

"""Idempotent migration patch — seeds Legacy Completion Contracts."""

from shree_polymer_legacy_bridge.completion_contract_seeder import (
	seed_legacy_completion_contracts,
)


def execute():
	seed_legacy_completion_contracts()
