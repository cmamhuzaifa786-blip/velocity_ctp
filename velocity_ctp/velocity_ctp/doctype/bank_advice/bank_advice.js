// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

frappe.ui.form.on("Bank Advice", {
	setup(frm) {
		frm.set_query("bank_account", () => ({
			filters: { is_company_account: 1, company: frm.doc.company, disabled: 0 },
		}));
		frm.set_query("payment_entry", "items", () => ({
			filters: {
				company: frm.doc.company,
				payment_type: "Pay",
				party_type: "Supplier",
				docstatus: ["<", 2],
			},
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.doc.bank_account) {
			frm.add_custom_button(__("Get Payments"), () => get_payments(frm));
		}
		if (frm.doc.docstatus === 0 && frm.doc.workflow_state === "Pending Approval") {
			frm.set_intro(
				frm.doc.owner === "Administrator"
					? __("Waiting for Administrator, who created this advice.")
					: __("Waiting for a Velocity Accounts Approver. You cannot approve your own advice."),
				"orange"
			);
		}
	},

	bank_account(frm) {
		frm.clear_table("items");
		frm.refresh_field("items");
	},
});

function get_payments(frm) {
	frappe.call({
		method: "velocity_ctp.velocity_ctp.doctype.bank_advice.bank_advice.get_payments",
		args: { bank_account: frm.doc.bank_account, company: frm.doc.company, advice: frm.doc.name },
		callback(r) {
			const have = new Set((frm.doc.items || []).map((row) => row.payment_entry));
			const rows = (r.message || []).filter((row) => !have.has(row.payment_entry));
			if (!rows.length) {
				frappe.msgprint(__("No other payments from this bank account are waiting for an advice."));
				return;
			}
			rows.forEach((row) => frm.add_child("items", row));
			frm.refresh_field("items");
			frm.dirty();
			frappe.show_alert({ message: __("{0} payments added", [rows.length]), indicator: "green" });
		},
	});
}
