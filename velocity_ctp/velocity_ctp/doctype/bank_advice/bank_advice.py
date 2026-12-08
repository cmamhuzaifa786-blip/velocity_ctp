# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

"""Bank Advice: a letter to the bank listing supplier transfers from one company bank account.

Rows are draft or submitted Payment Entries (Pay, to a Supplier) from that bank account. A Payment Entry
can be on only one advice that is not cancelled, so cancelling an advice releases its payments. The
"Velocity Bank Advice Approval" workflow sends it to a Velocity Accounts Approver, who cannot approve their
own advice.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, money_in_words

STATUS = {0: "Draft", 1: "Submitted", 2: "Cancelled"}


class BankAdvice(Document):
	def validate(self):
		self.validate_bank_account()
		seen = set()
		for row in self.items:
			if row.payment_entry in seen:
				frappe.throw(
					_("Row {0}: Payment Entry {1} is listed twice.").format(row.idx, row.payment_entry)
				)
			seen.add(row.payment_entry)
			self.validate_payment(row)
			row.update(payment_details(row.payment_entry))
		self.total_amount = sum(flt(row.amount) for row in self.items)
		currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.amount_in_words = money_in_words(self.total_amount, currency)

	def before_submit(self):
		for row in self.items:
			if frappe.db.get_value("Payment Entry", row.payment_entry, "docstatus") == 2:
				frappe.throw(_("Row {0}: Payment Entry {1} is cancelled.").format(row.idx, row.payment_entry))

	def validate_bank_account(self):
		account = frappe.db.get_value(
			"Bank Account", self.bank_account, ["is_company_account", "company", "account"], as_dict=True
		)
		if not account or not account.is_company_account or account.company != self.company:
			frappe.throw(_("{0} is not a bank account of {1}.").format(self.bank_account, self.company))
		self._gl_account = account.account

	def validate_payment(self, row):
		pe = frappe.db.get_value(
			"Payment Entry",
			row.payment_entry,
			["docstatus", "company", "payment_type", "party_type", "bank_account", "paid_from"],
			as_dict=True,
		)
		if not pe or pe.docstatus == 2:
			frappe.throw(_("Row {0}: Payment Entry {1} is cancelled.").format(row.idx, row.payment_entry))
		if pe.company != self.company or pe.payment_type != "Pay" or pe.party_type != "Supplier":
			frappe.throw(
				_("Row {0}: Payment Entry {1} is not a payment to a supplier of {2}.").format(
					row.idx, row.payment_entry, self.company
				)
			)
		if pe.bank_account != self.bank_account and pe.paid_from != self._gl_account:
			frappe.throw(
				_("Row {0}: Payment Entry {1} is not paid from {2}.").format(
					row.idx, row.payment_entry, self.bank_account
				)
			)
		other = advice_of(row.payment_entry, exclude=self.name)
		if other:
			frappe.throw(
				_("Row {0}: Payment Entry {1} is already on Bank Advice {2}.").format(
					row.idx, row.payment_entry, other
				)
			)


def advice_of(payment_entry: str, exclude: str | None = None) -> str | None:
	"""The Bank Advice (draft or submitted) that has this Payment Entry."""
	filters = {"payment_entry": payment_entry, "docstatus": ("<", 2), "parenttype": "Bank Advice"}
	if exclude:
		filters["parent"] = ("!=", exclude)
	return frappe.db.get_value("Bank Advice Item", filters, "parent")


def payment_details(payment_entry: str) -> dict:
	pe = frappe.get_doc("Payment Entry", payment_entry)
	bank = None
	if pe.party_bank_account:
		bank = frappe.db.get_value(
			"Bank Account", pe.party_bank_account, ["bank", "bank_account_no", "iban"], as_dict=True
		)
	if not bank:
		bank = frappe.db.get_value(
			"Bank Account",
			{"party_type": "Supplier", "party": pe.party, "disabled": 0},
			["bank", "bank_account_no", "iban"],
			as_dict=True,
			order_by="is_default desc, creation asc",
		)
	bank = bank or frappe._dict()
	invoices = []
	for ref in pe.references:
		bill_no = None
		if ref.reference_doctype == "Purchase Invoice":
			bill_no = frappe.db.get_value("Purchase Invoice", ref.reference_name, "bill_no")
		invoices.append(bill_no or ref.reference_name)
	return {
		"payment_status": STATUS[pe.docstatus],
		"supplier": pe.party,
		"beneficiary_name": pe.party_name or pe.party,
		"beneficiary_bank": bank.get("bank"),
		"beneficiary_account": bank.get("iban") or bank.get("bank_account_no"),
		"amount": flt(pe.paid_amount),
		"reference_invoices": ", ".join(filter(None, invoices)) or pe.reference_no,
	}


@frappe.whitelist()
def get_payments(bank_account: str, company: str, advice: str | None = None) -> list[dict]:
	"""Draft or submitted supplier payments from this bank account that are not on another advice."""
	if not frappe.has_permission("Bank Advice", "write"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	gl_account = frappe.db.get_value("Bank Account", bank_account, "account")
	names = frappe.get_all(
		"Payment Entry",
		filters={
			"company": company,
			"docstatus": ("<", 2),
			"payment_type": "Pay",
			"party_type": "Supplier",
		},
		or_filters={"bank_account": bank_account, "paid_from": gl_account or "__none__"},
		order_by="posting_date asc, name asc",
		pluck="name",
		ignore_permissions=True,
	)
	rows = []
	for name in names:
		if advice_of(name, exclude=advice):
			continue
		rows.append({"payment_entry": name, **payment_details(name)})
	return rows
