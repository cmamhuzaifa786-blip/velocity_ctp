"""Import Bill, rolled back afterwards.

Creates a foreign supplier and a Purchase Receipt for fabric, then an Import Bill with duties (Journal
Entry), bank charges (Journal Entry, credited to the company bank account) and service charges (Purchase
Invoices). Checks the Landed Cost Voucher adds the capitalised charges
to stock, recoverable sales tax goes to the input tax account, "Expenses Included In Valuation" nets to
zero, a receipt cannot be on two bills, a local supplier is refused, and cancelling reverses everything.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_import_bill.run
"""

from __future__ import annotations

import frappe
from frappe.utils import flt, nowdate

from velocity_ctp.setup.install import get_default_company

SAVEPOINT = "velocity_import_bill_test"


def _supplier(name: str, country: str) -> str:
	if not frappe.db.exists("Supplier", name):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": name,
				"country": country,
				"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
			}
		).insert(ignore_permissions=True)
	return name


def _company_bank(company: str) -> tuple[str, str]:
	"""A company Bank Account and its ledger (rolled back with the test)."""
	group = frappe.db.get_value(
		"Account", {"company": company, "account_name": "Bank Accounts", "is_group": 1}, "name"
	)
	gl = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": "Test Import Bank",
			"parent_account": group,
			"company": company,
			"account_type": "Bank",
			"is_group": 0,
		}
	).insert(ignore_permissions=True)
	if not frappe.db.exists("Bank", "Test Import Bank"):
		frappe.get_doc({"doctype": "Bank", "bank_name": "Test Import Bank"}).insert(ignore_permissions=True)
	account = frappe.get_doc(
		{
			"doctype": "Bank Account",
			"account_name": "Test Import Current",
			"bank": "Test Import Bank",
			"account": gl.name,
			"company": company,
			"is_company_account": 1,
			"bank_account_no": "0101-0009988",
		}
	).insert(ignore_permissions=True)
	return account.name, gl.name


def _gl_balance(voucher_type: str, voucher_no: str, account: str) -> float:
	return flt(
		frappe.db.sql(
			"""select sum(debit) - sum(credit) from `tabGL Entry`
			where voucher_type=%s and voucher_no=%s and account=%s and is_cancelled=0""",
			(voucher_type, voucher_no, account),
		)[0][0]
	)


def _stock_value(voucher_no: str) -> float:
	return flt(
		frappe.db.sql(
			"select sum(stock_value_difference) from `tabStock Ledger Entry` where voucher_no=%s and is_cancelled=0",
			voucher_no,
		)[0][0]
	)


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	company = get_default_company()
	foreign = _supplier("Test Import Mill Co", "China")
	local = _supplier("Test Local Clearing Agent", "Pakistan")
	shipper = _supplier("Test Freight Forwarder", "Pakistan")
	item = frappe.get_all(
		"Item",
		filters={"item_group": "Fabric", "is_stock_item": 1, "has_variants": 0, "disabled": 0},
		pluck="name",
		limit=1,
	)[0]
	store = frappe.db.get_value("Warehouse", {"warehouse_name": "Fabric Store", "company": company}, "name")
	bank_account, bank_gl = _company_bank(company)

	# Receipt without a PO (rolled back with the test).
	frappe.db.set_single_value("Buying Settings", "po_required", "No")
	pr = frappe.get_doc(
		{
			"doctype": "Purchase Receipt",
			"company": company,
			"supplier_challan_no": "INV-TEST-1",
			"supplier": foreign,
			"posting_date": nowdate(),
			"items": [
				{
					"item_code": item,
					"qty": 1000,
					"rate": 500,
					"warehouse": store,
					"supplier_lot_no": "IMP-LOT-1",
					"shade": "A",
				}
			],
		}
	)
	pr.flags.ignore_permissions = True
	pr.insert()
	pr.submit()
	before = _stock_value(pr.name)
	check("Purchase Receipt stock value", abs(before - 500000) < 1, before)

	charges = [
		("Customs Duty", 50000, local),
		("Additional Customs Duty", 10000, local),
		("Sales Tax", 90000, local),
		("Freight", 20000, shipper),
		("Insurance", 5000, shipper),
		("Clearing & Forwarding", 8000, local),
		("Bank Charges", 1500, None),
	]
	no_bank = frappe.get_doc(
		{
			"doctype": "Import Bill",
			"company": company,
			"supplier": foreign,
			"posting_date": nowdate(),
			"purchase_receipts": [{"purchase_receipt": pr.name}],
			"charges": [{"charge_type": "Bank Charges", "amount": 100}],
		}
	)
	try:
		no_bank.insert()
		check("Bank charges need a bank account", False)
	except frappe.ValidationError as e:
		check("Bank charges need a bank account", "Bank Account" in str(e), e)

	bill = frappe.get_doc(
		{
			"doctype": "Import Bill",
			"company": company,
			"supplier": foreign,
			"posting_date": nowdate(),
			"lc_no": "LC-TEST-1",
			"gd_no": "KPPI-TEST-1",
			"gd_date": nowdate(),
			"bl_awb_no": "BL-TEST-1",
			"port": "Karachi",
			"bank_account": bank_account,
			"purchase_receipts": [{"purchase_receipt": pr.name}],
			"charges": [{"charge_type": c, "amount": a, "party": p} for c, a, p in charges],
		}
	).insert()
	check(
		"Duties default to Journal Entry",
		{r.book_as for r in bill.charges if r.charge_type in ("Customs Duty", "Sales Tax")}
		== {"Journal Entry"},
	)
	check(
		"Services default to Purchase Invoice",
		{r.book_as for r in bill.charges if r.charge_type in ("Freight", "Clearing & Forwarding")}
		== {"Purchase Invoice"},
	)
	bank_row = next(r for r in bill.charges if r.charge_type == "Bank Charges")
	check(
		"Bank charges booked by Journal Entry with no party",
		bank_row.book_as == "Journal Entry" and not bank_row.party and bank_row.to_stock,
		(bank_row.book_as, bank_row.party, bank_row.to_stock),
	)
	check(
		"Landed cost includes bank charges, excludes recoverable sales tax",
		flt(bill.total_landed_cost) == 94500,
		bill.total_landed_cost,
	)
	check("Input tax total", flt(bill.total_input_tax) == 90000, bill.total_input_tax)
	bill.submit()
	bill.reload()

	pis = sorted({r.voucher_no for r in bill.charges if r.book_as == "Purchase Invoice"})
	check("One Purchase Invoice per service provider", len(pis) == 2, pis)
	check("Journal Entry for duties", bool(bill.journal_entry))
	check(
		"Landed Cost Voucher submitted",
		frappe.db.get_value("Landed Cost Voucher", bill.landed_cost_voucher, "docstatus") == 1,
	)

	after = _stock_value(pr.name) + _stock_value(bill.landed_cost_voucher)
	check("Stock value rises by the landed cost", abs(after - before - 94500) < 1, after - before)
	check(
		"Bank charges credited to the company bank account",
		abs(_gl_balance("Journal Entry", bill.journal_entry, bank_gl) + 1500) < 1,
		_gl_balance("Journal Entry", bill.journal_entry, bank_gl),
	)

	valuation = frappe.db.get_value(
		"Account",
		{"company": company, "account_type": "Expenses Included In Valuation", "is_group": 0},
		"name",
	)
	net = sum(
		_gl_balance(dt, dn, valuation)
		for dt, dn in [
			("Journal Entry", bill.journal_entry),
			("Landed Cost Voucher", bill.landed_cost_voucher),
			("Purchase Receipt", pr.name),
		]
		+ [("Purchase Invoice", p) for p in pis]
	)
	# The LCV reposts the receipt's GL (credit to this account on the Purchase Receipt).
	check("Expenses Included In Valuation nets to zero", abs(net) < 1, net)
	input_tax = frappe.db.get_single_value("Velocity Settings", "import_input_tax_account")
	check(
		"Sales tax debited to input tax",
		abs(_gl_balance("Journal Entry", bill.journal_entry, input_tax) - 90000) < 1,
	)
	check(
		"Vendor invoices claimed on the LCV",
		abs(
			sum(flt(frappe.db.get_value("Purchase Invoice", p, "claimed_landed_cost_amount")) for p in pis)
			- 33000
		)
		< 1,
	)

	html = frappe.get_print("Import Bill", bill.name, "Import Bill")
	check("Print format renders", "KPPI-TEST-1" in html and "Landed cost added to stock" in html)

	second = frappe.get_doc(
		{
			"doctype": "Import Bill",
			"company": company,
			"supplier": foreign,
			"posting_date": nowdate(),
			"purchase_receipts": [{"purchase_receipt": pr.name}],
			"charges": [{"charge_type": "Freight", "amount": 100, "party": shipper}],
		}
	)
	try:
		second.insert()
		check("A receipt cannot be on two bills", False)
	except frappe.ValidationError as e:
		check("A receipt cannot be on two bills", "already on Import Bill" in str(e), e)

	second.supplier = local
	try:
		second.insert()
		check("A local supplier is refused", False)
	except frappe.ValidationError as e:
		check("A local supplier is refused", "foreign suppliers" in str(e), e)

	try:
		frappe.get_doc("Purchase Invoice", pis[0]).cancel()
		check("A bill's Purchase Invoice cannot be cancelled on its own", False)
	except frappe.ValidationError:
		check("A bill's Purchase Invoice cannot be cancelled on its own", True)

	bill.reload()
	bill.cancel()
	states = [frappe.db.get_value("Purchase Invoice", p, "docstatus") for p in pis] + [
		frappe.db.get_value("Journal Entry", bill.journal_entry, "docstatus"),
		frappe.db.get_value("Landed Cost Voucher", bill.landed_cost_voucher, "docstatus"),
	]
	check("Cancel reverses the vouchers", states == [2] * len(states), states)
	check(
		"Stock value back to the receipt",
		abs(_stock_value(pr.name) + _stock_value(bill.landed_cost_voucher) - before) < 1,
	)
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.db.rollback(save_point=SAVEPOINT)
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
