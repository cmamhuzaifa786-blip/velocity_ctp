// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

const VT_CSS = "/assets/velocity_ctp/css/velocity.css";
const HOLD_ROLES = ["System Manager", "Velocity Merchandiser"];

frappe.ui.form.on("Garment Order", {
	setup(frm) {
		frm.set_query("style", () => ({
			filters: frm.doc.customer ? { customer: frm.doc.customer } : {},
		}));
		frm.set_query("cost_sheet", () => ({
			filters: { status: "Approved", customer: frm.doc.customer || "", style: frm.doc.style || "" },
		}));
	},

	onload(frm) {
		frappe.require(VT_CSS);
		if (frm.is_new()) {
			if (!frm.doc.company) {
				frm.set_value("company", frappe.defaults.get_user_default("Company"));
			} else if (!frm.doc.currency) {
				frm.trigger("company");
			}
		}
	},

	refresh(frm) {
		cost_sheet_notice(frm);
		frappe.require("/assets/velocity_ctp/js/excess.js", () => {
			velocity.excess.refresh(frm);
			velocity.excess.render_budget(frm);
		});
		frm.toggle_display("items", !!frm.vt_show_rows);
		vt_matrix.load(frm);
		add_action_buttons(frm);
	},

	company(frm) {
		if (frm.doc.company && !frm.doc.currency) {
			frappe.db.get_value("Company", frm.doc.company, "default_currency").then((r) => {
				if (r.message && r.message.default_currency) {
					frm.set_value("currency", r.message.default_currency);
				}
			});
		}
	},

	customer(frm) {
		if (frm.doc.style && frm.vt_layout && frm.vt_layout.customer !== frm.doc.customer) {
			frm.set_value("style", null);
		}
	},

	style(frm) {
		frm.vt_layout = null;
		vt_matrix.load(frm).then(() => {
			const layout = frm.vt_layout;
			if (!layout) return;
			if (!frm.doc.customer && layout.customer) {
				frm.set_value("customer", layout.customer);
			}
			// Drop rows that do not belong to the newly selected style.
			const stale = (frm.doc.items || []).filter((row) => !vt_matrix.in_layout(layout, row));
			if (stale.length) {
				stale.forEach((row) => frappe.model.clear_doc(row.doctype, row.name));
				vt_matrix.after_change(frm);
				frappe.show_alert({
					message: __("{0} row(s) removed because they do not match the selected style.", [
						stale.length,
					]),
					indicator: "orange",
				});
			}
		});
	},

	cost_sheet(frm) {
		if (!frm.doc.cost_sheet) return;
		frappe.db.get_value("Cost Sheet", frm.doc.cost_sheet, ["excess_percent", "currency", "quoted_fob_fc"]).then((r) => {
			const cs = r.message || {};
			if (frm.doc.docstatus !== 0) {
				frm.save("Update");
				return;
			}
			frm.set_value("excess_percent", cs.excess_percent);
			frm.set_value("currency", cs.currency);
			(frm.doc.items || []).forEach((row) => {
				row.rate = flt(cs.quoted_fob_fc);
				vt_matrix.calc_row(frm, row);
			});
			frm.vt_default_rate = flt(cs.quoted_fob_fc);
			vt_matrix.after_change(frm);
			frappe.show_alert({
				message: __("Excess {0}%, currency {1} and rate {2} copied from {3}. The rates stay editable.", [
					cs.excess_percent,
					cs.currency,
					cs.quoted_fob_fc,
					frm.doc.cost_sheet,
				]),
				indicator: "green",
			});
		});
	},

	excess_percent(frm) {
		(frm.doc.items || []).forEach((row) => vt_matrix.calc_row(frm, row));
		vt_matrix.after_change(frm);
	},
});

frappe.ui.form.on("Garment Order Item", {
	order_qty: (frm, cdt, cdn) => on_row_change(frm, cdt, cdn),
	rate: (frm, cdt, cdn) => on_row_change(frm, cdt, cdn),
	colour: (frm) => vt_matrix.render(frm),
	size: (frm) => vt_matrix.render(frm),
	items_remove: (frm) => vt_matrix.after_change(frm),
});

function on_row_change(frm, cdt, cdn) {
	vt_matrix.calc_row(frm, locals[cdt][cdn]);
	vt_matrix.after_change(frm);
}

function add_action_buttons(frm) {
	if (frm.doc.docstatus !== 1) return;

	if (!frm.doc.sales_order && frm.doc.status !== "Cancelled") {
		frm.add_custom_button(__("Create Sales Order"), () => {
			frappe.call({
				method: "velocity_ctp.velocity_ctp.doctype.garment_order.garment_order.make_sales_order",
				args: { garment_order: frm.doc.name },
				freeze: true,
				freeze_message: __("Creating Sales Order..."),
				callback: (r) => {
					if (r.message) {
						frappe.show_alert({
							message: __("Sales Order {0} created", [r.message]),
							indicator: "green",
						});
						frappe.set_route("Form", "Sales Order", r.message);
					}
				},
			});
		}).addClass("btn-primary");
	}

	frm.add_custom_button(__("Order Trace"), () => {
		frappe.route_options = { garment_order: frm.doc.name };
		frappe.set_route("order-trace");
	}, __("View"));

	const can_hold = HOLD_ROLES.some((role) => frappe.user.has_role(role));
	if (!can_hold) return;

	if (!["Completed", "Cancelled"].includes(frm.doc.status)) {
		frm.add_custom_button(__("Update Ship Date"), () => update_ship_date(frm), __("Status"));
	}

	const set_hold = (hold) =>
		frappe.call({
			method: "velocity_ctp.velocity_ctp.doctype.garment_order.garment_order.set_hold",
			args: { garment_order: frm.doc.name, hold: hold ? 1 : 0 },
			freeze: true,
			callback: () => frm.reload_doc(),
		});

	if (frm.doc.status === "On Hold") {
		frm.add_custom_button(__("Resume"), () => set_hold(false), __("Status"));
	} else if (!["Completed", "Cancelled"].includes(frm.doc.status)) {
		frm.add_custom_button(
			__("Hold"),
			() => {
				frappe.confirm(__("Put this Garment Order on hold?"), () => set_hold(true));
			},
			__("Status")
		);
	}
}

function update_ship_date(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Update Ship Date"),
		fields: [
			{
				fieldname: "current",
				fieldtype: "Date",
				label: __("Current Ship Date"),
				default: frm.doc.ship_date,
				read_only: 1,
			},
			{ fieldname: "ship_date", fieldtype: "Date", label: __("New Ship Date"), reqd: 1 },
			{
				fieldname: "reason",
				fieldtype: "Small Text",
				label: __("Reason"),
				description: __("Optional. Added to the timeline with the change."),
			},
		],
		primary_action_label: __("Update"),
		primary_action(values) {
			frappe.call({
				method: "velocity_ctp.velocity_ctp.doctype.garment_order.garment_order.update_ship_date",
				args: { garment_order: frm.doc.name, ship_date: values.ship_date, reason: values.reason },
				freeze: true,
				callback: (r) => {
					if (r.exc) return;
					dialog.hide();
					frappe.show_alert({ message: __("Ship date updated"), indicator: "green" });
					frm.reload_doc();
				},
			});
		},
	});
	dialog.show();
}

/**
 * Colour x size quantity matrix; with inseams the rows are colour + inseam and the columns sizes.
 *
 * The child table "items" stays the source of truth. The matrix reads from it and writes
 * back to it: a quantity above zero creates or updates the row, zero or blank removes it.
 */
const vt_matrix = {
	key: (colour, size, inseam) =>
		[colour, size, inseam].map((v) => (v || "").toLowerCase()).join("\u0000"),

	/** Matrix rows: one per colour, or one per colour and inseam. */
	lines(layout) {
		const inseams = layout.inseams && layout.inseams.length ? layout.inseams : [""];
		return layout.colours.flatMap((colour) => inseams.map((inseam) => ({ colour, inseam })));
	},

	in_layout(layout, row) {
		const colours = layout.colours.map((c) => c.toLowerCase());
		const sizes = layout.sizes.map((s) => s.toLowerCase());
		const inseams = (layout.inseams || []).map((s) => s.toLowerCase());
		return (
			colours.includes((row.colour || "").toLowerCase()) &&
			sizes.includes((row.size || "").toLowerCase()) &&
			(inseams.length ? inseams.includes((row.inseam || "").toLowerCase()) : !row.inseam)
		);
	},

	load(frm) {
		const wrapper = frm.get_field("quantity_matrix").$wrapper;
		if (!frm.doc.style) {
			frm.vt_layout = null;
			wrapper.html(
				`<div class="vt-matrix"><div class="vt-matrix__empty">${__(
					"Select a style to enter quantities by colour and size."
				)}</div></div>`
			);
			return Promise.resolve();
		}
		if (frm.vt_layout && frm.vt_layout.style === frm.doc.style) {
			this.render(frm);
			return Promise.resolve();
		}
		return frappe
			.call({
				method: "velocity_ctp.velocity_ctp.doctype.style.style.get_matrix_layout",
				args: { style: frm.doc.style },
			})
			.then((r) => {
				frm.vt_layout = Object.assign({ style: frm.doc.style }, r.message || {});
				this.render(frm);
			});
	},

	row_map(frm) {
		const map = {};
		(frm.doc.items || []).forEach((row) => (map[this.key(row.colour, row.size, row.inseam)] = row));
		return map;
	},

	colour_rate(frm, colour) {
		const rates = (frm.doc.items || [])
			.filter((r) => (r.colour || "").toLowerCase() === colour.toLowerCase())
			.map((r) => flt(r.rate));
		if (!rates.length) return { value: "", mixed: false };
		const same = rates.every((r) => r === rates[0]);
		return { value: same && rates[0] ? rates[0] : "", mixed: !same };
	},

	render(frm) {
		const layout = frm.vt_layout;
		const wrapper = frm.get_field("quantity_matrix").$wrapper;
		if (!layout) return;

		const cutting = this.mode(frm) === "cutting";
		const field = cutting ? "cutting_qty" : "order_qty";
		const editable = frm.doc.docstatus === 0 && !cutting;
		const rows = this.row_map(frm);
		const esc = frappe.utils.escape_html;
		const unmatched = (frm.doc.items || []).filter((r) => !this.in_layout(layout, r)).length;

		if (!layout.colours.length || !layout.sizes.length) {
			wrapper.html(
				`<div class="vt-matrix"><div class="vt-matrix__empty">${__(
					"The selected style has no colours or its size set has no sizes."
				)}</div></div>`
			);
			return;
		}

		const has_inseam = !!(layout.inseams && layout.inseams.length);
		const head = layout.sizes.map((s) => `<th>${esc(s)}</th>`).join("");
		const body = this.lines(layout)
			.map(({ colour, inseam }, line) => {
				const label = inseam ? `${colour} · ${inseam}` : colour;
				const cells = layout.sizes
					.map((size) => {
						const row = rows[this.key(colour, size, inseam)];
						const qty = row ? cint(row[field]) : "";
						if (!editable) {
							return `<td><span class="vt-matrix__value">${qty || "–"}</span></td>`;
						}
						return `<td><input type="number" min="0" step="1" inputmode="numeric"
							class="vt-qty ${qty ? "vt-has-value" : ""}"
							data-colour="${esc(colour)}" data-size="${esc(size)}" data-inseam="${esc(inseam)}"
							data-line="${line}" value="${qty}" aria-label="${esc(label)} ${esc(size)}"></td>`;
					})
					.join("");
				const rate = this.colour_rate(frm, colour);
				const rate_cell = cutting
					? ""
					: editable
					? `<input type="number" min="0" step="any" class="vt-rate" data-colour="${esc(colour)}"
						value="${rate.value}" placeholder="${rate.mixed ? __("Mixed") : "0.00"}"
						aria-label="${__("Rate")} ${esc(colour)}">`
					: `<span class="vt-matrix__value">${
							rate.mixed ? __("Mixed") : format_currency(rate.value || 0, frm.doc.currency)
					  }</span>`;
				return `<tr data-line="${line}">
					<th scope="row" class="vt-matrix__colour" title="${esc(label)}">${esc(colour)}${
						inseam ? ` <span class="text-muted">· ${esc(inseam)}</span>` : ""
					}</th>
					${cells}
					<td class="vt-matrix__total" data-row-total></td>
					${cutting ? "" : `<td class="vt-matrix__rate">${rate_cell}</td>`}
				</tr>`;
			})
			.join("");
		const foot = layout.sizes.map((s) => `<td data-col-total="${esc(s)}"></td>`).join("");
		const toggle_label = frm.vt_show_rows ? __("Hide detail rows") : __("Show detail rows");

		wrapper.html(`
			<div class="vt-matrix">
				<div class="vt-matrix__bar">
					<div class="vt-seg" role="group" aria-label="${__("Quantity shown")}">
						<button type="button" class="vt-seg__btn ${cutting ? "" : "is-active"}"
							data-matrix-mode="order" aria-pressed="${!cutting}">${__("Order Qty")}</button>
						<button type="button" class="vt-seg__btn ${cutting ? "is-active" : ""}"
							data-matrix-mode="cutting" aria-pressed="${cutting}">${__("Cutting Qty")}</button>
					</div>
					<div class="vt-matrix__summary" data-summary></div>
					<button type="button" class="btn btn-xs btn-default" data-toggle-rows>${toggle_label}</button>
				</div>
				${
					cutting
						? `<div class="vt-matrix__note">${__(
								"Cutting quantity = order quantity + {0}% excess per size. Switch to Order Qty to edit.",
								[flt(frm.doc.excess_percent)]
						  )}</div>`
						: ""
				}
				${
					unmatched
						? `<div class="vt-matrix__bar text-warning">${__(
								"{0} detail row(s) do not match this style's colours and sizes. Open the detail rows to review them.",
								[unmatched]
						  )}</div>`
						: ""
				}
				<div class="vt-matrix__scroll">
					<table>
						<thead><tr>
							<th class="vt-matrix__colour">${has_inseam ? __("Colour · Inseam / Size") : __("Colour / Size")}</th>
							${head}
							<th class="vt-matrix__total">${__("Total")}</th>
							${cutting ? "" : `<th>${__("Rate")}</th>`}
						</tr></thead>
						<tbody>${body}</tbody>
						<tfoot><tr>
							<td class="vt-matrix__colour">${__("Total")}</td>
							${foot}
							<td class="vt-matrix__total" data-grand-total></td>
							${cutting ? "" : "<td></td>"}
						</tr></tfoot>
					</table>
				</div>
			</div>`);

		this.update_totals(frm);
		this.bind(frm, wrapper);
	},

	mode(frm) {
		return frm.vt_matrix_mode === "cutting" ? "cutting" : "order";
	},

	bind(frm, wrapper) {
		wrapper.find("[data-matrix-mode]").on("click", (e) => {
			const mode = e.currentTarget.dataset.matrixMode;
			if (mode === this.mode(frm)) return;
			frm.vt_matrix_mode = mode;
			this.render(frm);
		});

		wrapper.find("[data-toggle-rows]").on("click", () => {
			frm.vt_show_rows = !frm.vt_show_rows;
			frm.toggle_display("items", frm.vt_show_rows);
			this.render(frm);
		});

		wrapper.find("input.vt-qty").on("input", () => this.update_totals(frm, wrapper));
		wrapper.find("input.vt-qty").on("change", (e) => {
			const input = e.currentTarget;
			const qty = Math.max(0, cint(input.value));
			input.value = qty || "";
			input.classList.toggle("vt-has-value", qty > 0);
			this.set_qty(frm, input.dataset.colour, input.dataset.size, input.dataset.inseam, qty);
		});
		wrapper.find("input.vt-qty").on("keydown", (e) => {
			// Enter moves down to the same size in the next colour, like a spreadsheet.
			if (e.key !== "Enter") return;
			e.preventDefault();
			const inputs = wrapper.find("input.vt-qty").toArray();
			const sizes = frm.vt_layout.sizes.length;
			const next = inputs[inputs.indexOf(e.currentTarget) + (e.shiftKey ? -sizes : sizes)];
			$(e.currentTarget).trigger("change");
			if (next) next.focus();
		});
		wrapper.find("input.vt-rate").on("change", (e) => {
			const input = e.currentTarget;
			if (input.value === "") return;
			this.set_rate(frm, input.dataset.colour, flt(input.value));
		});
	},

	set_qty(frm, colour, size, inseam, qty) {
		const row = this.row_map(frm)[this.key(colour, size, inseam)];
		if (qty > 0) {
			const target =
				row ||
				frm.add_child("items", {
					colour,
					size,
					inseam: inseam || null,
					rate: this.colour_rate(frm, colour).value || frm.vt_default_rate || 0,
				});
			target.order_qty = qty;
			this.calc_row(frm, target);
		} else if (row) {
			frappe.model.clear_doc(row.doctype, row.name);
		} else {
			return;
		}
		this.after_change(frm, { keep_matrix: true });
	},

	set_rate(frm, colour, rate) {
		(frm.doc.items || [])
			.filter((r) => (r.colour || "").toLowerCase() === colour.toLowerCase())
			.forEach((r) => {
				r.rate = rate;
				this.calc_row(frm, r);
			});
		this.after_change(frm, { keep_matrix: true });
	},

	calc_row(frm, row) {
		const qty = cint(row.order_qty);
		row.excess_qty = Math.floor((qty * flt(frm.doc.excess_percent)) / 100 + 0.5);
		row.cutting_qty = qty + row.excess_qty;
		row.amount = flt(qty * flt(row.rate), precision("amount", row));
	},

	after_change(frm, opts = {}) {
		const items = frm.doc.items || [];
		const sum = (field) => items.reduce((total, r) => total + flt(r[field]), 0);
		frm.doc.total_order_qty = sum("order_qty");
		frm.doc.total_excess_qty = sum("excess_qty");
		frm.doc.total_cutting_qty = sum("cutting_qty");
		frm.doc.total_amount = sum("amount");
		frm.refresh_fields([
			"items",
			"total_order_qty",
			"total_excess_qty",
			"total_cutting_qty",
			"total_amount",
		]);
		frm.dirty();
		if (opts.keep_matrix) {
			this.update_totals(frm);
		} else {
			this.render(frm);
		}
	},

	/** Recalculate row, column and grand totals from the inputs (or the model when read only). */
	update_totals(frm, wrapper) {
		wrapper = wrapper || frm.get_field("quantity_matrix").$wrapper;
		const layout = frm.vt_layout;
		if (!layout) return;
		const rows = this.row_map(frm);
		const field = this.mode(frm) === "cutting" ? "cutting_qty" : "order_qty";
		const qty_of = (line, colour, size, inseam) => {
			const input = wrapper.find(`input.vt-qty[data-line="${line}"][data-size="${CSS.escape(size)}"]`);
			if (input.length) return Math.max(0, cint(input.val()));
			const row = rows[this.key(colour, size, inseam)];
			return row ? cint(row[field]) : 0;
		};

		const col_totals = {};
		let grand = 0;
		this.lines(layout).forEach(({ colour, inseam }, line) => {
			let row_total = 0;
			layout.sizes.forEach((size) => {
				const qty = qty_of(line, colour, size, inseam);
				row_total += qty;
				col_totals[size] = (col_totals[size] || 0) + qty;
			});
			grand += row_total;
			wrapper.find(`tr[data-line="${line}"] [data-row-total]`).text(format_number(row_total, null, 0));
		});
		layout.sizes.forEach((size) =>
			wrapper
				.find(`[data-col-total="${CSS.escape(size)}"]`)
				.text(format_number(col_totals[size] || 0, null, 0))
		);
		wrapper.find("[data-grand-total]").text(format_number(grand, null, 0));

		const excess = flt(frm.doc.excess_percent);
		const items = frm.doc.items || [];
		const cutting = items.reduce((t, r) => t + cint(r.cutting_qty), 0);
		// In Order Qty mode the grid total is live (includes a value still being typed).
		const order = field === "order_qty" ? grand : items.reduce((t, r) => t + cint(r.order_qty), 0);
		wrapper.find("[data-summary]").html(
			__("Order {0} pcs · Excess {1}% · Cutting {2} pcs · Amount {3}", [
				`<b>${format_number(order, null, 0)}</b>`,
				`<b>${excess}</b>`,
				`<b>${format_number(cutting, null, 0)}</b>`,
				`<b>${format_currency(frm.doc.total_amount || 0, frm.doc.currency)}</b>`,
			])
		);
	},
};

/** If the linked Cost Sheet was superseded by a newer approved revision, offer to switch. */
function cost_sheet_notice(frm) {
	if (!frm.doc.cost_sheet || frm.doc.cost_sheet_status !== "Superseded") return;
	frappe
		.call("velocity_ctp.velocity_ctp.doctype.cost_sheet.cost_sheet.current_revision", { cost_sheet: frm.doc.cost_sheet })
		.then((r) => {
			const current = r.message;
			const esc = frappe.utils.escape_html;
			frm.dashboard.set_headline_alert(
				current
					? `${__("Cost Sheet {0} has been superseded by {1}.", [esc(frm.doc.cost_sheet), esc(current)])}
						<button class="btn btn-xs btn-default vt-switch-cs" style="margin-left:8px">${__("Switch to {0}", [esc(current)])}</button>`
					: __("Cost Sheet {0} has been superseded.", [esc(frm.doc.cost_sheet)]),
				"orange"
			);
			frm.dashboard.wrapper.find(".vt-switch-cs").on("click", () => frm.set_value("cost_sheet", current));
		});
}

// Cut Colours: order colours come from the quantity matrix, cut colours from the Style.
frappe.ui.form.on("Garment Order", {
	refresh: (frm) => vt_colour_map_options(frm),
	style: (frm) => vt_colour_map_options(frm),
});

frappe.ui.form.on("Garment Order Colour Map", {
	colour_map_add: (frm) => vt_colour_map_options(frm),
});

function vt_colour_map_options(frm) {
	const grid = frm.fields_dict.colour_map && frm.fields_dict.colour_map.grid;
	if (!grid) return;
	const ordered = [...new Set((frm.doc.items || []).map((r) => r.colour).filter(Boolean))];
	grid.update_docfield_property("order_colour", "options", ordered);
	if (!frm.doc.style) return;
	frappe.db
		.get_doc("Style", frm.doc.style)
		.then((style) => grid.update_docfield_property("cut_colour", "options", (style.colours || []).map((r) => r.colour)))
		.catch(() => {});
}
