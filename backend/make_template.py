"""Creates the blank real-data collection workbook.

Run:  python make_template.py      (from the backend folder)
Out:  ../templates/Real_Data_Collection_Template.xlsx

Every data sheet has only headers (no sample rows). The headers are the exact
names the app's ingestion recognises; the "Guide" sheet explains each column.
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

OUT = Path(__file__).resolve().parent.parent / "templates" / "Real_Data_Collection_Template.xlsx"

REQ, OPT = "Required", "Optional"

# sheet -> (purpose, usual source, [(header, required, what to fill, format / example from the PO file)])
SHEETS = {
    "Invoices": (
        "One row per vendor invoice, so part-invoices can be added up per PO and duplicates caught.",
        "Accounts payable / vendor invoice copies / ERP invoice register",
        [
            ("Invoice No", REQ, "Vendor's invoice number exactly as printed", "e.g. 26-27-BIPL-006"),
            ("Service PO No.", REQ, "PO the invoice is billed against", "e.g. 1162501738"),
            ("Vendor Code", REQ, "Vendor code", "e.g. 707504"),
            ("Invoice Date", REQ, "Date on the invoice", "DD-MM-YYYY"),
            ("Invoice Amount", REQ, "Amount claimed, before GST (same basis as Basic PO Value)", "number, no ₹ needed"),
            ("GST", OPT, "GST charged on the invoice", "number"),
        ],
    ),
    "Budget": (
        "Budget allocated to each vendor (per project), to compare with total PO value.",
        "Project finance / budget approval note",
        [
            ("Vendor Code", REQ, "Vendor code", "e.g. 707504"),
            ("Project", OPT, "Project the budget is for; leave blank if one budget per vendor", "e.g. BSNL_TCS"),
            ("Financial Year", OPT, "Financial year of the allocation", "e.g. 2026-27"),
            ("Allocated Budget", REQ, "Approved amount, before GST", "number"),
        ],
    ),
    "Vendors": (
        "Vendor master, to catch unknown, duplicate or blacklisted vendors.",
        "Procurement / vendor registration master",
        [
            ("Vendor Code", REQ, "Vendor code", "e.g. 707504"),
            ("Vendor Name", OPT, "Registered name", "e.g. Bujjamma Infra Pvt Ltd"),
            ("Vendor Status", OPT, "Active / Inactive / Blocked / Blacklisted", "text"),
            ("Region", OPT, "Region the vendor serves", "e.g. South"),
        ],
    ),
    "Sites": (
        "Site (tower) master, plus each warehouse as its own row, so distances can be checked from coordinates.",
        "Customer site database / network planning / GIS",
        [
            ("Site ID", REQ, "Site or tower ID; also add one row per warehouse (e.g. WH-BLR)", "text"),
            ("Site Name", OPT, "Site name", "text"),
            ("Circle", OPT, "Telecom circle / state", "AP / TS / KT / TN"),
            ("Project", OPT, "Project the site belongs to", "e.g. BSNL_TCS"),
            ("Vendor Code", OPT, "Vendor assigned to the site", "e.g. 707504"),
            ("Latitude", OPT, "Decimal degrees (needed for distance estimates)", "e.g. 12.9716"),
            ("Longitude", OPT, "Decimal degrees", "e.g. 77.5946"),
        ],
    ),
    "Hardware": (
        "Every new unit (RRH) issued to or supplied by the vendor, by serial number.",
        "Warehouse issue / dispatch register, material receipt (GRN) records",
        [
            ("Serial Number", REQ, "Serial of the NEW unit", "as printed on the unit"),
            ("Vendor Code", OPT, "Vendor it was issued to", "e.g. 707504"),
            ("Service PO No.", OPT, "PO it was issued / billed under", "e.g. 1162501738"),
            ("Manufacturer", OPT, "Make", "text"),
            ("Model", OPT, "Model", "text"),
            ("Site ID", OPT, "Site it was issued for", "text"),
            ("Install Date", OPT, "Date installed", "DD-MM-YYYY"),
        ],
    ),
    "Installed Base": (
        "The OLD unit at each site before the swap, to prove the removed serial was really there.",
        "Customer network inventory / NMS export",
        [
            ("Site ID", REQ, "Site ID", "text"),
            ("Serial Number", REQ, "Serial of the unit installed BEFORE replacement", "as printed on the unit"),
        ],
    ),
    "Replacements": (
        "One row per RRH swap the vendor claims (the work the PO pays for).",
        "Vendor closure report / ATP / work-order system",
        [
            ("Work Order", OPT, "Work order or ticket number of the swap", "text"),
            ("Vendor Code", OPT, "Vendor who did it", "e.g. 707504"),
            ("Service PO No.", OPT, "PO it is billed under", "e.g. 1162502034"),
            ("Site ID", REQ, "Site where the swap was done", "text"),
            ("Old Serial", REQ, "Serial removed", "as printed on the unit"),
            ("New Serial", REQ, "Serial installed", "as printed on the unit"),
            ("Replacement Date", OPT, "Date of swap", "DD-MM-YYYY"),
            ("Evidence", OPT, "Photo / ATP document reference", "file name or link"),
        ],
    ),
    "Distance": (
        "One row per trip / distance claim, with the distance the vendor claimed and the real one.",
        "Vendor claim sheet + measured route (Google Maps / GIS) or site coordinates",
        [
            ("Claim ID", OPT, "Work order or claim number", "text"),
            ("Vendor Code", OPT, "Vendor", "e.g. 707504"),
            ("From Site", OPT, "Warehouse ID (must exist in Sites to estimate from coordinates)", "e.g. WH-BLR"),
            ("To Site", OPT, "Site ID", "text"),
            ("Claimed KM", REQ, "One-way km the vendor claimed", "number"),
            ("Verified KM", OPT, "Measured one-way km; leave blank to estimate from coordinates", "number"),
            ("Rate per km", OPT, "₹ per km paid (e.g. 16 for beyond-150 km)", "number"),
        ],
    ),
}

HEAD_FILL = PatternFill("solid", fgColor="1F3A5F")
REQ_FILL = PatternFill("solid", fgColor="FDE2E2")
WHITE = Font(bold=True, color="FFFFFF")


def build(path: Path = OUT) -> Path:
    wb = Workbook()
    g = wb.active
    g.title = "Guide"
    g.append(["Real data collection template: vendor verification"])
    g["A1"].font = Font(bold=True, size=14)
    g.append(["Fill one sheet per record type with REAL records only. Keep the header row as it is. "
              "Red headers are required. Delete sheets you have no data for. Upload the file in the dashboard "
              "together with the PO claimed-details file."])
    g.append([])
    g.append(["Sheet", "Column", "Required?", "What to fill", "Format", "Why / usual source"])
    for c in g[4]:
        c.fill, c.font = HEAD_FILL, WHITE
    for sheet, (purpose, source, cols) in SHEETS.items():
        for i, (head, req, what, fmt) in enumerate(cols):
            g.append([sheet if i == 0 else "", head, req, what, fmt,
                      f"{purpose} Source: {source}" if i == 0 else ""])
            if req == REQ:
                g.cell(g.max_row, 3).fill = REQ_FILL
    for col, w in zip("ABCDEF", (16, 18, 11, 58, 28, 70)):
        g.column_dimensions[col].width = w
    for row in g.iter_rows(min_row=5):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    g["A2"].alignment = Alignment(wrap_text=True)
    g.merge_cells("A2:F2")
    g.row_dimensions[2].height = 45

    for sheet, (_, _, cols) in SHEETS.items():
        ws = wb.create_sheet(sheet)
        ws.append([c[0] for c in cols])
        for i, (head, req, _, _) in enumerate(cols, 1):
            cell = ws.cell(1, i)
            cell.font = WHITE if req == OPT else Font(bold=True, color="9B1C1C")
            cell.fill = HEAD_FILL if req == OPT else REQ_FILL
            ws.column_dimensions[get_column_letter(i)].width = max(len(head) + 6, 16)
        ws.freeze_panes = "A2"

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    print(build())
