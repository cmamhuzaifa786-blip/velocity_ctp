"""Fabric shade through production.

The shade is on the fabric Batch (one batch per supplier lot / shade, set at the Purchase Receipt). A Cutting
Marker lays one batch, so every Bundle cut from it carries that batch and its shade (a bundle never mixes
shades). The shade is shown on the bundle tickets, the Process Challan, the Packing List and the reports.

- Cut Receive: one garment order + order colour cut from batches of different shades (in this Cut Receive or
  with earlier ones) is a warning, recorded in the timeline; with Velocity Settings "Block mixed shades per
  colour" it is refused.
- Packing List: each carton row shows the shades packed into it, and a carton that mixes shades is warned.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint


def batch_shades(batches) -> dict[str, str]:
	batches = [b for b in set(batches) if b]
	if not batches:
		return {}
	return dict(
		frappe.get_all("Batch", filters={"name": ("in", batches)}, fields=["name", "shade"], as_list=True)
	)


def marker_batches(markers) -> dict[str, frappe._dict]:
	"""{marker: {batch_no, shade}}."""
	markers = [m for m in set(markers) if m]
	if not markers:
		return {}
	rows = frappe.get_all(
		"Cutting Marker", filters={"name": ("in", markers)}, fields=["name", "batch_no"], as_list=True
	)
	shades = batch_shades(b for _m, b in rows)
	return {m: frappe._dict(batch_no=b, shade=shades.get(b) or "") for m, b in rows}


def join(shades) -> str:
	return ", ".join(sorted({s for s in shades if s}))


# ----------------------------------------------------------------------------------------------
# Cut Receive
# ----------------------------------------------------------------------------------------------


def block_mixed() -> bool:
	from velocity_ctp.cutting.settings import get_settings

	return bool(cint(get_settings().get("block_mixed_shades")))


def mixed_shades(cut_receive) -> list[str]:
	"""Lines (garment order + order colour) cut from batches of more than one shade, with what was cut."""
	batches = marker_batches(p.cutting_marker for p in cut_receive.pieces)
	cut: dict[tuple, dict[str, set]] = defaultdict(lambda: defaultdict(set))
	for p in cut_receive.pieces:
		if cint(p.cut_qty) <= 0:
			continue
		info = batches.get(p.cutting_marker)
		if info and info.shade:
			cut[(p.garment_order, p.colour)][info.shade].add(info.batch_no)
	if not cut:
		return []
	earlier = frappe.get_all(
		"Bundle",
		filters={
			"garment_order": ("in", list({k[0] for k in cut})),
			"cut_receive": ("!=", cut_receive.name),
			"shade": ("is", "set"),
		},
		fields=["garment_order", "order_colour", "fabric_batch", "shade", "cut_receive"],
	)
	before: dict[tuple, dict[str, set]] = defaultdict(lambda: defaultdict(set))
	for b in earlier:
		before[(b.garment_order, b.order_colour)][b.shade].add(b.cut_receive)

	lines = []
	for (order, colour), shades in cut.items():
		all_shades = set(shades) | set(before.get((order, colour), {}))
		if len(all_shades) < 2:
			continue
		parts = [
			_("shade {0} (batch {1})").format(frappe.bold(s), ", ".join(sorted(shades[s])))
			for s in sorted(shades)
		]
		parts += [
			_("shade {0} on {1}").format(frappe.bold(s), ", ".join(sorted(crs)))
			for s, crs in sorted(before.get((order, colour), {}).items())
			if s not in shades
		]
		lines.append(
			_("Garment Order {0}, colour {1}: {2}.").format(
				frappe.bold(order), frappe.bold(colour), "; ".join(parts)
			)
		)
	return lines


def check_cut_receive(cut_receive, submitting: bool = False) -> None:
	"""Validate (warning) and before_submit (block when the setting says so, else a timeline comment)."""
	lines = mixed_shades(cut_receive)
	if not lines:
		return
	message = "<br>".join(lines)
	if block_mixed():
		if submitting:
			frappe.throw(
				message
				+ "<br>"
				+ _("Velocity Settings block mixed shades per colour. Cut each colour from one shade."),
				title=_("Mixed Shades"),
			)
		frappe.msgprint(
			message + "<br>" + _("This Cut Receive cannot be submitted: mixed shades are blocked."),
			title=_("Mixed Shades"),
			indicator="red",
		)
		return
	if submitting:
		cut_receive.add_comment("Comment", _("Mixed shades: {0}").format(message))
	else:
		frappe.msgprint(
			message + "<br>" + _("Keep the shades apart when stitching and packing."),
			title=_("Mixed Shades"),
			indicator="orange",
		)


# ----------------------------------------------------------------------------------------------
# Packing List
# ----------------------------------------------------------------------------------------------


def pick_order(bundles: list) -> list:
	"""Bundles in the order they are packed: by shade, then name (keeps a shade together in cartons)."""
	shades = dict(
		frappe.get_all(
			"Bundle",
			filters={"name": ("in", [b.name for b in bundles] or [""])},
			fields=["name", "shade"],
			as_list=True,
		)
	)
	for b in bundles:
		b.shade = shades.get(b.name) or ""
	return sorted(bundles, key=lambda b: (b.shade, b.name))


def carton_shades(cartons, bundles: list, key_of) -> list[str]:
	"""Fill the cartons from the bundles in pick order; set row.shade and return the mixed-carton warnings.

	bundles: finished bundles with name, colour, size, inseam, qty, packed_qty and shade (see pick_order).
	"""
	queue: dict = defaultdict(list)
	for b in bundles:
		left = cint(b.qty) - cint(b.packed_qty)
		if left > 0:
			queue[key_of(b.colour, b.size, b.inseam)].append([b.shade or "", left])
	warnings = []
	for row in cartons:
		pieces = queue.get(key_of(row.colour, row.size, row.inseam), [])
		row_shades, mixed = set(), []
		for number in range(cint(row.carton_from), cint(row.carton_to) + 1):
			need, in_carton = cint(row.pcs_per_carton), set()
			while need > 0 and pieces:
				shade, left = pieces[0]
				take = min(need, left)
				in_carton.add(shade)
				need -= take
				pieces[0][1] -= take
				if pieces[0][1] <= 0:
					pieces.pop(0)
			in_carton.discard("")
			row_shades |= in_carton
			if len(in_carton) > 1:
				mixed.append((number, join(in_carton)))
		row.shade = join(row_shades)
		if mixed:
			warnings.append(
				_("Carton row {0} ({1} / {2}): carton {3} mixes shades.").format(
					row.idx,
					row.colour,
					row.size + (f" x {row.inseam}" if row.get("inseam") else ""),
					", ".join(f"{n} ({s})" for n, s in mixed),
				)
			)
	return warnings


# ----------------------------------------------------------------------------------------------
# Existing bundles (patch)
# ----------------------------------------------------------------------------------------------


def backfill_bundles() -> int:
	"""Set fabric_batch and shade on bundles made before they were stored, from their Cut Receive markers.

	A bundle made from several markers of different batches gets no batch and the shades joined."""
	names = frappe.get_all("Bundle", filters={"fabric_batch": ("is", "not set")}, fields=["name", "cut_receive",
	                       "garment_order", "order_colour", "colour", "size", "inseam"])  # fmt: skip
	if not names:
		return 0
	pieces = frappe.get_all(
		"Cut Receive Piece",
		filters={"parent": ("in", list({b.cut_receive for b in names if b.cut_receive}) or [""])},
		fields=["parent", "cutting_marker", "garment_order", "colour", "size", "inseam", "cut_qty"],
	)
	batches = marker_batches(p.cutting_marker for p in pieces)
	by_line: dict[tuple, set] = defaultdict(set)
	for p in pieces:
		if cint(p.cut_qty) > 0 and p.cutting_marker in batches:
			key = (p.parent, p.garment_order, p.colour, p.size, p.inseam or "")
			by_line[key].add((batches[p.cutting_marker].batch_no, batches[p.cutting_marker].shade))
	updated = 0
	for b in names:
		found = by_line.get(
			(b.cut_receive, b.garment_order, b.order_colour or b.colour, b.size, b.inseam or "")
		)
		if not found:
			continue
		batch = next(iter(found))[0] if len({x[0] for x in found}) == 1 else None
		frappe.db.set_value(
			"Bundle",
			b.name,
			{"fabric_batch": batch, "shade": join(s for _b, s in found)},
			update_modified=False,
		)
		updated += 1
	return updated


def backfill_packing_lists() -> int:
	"""Shade on the packed-bundle and carton rows of Packing Lists made before it was stored."""
	from velocity_ctp.velocity_ctp.doctype.style.style import variant_key

	rows = frappe.get_all(
		"Packing List Bundle",
		filters={"parenttype": "Packing List", "shade": ("is", "not set")},
		fields=["name", "parent", "bundle", "colour", "size", "inseam"],
	)
	shades = dict(
		frappe.get_all(
			"Bundle",
			filters={"name": ("in", list({r.bundle for r in rows}) or [""])},
			fields=["name", "shade"],
			as_list=True,
		)
	)
	per_key: dict[tuple, set] = defaultdict(set)
	for r in rows:
		value = shades.get(r.bundle)
		if value:
			frappe.db.set_value("Packing List Bundle", r.name, "shade", value, update_modified=False)
			per_key[(r.parent, variant_key(r.colour, r.size, r.inseam))].add(value)
	cartons = frappe.get_all(
		"Packing List Carton",
		filters={"parenttype": "Packing List", "parent": ("in", list({r.parent for r in rows}) or [""])},
		fields=["name", "parent", "colour", "size", "inseam"],
	)
	for c in cartons:
		found = per_key.get((c.parent, variant_key(c.colour, c.size, c.inseam)))
		if found:
			frappe.db.set_value("Packing List Carton", c.name, "shade", join(found), update_modified=False)
	return len(rows)
