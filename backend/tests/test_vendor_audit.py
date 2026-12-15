"""Vendor audit card: budget (Z) -> POs (Y) -> invoices (X), one vendor at a time."""
import io
from datetime import datetime

import pandas as pd
import pytest
from openpyxl import load_workbook

from app.engine import run_verification
from app.report import build_report
from tests.test_verification import HEADERS, REAL_FILE, checks, line, xlsx

DAY = datetime(2026, 4, 1)


def claims(*rows) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=HEADERS)


def vline(vendor, name, po, qty, inv=None, bqty=0, project="P1", **over):
    return line(po, DAY, "Upto 25kms at Rs. 1,000/-", qty, 1000, inv, bqty,
                **{"Vendor Code": vendor, "Vendor Name": name, "Project": project, **over})


def budget(*rows) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(("Vendor Code", "Project", "Allocated Budget"), r)) for r in rows])


def run(**sheets):
    res = run_verification([("audit.xlsx", xlsx(sheets))])
    cards = {c["vendor_id"]: c for c in res["tables"]["vendor_audit"]}
    status = {v: {a["key"]: a["status"] for a in c["assertions"]} for v, c in cards.items()}
    return res, cards, status


@pytest.mark.skipif(not REAL_FILE.exists(), reason="real PO claims file not present")
def test_real_file_card():
    res = run_verification([(REAL_FILE.name, REAL_FILE.read_bytes())])
    (card,) = res["tables"]["vendor_audit"]
    assert (card["po_count"], card["po_value"], card["invoiced"], card["invoice_count"]) == (5, 3355000, 407540, 6)
    st = {a["key"]: a["status"] for a in card["assertions"]}
    assert card["budget"] is None and st["PO_WITHIN_BUDGET"] == st["INVOICES_WITHIN_BUDGET"] == "NOT_CHECKED"
    assert card["verdict"] == "REVIEW"
    pos = {r["po_number"]: r for r in res["tables"]["vendor_audit_pos"]}
    # Three invoices billed on the same lines: one shared amount, never split by guesswork.
    assert [(len(b["numbers"]), b["amount"]) for b in pos["1162501738"]["bills"]] == [(3, 160500), (1, 64400)]
    # What the tree shows adds up to the totals on the card.
    assert sum(b["amount"] for r in pos.values() for b in r["bills"]) == card["invoiced"]


def test_invoices_over_po_and_over_budget():
    """The notebook example: PO is 20, its invoices add up to 21, and the total passes the budget."""
    res, cards, st = run(
        Claims=claims(vline(1, "Alpha", "PO1", 20), vline(1, "Alpha", "PO2", 5)),
        Invoices=pd.DataFrame([
            {"Vendor Code": 1, "Invoice Number": "A1", "PO Number": "PO1", "Invoice Amount": 11800},
            {"Vendor Code": 1, "Invoice Number": "A2", "PO Number": "PO1", "Invoice Amount": 12980}]),
        Budget=budget((1, "P1", 20500)))
    c = cards["1"]
    assert c["po_value"] == 29500 and c["invoiced"] == 24780 and c["amount_basis"] == "with GST"
    assert st["1"]["INVOICES_WITHIN_PO"] == "FAIL" and st["1"]["INVOICES_WITHIN_BUDGET"] == "FAIL"
    assert st["1"]["PO_WITHIN_BUDGET"] == "FAIL" and c["verdict"] == "FAILED"
    f = checks(res)
    assert f["EXCESS_INVOICE_CLAIM"][0]["details"]["excess"] == 1180      # 24,780 - 20,000 x 1.18
    assert f["INVOICED_OVER_BUDGET"][0]["details"]["excess"] == 500          # 24,780 / 1.18 - 20,500
    assert len(f["BUDGET_EXCEEDED"]) == 1
    po1 = next(r for r in res["tables"]["vendor_audit_pos"] if r["po_number"] == "PO1")
    assert po1["status"] == "EXCEEDED" and po1["remaining"] == -1180


def test_invoice_gst_basis():
    """22,000 against a PO of 20,000 (23,600 with GST) must not slip through."""
    def po_check(invoice):
        _, cards, st = run(Claims=claims(vline(1, "Alpha", "PO1", 20)), Invoices=pd.DataFrame([
            {"Vendor Code": 1, "Invoice No": "A1", "Service PO No.": "PO1", **invoice}]))
        return cards["1"]["amount_basis"], st["1"]["INVOICES_WITHIN_PO"]
    assert po_check({"Invoice Amount": 22000, "GST": 3960}) == ("before GST", "FAIL")  # sheet states the GST
    assert po_check({"Invoice Amount": 22000}) == ("with GST", "REVIEW")               # not stated: ask
    assert po_check({"Invoice Amount": 20000, "GST": 3600}) == ("before GST", "PASS")


def test_clean_vendor_passes_only_with_a_budget():
    rows = claims(vline(1, "Alpha", "PO1", 20, "A1", 10))
    _, cards, st = run(Claims=rows, Budget=budget((1, "P1", 50000)))
    assert cards["1"]["verdict"] == "PASSED" and set(st["1"].values()) == {"PASS"}
    assert cards["1"]["budget_left"] == 40000
    res, cards, _ = run(Claims=rows)
    assert cards["1"]["verdict"] == "INCOMPLETE" and res["findings"] == []


def test_budget_edge_cases():
    # 20,000 before GST, 23,600 with GST, budget 22,000: nobody said which one it is, so ask.
    _, cards, st = run(Claims=claims(vline(1, "Alpha", "PO1", 20)), Budget=budget((1, "P1", 22000)))
    assert st["1"]["PO_WITHIN_BUDGET"] == "REVIEW"
    # The vendor total fits, but one project is over its own budget.
    res, _, st = run(Claims=claims(vline(1, "Alpha", "PO1", 20), vline(1, "Alpha", "PO2", 5, project="P2")),
                     Budget=budget((1, "P1", 10000), (1, "P2", 90000)))
    assert st["1"]["PO_WITHIN_BUDGET"] == "FAIL"
    (f,) = checks(res)["BUDGET_EXCEEDED"]
    assert f["details"]["project_id"] == "P1" and f["details"]["excess"] == 10000
    # A Budget sheet that forgets a vendor.
    res, _, st = run(Claims=claims(vline(1, "Alpha", "PO1", 20), vline(2, "Beta", "PO2", 5)),
                     Budget=budget((1, "P1", 90000)))
    assert st["2"]["PO_WITHIN_BUDGET"] == "NOT_CHECKED"
    assert [f["vendor_id"] for f in checks(res)["PO_WITHOUT_BUDGET"]] == ["2"]


def test_same_invoice_under_two_vendors_and_two_pos():
    """The circled AAA: one invoice number on POs that belong to different vendors."""
    res, _, st = run(Claims=claims(
        vline(1, "Alpha", "PO1", 20, "AAA", 4), vline(2, "Beta", "PO2", 20, "AAA", 4),       # same amount
        vline(3, "Gamma", "PO3", 20, "INV-1", 2), vline(4, "Delta", "PO4", 20, "INV-1", 3),  # coincidence?
        vline(5, "Eta", "PO5", 20, "E1", 2), vline(5, "Eta", "PO6", 20, "E1", 2)))           # two POs
    assert st["1"]["NOT_SHARED_WITH_VENDOR"] == st["2"]["NOT_SHARED_WITH_VENDOR"] == "FAIL"
    assert st["3"]["NOT_SHARED_WITH_VENDOR"] == "REVIEW"
    assert st["5"]["NO_DUPLICATE_INVOICE"] == "REVIEW" and st["1"]["NO_DUPLICATE_INVOICE"] == "PASS"
    (f,) = checks(res)["INVOICE_ACROSS_VENDORS"]
    assert f["entity_id"] == "AAA" and f["details"]["vendors"] == ["1", "2"]
    bill = next(r for r in res["tables"]["vendor_audit_pos"] if r["po_number"] == "PO1")["bills"][0]
    assert bill["other_vendors"] == ["2"]


def test_missing_links_are_failures():
    res, cards, st = run(
        Claims=claims(vline(1, "Alpha", "PO1", 20, "A1, A9", 4), vline(2, "Beta", "PO2", 20, None, 4)),
        Invoices=pd.DataFrame([
            {"Vendor Code": 1, "Invoice Number": "A1", "PO Number": "PO1", "Invoice Amount": 1180},
            {"Vendor Code": 1, "Invoice Number": "A1", "PO Number": "PO1", "Invoice Amount": 1180},
            {"Vendor Code": 1, "Invoice Number": "A3", "PO Number": "PO77", "Invoice Amount": 500}]))
    assert st["1"]["CLAIMS_MATCH_INVOICES"] == "FAIL"     # A9 was claimed but never invoiced
    assert st["1"]["NO_DUPLICATE_INVOICE"] == "FAIL"      # A1 is entered twice
    assert st["1"]["INVOICE_AND_PO_KNOWN"] == "FAIL"      # PO77 does not exist
    assert checks(res)["INVOICE_UNKNOWN_PO"][0]["details"]["po_number"] == "PO77"
    assert st["2"]["INVOICE_AND_PO_KNOWN"] == "FAIL"      # billed without an invoice number
    unknown = next(r for r in res["tables"]["vendor_audit_pos"] if r["status"] == "UNKNOWN_PO")
    assert unknown["bills"][0]["po"] == "PO77"            # the card names the PO it quotes
    assert cards["1"]["invoiced"] == 2860                 # every claim counts, the repeat included


def test_report_has_vendor_audit_sheet():
    res, *_ = run(Claims=claims(vline(1, "Alpha", "PO1", 20, "A1", 10)), Budget=budget((1, "P1", 5000)))
    doc = {"run_id": "x", "created_at": "now", "files": ["a.xlsx"], "summary": res["summary"]}
    ws = load_workbook(io.BytesIO(build_report(doc, res["findings"], res["tables"])))["Vendor Audit"]
    rows = list(ws.iter_rows(values_only=True))
    assert len(rows) == 9 and "FAIL" in {r[8] for r in rows[1:]}
