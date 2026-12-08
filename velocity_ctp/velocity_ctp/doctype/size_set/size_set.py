# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from velocity_ctp.item_attributes import (
	INSEAM_ATTRIBUTE,
	SIZE_ATTRIBUTE,
	ensure_attribute_values,
	inseam_abbreviation,
	size_abbreviation,
)


class SizeSet(Document):
	def validate(self) -> None:
		self.size_set_name = (self.size_set_name or "").strip()
		self.validate_sizes()
		self.validate_inseams()

	def validate_sizes(self) -> None:
		if not self.sizes:
			frappe.throw(_("Please add at least one size to the Size Set."))
		self._validate_rows(self.sizes, "size", _("Size"))

	def validate_inseams(self) -> None:
		self._validate_rows(self.get("inseams") or [], "inseam", _("Inseam"))

	@staticmethod
	def _validate_rows(rows, fieldname: str, label: str) -> None:
		seen: set[str] = set()
		for row in rows:
			value = (row.get(fieldname) or "").strip()
			row.set(fieldname, value)
			if not value:
				frappe.throw(_("Row {0}: {1} is required.").format(row.idx, label))
			if value.lower() in seen:
				frappe.throw(
					_("Row {0}: {1} {2} is entered more than once.").format(
						row.idx, label, frappe.bold(value)
					)
				)
			seen.add(value.lower())
			if not row.sequence:
				row.sequence = row.idx

	def on_update(self) -> None:
		# Every size and inseam must exist on its Item Attribute so that item variants can use it.
		ensure_attribute_values(SIZE_ATTRIBUTE, [row.size for row in self.sizes], size_abbreviation)
		if self.get("inseams"):
			ensure_attribute_values(
				INSEAM_ATTRIBUTE, [row.inseam for row in self.inseams], inseam_abbreviation
			)

	def get_ordered_sizes(self) -> list[str]:
		return [row.size for row in sorted(self.sizes, key=lambda r: (r.sequence or 0, r.idx))]

	def get_ordered_inseams(self) -> list[str]:
		return [
			row.inseam for row in sorted(self.get("inseams") or [], key=lambda r: (r.sequence or 0, r.idx))
		]
