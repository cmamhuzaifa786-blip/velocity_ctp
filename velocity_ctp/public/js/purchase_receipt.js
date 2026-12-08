// Velocity CTP additions to the standard Purchase Receipt form (loaded through doctype_js).
// - Gate Inward: only submitted Purchase gate entries of this supplier with something left to receive

frappe.ui.form.on("Purchase Receipt", {
	setup(frm) {
		frm.set_query("gate_inward", () => {
			const filters = { docstatus: 1, gate_pass_type: "Purchase", per_received: ["<", 100] };
			if (frm.doc.supplier) filters.party = frm.doc.supplier;
			return { filters };
		});
	},
});
