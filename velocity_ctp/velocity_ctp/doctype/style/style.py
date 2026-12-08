# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from erpnext.controllers.item_variant import copy_attributes_to_variant, make_variant_item_code
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from velocity_ctp.item_attributes import (
	COLOUR_ATTRIBUTE,
	INSEAM_ATTRIBUTE,
	SIZE_ATTRIBUTE,
	colour_abbreviation,
	ensure_attribute_values,
	inseam_abbreviation,
	size_abbreviation,
)

FINISHED_GOODS_GROUP = "Finished Goods"
STOCK_UOM_PREFERENCE = ("Pcs", "Nos")

VariantKey = tuple[str, str, str]  # (colour lower, size lower, inseam lower or "")


def variant_key(colour: str | None, size: str | None, inseam: str | None = None) -> VariantKey:
	"""Key of a Style variant: inseam is "" for styles without inseam."""
	return ((colour or "").strip().lower(), (size or "").strip().lower(), (inseam or "").strip().lower())


def style_inseams(style: str | None) -> list[str]:
	"""Inseams of a Style in sequence order ([] when the style has no inseam)."""
	if not style:
		return []
	values = frappe.db.get_value("Style", style, ["has_inseam", "size_set"], as_dict=True)
	if not values or not cint(values.has_inseam) or not values.size_set:
		return []
	return frappe.get_all(
		"Size Set Inseam",
		filters={"parent": values.size_set, "parenttype": "Size Set"},
		pluck="inseam",
		order_by="sequence asc, idx asc",
	)


def order_inseams(garment_order: str | None) -> list[str]:
	"""Inseams of a Garment Order's style ([] when the style has no inseam)."""
	return (
		style_inseams(frappe.db.get_value("Garment Order", garment_order, "style")) if garment_order else []
	)


def size_label(size: str | None, inseam: str | None = None) -> str:
	"""Size as shown to users: "32" or, with an inseam, "32 x 30" (waist x leg)."""
	return f"{size} x {inseam}" if inseam else (size or "")


class Style(Document):
	def onload(self) -> None:
		self.set_onload("variants_complete", bool(self.template_item) and not self.get_missing_combinations())

	def validate(self) -> None:
		self.style_no = (self.style_no or "").strip()
		self.validate_colours()
		self.validate_active_masters()
		self.validate_inseam()

	def validate_inseam(self) -> None:
		if cint(self.has_inseam) and self.size_set and not self.get_inseams():
			frappe.throw(
				_(
					"Size Set {0} has no inseams. Add the inseams to the Size Set or untick Has Inseam."
				).format(frappe.bold(self.size_set))
			)
		before = self.get_doc_before_save()
		if (
			before
			and cint(before.has_inseam) != cint(self.has_inseam)
			and self.template_item
			and frappe.db.exists("Item", {"variant_of": self.template_item})
		):
			frappe.throw(
				_("Has Inseam cannot change: template item {0} already has variants.").format(
					frappe.bold(self.template_item)
				)
			)

	def validate_colours(self) -> None:
		if not self.colours:
			frappe.throw(_("Please add at least one colour to the Style."))

		seen: set[str] = set()
		for row in self.colours:
			row.colour = (row.colour or "").strip()
			if not row.colour:
				frappe.throw(_("Row {0}: Colour is required.").format(row.idx))
			if row.colour.lower() in seen:
				frappe.throw(
					_("Row {0}: Colour {1} is entered more than once.").format(
						row.idx, frappe.bold(row.colour)
					)
				)
			seen.add(row.colour.lower())

	def validate_active_masters(self) -> None:
		if self.size_set and not frappe.db.get_value("Size Set", self.size_set, "is_active"):
			frappe.throw(_("Size Set {0} is not active.").format(frappe.bold(self.size_set)))
		if self.product_category and not frappe.db.get_value(
			"Product Category", self.product_category, "is_active"
		):
			frappe.throw(_("Product Category {0} is not active.").format(frappe.bold(self.product_category)))

	# ------------------------------------------------------------------
	# Item variants
	# ------------------------------------------------------------------

	def get_sizes(self) -> list[str]:
		return frappe.get_doc("Size Set", self.size_set).get_ordered_sizes()

	def get_inseams(self) -> list[str]:
		"""Inseams of the Size Set for a style with Has Inseam; [] otherwise."""
		if not cint(self.has_inseam) or not self.size_set:
			return []
		return frappe.get_doc("Size Set", self.size_set).get_ordered_inseams()

	def get_required_combinations(self) -> list[tuple[str, str, str]]:
		sizes = self.get_sizes()
		inseams = self.get_inseams() or [""]
		return [(row.colour, size, inseam) for row in self.colours for size in sizes for inseam in inseams]

	def get_variant_map(self, template: str | None = None) -> dict[VariantKey, str]:
		"""Map of (colour, size, inseam) in lower case to the variant Item code of the template.
		Inseam is "" for a style without inseam; such a style ignores variants that carry an inseam."""
		template = template or self.template_item
		if not template:
			return {}
		rows = frappe.db.sql(
			"""
			select va.parent, va.attribute, va.attribute_value
			from `tabItem Variant Attribute` va
			inner join `tabItem` i on i.name = va.parent
			where i.variant_of = %s and va.attribute in (%s, %s, %s)
			""",
			(template, COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE, INSEAM_ATTRIBUTE),
			as_dict=True,
		)
		by_item: dict[str, dict[str, str]] = {}
		for row in rows:
			by_item.setdefault(row.parent, {})[row.attribute] = (row.attribute_value or "").lower()

		with_inseam = bool(cint(self.has_inseam))
		return {
			(attrs[COLOUR_ATTRIBUTE], attrs[SIZE_ATTRIBUTE], attrs.get(INSEAM_ATTRIBUTE, "")): item
			for item, attrs in by_item.items()
			if COLOUR_ATTRIBUTE in attrs
			and SIZE_ATTRIBUTE in attrs
			and (INSEAM_ATTRIBUTE in attrs) == with_inseam
		}

	def get_existing_combinations(self, template: str) -> set[VariantKey]:
		"""Colour/size/inseam keys (lower case) that already have a variant of the template."""
		return set(self.get_variant_map(template))

	def get_missing_combinations(self) -> list[tuple[str, str, str]]:
		if not self.template_item or not self.size_set:
			return self.get_required_combinations() if self.size_set else []
		existing = self.get_existing_combinations(self.template_item)
		return [combo for combo in self.get_required_combinations() if variant_key(*combo) not in existing]

	def template_attributes(self) -> list[str]:
		"""Attribute order of the template: it gives the variant code STYLE-COLOUR-SIZE[-INSEAM]."""
		attributes = [COLOUR_ATTRIBUTE, SIZE_ATTRIBUTE]
		if cint(self.has_inseam):
			attributes.append(INSEAM_ATTRIBUTE)
		return attributes

	def get_or_create_template_item(self) -> str:
		if frappe.db.exists("Item", self.style_no):
			item = frappe.get_doc("Item", self.style_no)
			if not item.has_variants:
				frappe.throw(
					_(
						"Item {0} already exists but is not a template item (Has Variants is not set). "
						"Please rename that Item or enable Has Variants on it before creating variants."
					).format(frappe.bold(self.style_no))
				)
			current = {row.attribute for row in item.attributes}
			missing = [a for a in self.template_attributes() if a not in current]
			if missing:
				for attribute in missing:
					item.append("attributes", {"attribute": attribute})
				item.save(ignore_permissions=True)
			return item.name

		if not frappe.db.exists("Item Group", FINISHED_GOODS_GROUP):
			frappe.throw(
				_("Item Group {0} does not exist. Please run the Velocity CTP setup first.").format(
					frappe.bold(FINISHED_GOODS_GROUP)
				)
			)

		stock_uom = next((uom for uom in STOCK_UOM_PREFERENCE if frappe.db.exists("UOM", uom)), None)
		if not stock_uom:
			frappe.throw(_("Neither UOM Pcs nor UOM Nos exists. Please create one of them first."))

		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": self.style_no,
				"item_name": self.style_name or self.style_no,
				"item_group": FINISHED_GOODS_GROUP,
				"stock_uom": stock_uom,
				"is_stock_item": 1,
				"has_variants": 1,
				"variant_based_on": "Item Attribute",
				"description": self.description or self.style_name or self.style_no,
				"image": self.image,
				"attributes": [{"attribute": a} for a in self.template_attributes()],
			}
		)
		item.insert(ignore_permissions=True)
		return item.name

	def create_item_variants(self) -> dict:
		"""Create the template Item and every colour x size (x inseam) variant (safe to run again).

		Access is governed by write permission on the Style, not by Item permissions: the
		Items are created on the user's behalf with ignore_permissions=True.
		"""
		if self.is_new():
			frappe.throw(_("Please save the Style before creating item variants."))
		check_style_write_permission(self)
		self.validate_colours()
		self.validate_active_masters()

		sizes = self.get_sizes()
		if not sizes:
			frappe.throw(_("Size Set {0} has no sizes.").format(frappe.bold(self.size_set)))

		colour_values = ensure_attribute_values(
			COLOUR_ATTRIBUTE, [row.colour for row in self.colours], colour_abbreviation
		)
		size_values = ensure_attribute_values(SIZE_ATTRIBUTE, sizes, size_abbreviation)
		inseams = self.get_inseams()
		if cint(self.has_inseam) and not inseams:
			self.validate_inseam()
		inseam_values = (
			ensure_attribute_values(INSEAM_ATTRIBUTE, inseams, inseam_abbreviation) if inseams else {}
		)

		template = self.get_or_create_template_item()
		template_doc = frappe.get_doc("Item", template)
		existing = self.get_existing_combinations(template)

		created: list[str] = []
		for colour, size, inseam in self.get_required_combinations():
			key = variant_key(colour, size, inseam)
			if key in existing:
				continue
			attributes = {
				COLOUR_ATTRIBUTE: colour_values[colour.lower()],
				SIZE_ATTRIBUTE: size_values[size.lower()],
			}
			if inseam:
				attributes[INSEAM_ATTRIBUTE] = inseam_values[inseam.lower()]
			variant = build_variant(template_doc, attributes)
			variant.insert(ignore_permissions=True)
			existing.add(key)
			created.append(variant.name)

		if self.template_item != template:
			self.db_set("template_item", template)

		total = len(self.colours) * len(sizes) * max(len(inseams), 1)
		if created:
			message = _(
				"{0} item variant(s) created for template {1}. {2} of {3} variants now exist."
			).format(len(created), frappe.bold(template), total, total)
		else:
			message = _("All {0} item variants already exist for template {1}. Nothing was created.").format(
				total, frappe.bold(template)
			)
		frappe.msgprint(message, title=_("Item Variants"), indicator="green")

		return {"template_item": template, "created": created, "total": total}


def check_style_write_permission(style: Style) -> None:
	"""Variant creation is allowed by write permission on the Style.

	Items are then created with ignore_permissions=True, so no Item create permission is
	needed. ERPNext's own Item validation still checks that the user can read Item (it looks
	up existing variants), so a standard ERPNext role with Item read, such as Sales User or
	Stock User, is required; this is checked here to give a clear message.
	"""
	if not frappe.has_permission("Style", "write", style):
		frappe.throw(
			_("You need write permission on Style {0} to create its item variants.").format(
				frappe.bold(style.name)
			),
			frappe.PermissionError,
		)
	if not frappe.has_permission("Item", "read"):
		frappe.throw(
			_(
				"Creating item variants needs read access to Item. Please ask your administrator "
				"to give you a standard ERPNext role with Item access, such as Sales User or Stock User."
			),
			frappe.PermissionError,
		)


def build_variant(template: Document, attributes: dict[str, str]) -> Document:
	"""Build (not insert) a variant Item the same way ERPNext's create_variant does.

	erpnext.controllers.item_variant.create_variant checks Item create permission itself, so
	the same steps are done here with its helper functions; the caller inserts with
	ignore_permissions=True after checking Style write permission.
	"""
	variant = frappe.new_doc("Item")
	variant.variant_based_on = "Item Attribute"
	variant.set(
		"attributes",
		[
			{"attribute": row.attribute, "attribute_value": attributes[row.attribute]}
			for row in template.attributes
			if attributes.get(row.attribute)
		],
	)
	copy_attributes_to_variant(template, variant)
	make_variant_item_code(template.item_code, template.item_name, variant)
	return variant


@frappe.whitelist(methods=["POST"])
def create_item_variants(style: str) -> dict:
	"""Create the template Item and all colour x size (x inseam) variants for a Style (safe to run again)."""
	doc = frappe.get_doc("Style", style)
	return doc.create_item_variants()  # checks Style write permission first


@frappe.whitelist()
def get_matrix_layout(style: str) -> dict:
	"""Colours, sizes and inseams (in sequence order) used to draw the quantity matrix for a Style.
	With inseams the matrix rows are colour + inseam and the columns are sizes."""
	doc = frappe.get_doc("Style", style)
	doc.check_permission("read")
	return {
		"colours": [row.colour for row in doc.colours],
		"sizes": doc.get_sizes() if doc.size_set else [],
		"inseams": doc.get_inseams(),
		"customer": doc.customer,
	}
