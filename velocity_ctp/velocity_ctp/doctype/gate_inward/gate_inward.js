// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

// Purchase type: select the Purchase Order; the supplier and the items still pending at the gate come from it.
// After submit, Create > Purchase Receipt makes the GRN for what came in (velocity_ctp.shipping.gate_purchase).

const VT_GATE_PURCHASE = "velocity_ctp.shipping.gate_purchase.";

frappe.ui.form.on("Gate Inward", {
	setup(frm) {
		frm.set_query("against_gate_outward", () => ({ filters: { docstatus: 1, open_returnable_qty: [">", 0] } }));
		frm.set_query("party_type", () => ({ filters: { name: ["in", ["Customer", "Supplier"]] } }));
		frm.set_query("purchase_order", () => {
			const filters = { docstatus: 1, status: ["not in", ["Closed", "On Hold", "Completed"]], per_received: ["<", 100] };
			if (frm.doc.company) filters.company = frm.doc.company;
			return { filters };
		});
	},

	refresh(frm) {
		const purchase = frm.doc.gate_pass_type === "Purchase";
		if (frm.doc.docstatus === 0) {
			if (purchase) {
				frm.add_custom_button(__("Get Items from Purchase Order"), () => get_po_items(frm));
			} else {
				frm.add_custom_button(__("Get Returnable Items"), () => get_returnables(frm));
			}
		}
		if (frm.doc.docstatus === 1 && purchase && flt(frm.doc.per_received) < 100) {
			frm.add_custom_button(
				__("Purchase Receipt"),
				() => frappe.model.open_mapped_doc({ method: VT_GATE_PURCHASE + "make_purchase_receipt", frm }),
				__("Create")
			);
			frm.page.set_inner_btn_group_as_primary(__("Create"));
		}
	},

	onload(frm) {
		if (!frm.is_new() || (frm.doc.items || []).some((r) => r.item_code || r.description)) return;
		if (frm.doc.purchase_order) get_po_items(frm);
		else if (frm.doc.against_gate_outward) get_returnables(frm);
	},

	gate_pass_type(frm) {
		if (frm.doc.gate_pass_type !== "Purchase" && frm.doc.purchase_order) frm.set_value("purchase_order", null);
		frm.refresh();
	},

	purchase_order(frm) {
		if (frm.doc.purchase_order) get_po_items(frm);
	},
});

function get_po_items(frm) {
	if (!frm.doc.purchase_order) {
		frappe.msgprint(__("Select the Purchase Order first."));
		return;
	}
	frappe
		.call(VT_GATE_PURCHASE + "get_purchase_order_items", {
			purchase_order: frm.doc.purchase_order,
			gate_inward: frm.is_new() ? null : frm.doc.name,
		})
		.then((r) => {
			const data = r.message || {};
			frm.set_value("party_type", "Supplier");
			frm.set_value("party", data.supplier);
			frm.set_value("reference_doctype", "Purchase Order");
			frm.set_value("reference_name", frm.doc.purchase_order);
			frm.clear_table("items");
			(data.items || []).forEach((row) => frm.add_child("items", row));
			frm.refresh_field("items");
			if (!(data.items || []).length) {
				frappe.show_alert({ message: __("Nothing is pending on {0}.", [frm.doc.purchase_order]), indicator: "orange" });
			}
		});
}

function get_returnables(frm) {
	if (!frm.doc.against_gate_outward) {
		frappe.msgprint(__("Select the Gate Outward the items went out on."));
		return;
	}
	frappe.call("velocity_ctp.shipping.gate.get_returnable_items", { gate_outward: frm.doc.against_gate_outward }).then((r) => {
		const rows = r.message || [];
		frm.clear_table("items");
		rows.forEach((row) => frm.add_child("items", row));
		frm.refresh_field("items");
		if (!rows.length) frappe.show_alert({ message: __("Nothing is still out on {0}.", [frm.doc.against_gate_outward]), indicator: "orange" });
	});
}
