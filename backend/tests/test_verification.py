"""Run with:  python -m pytest -q   (from the backend folder)"""
from __future__ import annotations

import io
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from app.engine import run_verification

REAL_FILE = Path(os.getenv("PO_CLAIMS_FILE", r"C:\Users\DELL\Downloads\Bujjamma_PO_Claimed details.xlsx"))

HEADERS = ["Vendor Code", "Vendor Name", "Region", "Service PO No.", "Service PO Date", "Project",
           "Customer PO Reference", "Product", "PO Qty", "Currency", "Unit Price", "Basic PO Value", "GST",
           "PO Value", "Vendor Invoice No.", "Billed Qty", "Billed Value", "Balance Qty", "Balance Value"]
D25 = "One RRH swap, logistics upto 25 kms. 10.  Upto 25kms - 200 Nos. at Rs. 3,700/-."
D150 = "One RRH swap, logistics upto 150 kms. 10.  Upto 150 kms - 30 Nos. at Rs. 5,800/-."
DKM = " 20. Beyond 150kms - additional charges at Rs. 16 per km."


def xlsx(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, index=False)
    return buf.getvalue()


def line(po, date, desc, qty, price, inv=None, bqty=0, **over):
    basic = qty * price
    row = {"Vendor Code": 707504, "Vendor Name": "Bujjamma Infra Pvt Ltd", "Region": "South",
           "Service PO No.": po, "Service PO Date": date, "Project": "BSNL_TCS", "Customer PO Reference": "BSNL_TCS",
           "Product": desc, "PO Qty": qty, "Currency": "INR", "Unit Price": price, "Basic PO Value": basic,
           "GST": basic * 0.18, "PO Value": basic * 1.18, "Vendor Invoice No.": inv, "Billed Qty": bqty,
           "Billed Value": bqty * price, "Balance Qty": qty - bqty, "Balance Value": basic - bqty * price}
    row.update(over)
    return row


def checks(result) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in result["findings"]:
        out.setdefault(f["check"], []).append(f)
    return out


# --------------------------------------------------------------------------- #
# The user's real file
# --------------------------------------------------------------------------- #

@pytest.mark.skipif(not REAL_FILE.exists(), reason="real PO claims file not present")
def test_real_file():
    res = run_verification([(REAL_FILE.name, REAL_FILE.read_bytes())])
    assert res["datasets"] == {"po_lines": 17}
    c = checks(res)
    assert set(c) == {"EXTRA_KM_ON_SEPARATE_PO", "INVOICE_FORMAT_INCONSISTENT"}
    km = c["EXTRA_KM_ON_SEPARATE_PO"][0]
    assert km["severity"] == "medium" and km["details"]["po_number"] == "1162600105"
    assert km["details"]["extra_km"] == 490 and km["details"]["base_replacements_other_pos"] == 13
    assert km["details"]["other_pos"] == ["1162501738"]
    assert c["INVOICE_FORMAT_INCONSISTENT"][0]["entity_id"] == "25260043"
    t = res["summary"]["totals"]
    assert (t["purchase_orders"], t["po_basic_value"], t["po_value"], t["billed_value"]) == \
        (5, 3355000.0, 3958900.0, 407540.0)


# --------------------------------------------------------------------------- #
# Same layout with planted errors: every PO-claim rule must fire
# --------------------------------------------------------------------------- #

def test_po_claim_rules_fire():
    d1, d2 = datetime(2026, 2, 4), datetime(2026, 3, 22)
    rows = [
        line("PO1", d1, D25, 200, 3700, "26-27-BIPL-001", 23),                       # clean
        line("PO1", d1, D150, 30, 5800, "26-27-BIPL-002", 10, **{"Basic PO Value": 170000}),  # value wrong
        line("PO1", d1, D25, 200, 3700, "26-27-BIPL-003", 5),                        # duplicate of row 2
        line("PO2", d2, D25, 50, 3700, "26-27-BIPL-004", 60),                        # over-billed qty
        line("PO2", d2, D150, 30, 5800, None, 4),                                    # billed, no invoice
        line("PO2", d2, D150, 30, 6000, "26-27-BIPL-005", 0),                        # rate != description
        line("PO2", d2, D25, 75, 3700, "26-27-BIPL-001"),                            # desc qty 200 != 75; invoice on 2 POs
        line("PO2", datetime(2026, 3, 23), DKM, 500, 16, "26-27-BIPL-006", 490,      # header date differs
             **{"GST": 999}),                                                        # GST wrong
        line("PO3", d2, D150, 10, 5800, "X99", 1),                                   # odd invoice format
        line("PO3", d2, DKM, 500, 16, "26-27-BIPL-007", 400),                        # 400 km for 1 replacement
        line("PO4", d2, D25, 10, 3700, None, 2, **{"Billed Value": 9999}),          # billed value wrong
    ]
    res = run_verification([("claims.xlsx", xlsx({"Sheet1": pd.DataFrame(rows, columns=HEADERS)}))])
    c = checks(res)
    for code in ["LINE_VALUE_MISMATCH", "PO_TOTAL_MISMATCH", "BALANCE_VALUE_MISMATCH", "DUPLICATE_PO_LINE",
                 "OVER_BILLED_QTY", "OVER_BILLED_VALUE", "BILLED_WITHOUT_INVOICE", "RATE_MISMATCH",
                 "DESCRIPTION_QTY_MISMATCH", "INVOICE_ACROSS_POS", "GST_MISMATCH", "PO_HEADER_INCONSISTENT",
                 "INVOICE_FORMAT_INCONSISTENT", "EXTRA_KM_HIGH_AVERAGE", "BILLED_VALUE_MISMATCH"]:
        assert code in c, f"{code} not raised"
    assert c["OVER_BILLED_QTY"][0]["details"]["excess_qty"] == 10
    assert c["INVOICE_ACROSS_POS"][0]["entity_id"] == "26-27-BIPL-001"
    avg = {f["details"]["po_number"]: f["details"]["avg_extra_km"] for f in c["EXTRA_KM_HIGH_AVERAGE"]}
    assert avg == {"PO2": 122.5, "PO3": 400}  # 490 km / 4 and 400 km / 1 replacements
    assert c["RATE_MISMATCH"][0]["details"]["description_rate"] == 5800
    assert c["INVOICE_FORMAT_INCONSISTENT"][0]["entity_id"] == "X99"
    assert "EXTRA_KM_WITHOUT_BASE_SERVICE" not in c  # PO2 has 150-km replacements billed
    clean = [r for r in res["tables"]["po_line_items"] if r["excel_row"] == 2][0]
    assert clean["status"] == "OK"


# --------------------------------------------------------------------------- #
# Multi-sheet layout: budgets, invoices, serials, replacements, distances, sites
# --------------------------------------------------------------------------- #

def test_multi_sheet_rules_fire():
    sheets = {
        "Vendors": pd.DataFrame([
            {"Vendor ID": "V1", "Vendor Name": "Alpha Telecom Pvt Ltd", "Status": "Active"},
            {"Vendor ID": "V2", "Vendor Name": "Beta Infra", "Status": "Blacklisted"},
            {"Vendor ID": "V3", "Vendor Name": "Alpha Telecom Private Limited", "Status": "Active"},
        ]),
        "Budget": pd.DataFrame([
            {"Vendor ID": "V1", "Project": "P1", "Allocated Budget": "1,00,000"},
            {"Vendor ID": "V2", "Project": "P1", "Allocated Budget": 50000},
        ]),
        "Purchase Orders": pd.DataFrame([
            {"PO Number": "PO-1", "Vendor ID": "V1", "Project": "P1", "PO Date": "01/04/2025", "PO Amount": 80000},
            {"PO Number": "PO-2", "Vendor ID": "V1", "Project": "P1", "PO Date": "05/04/2025", "PO Amount": 40000},
            {"PO Number": "PO-3", "Vendor ID": "V2", "Project": "P1", "PO Date": "10/04/2025", "PO Amount": 20000},
            {"PO Number": "PO-3", "Vendor ID": "V2", "Project": "P1", "PO Date": "10/04/2025", "PO Amount": 20000},
            {"PO Number": "PO-9", "Vendor ID": "V9", "Project": "P2", "PO Date": "10/04/2025", "PO Amount": 5000},
        ]),
        "Invoices": pd.DataFrame([
            {"Invoice No": "I-1", "PO Number": "PO-1", "Vendor ID": "V1", "Invoice Date": "02/05/2025", "Invoice Amount": 50000},
            {"Invoice No": "I-2", "PO Number": "PO-1", "Vendor ID": "V1", "Invoice Date": "03/05/2025", "Invoice Amount": 40000},
            {"Invoice No": "I-2", "PO Number": "PO-1", "Vendor ID": "V1", "Invoice Date": "03/05/2025", "Invoice Amount": 40000},
            {"Invoice No": "I-3", "PO Number": "PO-2", "Vendor ID": "V2", "Invoice Date": "01/03/2025", "Invoice Amount": 1000},
            {"Invoice No": "I-4", "PO Number": "PO-X", "Vendor ID": "V1", "Invoice Date": "01/06/2025", "Invoice Amount": 700},
            {"Invoice No": "I-5", "PO Number": "PO-3", "Vendor ID": "V2", "Invoice Date": "01/06/2025", "Invoice Amount": 900},
            {"Invoice No": "I-6", "PO Number": "PO-3", "Vendor ID": "V2", "Invoice Date": "01/06/2025", "Invoice Amount": 900},
        ]),
        "Sites": pd.DataFrame([
            {"Site ID": "S1", "Vendor ID": "V1", "Project": "P1", "Latitude": 12.97, "Longitude": 77.59},
            {"Site ID": "S2", "Vendor ID": "V1", "Project": "P2", "Latitude": 13.08, "Longitude": 80.27},
            {"Site ID": "S3", "Vendor ID": "V1", "Project": "P1", "Latitude": 12.30, "Longitude": 76.64},
        ]),
        "Hardware": pd.DataFrame([
            {"Serial Number": "SN-100", "Vendor ID": "V1", "PO Number": "PO-1", "Manufacturer": "Nokia", "Model": "RRH-A", "Site ID": "S1"},
            {"Serial Number": "sn 100", "Vendor ID": "V1", "PO Number": "PO-2", "Manufacturer": "Ericsson", "Model": "RRH-A", "Site ID": "S1"},
            {"Serial Number": "SN-200", "Vendor ID": "V1", "PO Number": "PO-1", "Manufacturer": "Nokia", "Model": "RRH-B", "Site ID": "S2"},
            {"Serial Number": "SN-300", "Vendor ID": "V2", "PO Number": "PO-1", "Manufacturer": "Nokia", "Model": "RRH-B", "Site ID": "S9"},
            {"Serial Number": "SN-400", "Vendor ID": "V1", "PO Number": "PO-1", "Manufacturer": "Nokia", "Model": "RRH-B", "Site ID": "S3"},
        ]),
        "Installed Base": pd.DataFrame([
            {"Site ID": "S1", "Serial Number": "OLD-1"}, {"Site ID": "S3", "Serial Number": "OLD-3"},
        ]),
        "Replacements": pd.DataFrame([
            {"Replacement ID": "R1", "Vendor ID": "V1", "Site ID": "S3", "Old Serial": "OLD-3", "New Serial": "SN-400", "Replacement Date": "10/05/2025", "Evidence": "IMG1"},
            {"Replacement ID": "R2", "Vendor ID": "V1", "Site ID": "S1", "Old Serial": "OLD-1", "New Serial": "SN-200", "Replacement Date": "10/05/2025", "Evidence": None},
            {"Replacement ID": "R3", "Vendor ID": "V1", "Site ID": "S1", "Old Serial": "OLD-X", "New Serial": "SN-999", "Replacement Date": "10/05/2025", "Evidence": "IMG3"},
            {"Replacement ID": "R4", "Vendor ID": "V1", "Site ID": "S3", "Old Serial": "SN-777", "New Serial": "SN-777", "Replacement Date": "10/05/2025", "Evidence": "IMG4"},
            {"Replacement ID": "R5", "Vendor ID": "V1", "Site ID": "S1", "Old Serial": "SN-200", "New Serial": "OLD-1", "Replacement Date": "10/05/2025", "Evidence": "IMG5"},
        ]),
        "Distance": pd.DataFrame([
            {"Claim ID": "D1", "Vendor ID": "V1", "From Site": "S1", "To Site": "S3", "Claimed KM": 150, "Verified KM": 140, "Rate per km": 16},
            {"Claim ID": "D2", "Vendor ID": "V1", "From Site": "S1", "To Site": "S3", "Claimed KM": 200, "Verified KM": 140, "Rate per km": 16},
            {"Claim ID": "D3", "Vendor ID": "V1", "From Site": "S1", "To Site": "S2", "Claimed KM": 600, "Verified KM": None, "Rate per km": 16},
            {"Claim ID": "D4", "Vendor ID": "V1", "From Site": "S1", "To Site": "S8", "Claimed KM": 90, "Verified KM": None, "Rate per km": 16},
        ]),
    }
    res = run_verification([("vendor_data.xlsx", xlsx(sheets))])
    c = checks(res)
    expected = [
        "DUPLICATE_PO", "BUDGET_EXCEEDED", "PO_WITHOUT_BUDGET",                        # budget & PO
        "DUPLICATE_INVOICE", "POSSIBLE_DUPLICATE_INVOICE", "INVOICE_UNKNOWN_PO",       # invoices
        "INVOICE_VENDOR_MISMATCH", "INVOICE_BEFORE_PO", "EXCESS_INVOICE_CLAIM",
        "SERIAL_CONFLICT",                                                             # serials
        "NEW_SERIAL_NOT_PROCURED", "NEW_SERIAL_SITE_MISMATCH", "REPLACEMENT_SAME_SERIAL",  # replacements
        "RECYCLED_HARDWARE", "OLD_SERIAL_NOT_AT_SITE", "MISSING_EVIDENCE",
        "DISTANCE_OVERCLAIM", "DISTANCE_ESTIMATED", "DISTANCE_UNVERIFIED",             # distance
        "DUPLICATE_VENDOR_NAME", "UNKNOWN_VENDOR", "INACTIVE_VENDOR_ACTIVITY",         # vendor & location
        "UNKNOWN_SITE", "HARDWARE_VENDOR_MISMATCH", "SITE_PROJECT_MISMATCH",
    ]
    missing = [e for e in expected if e not in c]
    assert not missing, f"not raised: {missing}"

    # Exact values
    exc = c["EXCESS_INVOICE_CLAIM"][0]
    assert exc["entity_id"] == "PO-1" and exc["details"]["excess"] == 10000  # 50k + 40k (dup ignored) vs 80k
    assert c["DUPLICATE_INVOICE"][0]["details"]["duplicate_amount"] == 40000
    d2 = [f for f in c["DISTANCE_OVERCLAIM"] if f["entity_id"] == "D2"][0]
    assert d2["severity"] == "high" and d2["details"]["excess_amount"] == 960  # 60 km x 16
    assert not [f for f in c["DISTANCE_OVERCLAIM"] if f["entity_id"] == "D1"]  # 7.1% is inside tolerance
    assert c["SERIAL_CONFLICT"][0]["entity_id"] == "SN100"  # "SN-100" and "sn 100" are one unit
    status = {r["replacement_id"]: r["verification"] for r in res["tables"]["replacement_status"]}
    assert status["R1"] == "VERIFIED" and status["R3"] == "FLAGGED"
    budget = {r["vendor_id"]: r for r in res["tables"]["budget_utilization"]}
    assert budget["V1"]["po_committed"] == 120000 and budget["V1"]["status"] == "EXCEEDED"


def test_unrecognised_sheet_is_reported():
    res = run_verification([("x.xlsx", xlsx({"Notes": pd.DataFrame({"foo": [1], "bar": [2]})}))])
    assert res["datasets"] == {}
    assert res["sheets"][0]["note"].endswith("skipped")


# --------------------------------------------------------------------------- #
# Real-world export quirks in the PO claimed-details layout
# --------------------------------------------------------------------------- #

def messy_export() -> bytes:
    """Same 19-column layout, written the way ERP/Excel exports often are."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Claims Apr-26"
    heads = ["Vendor Code", "Vendor Name", "Region", "Service PO No.", "Service PO Date", "Project",
             "Customer PO Reference", "Product", "PO Qty", "Currency", "Unit Price", "Basic PO Value (INR)",
             "CGST", "SGST", "PO Value (INR)", "Vendor Invoice No.", "Billed Qty", "Billed Value",
             "Balance Qty", "Balance Value"]
    ws.append(["Bujjamma Infra - PO Claimed Details"])                      # row 1: title
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(heads))
    ws.append([])                                                            # row 2: blank
    ws.append(heads)                                                         # row 3: header

    def row(vc, vn, po, desc, q, price, inv, b):
        basic = q * price
        return [vc, vn, "South", po, datetime(2026, 7, 1), "BSNL_TCS", "BSNL_TCS", desc, q, "INR", price,
                basic, basic * 0.09, basic * 0.09, basic * 1.18, inv, b, b * price, q - b, basic - b * price]

    ws.append(row(707504, "Bujjamma Infra Pvt Ltd", 1162700001,
                  "Upto 25kms - 100 Nos. at INR 3,700/-", 100, 3700, "BIPL/26-27/010", 10))   # row 4
    ws.append(row(None, None, None, "Upto 75 kms - 50 Nos. at Rs. 4,600/-", 50, 4600, "BIPL/26-27/011", 5))
    ws.append(row(None, None, None, "Upto 150 kms - 20 Nos. at Rs. 5,800/-", 20, 5800, "INV-1", 2))   # row 6
    for col in (1, 2, 3, 4, 5, 6, 7):                                        # PO header merged down rows 4-6
        ws.merge_cells(start_row=4, start_column=col, end_row=6, end_column=col)
    ws.append([])                                                            # row 7: blank
    ws.append(row(800100, "Other Infra", 1162700002,
                  "Upto 25kms - 10 Nos. at Rs. 3,700/-", 10, 3700, "INV-1", 1))                # row 8
    total = ["", "Grand Total"] + [""] * 6 + [180, "", "", 753000, 67770, 67770, 888540, "", 18, 75300, 162, 677700]
    ws.append(total)                                                         # row 9: total row
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_messy_export_is_read_correctly():
    res = run_verification([("claims_apr.xlsx", messy_export())])
    sheet = res["sheets"][0]
    assert sheet["dataset"] == "po_lines" and sheet["header_row"] == 3 and sheet["rows"] == 4
    assert "1 total row(s) ignored" in sheet["note"] and "merged cells filled down" in sheet["note"]
    assert res["findings"] == [], [f["message"] for f in res["findings"]]   # every line is correct

    lines = {r["excel_row"]: r for r in res["tables"]["po_line_items"]}
    assert sorted(lines) == [4, 5, 6, 8]                       # true Excel rows, blank/total skipped
    assert {lines[r]["po_number"] for r in (4, 5, 6)} == {"1162700001"}   # merged PO filled down
    assert lines[4]["desc_rate"] == 3700                       # "INR 3,700" read
    assert lines[4]["invoice_list"] == "BIPL/26-27/010"        # "/" kept inside the number
    t = res["summary"]["totals"]
    assert t["po_value"] == 888540 and t["billed_value"] == 75300   # Grand Total row not double-counted
    inv = {(r["vendor_id"], r["invoice_number"]) for r in res["tables"]["invoice_summary"]}
    assert ("707504", "INV-1") in inv and ("800100", "INV-1") in inv   # same number, two vendors: no clash


def test_same_lines_in_two_files_are_flagged():
    data = messy_export()
    res = run_verification([("a.xlsx", data), ("b.xlsx", data)])
    dups = [f for f in res["findings"] if f["check"] == "DUPLICATE_PO_LINE"]
    assert len(dups) == 4 and all("of a.xlsx" in f["message"] for f in dups)
