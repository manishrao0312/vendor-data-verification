"""Budget allocation and purchase-order checks.

Rules
  DUPLICATE_PO            same PO number appears more than once
  INVALID_PO_AMOUNT       PO amount missing, zero or negative
  PO_WITHOUT_BUDGET       PO raised for a vendor/project with no allocated budget
  BUDGET_EXCEEDED         total PO value > allocated budget
  INVOICED_OVER_BUDGET    total invoiced > allocated budget
  BUDGET_NEAR_LIMIT       PO commitments >= warning % of the budget
Table
  budget_utilization      one row per budget line: allocated, committed, invoiced, remaining
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..findings import finding, has, records

CAT = "Budget & PO"


def unique_pos(pos: pd.DataFrame) -> pd.DataFrame:
    """First occurrence of each PO number (duplicates are reported separately)."""
    return pos[pos["po_number"].notna()].drop_duplicates("po_number", keep="first")


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    tables: dict[str, list] = {}

    if not has(data, "purchase_orders"):
        return out, tables
    pos = data["purchase_orders"]

    # --- PO integrity ---------------------------------------------------- #
    dup = pos[pos["po_number"].notna() & pos.duplicated("po_number", keep=False)]
    for po, g in dup.groupby("po_number"):
        out.append(finding(
            "DUPLICATE_PO", "high", CAT,
            f"PO {po} appears {len(g)} times (rows {', '.join(map(str, g['_row']))})",
            vendor_id=g["vendor_id"].iloc[0], entity_type="po", entity_id=po,
            amounts=g["po_amount"].tolist(), vendors=sorted(g["vendor_id"].dropna().unique().tolist())))

    for _, r in pos[pos["po_amount"].isna() | (pos["po_amount"] <= 0)].iterrows():
        out.append(finding(
            "INVALID_PO_AMOUNT", "medium", CAT,
            f"PO {r['po_number']} has an invalid amount ({r['po_amount']})",
            vendor_id=r["vendor_id"], entity_type="po", entity_id=r["po_number"], row=r["_row"]))

    if not has(data, "budgets"):
        return out, tables
    budgets = data["budgets"].copy()

    # Budgets may be per vendor or per vendor+project; match at the same grain.
    by_project = "project_id" in budgets.columns and budgets["project_id"].notna().any() \
        and "project_id" in pos.columns
    key = ["vendor_id", "project_id"] if by_project else ["vendor_id"]

    alloc = budgets.groupby(key, dropna=False, as_index=False)["allocated_budget"].sum()
    upos = unique_pos(pos)
    committed = upos.groupby(key, dropna=False, as_index=False).agg(
        po_committed=("po_amount", "sum"), po_count=("po_number", "nunique"))

    invoiced = pd.DataFrame(columns=key + ["invoiced"])
    if has(data, "invoices"):
        inv = data["invoices"].drop_duplicates(["po_number", "invoice_number"])
        inv = inv.merge(upos[["po_number", *key]], on="po_number", how="inner", suffixes=("_inv", ""))
        invoiced = inv.groupby(key, dropna=False, as_index=False).agg(invoiced=("invoice_amount", "sum"))

    util = alloc.merge(committed, on=key, how="outer").merge(invoiced, on=key, how="left")
    util[["allocated_budget", "po_committed", "invoiced"]] = \
        util[["allocated_budget", "po_committed", "invoiced"]].fillna(0.0)
    util["po_count"] = util["po_count"].fillna(0).astype(int)
    util["remaining"] = util["allocated_budget"] - util["po_committed"]
    util["utilization_pct"] = (util["po_committed"] / util["allocated_budget"].where(util["allocated_budget"] > 0)) * 100

    def status(r) -> str:
        if r["allocated_budget"] <= 0:
            return "NO_BUDGET"
        if r["po_committed"] > r["allocated_budget"]:
            return "EXCEEDED"
        if r["utilization_pct"] >= s.budget_warn_pct:
            return "NEAR_LIMIT"
        return "OK"
    util["status"] = util.apply(status, axis=1)

    for _, r in util.iterrows():
        scope = f"vendor {r['vendor_id']}" + (f", project {r['project_id']}" if by_project else "")
        ent = "/".join(str(r[k]) for k in key)
        if r["status"] == "NO_BUDGET":
            out.append(finding(
                "PO_WITHOUT_BUDGET", "medium", CAT,
                f"{r['po_count']} PO(s) worth {r['po_committed']:,.2f} raised for {scope} with no allocated budget",
                vendor_id=r["vendor_id"], entity_type="budget", entity_id=ent, po_committed=r["po_committed"]))
        elif r["status"] == "EXCEEDED":
            out.append(finding(
                "BUDGET_EXCEEDED", "high", CAT,
                f"POs for {scope} total {r['po_committed']:,.2f}, exceeding the allocated "
                f"{r['allocated_budget']:,.2f} by {-r['remaining']:,.2f}",
                vendor_id=r["vendor_id"], entity_type="budget", entity_id=ent,
                allocated=r["allocated_budget"], committed=r["po_committed"], excess=-r["remaining"]))
        elif r["status"] == "NEAR_LIMIT":
            out.append(finding(
                "BUDGET_NEAR_LIMIT", "low", CAT,
                f"Budget for {scope} is {r['utilization_pct']:.1f}% committed",
                vendor_id=r["vendor_id"], entity_type="budget", entity_id=ent,
                utilization_pct=r["utilization_pct"]))
        if r["allocated_budget"] > 0 and r["invoiced"] > r["allocated_budget"]:
            out.append(finding(
                "INVOICED_OVER_BUDGET", "high", CAT,
                f"Invoices for {scope} total {r['invoiced']:,.2f}, above the allocated {r['allocated_budget']:,.2f}",
                vendor_id=r["vendor_id"], entity_type="budget", entity_id=ent,
                allocated=r["allocated_budget"], invoiced=r["invoiced"]))

    tables["budget_utilization"] = records(util.sort_values("utilization_pct", ascending=False, na_position="first"))
    return out, tables
