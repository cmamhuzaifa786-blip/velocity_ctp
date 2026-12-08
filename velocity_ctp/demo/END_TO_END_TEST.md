# End-to-end test: one new Bulk order

Site: velocity-demo.local. Run on 2026-12-08 by `velocity_ctp.demo.e2e.run`; written from its records.

Order **STJ-0009/26**: Ink Clothing, style STADE OVER, buyer PO INK-SO-1240, USD 9.2/pc, Khaki and Olive, S to XXL, 24 pcs each (240 pcs).

Each step ran through the app's own code (the same functions the forms call) as the demo user of that role; approvals were given by the approver roles. *Carried forward* is what came from the previous document; *checked* is what the test compared.

Result: **48 of 48 steps passed.**

| # | Step | Document | User | Carried forward | Checked | Result |
|---|------|----------|------|-----------------|---------|--------|
| 1 | Cost Sheet | Cost Sheet CS-26-00009 | Ayesha Siddiqui (Costing) | Style STADE OVER and customer Ink Clothing from the masters<br>USD at 276 | Status after Submit for Approval: Pending Approval<br>Quoted FOB: 9.2<br>Costed FOB 7.16, profit 22.15% | PASS |
| 2 | Cost Sheet approval | Cost Sheet CS-26-00009 | Faisal Qureshi (Costing Approver) | Submitted Cost Sheet | Status: Approved<br>Approved by Faisal Qureshi (Costing Approver)<br>The creator cannot approve (self-approval blocked by the app) | PASS |
| 3 | Garment Order | Garment Order STJ-0009/26 | Muhammad Mirza (Merchandiser) | Cost Sheet CS-26-00009 (Approved): customer, style, currency<br>Rate 9.2 = quoted FOB | Customer: Ink Clothing<br>Style: STADE OVER<br>Currency: USD<br>Order qty: 240<br>Every line at the Cost Sheet quote<br>Variant item codes set for every colour and size<br>Lines (colour x size): 10 | PASS |
| 4 | Sales Order | Sales Order SAL-ORD-2026-00009 | Muhammad Mirza (Merchandiser) | From Garment Order STJ-0009/26: customer, items per colour/size, rates, currency, ship date<br>Buyer PO INK-SO-1240 | Customer: Ink Clothing<br>Currency: USD<br>Qty per colour/size = the order<br>Rates = order rates<br>Buyer PO: INK-SO-1240<br>Delivery date = ship date: 2027-01-22<br>Linked back on the Garment Order: SAL-ORD-2026-00009 | PASS |
| 5 | Job Map approvals | Job Map JMFM-00009 | Muhammad Mirza (Merchandiser) | Garment Order STJ-0009/26 on the Job Map | OK to Cut refused before the PP sample approval<br>Fit, Size Set, Photo, PP approvals stamped with date and approver<br>Status: Ready to Cut | PASS |
| 6 | Material Plan | Material Plan MP-26-00009 | Muhammad Mirza (Merchandiser) | Cutting qty per colour/size from STJ-0009/26<br>Fabric FAB-TWILL-PRT-24150 at 1.2 m/pc from the Cost Sheet | Fabric from the Cost Sheet: FAB-TWILL-PRT-24150<br>Consumption per piece: 1.2<br>Cutting qty: 240<br>Shortfall: FAB-TWILL-PRT-24150 269.74, ACC-SATIN-CARE-LABEL 240 | PASS |
| 7 | Material Request (Fabric) | Material Request MAT-MR-2026-00003 | Muhammad Mirza (Merchandiser) | Material Plan MP-26-00009<br>Shortfall quantities per item<br>Store per category | Material Plan link: MP-26-00009<br>Workflow state: Pending Approval<br>Quantities = plan shortfall | PASS |
| 8 | Material Request (Accessory) | Material Request MAT-MR-2026-00004 | Muhammad Mirza (Merchandiser) | Material Plan MP-26-00009<br>Shortfall quantities per item<br>Store per category | Material Plan link: MP-26-00009<br>Workflow state: Pending Approval<br>Quantities = plan shortfall | PASS |
| 9 | Material Request approval (Fabric) | Material Request MAT-MR-2026-00003 | Nadeem Akhtar (PO Approver L1, Requisition Approver) | Request submitted for approval by the merchandiser | Workflow state: Approved<br>Docstatus: 1 | PASS |
| 10 | Material Request approval (Accessory) | Material Request MAT-MR-2026-00004 | Nadeem Akhtar (PO Approver L1, Requisition Approver) | Request submitted for approval by the merchandiser | Workflow state: Approved<br>Docstatus: 1 | PASS |
| 11 | Purchase Order (Fabric, MS Clothing) | Purchase Order PUR-ORD-2026-00014 | Muhammad Mirza (Merchandiser) | Material Request MAT-MR-2026-00003: items, quantities, category<br>Garment Order and Job Map on every row (from the Material Plan) | PO category: Fabric<br>Every row carries the Garment Order<br>Every row carries the Job Map<br>Every row linked to the Material Request<br>Workflow state: Approved<br>Approved by Nadeem Akhtar (PO Approver L1, Requisition Approver) | PASS |
| 12 | Purchase Order (Accessory, Kqing Fashion Export Co., Ltd) | Purchase Order PUR-ORD-2026-00015 | Muhammad Mirza (Merchandiser) | Material Request MAT-MR-2026-00004: items, quantities, category<br>Garment Order and Job Map on every row (from the Material Plan) | PO category: Accessory<br>Every row carries the Garment Order<br>Every row carries the Job Map<br>Every row linked to the Material Request<br>Workflow state: Approved<br>Approved by Nadeem Akhtar (PO Approver L1, Requisition Approver) | PASS |
| 13 | Service Order (Cutting, Muhammad Kafil Cutting Contractor) | Purchase Order PUR-ORD-2026-00016 | Muhammad Mirza (Merchandiser) | Garment Order STJ-0009/26, 240 pcs at 14 per piece | PO category: Service<br>Process on the row: Cutting<br>Workflow state: Approved<br>Approved by Nadeem Akhtar (PO Approver L1, Requisition Approver) | PASS |
| 14 | Service Order (Stitching, MS Garments) | Purchase Order PUR-ORD-2026-00017 | Muhammad Mirza (Merchandiser) | Garment Order STJ-0009/26, 240 pcs at 165 per piece | PO category: Service<br>Process on the row: Stitching<br>Workflow state: Approved<br>Approved by Nadeem Akhtar (PO Approver L1, Requisition Approver) | PASS |
| 15 | Gate Inward (MS Clothing) | Gate Inward GI-26-00002 | Rashid Khan (Store Keeper and Gate) | Purchase Order PUR-ORD-2026-00014: supplier, pending items and quantities | Supplier: MS Clothing<br>Qty at the gate = PO pending: 269.74<br>Every row linked to its PO row | PASS |
| 16 | Purchase Receipt (fabric, two lots) | Purchase Receipt MAT-PRE-2026-00011 | Rashid Khan (Store Keeper and Gate) | Gate Inward GI-26-00002: PO rows and quantities<br>Rate from the PO<br>Garment Order / Job Map from the PO row | Gate Inward link: GI-26-00002<br>Supplier challan from the gate: MSC-DC-7781<br>Garment Order on every row<br>Gate Inward received %: 100<br>PO received %: 100<br>One Batch per lot with lot and shade: FAB-TWILL-PRT-24150-MSC-PRT-21 (MSC-PRT-21, Print 21), FAB-TWILL-PRT-24150-MSC-PRT-22 (MSC-PRT-22, Print 22)<br>Rate = PO rate: 575 | PASS |
| 17 | Gate Inward (Kqing Fashion Export Co., Ltd) | Gate Inward GI-26-00003 | Rashid Khan (Store Keeper and Gate) | Purchase Order PUR-ORD-2026-00015: supplier, pending items and quantities | Supplier: Kqing Fashion Export Co., Ltd<br>Qty at the gate = PO pending: 240<br>Every row linked to its PO row | PASS |
| 18 | Purchase Receipt (accessories, Kqing Fashion Export Co., Ltd) | Purchase Receipt MAT-PRE-2026-00012 | Rashid Khan (Store Keeper and Gate) | Gate Inward GI-26-00003: PO rows and quantities<br>Rates from the PO | Gate Inward link: GI-26-00003<br>Supplier challan from the gate: KQI-DC-1240<br>Garment Order on every row<br>Gate Inward received %: 100<br>PO received %: 100<br>Rates = PO rates | PASS |
| 19 | Shortfall Purchase Order (swing tags) | Purchase Order PUR-ORD-2026-00018 | Muhammad Mirza (Merchandiser) | Swing tags on PUR-ORD-2026-00006 not released<br>Garment Order STJ-0009/26 and Job Map JMFM-00009 on the row (required for a shortfall) | PO type: Shortfall<br>Reason entered<br>Workflow state: Approved<br>Approved by Nadeem Akhtar (PO Approver L1, Requisition Approver) | PASS |
| 20 | Gate Inward (Trimstex Enterprises) | Gate Inward GI-26-00004 | Rashid Khan (Store Keeper and Gate) | Purchase Order PUR-ORD-2026-00018: supplier, pending items and quantities | Supplier: Trimstex Enterprises<br>Qty at the gate = PO pending: 246<br>Every row linked to its PO row | PASS |
| 21 | Purchase Receipt (shortfall swing tags, inspected) | Purchase Receipt MAT-PRE-2026-00013 | Rashid Khan (Store Keeper and Gate) | Gate Inward GI-26-00004: 246 at the gate<br>Rejected qty from the inspection | Gate Inward link: GI-26-00004<br>Supplier challan from the gate: TX-DC-1240<br>Garment Order on every row<br>Gate Inward received %: 100<br>PO received %: 100<br>Accepted: 240<br>Rejected at inspection: 6<br>Rejected qty to the Rejection Store<br>Inspection linked on the row | PASS |
| 22 | Quality Inspection (ACC-SWING-TAG) | Quality Inspection MAT-QA-2026-00002 | Rashid Khan (Store Keeper and Gate) | Purchase Receipt MAT-PRE-2026-00013 row: item and received qty | Status: Accepted<br>Rejected qty: 6<br>Rejection reason entered | PASS |
| 23 | Purchase Invoice (MS Clothing) | Purchase Invoice ACC-PINV-2026-00005 | Sana Javed (Accounts) | Purchase Receipt MAT-PRE-2026-00011: accepted qty and rates<br>PO and Garment Order on the rows | Total = receipt total (accepted qty only): 155100<br>Every row linked to the receipt and PO row<br>Receipt billed %: 100 | PASS |
| 24 | Purchase Invoice (Kqing Fashion Export Co., Ltd) | Purchase Invoice ACC-PINV-2026-00006 | Sana Javed (Accounts) | Purchase Receipt MAT-PRE-2026-00012: accepted qty and rates<br>PO and Garment Order on the rows | Total = receipt total (accepted qty only): 600<br>Every row linked to the receipt and PO row<br>Receipt billed %: 100 | PASS |
| 25 | Purchase Invoice (Trimstex Enterprises) | Purchase Invoice ACC-PINV-2026-00007 | Sana Javed (Accounts) | Purchase Receipt MAT-PRE-2026-00013: accepted qty and rates<br>PO and Garment Order on the rows | Total = receipt total (accepted qty only): 1560<br>Every row linked to the receipt and PO row<br>Receipt billed %: 100 | PASS |
| 26 | Accessory Allocation | Accessory Allocation AAL-26-00004 | Muhammad Mirza (Merchandiser) | Required quantities from Material Plan MP-26-00009<br>Job Map JMFM-00009, Garment Order STJ-0009/26 | Allocated = plan requirement per item | PASS |
| 27 | Fabric Issue (Khaki) | Fabric Issue FI-00010 | Imran Ali (Cutting Supervisor) | Job Map JMFM-00009<br>Lot MSC-PRT-21, shade Print 21 (Batch FAB-TWILL-PRT-24150-MSC-PRT-21) | Fabric: FAB-TWILL-PRT-24150<br>Shade carried from the lot: Print 21 | PASS |
| 28 | Cutting Marker (Khaki) | Cutting Marker MK-00010 | Imran Ali (Cutting Supervisor) | Garment Order STJ-0009/26 colour Khaki, sizes S-XXL<br>Batch FAB-TWILL-PRT-24150-MSC-PRT-21 (lot MSC-PRT-21) | Pieces planned: 120 | PASS |
| 29 | Fabric Issue (Olive) | Fabric Issue FI-00011 | Imran Ali (Cutting Supervisor) | Job Map JMFM-00009<br>Lot MSC-PRT-22, shade Print 22 (Batch FAB-TWILL-PRT-24150-MSC-PRT-22) | Fabric: FAB-TWILL-PRT-24150<br>Shade carried from the lot: Print 22 | PASS |
| 30 | Cutting Marker (Olive) | Cutting Marker MK-00011 | Imran Ali (Cutting Supervisor) | Garment Order STJ-0009/26 colour Olive, sizes S-XXL<br>Batch FAB-TWILL-PRT-24150-MSC-PRT-22 (lot MSC-PRT-22) | Pieces planned: 120 | PASS |
| 31 | Cut Receive | Cut Receive CR-00007 | Imran Ali (Cutting Supervisor) | Markers MK-00010, MK-00011: colours, sizes, plies<br>Service order PUR-ORD-2026-00016 (piece rate 14) | Pieces cut: 240<br>Stock entry made (fabric consumed, pieces into Cutting WIP)<br>Service order: PUR-ORD-2026-00016 | PASS |
| 32 | Bundles | Bundle 20 bundles | Imran Ali (Cutting Supervisor) | Cut Receive CR-00007: colour, size, qty per bundle | Bundle qty per colour/size = cut qty<br>20 bundles, every one with colour, size and qty | PASS |
| 33 | Stitching: Process Issue to MS Garments | Process Issue PI-26-00015 | Shahid Hussain (Production Supervisor, Gate Approver) | Bundles of STJ-0009/26 received from the previous process: colour, size, qty<br>Service order PUR-ORD-2026-00017 | Bundles issued: 20<br>Piece rate from the service order: 165 | PASS |
| 34 | Stitching: Gate Outward (challan) | Gate Outward GO-26-00008 | Rashid Khan (Store Keeper and Gate) | Process Issue PI-26-00015: party, vehicle, items and quantities | Party: MS Garments<br>Qty = issued: 240<br>Status: 1 | PASS |
| 35 | Stitching: Process Receive | Process Receive PR-26-00012 | Shahid Hussain (Production Supervisor, Gate Approver) | Process Issue PI-26-00015: open bundles and quantities<br>Rate from the issue | Fresh + rejected = issued: 240<br>Rejected: 1<br>Stock entry made | PASS |
| 36 | Washing: Process Issue (in-house) | Process Issue PI-26-00016 | Shahid Hussain (Production Supervisor, Gate Approver) | Bundles of STJ-0009/26 received from the previous process: colour, size, qty | Bundles issued: 20 | PASS |
| 37 | Washing: Process Receive | Process Receive PR-26-00013 | Shahid Hussain (Production Supervisor, Gate Approver) | Process Issue PI-26-00016: open bundles and quantities<br>In-house | Fresh + rejected = issued: 239<br>Rejected: 0<br>Conversion cost absorbed (absorption entry) | PASS |
| 38 | Accessory Issue to Finishing | Accessory Issue AIS-26-00005 | Rashid Khan (Store Keeper and Gate) | Accessory Allocation AAL-26-00004: items and quantities | Issued = allocated | PASS |
| 39 | Accessory Issue to Packing | Accessory Issue AIS-26-00006 | Rashid Khan (Store Keeper and Gate) | Accessory Allocation AAL-26-00004: items and quantities | Issued = allocated | PASS |
| 40 | Finishing: Process Issue (in-house) | Process Issue PI-26-00017 | Shahid Hussain (Production Supervisor, Gate Approver) | Bundles of STJ-0009/26 received from the previous process: colour, size, qty | Bundles issued: 20 | PASS |
| 41 | Finishing: Process Receive | Process Receive PR-26-00014 | Shahid Hussain (Production Supervisor, Gate Approver) | Process Issue PI-26-00017: open bundles and quantities<br>In-house | Fresh + rejected = issued: 239<br>Rejected: 0<br>Conversion cost absorbed (absorption entry) | PASS |
| 42 | Packing List | Packing List PCKL-26-00004 | Shahid Hussain (Production Supervisor, Gate Approver) | Finished pieces of STJ-0009/26 per colour/size<br>Sales Order SAL-ORD-2026-00009 | Pieces packed = finished: 239<br>Sales Order: SAL-ORD-2026-00009<br>Stock entry made (pieces into the Finished Goods Store) | PASS |
| 43 | Delivery Note | Delivery Note MAT-DN-2026-00002 | Muhammad Mirza (Merchandiser) | Packing List PCKL-26-00004: pieces per colour/size<br>Sales Order SAL-ORD-2026-00009: rates, currency, customer | Qty = packed: 239<br>Every row against the Sales Order<br>Rates = order rate<br>Currency: USD<br>Garment Order: STJ-0009/26<br>Packing List shipped on the DN: MAT-DN-2026-00002 | PASS |
| 44 | Gate Outward (shipment) | Gate Outward GO-26-00009 | Rashid Khan (Store Keeper and Gate) | Delivery Note MAT-DN-2026-00002: customer, items, quantities | Customer: Ink Clothing<br>Qty = shipped: 239 | PASS |
| 45 | Sales Invoice (Commercial Invoice) | Sales Invoice ACC-SINV-2026-00002 | Sana Javed (Accounts) | Delivery Note MAT-DN-2026-00002: items, quantities, rates<br>Currency USD at 276 | Qty = shipped: 239<br>Grand total = DN: 2198.8<br>Currency: USD<br>Exchange rate: 276<br>Every row linked to the DN and Sales Order<br>Garment Order: STJ-0009/26<br>Invoice category: Export | PASS |
| 46 | Contractor Bill Run (Cutting, Muhammad Kafil Cutting Contractor) | Contractor Bill Run CBR-26-00003 | Sana Javed (Accounts) | Unbilled cutting work of STJ-0009/26: fresh pieces and rate from the service order | Fresh pieces billed: 240<br>Amount = pieces x rate: 3360<br>Purchase Invoice ACC-PINV-2026-00008 submitted | PASS |
| 47 | Contractor Bill Run (Stitching, MS Garments) | Contractor Bill Run CBR-26-00004 | Sana Javed (Accounts) | Unbilled stitching work of STJ-0009/26: fresh pieces and rate from the service order | Fresh pieces billed: 239<br>Amount = pieces x rate: 39435<br>Purchase Invoice ACC-PINV-2026-00009 submitted | PASS |
| 48 | Order Trace | Garment Order STJ-0009/26 | Administrator | Every document above, found through its links | Breaks: 0<br>60 OK, 0 to check | PASS |

## Order Trace

60 OK, 0 to check, 0 breaks.

- Nothing to check.

## Problems found and fixed

1. **Purchase-type Gate Inward was not linked to the Purchase Order, and the Purchase Receipt could not be made from it, so Gate Inward -> GRN -> Purchase Bill was not connected.**  
   Fixed: Gate Inward has a Purchase Order link (supplier and pending items from the PO, quantities capped at what is pending); Create > Purchase Receipt on the Gate Inward; Purchase Receipt.gate_inward links back and caps the receipt at what came in at the gate (commit 91f93fe). This run uses it for every purchase.
2. **The Purchase Invoice made from a receipt with goods rejected at the incoming inspection billed the rejected quantity too (246 swing tags billed, 240 accepted): ERPNext's Buying Settings "Bill for Rejected Quantity in Purchase Invoice" was on.**  
   Fixed: velocity_ctp.setup.procurement_settings now sets it off (rejected goods go back to the supplier); applied on velocity.local and velocity-demo.local. The invoice now equals the receipt's accepted value.
3. **Demo data: STJ-0001/26, STJ-0005/26 and STJ-0006/26 were submitted without a Sales Order, and STJ-0006/26 had no Material Plan (Breaks on the Order Trace).**  
   Fixed: The demo seed creates them (steps open_sales_orders and o6_material_plan; a ship date that has passed on an older demo site is moved first). All three orders now trace with 0 breaks.

The app also refused wrong input during the run, as it should: OK to Cut before the PP sample approval, and (in a dry run) a Cutting Marker needing 0.04 m more fabric than had been issued to the Job Map from that lot.

## Screenshots

Git-ignored; made with `E2E=1 SITE=velocity-demo.local WIDTHS=1366 THEMES=light OUT_DIR=$PWD/output/e2e node run.js` in velocity_ctp/tests/screenshots (the screenshot tool opens this order's documents). Paths from the app folder:

- Cost Sheet (approved): `velocity_ctp/tests/screenshots/output/e2e/cost-sheet-light-1366.png`
- Garment Order: `velocity_ctp/tests/screenshots/output/e2e/garment-order-light-1366.png`
- Sales Order: `velocity_ctp/tests/screenshots/output/e2e/sales-order-light-1366.png`
- Proforma Invoice: `velocity_ctp/tests/screenshots/output/e2e/print-sales-order-light-1366.png`
- Job Map with approvals: `velocity_ctp/tests/screenshots/output/e2e/job-map-light-1366.png`
- Material Plan: `velocity_ctp/tests/screenshots/output/e2e/material-plan-light-1366.png`
- Material Request: `velocity_ctp/tests/screenshots/output/e2e/material-request-light-1366.png`
- Purchase Order (fabric): `velocity_ctp/tests/screenshots/output/e2e/purchase-order-light-1366.png`
- Purchase Order print: `velocity_ctp/tests/screenshots/output/e2e/print-purchase-order-light-1366.png`
- Service Order (CMT): `velocity_ctp/tests/screenshots/output/e2e/service-order-light-1366.png`
- Gate Inward against the Purchase Order: `velocity_ctp/tests/screenshots/output/e2e/gate-inward-purchase-light-1366.png`
- Purchase Receipt from the Gate Inward (lots and shades): `velocity_ctp/tests/screenshots/output/e2e/purchase-receipt-light-1366.png`
- Quality Inspection (swing tags, 6 rejected): `velocity_ctp/tests/screenshots/output/e2e/quality-inspection-light-1366.png`
- Gate Inward (shortfall swing tags): `velocity_ctp/tests/screenshots/output/e2e/gate-inward-light-1366.png`
- Gate Inward Slip: `velocity_ctp/tests/screenshots/output/e2e/print-gate-inward-light-1366.png`
- Purchase Invoice: `velocity_ctp/tests/screenshots/output/e2e/purchase-invoice-light-1366.png`
- Accessory Allocation: `velocity_ctp/tests/screenshots/output/e2e/accessory-allocation-light-1366.png`
- Accessory Issue: `velocity_ctp/tests/screenshots/output/e2e/accessory-issue-light-1366.png`
- Fabric Issue: `velocity_ctp/tests/screenshots/output/e2e/fabric-issue-light-1366.png`
- Cutting Marker: `velocity_ctp/tests/screenshots/output/e2e/cutting-marker-light-1366.png`
- Cut Receive: `velocity_ctp/tests/screenshots/output/e2e/cut-receive-light-1366.png`
- Bundle: `velocity_ctp/tests/screenshots/output/e2e/bundle-light-1366.png`
- Bundle tickets (A4): `velocity_ctp/tests/screenshots/output/e2e/bundle-ticket-a4-light-1366.png`
- Process Issue to MS Garments (CMT): `velocity_ctp/tests/screenshots/output/e2e/process-issue-light-1366.png`
- Process Challan: `velocity_ctp/tests/screenshots/output/e2e/print-process-issue-light-1366.png`
- Process Receive: `velocity_ctp/tests/screenshots/output/e2e/process-receive-light-1366.png`
- Packing List: `velocity_ctp/tests/screenshots/output/e2e/packing-list-light-1366.png`
- Packing List print: `velocity_ctp/tests/screenshots/output/e2e/print-packing-list-light-1366.png`
- Delivery Note: `velocity_ctp/tests/screenshots/output/e2e/delivery-note-light-1366.png`
- Gate Outward (shipment): `velocity_ctp/tests/screenshots/output/e2e/gate-outward-light-1366.png`
- Gate Outward Slip: `velocity_ctp/tests/screenshots/output/e2e/print-gate-outward-light-1366.png`
- Sales Invoice (export): `velocity_ctp/tests/screenshots/output/e2e/sales-invoice-light-1366.png`
- Commercial Invoice: `velocity_ctp/tests/screenshots/output/e2e/print-sales-invoice-light-1366.png`
- Contractor Bill Run (stitching): `velocity_ctp/tests/screenshots/output/e2e/contractor-bill-run-light-1366.png`
- Contractor statement: `velocity_ctp/tests/screenshots/output/e2e/print-contractor-statement-light-1366.png`
- Order Trace page: `velocity_ctp/tests/screenshots/output/e2e/order-trace-light-1366.png`
- Order Trace print (for the client): `velocity_ctp/tests/screenshots/output/e2e/print-order-trace-light-1366.png`
