// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

// Order Trace: every document linked to one Garment Order in flow order, the quantity flow per stage and
// checks that flag a break. Data: velocity_ctp.api.trace.get_order_trace. Print: Garment Order "Order Trace".

frappe.pages["order-trace"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Order Trace"),
		single_column: true,
	});
	frappe.require("/assets/velocity_ctp/css/velocity.css", () => {
		wrapper.order_trace = new OrderTrace(page);
	});
};

frappe.pages["order-trace"].on_page_show = function (wrapper) {
	if (wrapper.order_trace) wrapper.order_trace.load_from_route();
};

const TRACE_CHECK = {
	ok: { label: __("OK"), tone: "ok" },
	warn: { label: __("Check"), tone: "warn" },
	fail: { label: __("Break"), tone: "bad" },
};

class OrderTrace {
	constructor(page) {
		this.page = page;
		this.add_styles();
		this.$root = $('<div class="vt-page vt-trace"></div>').appendTo(page.main);
		this.$body = $("<div></div>").appendTo(this.$root);
		this.field = page.add_field({
			fieldname: "garment_order",
			fieldtype: "Link",
			options: "Garment Order",
			label: __("Garment Order"),
			get_query: () => ({ filters: { docstatus: ["<", 2] } }),
			change: () => {
				const value = this.field.get_value();
				if (value && value !== this.garment_order) this.load(value);
			},
		});
		page.set_primary_action(__("Print"), () => this.print(), "printer");
		page.set_secondary_action(__("Refresh"), () => this.load(this.garment_order), "refresh");
		page.add_inner_button(__("Order Tracker"), () => frappe.set_route("order-tracker"));
		this.load_from_route();
	}

	load_from_route() {
		const from_route = (frappe.route_options || {}).garment_order || frappe.utils.get_url_arg("garment_order");
		frappe.route_options = null;
		if (from_route && from_route !== this.garment_order) {
			this.field.set_value(from_route);
			this.load(from_route);
		} else if (!this.garment_order) {
			this.render_empty();
		}
	}

	load(garment_order) {
		if (!garment_order) return this.render_empty();
		this.garment_order = garment_order;
		this.$body.html(`<div class="vt-empty">${__("Loading…")}</div>`);
		frappe
			.call("velocity_ctp.api.trace.get_order_trace", { garment_order })
			.then((r) => this.render(r.message))
			.catch(() => this.$body.html(`<div class="vt-empty">${__("Could not load the trace.")}</div>`));
	}

	print() {
		if (!this.garment_order) {
			frappe.msgprint(__("Select a Garment Order first."));
			return;
		}
		const params = new URLSearchParams({ doctype: "Garment Order", name: this.garment_order, format: "Order Trace" });
		window.open(`/printview?${params}`, "_blank");
	}

	render_empty() {
		this.$body.html(`<div class="vt-card"><div class="vt-empty">
			${__("Select a Garment Order to see every linked document, from the Cost Sheet to the Sales Invoice.")}
		</div></div>`);
	}

	render(data) {
		const esc = frappe.utils.escape_html;
		const o = data.order;
		const s = data.summary;
		const badge = (check) => {
			const meta = TRACE_CHECK[check] || TRACE_CHECK.ok;
			return `<span class="vt-badge vt-badge--${meta.tone}">${meta.label}</span>`;
		};
		const qty = (v) => (v === null || v === undefined ? "" : format_number(v, null, Number.isInteger(+v) ? 0 : 2));
		const date = (v) => (v ? frappe.datetime.str_to_user(String(v).slice(0, 10)) : "");
		const money = (v, currency) => (v === null || v === undefined ? "" : format_currency(v, currency));
		const link = (d) => {
			if (d.doctype === "Bundle" && !d.name) {
				const url = `/desk/bundle?garment_order=${encodeURIComponent(o.name)}`;
				return `<a href="${url}">${__("Bundles")}</a>`;
			}
			if (!d.name) return `<span class="vt-muted">${__("Missing")}</span>`;
			return `<a href="${frappe.utils.get_form_link(d.doctype, d.name)}">${esc(d.name)}</a>`;
		};

		const flow_rows = data.flow
			.map(
				(f) => `<tr class="vt-trace__${f.check}">
					<td>${esc(f.stage)}</td>
					<td class="vt-num"><b>${qty(f.qty)}</b></td>
					<td class="vt-num vt-muted">${qty(f.expected)}</td>
					<td>${badge(f.check)}</td>
					<td class="vt-trace__wrap">${esc(f.message || "")}${
					f.extra ? `<span class="vt-muted">${f.message ? " · " : ""}${esc(f.extra)}</span>` : ""
				}</td>
				</tr>`
			)
			.join("");

		const doc_rows = data.sections
			.map((sec) => {
				const head = `<tr class="vt-trace__section"><td colspan="9">${esc(sec.title)}${
					sec.note ? ` <span class="vt-muted">· ${esc(sec.note)}</span>` : ""
				}</td></tr>`;
				if (!sec.docs.length) {
					return `${head}<tr><td colspan="9" class="vt-muted">${__("None")}</td></tr>`;
				}
				const rows = sec.docs
					.map(
						(d) => `<tr class="vt-trace__${d.check}">
							<td>${d.doctype && d.name ? `<span class="vt-muted vt-trace__dt">${esc(__(d.doctype))}</span>` : ""}${link(d)}</td>
							<td>${date(d.date)}</td>
							<td>${esc(d.status || "")}</td>
							<td>${esc(d.approver || "")}</td>
							<td class="vt-trace__wrap">${esc(d.party || "")}</td>
							<td class="vt-num">${qty(d.qty)}</td>
							<td class="vt-num">${money(d.value, d.currency)}</td>
							<td class="vt-trace__wrap vt-trace__details">${esc(d.details || "")}</td>
							<td class="vt-trace__wrap">${badge(d.check)}${
							d.message ? `<div class="vt-trace__msg">${esc(d.message)}</div>` : ""
						}</td>
						</tr>`
					)
					.join("");
				return head + rows;
			})
			.join("");

		this.$body.html(`
			<div class="vt-header">
				<div>
					<div class="vt-header__eyebrow">${esc(o.customer)} · ${esc(o.style)}${o.style_name ? " · " + esc(o.style_name) : ""}</div>
					<h2 class="vt-header__title"><a href="${frappe.utils.get_form_link("Garment Order", o.name)}">${esc(o.name)}</a>
						<span class="vt-badge vt-badge--info">${esc(__(o.status || ""))}</span></h2>
					<div class="vt-header__meta">${__("Ordered {0} · ship {1} · {2} pcs · {3}", [
						date(o.order_date),
						date(o.ship_date),
						qty(o.total_order_qty),
						money(o.total_amount, o.currency),
					])}${o.buyer_po_no ? " · " + __("Buyer PO {0}", [esc(o.buyer_po_no)]) : ""}</div>
				</div>
				<div class="vt-trace__summary">
					<span class="vt-badge vt-badge--ok">${__("{0} OK", [s.ok])}</span>
					<span class="vt-badge vt-badge--warn">${__("{0} to check", [s.warn])}</span>
					<span class="vt-badge vt-badge--bad">${__("{0} breaks", [s.fail])}</span>
				</div>
			</div>
			<div class="vt-card">
				<div class="vt-card__title"><span>${__("Quantity Flow")}</span>
					<span class="vt-muted">${__("Pieces at each stage; the expected column is what the stage could take")}</span></div>
				<div class="vt-table-wrap"><table class="vt-table vt-trace__table">
					<thead><tr><th>${__("Stage")}</th><th class="vt-num">${__("Pieces")}</th><th class="vt-num">${__("Expected")}</th>
					<th>${__("Check")}</th><th>${__("Note")}</th></tr></thead>
					<tbody>${flow_rows}</tbody>
				</table></div>
			</div>
			<div class="vt-card">
				<div class="vt-card__title"><span>${__("Linked Documents")}</span>
					<span class="vt-muted">${__("In flow order; click a number to open it")}</span></div>
				<div class="vt-table-wrap"><table class="vt-table vt-trace__table">
					<thead><tr><th>${__("Document")}</th><th>${__("Date")}</th><th>${__("Status")}</th><th>${__("Approver")}</th>
					<th>${__("Party")}</th><th class="vt-num">${__("Qty")}</th><th class="vt-num">${__("Value")}</th>
					<th>${__("Details")}</th><th>${__("Check")}</th></tr></thead>
					<tbody>${doc_rows}</tbody>
				</table></div>
			</div>
		`);
	}

	add_styles() {
		if (document.getElementById("vt-trace-styles")) return;
		$(`<style id="vt-trace-styles">
			.vt-trace .vt-card { margin-bottom: 16px; }
			.vt-trace__table tbody tr { cursor: default; }
			.vt-trace__table td { vertical-align: top; }
			.vt-trace__wrap { white-space: normal !important; min-width: 140px; }
			.vt-trace__details { min-width: 260px; max-width: 420px; }
			.vt-trace__dt { display: block; font-size: var(--text-xs, 11px); }
			.vt-trace__section td { background: var(--subtle-fg); font-weight: 600; color: var(--heading-color, var(--text-color)); }
			.vt-trace__msg { font-size: var(--text-xs, 11px); color: var(--text-muted); margin-top: 3px; }
			.vt-trace__fail td:first-child { box-shadow: inset 3px 0 0 var(--red-500); }
			.vt-trace__warn td:first-child { box-shadow: inset 3px 0 0 var(--orange-500); }
			.vt-trace__summary { display: flex; gap: 6px; flex-wrap: wrap; }
			.vt-header__title a { color: inherit; }
		</style>`).appendTo("head");
	}
}
