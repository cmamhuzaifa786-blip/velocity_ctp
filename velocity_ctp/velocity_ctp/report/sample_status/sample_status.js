// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

frappe.query_reports["Sample Status"] = {
	filters: [
		{ fieldname: "customer", label: __("Buyer"), fieldtype: "Link", options: "Customer" },
		{
			fieldname: "sample_type",
			label: __("Type"),
			fieldtype: "Select",
			options: "\nProto\nFit\nSize Set\nPhoto\nPP\nSalesman\nShipment",
		},
		{ fieldname: "style", label: __("Style"), fieldtype: "Link", options: "Style" },
		{ fieldname: "garment_order", label: __("Garment Order"), fieldtype: "Link", options: "Garment Order" },
		{ fieldname: "overdue_only", label: __("Overdue Only"), fieldtype: "Check" },
		{ fieldname: "include_closed", label: __("Include Approved / Rejected"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && data.overdue && ["required_date", "days", "status"].includes(column.fieldname)) {
			value = `<span class="text-danger" style="font-weight:600">${value}</span>`;
		}
		return value;
	},
};
