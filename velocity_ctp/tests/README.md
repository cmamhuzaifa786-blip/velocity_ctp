# Velocity CTP – development tests

These tools are for development only. The app never imports them, and they do not run on
install or migrate.

## Quantity matrix test

Runs the Garment Order form script in Node with stubbed Frappe objects and checks the colour × size
matrix (rows created, updated and removed from the grid, rates, totals, read-only mode).

```bash
node velocity_ctp/tests/quantity_matrix.test.js
```

## Setup must not change existing records

`setup_masters()` only creates missing records and sets defaults on the records it creates. This test changes
existing values (Washing's colour change, a process type, a warehouse account, Stock Settings, Velocity Settings, a wash
type, a UOM), runs `setup_masters()` again inside a transaction, checks every value is unchanged and rolls back:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_setup_masters.run
```

## Inseam

Creates a size set with inseams, a style with Has Inseam, its colour x size x inseam variants and a Garment Order
inside a savepoint, checks the codes (STYLE-KHA-32-30) and the line validation, then rolls back:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_inseam.run
```

## Cutting Order and Cutting Request

On a Ready to Cut Job Map with pieces still to cut: Get Lines, the cap against the order, a Cutting Request that
goes to Pending Cutting Approval (Velocity Cutting Approver, not the maker) and a Fabric Issue refused without a
request. Rolled back afterwards:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_cutting_order.run
```

## Packing as Process

Turns the Velocity Settings flag on inside a savepoint: Packing becomes issuable, a bundle received from Finishing
goes to Packing (Packing WIP) and back, and only then can a Packing List pack it. Rolled back afterwards:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_packing_process.run
```

## Sample Program

Fit sample approval ticks and unticks the Job Map's Fit approval, PP cannot be un-approved once cutting has
started, a rejection with comments becomes Re-submit, and a Department Issue records the sample cost. Rolled back:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_sample_program.run
```

## Import Bill

An Import Bill on a foreign supplier's Purchase Receipt books duties with a Journal Entry and service charges
with Purchase Invoices. Its Landed Cost Voucher adds the capitalised charges to stock value. Recoverable sales
tax goes to the input tax account, and Expenses Included In Valuation nets to zero. A receipt can be on only
one bill, and cancelling reverses everything. Rolled back:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_import_bill.run
```

## Bank Advice

Get Payments finds draft and submitted supplier payments from the bank account, with the beneficiary bank and
IBAN. The maker cannot approve their own advice, and a payment can be on only one advice. The print is a
letter with two signatory lines, and cancelling releases the payments. Rolled back:

```bash
bench --site velocity.local execute velocity_ctp.tests.test_bank_advice.run
```

## Screenshot check

`screenshots/run.js` opens the Velocity pages in a headless Chromium and saves full-page screenshots.

**Covers:** Velocity Home, Order Tracker, the latest Garment Order (plus its Cutting Qty view), the latest
Job Map, Fabric Issue, Cutting Marker, Cut Receive and Bundle, the Bundle list and the Cutting Report, in light and
dark theme, at 1920px, 1366px and 820px (tablet) width; the Scan Station, Production Control Tower, Process Issue,
Process Receive, Packing List and the Process Movement Report likewise; plus the Bundle Ticket (A4 and thermal), Process
Challan and Packing List prints at 1366px; and the Cost Sheet (with its Summary tab), Material Plan (with availability),
Order Costing report and Cost Head list in both themes and all widths. Procurement (Phase 6): Material Request, Purchase
Order (approved and pending), Purchase Receipt, Quality Inspection, Purchase Invoice, Accessory Allocation, Accessory
Issue, Department Issue, the Material Request and Purchase Order lists and the PO Status, GRN Register, Job Accessory
Balance and Supplier Performance reports; plus the Velocity Purchase Order print (approved and UNAPPROVED) at 1366px.

Services and costing (Phase 7): the Contractor Bill Run (with its Contractor Statement print), a Service Purchase
Order and the Contractor Ledger and Accrued Contractor Charges reports.

Shipment and gate (Phase 8): Delivery Note, Sales Invoice with the Commercial Invoice print, Sales Order with the
Proforma Invoice print, Gate Outward and Gate Inward with their slips, and the Shipment Register, Gate Balance and
Order Closing Sheet reports.

`ONLY=key1,key2` runs only the pages whose key contains one of the parts, for example
`ONLY=purchase,report-po node velocity_ctp/tests/screenshots/run.js`.

**Reports:** JavaScript errors, cut-off text, and pages that scroll sideways. Every result is also written to
`screenshots/output/summary.json`. Always look at the screenshots yourself as well: the automatic checks cannot
judge contrast or overlap.

### Run

From the app folder (`apps/velocity_ctp`), with `bench start` running:

```bash
node velocity_ctp/tests/screenshots/run.js
```

Optional environment variables: `SITE` (default `velocity.local`), `BASE_URL` (default `http://<SITE>:8000`),
`BENCH_DIR`, `CHROMIUM_PATH`, `OUT_DIR`, `ONLY`, `LETTER_HEAD` (letter head on the print screenshots, default
"Velocity Textiles"; empty for none). The login page (logged out) and the desktop are included; failed requests are
reported with their URL. When the host in `BASE_URL` is not the site name, the
`X-Frappe-Site-Name` header is sent, so a site without a hosts entry works too:

```bash
SITE=velocity-demo.local BASE_URL=http://127.0.0.1:8000 node velocity_ctp/tests/screenshots/run.js
```

Screenshots go to `velocity_ctp/tests/screenshots/output/` (git-ignored, replaced on every run).

### Test user

The script creates a temporary user `vt.screenshots@example.com` with the roles **Velocity Merchandiser**, **Velocity Cutting**, **Stock User**,
**Sales User**, **Purchase User**, **Quality Manager** and **Accounts User** and a random password, and always deletes it at the end, also after an error or Ctrl+C.
If a run is killed hard, remove the user with:

```bash
bench --site velocity.local execute velocity_ctp.tests.screenshots.user.delete
```

### Requirements (no sudo)

- **Playwright**: any copy on the bench works; the script looks in `node_modules` of every app
  (for example `apps/crm`), or install it with `npm i -D playwright`.
- **Chromium**: Playwright's browser in `~/.cache/ms-playwright` (`npx playwright install chromium`).
- **Shared libraries**: on a bare WSL/Ubuntu the browser may fail with
  `error while loading shared libraries: libnspr4.so`. Run `bash velocity_ctp/tests/screenshots/fetch_browser_libs.sh`
  once: it downloads the missing libraries with `apt-get download` (no root) into
  `screenshots/.browser-libs/` (git-ignored), and `run.js` uses them automatically.
