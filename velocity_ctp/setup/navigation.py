"""Keep the Velocity Workspace Sidebar and Desktop Icon in step with the app's JSON files.

Frappe imports velocity_ctp/workspace_sidebar/*.json and velocity_ctp/desktop_icon/*.json on install and
migrate, but it skips a file when the record in the database has a newer "modified" timestamp. On a site
where Frappe had already made its own "Velocity" sidebar (from the workspace shortcuts, without the app),
the app's grouped sidebar was then never imported, and the desk fell back to Frappe's auto-generated
"Velocity CTP" module sidebar.

ensure_navigation() runs after install and after every migrate. It compares each record with its file
(the fields and rows in the file) and re-imports the file when the record is missing or different. A
failure is printed and written to the Error Log ("Velocity navigation sync failed"); it does not stop
the install or migrate.

Run by hand:  bench --site <site> execute velocity_ctp.setup.navigation.ensure_navigation
"""

from __future__ import annotations

import json
import os

import frappe
from frappe.modules.import_file import import_file_by_path

FOLDERS = {"workspace_sidebar": "Workspace Sidebar", "desktop_icon": "Desktop Icon"}
# not compared: bookkeeping, and values a System Manager may change on the site (hiding the icon)
IGNORED = {
	"creation",
	"modified",
	"modified_by",
	"owner",
	"idx",
	"docstatus",
	"name",
	"doctype",
	"parent",
	"parentfield",
	"parenttype",
	"migration_hash",
	"hidden",
}
TITLE = "Velocity navigation sync failed"


def files() -> list[tuple[str, str]]:
	"""(doctype, path) of the app's sidebar and desktop icon files."""
	result = []
	app_path = frappe.get_app_path("velocity_ctp")
	for folder, doctype in FOLDERS.items():
		directory = os.path.join(app_path, folder)
		if not os.path.isdir(directory):
			continue
		for filename in sorted(os.listdir(directory)):
			if filename.endswith(".json"):
				result.append((doctype, os.path.join(directory, filename)))
	return result


def _same(expected, actual) -> bool:
	if isinstance(expected, list):
		actual = actual or []
		return len(expected) == len(actual) and all(
			_same(e, a) for e, a in zip(expected, actual, strict=False)
		)
	if isinstance(expected, dict):
		return all(_same(v, actual.get(k)) for k, v in expected.items() if k not in IGNORED)
	if expected in (None, "", 0) and actual in (None, "", 0):
		return True
	if isinstance(expected, int | float) and not isinstance(expected, bool):
		try:
			return float(expected) == float(actual)
		except (TypeError, ValueError):
			return False
	return expected == actual


def differences(doctype: str, data: dict) -> list[str]:
	"""Fields (and child tables) of the record that differ from the file; ["missing"] if there is none."""
	if not frappe.db.exists(doctype, data["name"]):
		return ["missing"]
	doc = frappe.get_doc(doctype, data["name"]).as_dict()
	return [k for k, v in data.items() if k not in IGNORED and not _same(v, doc.get(k))]


def ensure_navigation(commit: bool = True) -> dict[str, str]:
	"""Import the Velocity sidebar and desktop icon from their files where missing or outdated.
	Returns {"Doctype name": "ok" | "imported (...)" | "failed: ..."}."""
	result: dict[str, str] = {}
	changed = False
	for doctype, path in files():
		key = f"{doctype} {os.path.basename(path)}"
		try:
			with open(path) as f:
				data = json.load(f)
			key = f"{doctype} {data['name']}"
			diff = differences(doctype, data)
			if not diff:
				result[key] = "ok"
				continue
			hidden = (
				frappe.db.get_value(doctype, data["name"], "hidden") if doctype == "Desktop Icon" else None
			)
			import_file_by_path(path, force=True, ignore_version=True, reset_permissions=True)
			if hidden:  # keep an icon a System Manager hid
				frappe.db.set_value(doctype, data["name"], "hidden", hidden, update_modified=False)
			still = differences(doctype, data)
			if still:
				raise frappe.ValidationError(f"still different after import: {', '.join(still)}")
			result[key] = f"imported ({', '.join(diff)})"
			changed = True
		except Exception as e:
			result[key] = f"failed: {e}"
			frappe.log_error(title=TITLE, message=f"{key} from {path}\n\n{frappe.get_traceback()}")
	if changed:
		frappe.clear_cache()
	if commit:
		frappe.db.commit()
	for key, status in result.items():
		if status.startswith("failed"):
			print(f"Velocity: could not sync {key}: {status[8:]} (see Error Log '{TITLE}')")
		elif status != "ok":
			print(f"Velocity: {key} {status}")
	return result


def after_migrate() -> None:
	ensure_navigation()
