"""Helpers for keeping ERPNext Item Attribute values in sync with Velocity CTP masters."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

import frappe
from frappe import _

SIZE_ATTRIBUTE = "Size"
COLOUR_ATTRIBUTE = "Colour"
INSEAM_ATTRIBUTE = "Inseam"


def size_abbreviation(size: str) -> str:
	"""Sizes use the size itself as the abbreviation (for example 32 or XL)."""
	return size.strip()


def inseam_abbreviation(inseam: str) -> str:
	"""Inseams use the length itself as the abbreviation (for example 30 in STYLE-KHA-32-30)."""
	return inseam.strip()


def colour_abbreviation(colour: str) -> str:
	"""Build a short abbreviation from a colour name.

	One word -> first three letters ("Indigo" -> "IND").
	Several words -> initials, up to four ("Dark Stone Blue" -> "DSB").
	"""
	words = re.findall(r"[A-Za-z0-9]+", colour)
	if not words:
		return "CLR"
	if len(words) == 1:
		return words[0][:3].upper()
	return "".join(w[0] for w in words[:4]).upper()


# ERPNext's setup wizard adds these Size values. Their abbreviations (S, M, L, XL) would push the Velocity
# sizes S, M, L, XL to S1, M1, L1, XL1 and give variant codes such as STYLE-KHA-S1.
ERPNEXT_DEFAULT_SIZES = (
	("Extra Small", "XS"),
	("Small", "S"),
	("Medium", "M"),
	("Large", "L"),
	("Extra Large", "XL"),
)


def release_default_sizes() -> list[str]:
	"""Remove ERPNext's default Size values that no Item uses, so Velocity sizes get S, M, L, XL.

	A value used by any item (template or variant) is kept. Returns the removed values.
	"""
	if not frappe.db.exists("Item Attribute", SIZE_ATTRIBUTE):
		return []
	doc = frappe.get_doc("Item Attribute", SIZE_ATTRIBUTE)
	defaults = set(ERPNEXT_DEFAULT_SIZES)
	candidates = [
		r.attribute_value for r in doc.item_attribute_values if (r.attribute_value, r.abbr) in defaults
	]
	if not candidates:
		return []
	used = set(
		frappe.get_all(
			"Item Variant Attribute",
			filters={"attribute": SIZE_ATTRIBUTE, "attribute_value": ("in", candidates)},
			pluck="attribute_value",
		)
	)
	removed = [v for v in candidates if v not in used]
	if removed:
		doc.set(
			"item_attribute_values",
			[r for r in doc.item_attribute_values if r.attribute_value not in removed],
		)
		for i, row in enumerate(doc.item_attribute_values, 1):
			row.idx = i
		doc.flags.ignore_permissions = True
		doc.save()
	return removed


def suffixed_variant_values(templates: Iterable[str] | None = None) -> list[str]:
	"""Size, Colour and Inseam values used by variants whose abbreviation is not the Velocity one (for example
	size S stored as S1). Limited to the variants of the given templates when given."""
	makers = {
		SIZE_ATTRIBUTE: size_abbreviation,
		COLOUR_ATTRIBUTE: colour_abbreviation,
		INSEAM_ATTRIBUTE: inseam_abbreviation,
	}
	filters = {"attribute": ("in", list(makers)), "attribute_value": ("is", "set"), "parenttype": "Item"}
	if templates is not None:
		variants = frappe.get_all(
			"Item", filters={"variant_of": ("in", list(templates) or [""])}, pluck="name"
		)
		filters["parent"] = ("in", variants or [""])
	used = {
		(r.attribute, r.attribute_value)
		for r in frappe.get_all(
			"Item Variant Attribute", filters=filters, fields=["attribute", "attribute_value"]
		)
	}
	abbr = {
		(r.parent, r.attribute_value): r.abbr
		for r in frappe.get_all(
			"Item Attribute Value",
			filters={"parent": ("in", list(makers))},
			fields=["parent", "attribute_value", "abbr"],
		)
	}
	bad = []
	for attribute, value in sorted(used):
		stored = abbr.get((attribute, value)) or ""
		expected = makers[attribute](value)
		if stored != expected and re.fullmatch(re.escape(expected) + r"\d+", stored, re.I):
			bad.append(f"{attribute} {value} = {stored}")
	return bad


def _unique_abbreviation(base: str, used: set[str]) -> str:
	abbr = base or "X"
	counter = 1
	while abbr.lower() in used:
		abbr = f"{base}{counter}"
		counter += 1
	return abbr


def ensure_attribute_values(
	attribute: str,
	values: Iterable[str],
	make_abbreviation: Callable[[str], str],
) -> dict[str, str]:
	"""Make sure every value exists on the given Item Attribute.

	Matching is case-insensitive. Missing values are appended with a unique abbreviation.
	Returns a mapping of each requested value (lower case) to the stored attribute value,
	so callers can pass the exact stored spelling to the variant API.
	"""
	if not frappe.db.exists("Item Attribute", attribute):
		frappe.throw(
			_(
				"Item Attribute {0} does not exist. Please run the Velocity CTP setup "
				"(velocity_ctp.setup.install.setup_masters) first."
			).format(frappe.bold(attribute))
		)

	doc = frappe.get_doc("Item Attribute", attribute)
	if doc.numeric_values:
		frappe.throw(
			_(
				"Item Attribute {0} uses numeric values. Velocity CTP requires a non-numeric attribute."
			).format(frappe.bold(attribute))
		)

	stored = {row.attribute_value.lower(): row.attribute_value for row in doc.item_attribute_values}
	used_abbrs = {(row.abbr or "").lower() for row in doc.item_attribute_values}

	added = False
	for value in values:
		value = (value or "").strip()
		if not value or value.lower() in stored:
			continue
		abbr = _unique_abbreviation(make_abbreviation(value), used_abbrs)
		doc.append("item_attribute_values", {"attribute_value": value, "abbr": abbr})
		stored[value.lower()] = value
		used_abbrs.add(abbr.lower())
		added = True

	if added:
		doc.flags.ignore_permissions = True
		doc.save()

	return stored
