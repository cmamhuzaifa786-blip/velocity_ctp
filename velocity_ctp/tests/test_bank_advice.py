"""Bank Advice, rolled back afterwards.

Creates a company bank account, a supplier with its bank account (IBAN), one draft and one submitted
Payment Entry. Checks Get Payments, the beneficiary details, the total in words, the approval workflow
(no self-approval), one advice per Payment Entry, the print, and that cancelling releases the payments.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_bank_advice.run
"""

from __future__ import annotations

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import nowdate

from velocity_ctp.setup.install import get_default_company
from velocity_ctp.velocity_ctp.doctype.bank_advice.bank_advice import get_payments

SAVEPOINT = "velocity_bank_advice_test"


def _user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		)
		user.flags.ignore_permissions = True
		user.insert()
		user.add_roles(*roles)
	return email


def _fixtures(company: str) -> frappe._dict:
	group = frappe.db.get_value(
		"Account", {"company": company, "account_name": "Bank Accounts", "is_group": 1}, "name"
	)
	gl = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": "Test Advice Bank",
			"parent_account": group,
			"company": company,
			"account_type": "Bank",
			"is_group": 0,
		}
	).insert(ignore_permissions=True)
	for bank in ("Test Meezan Bank", "Test HBL"):
		if not frappe.db.exists("Bank", bank):
			frappe.get_doc({"doctype": "Bank", "bank_name": bank}).insert(ignore_permissions=True)
	ours = frappe.get_doc(
		{
			"doctype": "Bank Account",
			"account_name": "Test Current",
			"bank": "Test Meezan Bank",
			"account": gl.name,
			"company": company,
			"is_company_account": 1,
			"bank_account_no": "0101-0001234",
		}
	).insert(ignore_permissions=True)
	supplier = frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": "Test Advice Supplier",
			"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
		}
	).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Bank Account",
			"account_name": "Test Supplier Account",
			"bank": "Test HBL",
			"party_type": "Supplier",
			"party": supplier.name,
			"is_default": 1,
			"iban": "PK13HABB0000001123456702",
		}
	).insert(ignore_permissions=True)
	payable = frappe.get_cached_value("Company", company, "default_payable_account")

	def payment(amount: float, submit: bool) -> str:
		pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"company": company,
				"posting_date": nowdate(),
				"party_type": "Supplier",
				"party": supplier.name,
				"paid_from": gl.name,
				"paid_to": payable,
				"paid_amount": amount,
				"received_amount": amount,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"bank_account": ours.name,
				"reference_no": f"TRF-{int(amount)}",
				"reference_date": nowdate(),
			}
		)
		pe.flags.ignore_permissions = True
		pe.insert()
		if submit:
			pe.submit()
		return pe.name

	return frappe._dict(bank_account=ours.name, draft=payment(125000, False), submitted=payment(75500, True))


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	company = get_default_company()
	f = _fixtures(company)
	maker = _user("test.advice.maker@example.com", ["Accounts User", "Velocity Accounts Approver"])
	approver = _user("test.advice.approver@example.com", ["Accounts User", "Velocity Accounts Approver"])

	rows = get_payments(f.bank_account, company)
	names = [r["payment_entry"] for r in rows]
	check("Get Payments finds draft and submitted payments", {f.draft, f.submitted} <= set(names), names)
	row = next(r for r in rows if r["payment_entry"] == f.draft)
	check(
		"Beneficiary bank and IBAN from the supplier's bank account",
		row["beneficiary_bank"] == "Test HBL" and row["beneficiary_account"].startswith("PK13"),
		row,
	)

	frappe.set_user(maker)
	advice = frappe.get_doc(
		{
			"doctype": "Bank Advice",
			"company": company,
			"bank_account": f.bank_account,
			"advice_date": nowdate(),
			"items": [{"payment_entry": f.draft}, {"payment_entry": f.submitted}],
		}
	).insert()
	check("Total", advice.total_amount == 200500, advice.total_amount)
	check(
		"Total in words",
		"Two Hundred Thousand, Five Hundred" in (advice.amount_in_words or ""),
		advice.amount_in_words,
	)
	advice = apply_workflow(advice, "Submit for Approval")
	check("Pending Approval", advice.workflow_state == "Pending Approval", advice.workflow_state)
	try:
		apply_workflow(frappe.get_doc("Bank Advice", advice.name), "Approve")
		check("The maker cannot approve their own advice", False)
	except frappe.ValidationError:
		check("The maker cannot approve their own advice", True)

	try:
		frappe.get_doc(
			{
				"doctype": "Bank Advice",
				"company": company,
				"bank_account": f.bank_account,
				"advice_date": nowdate(),
				"items": [{"payment_entry": f.submitted}],
			}
		).insert()
		check("A payment can be on only one advice", False)
	except frappe.ValidationError as e:
		check("A payment can be on only one advice", "already on Bank Advice" in str(e), e)
	check("Get Payments skips payments on an advice", not get_payments(f.bank_account, company))

	frappe.set_user(approver)
	advice = apply_workflow(frappe.get_doc("Bank Advice", advice.name), "Approve")
	check(
		"Another approver approves",
		advice.docstatus == 1 and advice.workflow_state == "Approved",
		advice.workflow_state,
	)
	frappe.set_user("Administrator")

	html = frappe.get_print("Bank Advice", advice.name, "Bank Advice")
	check(
		"Print: letter with transfers and signatories",
		"PK13HABB0000001123456702" in html
		and html.count("Authorised Signatory") == 2
		and "0101-0001234" in html,
	)

	frappe.set_user(approver)
	advice = apply_workflow(frappe.get_doc("Bank Advice", advice.name), "Cancel")
	frappe.set_user("Administrator")
	check("Cancelled", advice.docstatus == 2, advice.docstatus)
	released = [r["payment_entry"] for r in get_payments(f.bank_account, company)]
	check("Cancelling releases the payments", {f.draft, f.submitted} <= set(released), released)
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point=SAVEPOINT)
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
