"""Runs ingestion + every validator and builds the run summary.

Each validator only fires when the sheets it needs are present, so the same
pipeline handles the single-sheet PO claimed-details file and the full
multi-sheet layout (budgets, invoices, hardware, replacements, distances ...).
"""
from __future__ import annotations

from collections import Counter

import pandas as pd

from .config import SEVERITY_WEIGHT, Settings
from .findings import records, to_jsonable
from .ingestion import load_workbooks
from .validators import budget_po, distance, invoices, po_lines, replacement, serials, vendor_audit, vendor_location

VALIDATORS = [po_lines, budget_po, invoices, serials, replacement, distance, vendor_location, vendor_audit]
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}


def run_verification(files: list[tuple[str, bytes]], settings: Settings | None = None) -> dict:
    """files = [(filename, raw bytes), ...] -> full result dict (findings, tables, summary)."""
    settings = settings or Settings()
    data, sheet_report, findings = load_workbooks(files, settings)

    tables: dict[str, list] = {}
    for module in VALIDATORS:
        f, t = module.check(data, settings)
        findings.extend(f)
        tables.update(t)

    findings.sort(key=lambda x: (SEV_ORDER.get(x["severity"], 9), x["category"], x["check"]))
    for i, f in enumerate(findings, 1):
        f["finding_no"] = i

    if "vendor_audit" in tables:
        tables["vendor_audit"] = vendor_audit.finish(tables["vendor_audit"], findings)
    tables["vendor_risk"] = vendor_risk(data, findings)
    return {
        "settings": settings.to_dict(),
        "sheets": sheet_report,
        "datasets": {k: int(len(v)) for k, v in data.items()},
        "summary": summarize(data, findings, tables),
        "findings": findings,
        "tables": tables,
        "data": {k: records(v) for k, v in data.items()},
    }


def vendor_names(data: dict[str, pd.DataFrame]) -> dict:
    names = {}
    for kind in ("po_lines", "vendors"):
        df = data.get(kind)
        if df is not None and {"vendor_id", "vendor_name"} <= set(df.columns):
            names.update(df.dropna(subset=["vendor_id", "vendor_name"])
                         .drop_duplicates("vendor_id").set_index("vendor_id")["vendor_name"].to_dict())
    return names


def vendor_risk(data: dict[str, pd.DataFrame], findings: list[dict]) -> list[dict]:
    """Per-vendor count of findings and a weighted risk score (high 10, medium 4, low 1)."""
    names = vendor_names(data)
    rows: dict[str, dict] = {}
    for f in findings:
        vid = f.get("vendor_id")
        if not vid:
            continue
        r = rows.setdefault(vid, {"vendor_id": vid, "vendor_name": names.get(vid), "high": 0, "medium": 0,
                                  "low": 0, "risk_score": 0, "checks": Counter()})
        r[f["severity"]] += 1
        r["risk_score"] += SEVERITY_WEIGHT.get(f["severity"], 0)
        r["checks"][f["check"]] += 1
    out = []
    for r in rows.values():
        r["top_checks"] = ", ".join(c for c, _ in r.pop("checks").most_common(3))
        out.append(r)
    return to_jsonable(sorted(out, key=lambda r: -r["risk_score"]))


def summarize(data: dict[str, pd.DataFrame], findings: list[dict], tables: dict) -> dict:
    def total(kind, column, dedupe=None):
        df = data.get(kind)
        if df is None or column not in df.columns:
            return 0.0
        if dedupe:
            df = df.drop_duplicates(dedupe)
        return float(pd.to_numeric(df[column], errors="coerce").sum(skipna=True))

    def detail_sum(check, key):
        return sum(f["details"].get(key) or 0 for f in findings if f["check"] == check)

    lines = tables.get("po_line_items", [])
    dist = tables.get("distance_verification", [])
    rep = tables.get("replacement_status", [])
    po_count = len({r["po_number"] for r in lines}) or (
        int(data["purchase_orders"]["po_number"].nunique()) if "purchase_orders" in data else 0)

    return to_jsonable({
        "total_findings": len(findings),
        "by_severity": dict(Counter(f["severity"] for f in findings)),
        "by_category": dict(Counter(f["category"] for f in findings)),
        "by_check": dict(Counter(f["check"] for f in findings)),
        "totals": {
            "vendors": len(vendor_names(data)) or (int(len(data["vendors"])) if "vendors" in data else 0),
            "purchase_orders": po_count,
            "po_lines": len(lines),
            "po_lines_flagged": sum(1 for r in lines if r["status"] == "FLAGGED"),
            "allocated_budget": total("budgets", "allocated_budget"),
            "po_basic_value": total("po_lines", "basic_value"),
            "po_value": total("po_lines", "po_amount") or total("purchase_orders", "po_amount", "po_number"),
            "billed_value": total("po_lines", "billed_value") or total("invoices", "invoice_amount"),
            "balance_value": total("po_lines", "balance_value"),
            "over_billed_value": detail_sum("OVER_BILLED_VALUE", "excess_value")
            + detail_sum("EXCESS_INVOICE_CLAIM", "excess"),
            "duplicate_invoice_amount": detail_sum("DUPLICATE_INVOICE", "duplicate_amount"),
            "invoices": len(tables.get("invoice_summary", [])) or (
                int(data["invoices"]["invoice_number"].nunique()) if "invoices" in data else 0),
            "distance_claims": len(dist),
            "distance_flagged": sum(1 for d in dist if d["status"] in ("DEVIATION", "HIGH_DEVIATION")),
            "replacements": len(rep),
            "replacements_verified": sum(1 for r in rep if r["verification"] == "VERIFIED"),
            "serials_duplicated": len(tables.get("serial_duplicates", [])),
        },
    })
