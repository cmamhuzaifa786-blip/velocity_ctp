"""Velocity navigation sync (setup/navigation.py), rolled back.

Runs on the local Frappe 16.36 (Workspace Sidebar). The 16.66 Sidebar is checked as a file: its items
must match the source, and its fields must be the ones Frappe 16.66 uses (Hammad's live file).

Run:  bench --site <site> execute velocity_ctp.tests.test_navigation.run
"""

from __future__ import annotations

import frappe
from frappe.modules.import_file import import_file_by_path
from frappe.utils import add_days

from velocity_ctp.setup import navigation as nav

SAVEPOINT = "velocity_navigation_test"
SIDEBAR_FIELDS_16_66 = {"app", "doctype", "header_icon", "module", "name", "standard", "title", "items"}
ITEM_FIELDS_16_66 = set(nav.ROW_FIELDS) | {
	"doctype",
	"idx",
	"item_type",
	"link_doctype",
	"parentfield",
	"parenttype",
}


def _stale_sidebar(model: str) -> None:
	"""What a site had when Frappe made the sidebar from the workspace before the app shipped one."""
	frappe.delete_doc(model, nav.SIDEBAR, force=True, ignore_permissions=True)
	doc = frappe.new_doc(model)
	doc.title = nav.SIDEBAR
	doc.append("items", {"label": "Home", "link_to": "Velocity", "link_type": "Workspace", "type": "Link"})
	doc.insert(ignore_permissions=True)
	# newer than the file, as a record Frappe made after the file was written
	newer = add_days(nav.source()["modified"], 1)
	frappe.db.set_value(model, nav.SIDEBAR, "modified", newer, update_modified=False)


def _checks() -> list[tuple[str, bool, str]]:
	results = []
	model = nav.sidebar_model()
	results.append(
		(
			f"Frappe {nav.version('frappe')}: sidebar DocType {model}",
			model == nav.WORKSPACE_SIDEBAR,
			str(model),
		)
	)

	src = nav.source()
	labels = [r["label"] for r in src["rows"]]
	sections = [r["label"] for r in src["rows"] if r["type"] == "Section Break"]
	move = next(r for r in src["rows"] if r["label"] == "Move Stock")
	results.append(
		(
			"Source: 65 rows, 7 sections, no duplicate Order Costing, Move Stock on /desk/",
			len(labels) == 65
			and len(sections) == 7
			and labels.count("Order Costing") == 1
			and move["url"].startswith("/desk/stock-entry/new?"),
			f"{len(labels)} rows, {sections}, {move['url']}",
		)
	)

	shipped = nav.read_json(nav.MODULE_FILE)
	built = nav.build(nav.NEW_SIDEBAR)
	results.append(
		(
			"16.66 module file: same items and sections as the source",
			nav._same(built["items"], shipped["items"]) and len(shipped["items"]) == 65,
			"",
		)
	)
	extra = {k for k in shipped if k not in SIDEBAR_FIELDS_16_66 and k not in nav.IGNORED}
	extra_rows = {k for row in shipped["items"] for k in row if k not in ITEM_FIELDS_16_66}
	results.append(
		(
			"16.66 module file: Sidebar / Sidebar Item with the 16.66 fields only",
			shipped["doctype"] == "Sidebar"
			and shipped["name"] == nav.SIDEBAR
			and shipped["module"] == nav.MODULE
			and all(r["doctype"] == "Sidebar Item" and r.get("item_type") for r in shipped["items"])
			and not extra
			and not extra_rows,
			f"{extra} {extra_rows}",
		)
	)
	ws = nav.build(nav.WORKSPACE_SIDEBAR)
	results.append(
		(
			"16.36 record: Workspace Sidebar Item rows without the 16.66 columns",
			all(r["doctype"] == "Workspace Sidebar Item" and "item_type" not in r for r in ws["items"]),
			"",
		)
	)

	r = nav.ensure_navigation(commit=False)  # the source changed (duplicate removed, /desk/ link)
	r = nav.ensure_navigation(commit=False)
	results.append(
		("In step: nothing imported on the second run", all(v == "ok" for v in r.values()), str(r))
	)
	rows = frappe.get_doc(model, nav.SIDEBAR).items
	results.append(
		(
			"Site sidebar: 65 rows, Move Stock on /desk/",
			len(rows) == 65 and next(x for x in rows if x.label == "Move Stock").url.startswith("/desk/"),
			str(len(rows)),
		)
	)

	frappe.delete_doc(model, nav.SIDEBAR, force=True, ignore_permissions=True)
	frappe.delete_doc("Desktop Icon", "Velocity", force=True, ignore_permissions=True)
	r = nav.ensure_navigation(commit=False)
	results.append(
		(
			"Missing: sidebar and icon imported",
			r.get(f"{model} {nav.SIDEBAR}", "").startswith("imported (missing")
			and r.get("Desktop Icon Velocity", "").startswith("imported (missing"),
			str(r),
		)
	)

	_stale_sidebar(model)
	import_file_by_path(nav.app_path(*nav.SOURCE_FILE), ignore_version=True)  # what Frappe's migrate does
	results.append(
		(
			"Stale sidebar: Frappe's own import skips it",
			len(frappe.get_doc(model, nav.SIDEBAR).items) == 1,
			"",
		)
	)
	r = nav.ensure_navigation(commit=False)
	results.append(
		(
			"Stale sidebar: updated in place",
			r.get(f"{model} {nav.SIDEBAR}", "").startswith("imported"),
			str(r),
		)
	)
	results.append(
		(
			"No duplicate: one sidebar on the module",
			frappe.get_all(model, filters={"module": nav.MODULE}, pluck="name") == [nav.SIDEBAR],
			"",
		)
	)
	shells, _how = nav.boot_shells()
	results.append(
		(
			"Desk boot: grouped Velocity sidebar for velocity_ctp",
			(shells or {}).get(nav.SIDEBAR) == nav.APP,
			str(shells),
		)
	)

	# a field this version does not have is left out; the rest is written
	data = nav.build(model)
	data["made_up_field"] = "x"
	for row in data["items"]:
		row["item_type"] = "DocType"  # a 16.66 column, not on 16.36
	data["items"][0]["label"] = "Home Test"
	_fitted, dropped = nav.fit(model, data)
	status = nav.apply(model, data)
	results.append(
		(
			"Fields not on this version dropped, the rest imported",
			dropped == ["items.item_type", "made_up_field"]
			and "not on this version" in status
			and frappe.get_doc(model, nav.SIDEBAR).items[0].label == "Home Test",
			f"{dropped} / {status}",
		)
	)
	nav.ensure_navigation(commit=False)

	# the import fails half way: the existing sidebar stays as it was
	_stale_sidebar(model)
	errors_before = frappe.db.count("Error Log", {"method": nav.TITLE})
	real_import = nav.import_doc
	child = nav.CHILD[model]

	def broken(docdict, **kwargs):
		if docdict.get("doctype") == model:
			frappe.db.sql(f"delete from `tab{child}` where parent=%s", nav.SIDEBAR)  # half done
			raise OSError("disk read error (test)")
		return real_import(docdict, **kwargs)

	nav.import_doc = broken
	try:
		r = nav.ensure_navigation(commit=False)
	finally:
		nav.import_doc = real_import
	results.append(
		(
			"Failure: existing sidebar left as it was, logged, no exception",
			r.get(f"{model} {nav.SIDEBAR}", "").startswith("failed: disk read error")
			and len(frappe.get_doc(model, nav.SIDEBAR).items) == 1
			and frappe.db.count("Error Log", {"method": nav.TITLE}) == errors_before + 1,
			str(r),
		)
	)
	check = nav.check_navigation()
	results.append(("Health check reports the difference", not check["ok"], ""))
	nav.ensure_navigation(commit=False)

	frappe.db.set_value("Desktop Icon", "Velocity", {"hidden": 1, "bg_color": "red"})
	r = nav.ensure_navigation(commit=False)
	results.append(
		(
			"Hidden icon: re-imported for its colour, stays hidden",
			r.get("Desktop Icon Velocity", "").startswith("imported (bg_color")
			and frappe.db.get_value("Desktop Icon", "Velocity", "hidden") == 1,
			str(r),
		)
	)

	real_page, real_model = nav.desktop_page, nav.sidebar_model
	nav.desktop_page = lambda: "Apps"
	try:
		r = nav.ensure_navigation(commit=False)
	finally:
		nav.desktop_page = real_page
	results.append(
		(
			"Apps desktop (16.66): no icon row written",
			r.get("Desktop Icon Velocity", "").startswith("skipped"),
			str(r),
		)
	)
	nav.sidebar_model = lambda: None
	try:
		r = nav.ensure_navigation(commit=False)
	finally:
		nav.sidebar_model = real_model
	results.append(
		(
			"No known sidebar DocType: reported, no exception",
			r.get("Sidebar", "").startswith("failed"),
			str(r),
		)
	)

	check = nav.check_navigation()
	results.append(("Health check: all OK", check["ok"], "\n".join(check["lines"])))
	return results


def run() -> dict:
	# in developer mode, deleting a standard sidebar or icon deletes its JSON file in the app: not here
	developer_mode = frappe.conf.developer_mode
	frappe.conf.developer_mode = 0
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.conf.developer_mode = developer_mode
		frappe.clear_cache()
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
