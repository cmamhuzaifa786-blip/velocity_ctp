# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

"""Import Bill: the landed cost of an import shipment.

On submit it books, with standard ERPNext documents:

- one Purchase Invoice per service provider (freight, insurance, clearing, port). The charge goes to the
  company's "Expenses Included In Valuation" account;
- one Journal Entry for the duties on the Goods Declaration (customs duty, additional customs duty, sales
  tax) and the bank charges. Capitalised duties and bank charges go to "Expenses Included In Valuation" and
  recoverable sales tax goes to the input tax account. Duties are credited to the party who is paid (the
  clearing agent or customs account); bank charges are credited to the company bank account selected on the
  Import Bill, which the bank debits directly;
- one Landed Cost Voucher on the Purchase Receipts, distributed by value. It moves the capitalised total
  from "Expenses Included In Valuation" into stock, so that account nets to zero.

Duties are booked with a Journal Entry because the GD is a government assessment, not a supplier invoice.
Service providers send invoices, so a Purchase Invoice keeps them in the purchase register and the
supplier ledger.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

DUTY_CHARGES = ("Customs Duty", "Additional Customs Duty", "Sales Tax")
BANK_CHARGES = "Bank Charges"
SALES_TAX = "Sales Tax"
SERVICE_ITEM = "Import Charges"
LINKED_DOCTYPES = ("Purchase Invoice", "Journal Entry", "Landed Cost Voucher")


class ImportBill(Document):
	def validate(self):
		self.validate_supplier()
		self.validate_receipts()
		self.validate_charges()
		self.validate_bank_account()

	def before_cancel(self):
		self.ignore_linked_doctypes = LINKED_DOCTYPES

	def on_submit(self):
		accounts = self.accounts()
		self.make_purchase_invoices(accounts)
		self.make_journal_entry(accounts)
		self.make_landed_cost_voucher(accounts)

	def on_cancel(self):
		self.ignore_linked_doctypes = LINKED_DOCTYPES
		if self.landed_cost_voucher:
			cancel_document("Landed Cost Voucher", self.landed_cost_voucher)
		if self.journal_entry:
			cancel_document("Journal Entry", self.journal_entry)
		for name in {row.voucher_no for row in self.charges if row.book_as == "Purchase Invoice"}:
			if name:
				cancel_document("Purchase Invoice", name)

	# ------------------------------------------------------------------
	# Validation
	# ------------------------------------------------------------------

	def validate_supplier(self):
		supplier = frappe.db.get_value(
			"Supplier", self.supplier, ["country", "default_currency"], as_dict=True
		)
		company_country, company_currency = frappe.get_cached_value(
			"Company", self.company, ["country", "default_currency"]
		)
		foreign = (supplier.country and supplier.country != company_country) or (
			supplier.default_currency and supplier.default_currency != company_currency
		)
		if not foreign:
			frappe.throw(
				_(
					"Import Bill is for foreign suppliers. Set the Country or Billing Currency on Supplier {0}."
				).format(frappe.bold(self.supplier))
			)

	def validate_receipts(self):
		seen = set()
		for row in self.purchase_receipts:
			if row.purchase_receipt in seen:
				frappe.throw(
					_("Row {0}: Purchase Receipt {1} is listed twice.").format(row.idx, row.purchase_receipt)
				)
			seen.add(row.purchase_receipt)
			pr = frappe.db.get_value(
				"Purchase Receipt",
				row.purchase_receipt,
				[
					"docstatus",
					"company",
					"supplier",
					"is_return",
					"posting_date",
					"currency",
					"grand_total",
					"base_grand_total",
				],
				as_dict=True,
			)
			if not pr or pr.docstatus != 1 or pr.is_return:
				frappe.throw(
					_("Row {0}: Purchase Receipt {1} must be submitted (not a return).").format(
						row.idx, row.purchase_receipt
					)
				)
			if pr.company != self.company or pr.supplier != self.supplier:
				frappe.throw(
					_("Row {0}: Purchase Receipt {1} is not from {2} for {3}.").format(
						row.idx, row.purchase_receipt, self.supplier, self.company
					)
				)
			other = frappe.db.get_value(
				"Import Bill Receipt",
				{"purchase_receipt": row.purchase_receipt, "docstatus": 1, "parent": ("!=", self.name)},
				"parent",
			)
			if other:
				frappe.throw(
					_("Row {0}: Purchase Receipt {1} is already on Import Bill {2}.").format(
						row.idx, row.purchase_receipt, other
					)
				)
			row.posting_date = pr.posting_date
			row.currency = pr.currency
			row.grand_total = pr.grand_total
			row.base_grand_total = pr.base_grand_total

	def validate_charges(self):
		recoverable = sales_tax_recoverable()
		self.total_charges = self.total_landed_cost = self.total_input_tax = 0
		for row in self.charges:
			if flt(row.amount) <= 0:
				frappe.throw(
					_("Row {0}: enter an amount above zero for {1}.").format(row.idx, row.charge_type)
				)
			if row.charge_type == BANK_CHARGES:
				# The bank debits our account directly: Journal Entry against the company bank account.
				row.book_as, row.party, row.bill_no = "Journal Entry", None, None
			elif not row.party:
				frappe.throw(_("Row {0}: select who is paid for {1}.").format(row.idx, row.charge_type))
			if not row.book_as:
				row.book_as = "Journal Entry" if row.charge_type in DUTY_CHARGES else "Purchase Invoice"
			row.to_stock = 0 if (row.charge_type == SALES_TAX and recoverable) else 1
			self.total_charges += flt(row.amount)
			if row.to_stock:
				self.total_landed_cost += flt(row.amount)
			else:
				self.total_input_tax += flt(row.amount)
		if not self.total_landed_cost:
			frappe.throw(_("Add at least one charge that goes to stock value."))
		self.validate_invoice_parties()

	def validate_bank_account(self):
		"""Bank charges need the company bank account the bank debits."""
		if not any(r.charge_type == BANK_CHARGES for r in self.charges):
			return
		if not self.bank_account:
			frappe.throw(
				_("Select the company Bank Account that the bank charges are debited from."),
				title=_("Bank Account Needed"),
			)
		account = frappe.db.get_value(
			"Bank Account", self.bank_account, ["is_company_account", "company", "account"], as_dict=True
		)
		if not account or not account.is_company_account or account.company != self.company:
			frappe.throw(_("{0} is not a bank account of {1}.").format(self.bank_account, self.company))
		if not account.account:
			frappe.throw(_("Bank Account {0} has no ledger account.").format(self.bank_account))

	def validate_invoice_parties(self):
		"""Charges booked as a Purchase Invoice have no Purchase Order. When Buying Settings require one, the
		party must allow invoices without a PO (standard Supplier setting)."""
		if frappe.db.get_single_value("Buying Settings", "po_required") != "Yes":
			return
		for party in sorted({r.party for r in self.charges if r.book_as == "Purchase Invoice"}):
			if not frappe.db.get_value(
				"Supplier", party, "allow_purchase_invoice_creation_without_purchase_order"
			):
				frappe.throw(
					_(
						"Buying Settings require a Purchase Order for every Purchase Invoice. Tick Allow Purchase "
						"Invoice Creation Without Purchase Order on Supplier {0}, or book its charges as a Journal Entry."
					).format(frappe.bold(party)),
					title=_("Purchase Order Required"),
				)

	# ------------------------------------------------------------------
	# Vouchers
	# ------------------------------------------------------------------

	def accounts(self) -> frappe._dict:
		valuation = frappe.db.get_value(
			"Account",
			{
				"company": self.company,
				"account_type": "Expenses Included In Valuation",
				"is_group": 0,
				"disabled": 0,
			},
			"name",
		)
		if not valuation:
			frappe.throw(
				_("Create an account of type Expenses Included In Valuation for {0}.").format(self.company)
			)
		input_tax = None
		if self.total_input_tax:
			input_tax = frappe.db.get_single_value("Velocity Settings", "import_input_tax_account")
			if not input_tax:
				frappe.throw(_("Set the Input Tax Account (Imports) in Velocity Settings."))
		bank = None
		if self.bank_account and any(r.charge_type == BANK_CHARGES for r in self.charges):
			bank = frappe.db.get_value("Bank Account", self.bank_account, "account")
		return frappe._dict(
			valuation=valuation,
			input_tax=input_tax,
			bank=bank,
			cost_center=frappe.get_cached_value("Company", self.company, "cost_center"),
		)

	def debit_account(self, row, accounts) -> str:
		return accounts.valuation if row.to_stock else accounts.input_tax

	def description(self, row) -> str:
		ref = " ".join(
			filter(None, [f"GD {self.gd_no}" if self.gd_no else "", f"LC {self.lc_no}" if self.lc_no else ""])
		)
		return f"{row.charge_type} - {self.name}" + (f" ({ref})" if ref else "")

	def make_purchase_invoices(self, accounts):
		if not frappe.db.exists("Item", SERVICE_ITEM):
			frappe.throw(_("Item {0} is missing. Run Velocity setup.").format(SERVICE_ITEM))
		by_party: dict[str, list] = {}
		for row in self.charges:
			if row.book_as == "Purchase Invoice":
				by_party.setdefault(row.party, []).append(row)
		currency = frappe.get_cached_value("Company", self.company, "default_currency")
		for party, rows in by_party.items():
			pi = frappe.new_doc("Purchase Invoice")
			pi.update(
				{
					"company": self.company,
					"supplier": party,
					"posting_date": self.posting_date,
					"set_posting_time": 1,
					"bill_no": next((r.bill_no for r in rows if r.bill_no), None) or self.name,
					"bill_date": self.posting_date,
					"currency": currency,
					"conversion_rate": 1,
					"update_stock": 0,
					"remarks": _("Import charges for {0}").format(self.name),
				}
			)
			for row in rows:
				pi.append(
					"items",
					{
						"item_code": SERVICE_ITEM,
						"item_name": row.charge_type,
						"description": self.description(row),
						"qty": 1,
						"rate": flt(row.amount),
						"expense_account": self.debit_account(row, accounts),
						"cost_center": accounts.cost_center,
					},
				)
			pi.flags.ignore_permissions = True
			pi.insert()
			pi.submit()
			for row in rows:
				row.db_set("voucher_no", pi.name)

	def make_journal_entry(self, accounts):
		rows = [row for row in self.charges if row.book_as == "Journal Entry"]
		if not rows:
			return
		from erpnext.accounts.party import get_party_account

		je = frappe.new_doc("Journal Entry")
		je.update(
			{
				"voucher_type": "Journal Entry",
				"company": self.company,
				"posting_date": self.posting_date,
				"cheque_no": self.gd_no or self.name,
				"cheque_date": self.gd_date or self.posting_date,
				"user_remark": _("Import duties and bank charges for {0}").format(self.name),
			}
		)
		for row in rows:
			je.append(
				"accounts",
				{
					"account": self.debit_account(row, accounts),
					"debit_in_account_currency": flt(row.amount),
					"cost_center": accounts.cost_center,
					"user_remark": self.description(row),
				},
			)
			if row.charge_type == BANK_CHARGES:
				credit = {"account": accounts.bank}
			else:
				credit = {
					"account": get_party_account("Supplier", row.party, self.company),
					"party_type": "Supplier",
					"party": row.party,
				}
			je.append(
				"accounts",
				{
					**credit,
					"credit_in_account_currency": flt(row.amount),
					"cost_center": accounts.cost_center,
					"user_remark": self.description(row),
				},
			)
		je.flags.ignore_permissions = True
		je.insert()
		je.submit()
		self.db_set("journal_entry", je.name)
		for row in rows:
			row.db_set("voucher_no", je.name)

	def make_landed_cost_voucher(self, accounts):
		lcv = frappe.new_doc("Landed Cost Voucher")
		lcv.update(
			{
				"company": self.company,
				"posting_date": self.posting_date,
				"distribute_charges_based_on": "Amount",
			}
		)
		for row in self.purchase_receipts:
			lcv.append(
				"purchase_receipts",
				{
					"receipt_document_type": "Purchase Receipt",
					"receipt_document": row.purchase_receipt,
					"supplier": self.supplier,
					"posting_date": row.posting_date,
					"grand_total": row.base_grand_total,
				},
			)
		lcv.get_items_from_purchase_receipts()
		invoiced: dict[str, float] = {}
		for row in self.charges:
			if not row.to_stock:
				continue
			lcv.append(
				"taxes",
				{
					"description": self.description(row),
					"expense_account": accounts.valuation,
					"amount": flt(row.amount),
				},
			)
			if row.book_as == "Purchase Invoice" and row.voucher_no:
				invoiced[row.voucher_no] = invoiced.get(row.voucher_no, 0) + flt(row.amount)
		for invoice, amount in invoiced.items():
			lcv.append("vendor_invoices", {"vendor_invoice": invoice, "amount": amount})
		lcv.flags.ignore_permissions = True
		lcv.insert()
		lcv.submit()
		self.db_set("landed_cost_voucher", lcv.name)


def sales_tax_recoverable() -> bool:
	from velocity_ctp.cutting.settings import get_settings

	return bool(get_settings().import_sales_tax_recoverable)


def cancel_document(doctype: str, name: str) -> None:
	doc = frappe.get_doc(doctype, name)
	if doc.docstatus == 1:
		doc.flags.ignore_permissions = True
		doc.cancel()


@frappe.whitelist()
def get_receipts(supplier: str, company: str) -> list[dict]:
	"""Submitted Purchase Receipts of the supplier that are not on a submitted Import Bill."""
	if not frappe.has_permission("Import Bill", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	used = frappe.get_all("Import Bill Receipt", filters={"docstatus": 1}, pluck="purchase_receipt")
	filters = {"supplier": supplier, "company": company, "docstatus": 1, "is_return": 0}
	if used:
		filters["name"] = ("not in", used)
	return frappe.get_all(
		"Purchase Receipt",
		filters=filters,
		fields=["name as purchase_receipt", "posting_date", "currency", "grand_total", "base_grand_total"],
		order_by="posting_date desc",
		ignore_permissions=True,
	)
