"""The Velocity desk navigation (grouped sidebar, desktop icon, apps-screen entry) on Frappe v16.

Frappe changed the sidebar DocType during v16:

- Frappe 16.36: "Workspace Sidebar" with child "Workspace Sidebar Item". Frappe imports
  `velocity_ctp/workspace_sidebar/velocity.json` itself on install and migrate.
- Frappe 16.66: "Sidebar" with child "Sidebar Item" (rows also carry `item_type` / `link_doctype`).
  "Workspace Sidebar" is kept only as an archive. Frappe imports a module's sidebar from
  `velocity_ctp/velocity_ctp/sidebar/velocity/velocity.json`, and migrate deletes a standard Sidebar
  that has no file there.

One source: `velocity_ctp/workspace_sidebar/velocity.json` holds the items and sections (edit the sidebar
on a 16.36 developer site; Frappe writes this file). The 16.66 file is generated from it:

    bench --site <site> execute velocity_ctp.setup.navigation.export_sidebar_file

The test checks the two files hold the same items.

ensure_navigation() runs after install and after every migrate. It finds which DocType the running
Frappe has, builds the record from the source with only the fields that DocType (and its child) has,
and imports it when the record is missing or differs. The record keeps the name "Velocity", so a site
that already has it (such as a live 16.66 site fixed by hand) is updated in place, never duplicated.
Each import runs in a savepoint: if it fails, the existing sidebar stays as it was, the failure is
printed and written to the Error Log ("Velocity navigation sync failed"), and migrate carries on.

Health check:  bench --site <site> execute velocity_ctp.setup.navigation.check_navigation
"""

from __future__ import annotations

import copy
import json
import os

import frappe
from frappe.model import child_table_fields, default_fields
from frappe.modules.import_file import import_doc

APP = "velocity_ctp"
MODULE = "Velocity CTP"
SIDEBAR = "Velocity"
TITLE = "Velocity navigation sync failed"

WORKSPACE_SIDEBAR = "Workspace Sidebar"  # Frappe 16.36
NEW_SIDEBAR = "Sidebar"  # Frappe 16.66
CHILD = {WORKSPACE_SIDEBAR: "Workspace Sidebar Item", NEW_SIDEBAR: "Sidebar Item"}

# not compared: bookkeeping, and what a System Manager may change on the site (hiding an icon)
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

# The row columns both formats share (Frappe's own 16.66 converter copies the same ones).
ROW_FIELDS = (
	"type",
	"label",
	"link_type",
	"link_to",
	"icon",
	"child",
	"indent",
	"collapsible",
	"keep_closed",
	"url",
	"show_arrow",
	"filters",
	"route_options",
	"navigate_to_tab",
	"open_in_new_tab",
)
DESK_LINK_TYPES = ("DocType", "Page", "Report", "Workspace", "Dashboard", "URL")


# ------------------------------------------------------------------ files and the running version


def app_path(*parts: str) -> str:
	return os.path.join(frappe.get_app_path(APP), *parts)


SOURCE_FILE = ("workspace_sidebar", "velocity.json")
MODULE_FILE = ("velocity_ctp", "sidebar", "velocity", "velocity.json")  # 16.66
ICON_FILE = ("desktop_icon", "velocity.json")


def read_json(parts: tuple[str, ...]) -> dict:
	with open(app_path(*parts)) as f:
		data = json.load(f)
	return data[0] if isinstance(data, list) else data


def version(app: str) -> str:
	try:
		return frappe.get_attr(f"{app}.__version__")
	except Exception:
		return "not installed"


def doctype_ready(doctype: str, fields: tuple[str, ...] = ()) -> bool:
	"""The DocType exists on this site, has a table, and has these fields."""
	try:
		if not frappe.db.exists("DocType", doctype) or not frappe.db.table_exists(doctype):
			return False
		meta = frappe.get_meta(doctype)
		return all(meta.has_field(f) for f in fields)
	except Exception:
		return False


def sidebar_model() -> str | None:
	""" "Sidebar" (16.66), "Workspace Sidebar" (16.36), or None when neither has the fields we write."""
	for model in (NEW_SIDEBAR, WORKSPACE_SIDEBAR):
		if doctype_ready(model, ("title", "items")) and doctype_ready(
			CHILD[model], ("label", "link_to", "type")
		):
			return model
	return None


def desktop_page() -> str:
	""" "Desktop Icons" (the icon grid) or "Apps" (the 16.66 apps screen, which keeps no icon rows)."""
	try:
		from frappe.desk.doctype.desktop_settings.desktop_settings import is_desktop_icons_page
	except ImportError:
		return "Desktop Icons"  # 16.36 has only the grid
	try:
		return "Desktop Icons" if is_desktop_icons_page() else "Apps"
	except Exception:
		return "Desktop Icons"


# ------------------------------------------------------------------ one source, two formats


def source() -> dict:
	"""The sidebar from the source file, whichever of the two formats it is written in."""
	data = read_json(SOURCE_FILE)
	return {
		"name": data.get("title") or data["name"],
		"title": data.get("title") or data["name"],
		"module": data.get("module") or MODULE,
		"app": data.get("app") or APP,
		"header_icon": data.get("header_icon"),
		"modified": data.get("modified"),
		"rows": [
			{f: row.get(f) for f in ROW_FIELDS if row.get(f) is not None} for row in data.get("items") or []
		],
	}


def item_type_columns(row: dict) -> dict:
	"""`item_type` / `link_doctype` of a 16.66 Sidebar Item, as Frappe's converter sets them."""
	kind, link_type = row.get("type"), row.get("link_type")
	if kind == "Section Break":
		return {"item_type": "Section", "link_doctype": link_type}
	if kind == "Spacer":
		return {"item_type": "Spacer", "link_doctype": link_type}
	if link_type == "URL":
		return {"item_type": "URL"}
	if link_type in DESK_LINK_TYPES:
		return {"item_type": link_type, "link_doctype": link_type}
	return {}


def build(model: str, data: dict | None = None) -> dict:
	"""The sidebar record for `model` from the source."""
	data = data or source()
	child = CHILD[model]
	items = []
	for idx, row in enumerate(data["rows"], start=1):
		item = {"doctype": child, "parentfield": "items", "parenttype": model, "idx": idx, **row}
		if model == NEW_SIDEBAR:
			item.update({k: v for k, v in item_type_columns(row).items() if v is not None})
		items.append(item)
	return {
		"doctype": model,
		"name": data["name"],
		"title": data["title"],
		"module": data["module"],
		"app": data["app"],
		"header_icon": data["header_icon"],
		"standard": 1,
		"modified": data.get("modified"),
		"items": items,
	}


def export_sidebar_file() -> str:
	"""Write the 16.66 module file from the source (run after changing the sidebar)."""
	doc = build(NEW_SIDEBAR)
	doc.update({"creation": doc["modified"], "modified_by": "Administrator", "owner": "Administrator"})
	path = app_path(*MODULE_FILE)
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w") as f:
		f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
	print(f"Velocity: wrote {os.path.join(*MODULE_FILE)}")
	return path


# ------------------------------------------------------------------ comparing and importing


def fit(doctype: str, data: dict) -> tuple[dict, list[str]]:
	"""`data` with only the fields this version's DocType (and child DocTypes) has; and what was dropped."""
	meta = frappe.get_meta(doctype)
	keep = set(default_fields) | set(child_table_fields) | {"doctype"}
	fitted, dropped = {}, []
	for key, value in data.items():
		field = meta.get_field(key)
		if key in keep:
			fitted[key] = value
		elif field and field.fieldtype in ("Table", "Table MultiSelect") and isinstance(value, list):
			rows = []
			for row in value:
				row_fitted, row_dropped = fit(field.options, {**row, "doctype": field.options})
				rows.append(row_fitted)
				dropped += [f"{key}.{d}" for d in row_dropped]
			fitted[key] = rows
		elif field:
			fitted[key] = value
		else:
			dropped.append(key)
	return fitted, sorted(set(dropped))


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
	"""Fields (and child tables) of the record that differ from `data`; ["missing"] if there is none."""
	if not frappe.db.exists(doctype, data["name"]):
		return ["missing"]
	doc = frappe.get_doc(doctype, data["name"]).as_dict()
	return [k for k, v in data.items() if k not in IGNORED and not _same(v, doc.get(k))]


def apply(doctype: str, data: dict) -> str:
	"""Import `data` (fitted to this version) when the record is missing or differs. On failure the
	previous record is restored and the error raised."""
	fitted, dropped = fit(doctype, data)
	diff = differences(doctype, fitted)
	if not diff:
		return "ok"
	hidden = frappe.db.get_value(doctype, fitted["name"], "hidden") if doctype == "Desktop Icon" else None
	savepoint = "velocity_navigation"
	frappe.db.savepoint(savepoint)
	try:
		import_doc(copy.deepcopy(fitted), ignore_version=True, reset_permissions=True)
		if hidden:  # keep an icon a System Manager hid
			frappe.db.set_value(doctype, fitted["name"], "hidden", hidden, update_modified=False)
		still = differences(doctype, fitted)
		if still:
			raise frappe.ValidationError(f"still different after import: {', '.join(still)}")
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise
	note = f"imported ({', '.join(diff)})"
	return note + (f"; not on this version: {', '.join(dropped)}" if dropped else "")


# ------------------------------------------------------------------ sync


def ensure_navigation(commit: bool = True) -> dict[str, str]:
	"""Bring the Velocity sidebar and desktop icon in step with the source on this Frappe version.
	Returns {"what": "ok" | "imported (...)" | "skipped: ..." | "failed: ..."}."""
	result: dict[str, str] = {}

	def attempt(key: str, fn) -> None:
		try:
			result[key] = fn()
		except Exception as e:
			result[key] = f"failed: {e}"
			frappe.log_error(title=TITLE, message=f"{key}\n\n{frappe.get_traceback()}")

	model = sidebar_model()
	if model:
		attempt(f"{model} {SIDEBAR}", lambda: apply(model, build(model)))
	else:
		result["Sidebar"] = "failed: neither Sidebar nor Workspace Sidebar has the expected fields"
		frappe.log_error(title=TITLE, message=result["Sidebar"])

	if doctype_ready("Desktop Icon", ("label", "link_type", "link_to")):
		data = read_json(ICON_FILE)
		options = (frappe.get_meta("Desktop Icon").get_field("link_type").options or "").split("\n")
		if desktop_page() == "Apps":
			result["Desktop Icon Velocity"] = "skipped: this site uses the Apps desktop (no icon rows)"
		elif data.get("link_type") not in options:
			result["Desktop Icon Velocity"] = (
				f"skipped: link type {data.get('link_type')} not on this version"
			)
		else:
			attempt("Desktop Icon Velocity", lambda: apply("Desktop Icon", data))

	if any(v.startswith("imported") for v in result.values()):
		frappe.clear_cache()
	if commit:
		frappe.db.commit()
	for key, status in result.items():
		if status.startswith("failed"):
			print(f"Velocity: could not sync {key}: {status[8:]} (see Error Log '{TITLE}')")
		elif status.startswith("imported"):
			print(f"Velocity: {key} {status}")
	return result


def after_migrate() -> None:
	ensure_navigation()


# ------------------------------------------------------------------ health check


def boot_shells() -> tuple[dict | None, str]:
	"""{sidebar name: app} of the Velocity module's sidebars as the desk boot builds them, and how it was read."""
	try:
		from frappe.boot import get_module_sidebars  # 16.66
	except ImportError:
		get_module_sidebars = None
	try:
		if get_module_sidebars:
			shells = get_module_sidebars()
			return {
				name: entry.get("app")
				for name, entry in shells.items()
				if isinstance(entry, dict) and entry.get("module") == MODULE
			}, "module_sidebars"
		from frappe.boot import get_sidebar_items  # 16.36

		items = get_sidebar_items(None)
		return {
			v["label"]: v.get("app") for v in items.values() if v.get("module") == MODULE
		}, "workspace_sidebar_item"
	except Exception as e:
		return None, f"desk boot could not be read on this version: {e}"


def check_navigation() -> dict:
	"""Print the Frappe version and whether the Velocity sidebar, desktop icon and app entry are right."""
	lines: list[tuple[str, str]] = []  # OK | WARN | FAIL | INFO
	model = sidebar_model()
	lines.append(("INFO", f"Frappe {version('frappe')}, ERPNext {version('erpnext')}"))
	lines.append(("INFO", f"Sidebar DocType: {model or 'none'}; desktop: {desktop_page()}"))

	if model:
		fitted, _dropped = fit(model, build(model))
		diff = differences(model, fitted)
		lines.append(
			("OK", f'{model} "{SIDEBAR}" matches the source ({len(fitted["items"])} rows)')
			if not diff
			else ("FAIL", f'{model} "{SIDEBAR}" differs from the source: {", ".join(diff)}')
		)
		others = frappe.get_all(model, filters={"module": MODULE, "name": ("!=", SIDEBAR)}, pluck="name")
		if others:
			lines.append(("WARN", f"Other {model} records on module {MODULE}: {', '.join(others)}"))
	else:
		lines.append(("FAIL", "Neither Sidebar nor Workspace Sidebar has the expected fields"))

	if os.path.exists(app_path(*MODULE_FILE)):
		shipped = read_json(MODULE_FILE)
		built = build(NEW_SIDEBAR)
		same = [r for r in shipped.get("items", [])] and _same(built["items"], shipped.get("items"))
		lines.append(
			("OK", "16.66 module file holds the same items as the source")
			if same
			else (
				"FAIL",
				"16.66 module file is out of step: run velocity_ctp.setup.navigation.export_sidebar_file",
			)
		)
	else:
		lines.append(
			("FAIL", "16.66 module file is missing: run velocity_ctp.setup.navigation.export_sidebar_file")
		)

	shells, how = boot_shells()
	if shells is None:
		lines.append(("WARN", how))
	elif shells.get(SIDEBAR) == APP:
		auto = model == NEW_SIDEBAR and MODULE in shells
		lines.append(
			("WARN", f'Desk ({how}): the computed "{MODULE}" sidebar is shown next to "{SIDEBAR}"')
			if auto
			else ("OK", f'Desk ({how}): module "{MODULE}" shows the grouped "{SIDEBAR}" sidebar')
		)
	else:
		lines.append(("FAIL", f'Desk ({how}): no grouped "{SIDEBAR}" sidebar; module sidebars: {shells}'))

	if not doctype_ready("Desktop Icon", ("label", "link_type", "link_to")):
		lines.append(("INFO", "Desktop Icon: not on this version"))
	elif desktop_page() == "Apps":
		lines.append(("INFO", "Desktop Icon: not used on the Apps desktop (the app entry below is)"))
	else:
		fitted, _dropped = fit("Desktop Icon", read_json(ICON_FILE))
		diff = differences("Desktop Icon", fitted)
		lines.append(
			("OK", 'Desktop Icon "Velocity" matches its file')
			if not diff
			else ("FAIL", f'Desktop Icon "Velocity" differs from its file: {", ".join(diff)}')
		)

	entry = next(
		(e for e in frappe.get_hooks("add_to_apps_screen", app_name=APP) if e.get("name") == APP), None
	)
	if not entry:
		lines.append(("FAIL", "App entry: add_to_apps_screen is missing"))
	else:
		logo, route = entry.get("logo") or "", entry.get("route") or ""
		prefix = f"/assets/{APP}/"
		problems = []
		if not (logo.startswith(prefix) and os.path.exists(app_path("public", logo[len(prefix) :]))):
			problems.append(f"logo {logo} not found")
		if not frappe.db.exists("Page", route.rstrip("/").split("/")[-1]):
			problems.append(f"route {route} is not a page")
		lines.append(
			("OK", f'App entry "{entry.get("title")}": logo {logo}, route {route}')
			if not problems
			else ("FAIL", f"App entry: {'; '.join(problems)}")
		)

	for level, text in lines:
		print(f"[{level}] {text}")
	ok = not any(level == "FAIL" for level, _t in lines)
	print("Velocity navigation:", "OK" if ok else "PROBLEMS FOUND")
	return {"ok": ok, "lines": [f"[{level}] {text}" for level, text in lines]}
