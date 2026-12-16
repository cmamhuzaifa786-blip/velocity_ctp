"""Velocity Workspace Sidebar and Desktop Icon sync (setup/navigation.py), rolled back.

- the site's records match the files: nothing imported
- both records deleted: both imported again
- a Frappe-made "Velocity" sidebar (shortcuts only, no app) newer than the file: Frappe's own import skips
  it; ensure_navigation replaces it, and the desk boot then has the grouped sidebar for the app
- a hidden desktop icon stays hidden

Run:  bench --site <site> execute velocity_ctp.tests.test_navigation.run
"""

from __future__ import annotations

import os

import frappe
from frappe.modules.import_file import import_file_by_path
from frappe.utils import now_datetime

from velocity_ctp.setup import navigation

SAVEPOINT = "velocity_navigation_test"
SIDEBAR, ICON = "Velocity", "Velocity"


def _boot_sidebar() -> dict:
	from frappe.boot import get_sidebar_items

	return get_sidebar_items(None).get("velocity") or {}


def _stale_sidebar() -> None:
	"""What a site had when Frappe made the sidebar from the workspace before the app shipped one."""
	frappe.delete_doc("Workspace Sidebar", SIDEBAR, force=True, ignore_permissions=True)
	doc = frappe.new_doc("Workspace Sidebar")
	doc.title = SIDEBAR
	doc.append("items", {"label": "Home", "link_to": "Velocity", "link_type": "Workspace", "type": "Link"})
	doc.insert(ignore_permissions=True)
	frappe.db.set_value("Workspace Sidebar", SIDEBAR, "modified", now_datetime(), update_modified=False)


def _checks() -> list[tuple[str, bool, str]]:
	results = []
	files = navigation.files()
	results.append(
		(
			"files: one sidebar and one desktop icon",
			[d for d, _p in files] == ["Workspace Sidebar", "Desktop Icon"],
			str(files),
		)
	)

	r = navigation.ensure_navigation(commit=False)
	results.append(("Site in step: nothing imported", all(v == "ok" for v in r.values()), str(r)))

	frappe.delete_doc("Workspace Sidebar", SIDEBAR, force=True, ignore_permissions=True)
	frappe.delete_doc("Desktop Icon", ICON, force=True, ignore_permissions=True)
	r = navigation.ensure_navigation(commit=False)
	results.append(
		(
			"Missing: both imported",
			all(v.startswith("imported (missing") for v in r.values()) and len(r) == 2,
			str(r),
		)
	)
	results.append(
		(
			"Desktop Icon opens the Velocity sidebar",
			frappe.db.get_value("Desktop Icon", ICON, ["link_type", "link_to"])
			== ("Workspace Sidebar", SIDEBAR),
			str(frappe.db.get_value("Desktop Icon", ICON, ["link_type", "link_to"])),
		)
	)

	_stale_sidebar()
	sidebar_file = next(p for d, p in files if d == "Workspace Sidebar")
	import_file_by_path(sidebar_file, ignore_version=True)  # what Frappe's migrate does
	stale = frappe.get_doc("Workspace Sidebar", SIDEBAR)
	results.append(
		(
			"Stale sidebar: Frappe's own import skips it",
			len(stale.items) == 1 and not stale.app,
			f"{len(stale.items)} items, app {stale.app}",
		)
	)
	r = navigation.ensure_navigation(commit=False)
	results.append(
		(
			"Stale sidebar: replaced from the file",
			r.get(f"Workspace Sidebar {SIDEBAR}", "").startswith("imported")
			and r.get(f"Desktop Icon {ICON}") == "ok",
			str(r),
		)
	)
	boot = _boot_sidebar()
	results.append(
		(
			"Boot: grouped Velocity sidebar for velocity_ctp",
			boot.get("app") == "velocity_ctp" and len(boot.get("items", [])) > 30,
			f"app {boot.get('app')}, {len(boot.get('items', []))} items",
		)
	)

	frappe.db.set_value("Desktop Icon", ICON, {"hidden": 1, "bg_color": "red"})
	r = navigation.ensure_navigation(commit=False)
	results.append(
		(
			"Hidden icon: re-imported for its colour, stays hidden",
			r.get(f"Desktop Icon {ICON}", "").startswith("imported (bg_color")
			and frappe.db.get_value("Desktop Icon", ICON, "hidden") == 1,
			str(r),
		)
	)
	errors_before = frappe.db.count("Error Log", {"method": navigation.TITLE})
	frappe.delete_doc("Desktop Icon", ICON, force=True, ignore_permissions=True)
	real_import = navigation.import_file_by_path

	def broken(*args, **kwargs):
		raise OSError("disk read error (test)")

	navigation.import_file_by_path = broken
	try:
		r = navigation.ensure_navigation(commit=False)
	finally:
		navigation.import_file_by_path = real_import
	results.append(
		(
			"Failure: reported and written to the Error Log, no exception",
			r.get(f"Desktop Icon {ICON}", "").startswith("failed: disk read error")
			and frappe.db.count("Error Log", {"method": navigation.TITLE}) == errors_before + 1,
			str(r),
		)
	)
	r = navigation.ensure_navigation(commit=False)
	results.append(
		(
			"Next run recovers the icon",
			r.get(f"Desktop Icon {ICON}", "").startswith("imported (missing")
			and not navigation.differences("Desktop Icon", {"name": ICON, "link_to": SIDEBAR}),
			str(r),
		)
	)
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
