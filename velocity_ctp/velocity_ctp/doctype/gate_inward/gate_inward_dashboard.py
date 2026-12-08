from frappe import _


def get_data():
	return {
		"fieldname": "gate_inward",
		"transactions": [{"label": _("Receipt"), "items": ["Purchase Receipt"]}],
	}
