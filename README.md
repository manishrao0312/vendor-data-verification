# Vendor Data Comparison and Verification

Upload vendor Excel files → Python (Pandas/OpenPyXL) cleans and matches the records → validation
rules flag discrepancies → results are saved in **MongoDB** (view them in **MongoDB Compass**) →
FastAPI serves them → the React dashboard shows them and exports an Excel report.

```
Excel ─► ingestion.py ─► validators/*.py ─► engine.py ─► storage.py (MongoDB) ─► main.py (FastAPI) ─► React dashboard
          clean + map      rules → findings   summary                              report.py (Excel export)
```

## How to run (Windows)

**1. MongoDB.** Use the same server MongoDB Compass connects to (`mongodb://localhost:27017`). It must be
running (Services → *MongoDB* → Running). Nothing needs creating. The database `vendor_verification`
and its collections are created on the first upload.

**2. Backend** (terminal 1):
```powershell
cd C:\Users\DELL\Desktop\dataa\backend
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```
API docs (try every endpoint in the browser): http://localhost:8000/docs

**3. Frontend** (terminal 2):
```powershell
cd C:\Users\DELL\Desktop\dataa\frontend
npm install
npm run dev
```
Open http://localhost:5173. It starts blank: drop the Excel file → **Run verification**, and only then are the files processed and the results shown.

**4. Tests** (optional): `cd backend` then `python -m pytest -q`. 16 tests run: your real file, a copy with
planted errors, a "messy export" of the same layout (title rows, merged PO cells, Grand Total row,
`/` in invoice numbers, CGST+SGST columns), the same file uploaded twice, the multi-sheet layout, and the API against MongoDB (using a throw-away
`vendor_verification_test` database that is deleted afterwards).

To use a different MongoDB: `set MONGO_URI=mongodb://host:27017` and `set MONGO_DB=name` before starting the backend.

## What you see in MongoDB Compass

Database **`vendor_verification`**:

| Collection   | One document per…                 | Contains |
|--------------|-----------------------------------|----------|
| `runs`       | upload (verification run)         | run_id, created_at, files, settings used, summary totals, which sheets were read |
| `findings`   | discrepancy                       | run_id, check, severity, category, vendor_id, entity_id, message, details (evidence) |
| `run_tables` | part of a result table (2,000 rows) | run_id, name, part (`po_summary`, `po_line_items`, `invoice_summary`, `vendor_risk`, …), rows |
| `records`    | cleaned input row                 | run_id, dataset (`po_lines`, …), the cleaned columns |

Useful Compass filters: `{severity: "high"}` on `findings`, or `{run_id: "<id>", check: "OVER_BILLED_QTY"}`.

## Your file: `Bujjamma_PO_Claimed details.xlsx`

It is read as the **`po_lines`** dataset: one row per PO line. Column mapping:

| Excel column | Internal name | | Excel column | Internal name |
|---|---|---|---|---|
| Vendor Code | vendor_id | | Basic PO Value | basic_value |
| Vendor Name | vendor_name | | GST | gst_amount |
| Region | region | | PO Value | po_amount |
| Service PO No. | po_number | | Vendor Invoice No. | invoice_numbers (split on commas) |
| Service PO Date | po_date | | Billed Qty | billed_qty |
| Project | project_id | | Billed Value | billed_value |
| Customer PO Reference | customer_po_ref | | Balance Qty | balance_qty |
| Product | item_description | | Balance Value | balance_value |
| PO Qty / Currency / Unit Price | po_qty / currency / unit_price | | | |

**Bigger files in this layout** (thousands of rows, many POs and vendors) work the same way. The reader also copes with:
- title/logo rows above the header (the header row is found automatically in the first 25 rows);
- PO / vendor / date cells merged down several lines (filled down; amounts are never copied);
- blank rows, section rows and **Total / Grand Total** rows (ignored, so totals are not counted twice);
- headers with units, e.g. `Basic PO Value (INR)`; GST split into CGST + SGST / IGST (summed);
- invoice numbers with `/` such as `BIPL/26-27/006`; several per cell separated by `,` `;` `&` or new lines;
- several files or sheets in one upload (identical lines in two files are flagged as DUPLICATE_PO_LINE).

Measured: 10,200 rows (600 POs, 5 vendors) verified in about 9 seconds. The dashboard pages tables
(100 rows a page) and findings (50 at a time).

From the **Product** text the code also reads the rate (`Rs. 3,700/-`), the quantity (`200 Nos.`), the
distance slab (`Upto 75 kms`) and the surcharge (`Beyond 150kms … Rs. 16 per km`).

**Result on the current file** (17 lines, 5 POs, PO value ₹39,58,900, billed ₹4,07,540):
- All arithmetic is consistent: qty × rate, 18% GST, totals, billed values and balances.
- ■ **Medium: PO 1162600105, row 5.** 490 km of "beyond 150 km" surcharge (₹7,840) is billed on a PO
  with no replacement billed. The vendor's 13 replacements in the 150 km slab are on PO 1162501738
  (37.7 extra km each on average). Match each km claim to a site before paying.
- ● **Low: invoice `25260043`.** It does not match the vendor's usual numbering `26-27-BIPL-###`.
  Check that it is a genuine vendor invoice.

## Vendor Audit card (the main page)

One block per vendor, drawn left to right on a single line, with the next vendor below:
**Vendor → POs (Y) → Invoices (X) → Budget (Z) → Checks**. Each PO branches to its own invoices, and the invoice that
takes a PO over its value is marked. The checks column lists these audit assertions:

| Assertion | Fails when |
|---|---|
| POs are within the budget | total PO value > budget (vendor, and each project that has its own budget) |
| Invoices are within the budget | total invoiced > budget |
| Invoices are within each PO | invoices on a PO add up to more than that PO |
| Every billed amount has an invoice and a PO | amount billed with no invoice number, or an invoice for an unknown PO |
| No invoice is claimed twice | same invoice entered twice (review when one invoice is billed on several POs) |
| No invoice is shared with another vendor | two vendors claim the same invoice number for the same amount (review when only the number matches) |
| Claimed invoices exist in the Invoices sheet | only when both are uploaded |
| Quantities, rates, GST and balances add up | any high arithmetic finding on the vendor's PO lines |
| No other audit finding is open | any other high finding (review for medium and low) |

- The verdict is Failed, Review, Incomplete or Passed. A vendor without a budget is never "Passed".
- The claims file has no budget column. Upload a **Budget** sheet with it (Vendor Code, Allocated Budget, optional Project).
- Invoice amounts come from an **Invoices** sheet when there is one, otherwise from Billed Value. Lines that quote several
  invoices give one amount for all of them, so the card shows them together.
- Invoices sheet with a GST column: amounts are before GST. Without it they are taken as including GST.

## Price Comparison page

Every billed line with its prices side by side: **PO price | price in the description | price billed**, then
**should be (billed qty × PO price) | billed | difference**. Mismatches come first. The results come from the checks in
`po_lines.py`. All prices come from the uploaded Excel; the vendor's actual invoice documents are not compared.

## Every rule

| Area | Check code | Severity | What it means |
|---|---|---|---|
| **PO claims** (your file) | LINE_VALUE_MISMATCH | high | Basic PO Value ≠ PO Qty × Unit Price |
| | GST_MISMATCH | medium | GST ≠ 18% (configurable) of basic value |
| | PO_TOTAL_MISMATCH | high | PO Value ≠ Basic + GST |
| | BILLED_VALUE_MISMATCH | high | Billed Value ≠ Billed Qty × Unit Price |
| | BALANCE_QTY_MISMATCH / BALANCE_VALUE_MISMATCH | medium | Balances don't equal ordered − billed |
| | OVER_BILLED_QTY | high | Billed more units than ordered (including billing on a 0-qty line) |
| | OVER_BILLED_VALUE | high | Billed more money than the line's basic value |
| | BILLED_WITHOUT_INVOICE | high | Amount billed but no invoice number |
| | INVOICE_WITHOUT_BILLING | low | Invoice listed, nothing billed |
| | RATE_MISMATCH | high | Unit Price differs from the rate written in the description |
| | DESCRIPTION_QTY_MISMATCH | medium | PO Qty differs from "NN Nos." in the description |
| | DUPLICATE_PO_LINE | medium | Same PO + description + rate twice |
| | PO_HEADER_INCONSISTENT | high | Lines of one PO disagree on vendor/date/project/region |
| | EXTRA_KM_WITHOUT_BASE_SERVICE | high | Beyond-150 km surcharge billed, but the vendor has no 150-km-slab replacement billed on ANY PO |
| | EXTRA_KM_ON_SEPARATE_PO | medium | Surcharge on a PO with no 150-km replacement; the vendor's replacements are on other POs |
| | EXTRA_KM_HIGH_AVERAGE | medium | Extra km per 150-km replacement above the limit (default 100 km), per PO or per vendor |
| | INVOICE_ACROSS_POS | medium | One vendor's invoice number used on several POs |
| **Vendor audit** | INVOICE_ACROSS_VENDORS | high | Two vendors claim the same invoice number for the same amount |
| **PO claims** | INVOICE_FORMAT_INCONSISTENT | low | Invoice number pattern differs from the vendor's usual one |
| **Budget & PO** | DUPLICATE_PO, INVALID_PO_AMOUNT, PO_WITHOUT_BUDGET, BUDGET_EXCEEDED, INVOICED_OVER_BUDGET, BUDGET_NEAR_LIMIT | | POs vs allocated budget per vendor (and project) |
| **Invoices** | DUPLICATE_INVOICE, POSSIBLE_DUPLICATE_INVOICE, INVOICE_UNKNOWN_PO, INVOICE_VENDOR_MISMATCH, INVOICE_BEFORE_PO, INVALID_INVOICE_AMOUNT, EXCESS_INVOICE_CLAIM | | Part invoices summed per PO (duplicates removed) and compared with the PO value |
| **Hardware serials** | SERIAL_CONFLICT, DUPLICATE_SERIAL | | Same serial (ignoring case/spaces/dashes) with different vendor/make/model/site, or billed twice |
| **Replacements** | REPLACEMENT_SAME_SERIAL, REPLACEMENT_MISSING_SERIAL, NEW_SERIAL_NOT_PROCURED, NEW_SERIAL_SITE_MISMATCH, NEW_SERIAL_VENDOR_MISMATCH, NEW_SERIAL_REUSED, OLD_SERIAL_REPLACED_TWICE, RECYCLED_HARDWARE, OLD_SERIAL_NOT_AT_SITE, REPLACEMENT_BEFORE_PO, MISSING_EVIDENCE | | Old→new swap claims checked against the purchase register and installed base |
| **Distance** | DISTANCE_OVERCLAIM, DISTANCE_UNVERIFIED, DISTANCE_ESTIMATED, INVALID_DISTANCE | | Claimed vs verified km; >10% medium, >25% high; estimates from site coordinates if no verified km |
| **Vendor & location** | DUPLICATE_VENDOR_ID, DUPLICATE_VENDOR_NAME, UNKNOWN_VENDOR, INACTIVE_VENDOR_ACTIVITY, UNKNOWN_SITE, SITE_VENDOR_MISMATCH, HARDWARE_UNKNOWN_PO, HARDWARE_VENDOR_MISMATCH, SITE_PROJECT_MISMATCH, INVALID_COORDINATES | | Cross-sheet consistency |
| **Data quality** | MISSING_COLUMNS, MISSING_KEY_FIELD | | Sheet lacks a required column, or a row lacks a key value |

All tolerances (GST %, rounding, distance %, km limit, budget warning %) can be changed per upload
under **Show tolerances** in the dashboard, or as defaults in `backend/app/config.py`.

## Adding more data later

The other areas (budget, separate invoices, serial numbers, replacements, distances, sites) run
automatically as soon as a workbook contains those sheets. Sheets are recognised by name or by their
columns, and headers are matched loosely (`Serial No`, `serial number` and `SN` all work):

| Sheet | Needs at least | Optional |
|---|---|---|
| Vendors | Vendor ID | Vendor Name, Status (Active/Blacklisted…), Region |
| Budget | Vendor ID, Allocated Budget | Project, Fiscal Year |
| Purchase Orders | PO Number, Vendor ID, PO Amount | Project, PO Date, PO Type |
| Invoices | Invoice No, PO Number, Invoice Amount | Vendor ID, Invoice Date |
| Hardware | Serial Number | Vendor ID, PO Number, Manufacturer, Model, Site ID |
| Installed Base | Site ID, Serial Number | (the old hardware at each tower before replacement) |
| Replacements | Site ID, Old Serial, New Serial | Replacement ID, Vendor ID, Replacement Date, Evidence |
| Sites | Site ID | Vendor ID, Project, Latitude, Longitude |
| Distance | Claimed KM | Claim ID, Vendor ID, From Site, To Site, Verified KM, Rate per km |

If your real files use header names the code doesn't recognise, the dashboard's **Sheets read** panel
shows it. Add the header text to `COLUMN_ALIASES` in `backend/app/ingestion.py`.

## What each file does

### backend/app
| File | Purpose |
|---|---|
| `config.py` | Default tolerances (`Settings`), MongoDB URI/database name, severity weights for the vendor risk score |
| `ingestion.py` | Reads every sheet of every uploaded file. Recognises which dataset each sheet is, renames headers to internal names, and cleans the values: IDs trimmed and upper-cased, serials stripped of spaces/dashes, "₹1,00,000"-style amounts turned into numbers, dates parsed day-first. Also reports missing columns and key fields |
| `findings.py` | `finding()` builds the one record shape every rule emits. `to_jsonable()` converts pandas/numpy values so MongoDB and JSON accept them |
| `validators/po_lines.py` | All checks for your PO claimed-details layout (table above), plus the PO summary, line-item and invoice tables |
| `validators/vendor_audit.py` | The Vendor Audit card: budget, POs, invoices, assertions and verdict per vendor |
| `validators/budget_po.py` | Budget allocation vs PO commitments and invoices; budget utilisation table |
| `validators/invoices.py` | Duplicate invoices; invoices matched to POs with `merge()`; cumulative invoice totals per PO with `groupby()` |
| `validators/serials.py` | Duplicate/conflicting hardware serial numbers |
| `validators/replacement.py` | Old→new hardware replacement verification |
| `validators/distance.py` | Claimed vs verified distance, with a haversine estimate from site coordinates |
| `validators/vendor_location.py` | Vendor master, site master and hardware-vs-PO consistency |
| `engine.py` | `run_verification()`: ingestion → every validator → sorted, numbered findings + summary totals + per-vendor risk |
| `storage.py` | `MongoStore`: saves and reads runs, findings, tables and records in MongoDB |
| `report.py` | Builds the downloadable Excel report (Summary, Findings, and one sheet per table, colour-coded) |
| `main.py` | FastAPI endpoints (listed at the top of the file and at `/docs`) |

### backend/tests
`test_verification.py` checks the rules on your real file, on a copy with planted errors, and on the
multi-sheet layout. `test_api.py` covers upload → MongoDB → read back → report → delete.

### frontend/src
| File | Purpose |
|---|---|
| `main.jsx` | Mounts the React app |
| `App.jsx` | App shell: sidebar (pages, collapsed "Previous runs", MongoDB status), top bar (Excel report, delete, light/dark toggle), Line Items page filters, toasts. Always starts on the blank upload screen; results appear only after an upload (or when you reopen a previous run). Clicking the logo returns to the blank screen |
| `pages/PriceComparison.jsx` | PO price, description price and billed price of every billed line, with the difference |
| `pages/VendorAudit.jsx` | The left-to-right drawing: vendor, POs, invoices, budget and checks |
| `pages/Overview.jsx` | KPI cards, "Needs attention" findings, findings-by-check chart, billing progress per PO, sheets read |
| `components/Charts.jsx` | Billing-progress bars per PO and findings-by-check bars, with hover tooltips; click to drill in |
| `components/Findings.jsx` | Findings page: severity filter, category/check filters, search, and expandable cards with evidence |
| `components/UploadPanel.jsx` | Upload dialog and dropzone, plus the tolerance settings with explanations |
| `components/DataTable.jsx` | Sortable, searchable table used by every table page (flagged rows highlighted) |
| `components/Badges.jsx` | Severity/status badges (icon + text) and the billed-% meter |
| `api.js` | All calls to the backend |
| `format.js` | ₹ / Lakh / Crore and % formatting, readable check names, "5 min ago" times |
| `icons.jsx` | Inline SVG icons |
| `styles.css` | All styling: light and dark themes, layout, cards, tables, charts, dialog |
| `../vite.config.js` | Dev server; forwards `/api` to the backend at 127.0.0.1:8000 |
