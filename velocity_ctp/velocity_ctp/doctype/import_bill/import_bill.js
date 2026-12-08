// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

const VT_IMPORT_DUTIES = ["Customs Duty", "Additional Customs Duty", "Sales Tax"];

frappe.ui.form.on("Import Bill", {
	setup(frm) {
		frm.set_query("bank_account", () => ({
			filters: { is_company_account: 1, company: frm.doc.company, disabled: 0 },
		}));
		frm.set_query("purchase_receipt", "purchase_receipts", () => ({
			filters: {
				supplier: frm.doc.supplier,
				company: frm.doc.company,
				docstatus: 1,
				is_return: 0,
			},
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.doc.supplier && frm.doc.company) {
			frm.add_custom_button(__("Get Purchase Receipts"), () => get_receipts(frm));
		}
		if (frm.doc.docstatus === 1) {
			if (frm.doc.landed_cost_voucher) {
				frm.add_custom_button(
					__("Landed Cost Voucher"),
					() =>
						frappe.set_route(
							"Form",
							"Landed Cost Voucher",
							frm.doc.landed_cost_voucher,
						),
					__("View"),
				);
			}
			if (frm.doc.journal_entry) {
				frm.add_custom_button(
					__("Journal Entry"),
					() => frappe.set_route("Form", "Journal Entry", frm.doc.journal_entry),
					__("View"),
				);
			}
			frm.add_custom_button(
				__("Stock Ledger"),
				() =>
					frappe.set_route("query-report", "Stock Ledger", {
						company: frm.doc.company,
						voucher_no: frm.doc.landed_cost_voucher,
					}),
				__("View"),
			);
		}
	},

	supplier(frm) {
		frm.clear_table("purchase_receipts");
		frm.refresh_field("purchase_receipts");
	},
});

frappe.ui.form.on("Import Bill Charge", {
	charge_type(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		// Bank charges: Journal Entry against the company bank account on the Import Bill.
		const bank = row.charge_type === "Bank Charges";
		const book_as =
			bank || VT_IMPORT_DUTIES.includes(row.charge_type)
				? "Journal Entry"
				: "Purchase Invoice";
		frappe.model.set_value(cdt, cdn, "book_as", book_as);
		if (bank) frappe.model.set_value(cdt, cdn, "party", null);
	},
	amount(frm) {
		set_totals(frm);
	},
	charges_remove(frm) {
		set_totals(frm);
	},
});

function set_totals(frm) {
	const total = (frm.doc.charges || []).reduce((sum, row) => sum + flt(row.amount), 0);
	frm.set_value("total_charges", total);
}

function get_receipts(frm) {
	frappe.call({
		method: "velocity_ctp.velocity_ctp.doctype.import_bill.import_bill.get_receipts",
		args: { supplier: frm.doc.supplier, company: frm.doc.company },
		callback(r) {
			const have = new Set(
				(frm.doc.purchase_receipts || []).map((row) => row.purchase_receipt),
			);
			const rows = (r.message || []).filter((row) => !have.has(row.purchase_receipt));
			if (!rows.length) {
				frappe.msgprint(
					__(
						"No other Purchase Receipts from this supplier are waiting for an Import Bill.",
					),
				);
				return;
			}
			rows.forEach((row) => frm.add_child("purchase_receipts", row));
			frm.refresh_field("purchase_receipts");
			frappe.show_alert({
				message: __("{0} Purchase Receipts added", [rows.length]),
				indicator: "green",
			});
		},
	});
}
