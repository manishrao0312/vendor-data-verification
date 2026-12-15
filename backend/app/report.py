"""Builds the downloadable Excel verification report with openpyxl."""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
SEVERITY_FILL = {
    "high": PatternFill("solid", fgColor="F8D0D0"),
    "medium": PatternFill("solid", fgColor="FBE3D3"),
    "low": PatternFill("solid", fgColor="FFF2C6"),
}
STATUS_FILL = {"FLAGGED": SEVERITY_FILL["high"], "EXCESS": SEVERITY_FILL["high"],
               "EXCEEDED": SEVERITY_FILL["high"], "HIGH_DEVIATION": SEVERITY_FILL["high"],
               "FAIL": SEVERITY_FILL["high"], "REVIEW": SEVERITY_FILL["medium"],
               "DEVIATION": SEVERITY_FILL["medium"], "NEAR_LIMIT": SEVERITY_FILL["low"]}

def vendor_audit_rows(cards: list[dict]) -> list[dict]:
    """One Excel row per vendor and assertion."""
    return [{"vendor_id": c["vendor_id"], "vendor_name": c["vendor_name"], "verdict": c["verdict"],
             "budget": c["budget"], "po_value": c["po_value"], "invoiced": c["invoiced"],
             "amount_basis": c["amount_basis"], "assertion": a["title"], "status": a["status"], "detail": a["detail"]}
            for c in cards for a in c["assertions"]]


TABLE_SHEETS = [
    ("po_summary", "PO Summary"),
    ("po_line_items", "PO Line Items"),
    ("invoice_summary", "Invoices"),
    ("budget_utilization", "Budget Utilization"),
    ("po_reconciliation", "PO Reconciliation"),
    ("serial_duplicates", "Serial Duplicates"),
    ("replacement_status", "Replacements"),
    ("distance_verification", "Distance"),
    ("vendor_risk", "Vendor Risk"),
]


def _write_table(ws, rows: list[dict], status_key: str | None = None):
    if not rows:
        ws.append(["No records"])
        return
    headers = list(dict.fromkeys(k for r in rows for k in r.keys()))
    ws.append([h.replace("_", " ").title() for h in headers])
    for c in ws[1]:
        c.fill, c.font = HEADER_FILL, HEADER_FONT
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for r in rows:
        ws.append([", ".join(map(str, v)) if isinstance(v, list) else
                   (str(v) if isinstance(v, dict) else v) for v in (r.get(h) for h in headers)])
        if status_key and status_key in r:
            fill = SEVERITY_FILL.get(r[status_key]) or STATUS_FILL.get(r[status_key])
            if fill:
                for c in ws[ws.max_row]:
                    c.fill = fill
    for i, h in enumerate(headers, 1):
        width = max([len(str(h))] + [len(str(r.get(h) or "")) for r in rows[:500]])
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 70)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def build_report(run: dict, findings: list[dict], tables: dict[str, list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    s = run["summary"]
    ws.append(["Vendor Verification Report"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Run ID", run["run_id"]])
    ws.append(["Created", run["created_at"]])
    ws.append(["Files", ", ".join(run["files"])])
    ws.append([])
    ws.append(["Findings", s["total_findings"]])
    for sev in ("high", "medium", "low"):
        ws.append([f"  {sev.title()}", s["by_severity"].get(sev, 0)])
    ws.append([])
    ws.append(["Totals"])
    ws[f"A{ws.max_row}"].font = Font(bold=True)
    for k, v in s["totals"].items():
        if v:
            ws.append([k.replace("_", " ").title(), v])
    ws.append([])
    ws.append(["Findings by check"])
    ws[f"A{ws.max_row}"].font = Font(bold=True)
    for k, v in sorted(s["by_check"].items(), key=lambda x: -x[1]):
        ws.append([k, v])
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 50

    flat = [{"no": f.get("finding_no"), "severity": f["severity"], "category": f["category"],
             "check": f["check"], "vendor_id": f.get("vendor_id"), "entity": f.get("entity_id"),
             "message": f["message"]} for f in findings]
    _write_table(wb.create_sheet("Findings"), flat, status_key="severity")

    if tables.get("vendor_audit"):
        _write_table(wb.create_sheet("Vendor Audit", 1), vendor_audit_rows(tables["vendor_audit"]),
                     status_key="status")
    for key, title in TABLE_SHEETS:
        if tables.get(key):
            _write_table(wb.create_sheet(title), tables[key],
                         status_key="verification" if key == "replacement_status" else "status")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
