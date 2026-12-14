"""Invoice verification and PO reconciliation.

Rules
  DUPLICATE_INVOICE           same invoice number submitted more than once by a vendor
  POSSIBLE_DUPLICATE_INVOICE  different invoice numbers, same PO + amount + date
  INVOICE_UNKNOWN_PO          invoice quotes a PO number that does not exist
  INVOICE_VENDOR_MISMATCH     invoice vendor differs from the PO's vendor
  INVOICE_BEFORE_PO           invoice dated before the PO was raised
  INVALID_INVOICE_AMOUNT      amount missing, zero or negative
  EXCESS_INVOICE_CLAIM        cumulative invoices (duplicates removed) > PO value
Table
  po_reconciliation           one row per PO: invoice count, invoiced total, balance, status
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..findings import finding, has, records
from .budget_po import unique_pos

CAT = "Invoices"


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    tables: dict[str, list] = {}
    if not has(data, "invoices"):
        return out, tables
    inv = data["invoices"].copy()
    if "vendor_id" not in inv.columns:
        inv["vendor_id"] = None

    # --- duplicates ------------------------------------------------------ #
    inv["_dup_key"] = inv["vendor_id"].fillna("?") + "|" + inv["invoice_number"].fillna("")
    exact = inv[inv["invoice_number"].notna() & inv.duplicated("_dup_key", keep=False)]
    for _, g in exact.groupby("_dup_key"):
        first = g.iloc[0]
        out.append(finding(
            "DUPLICATE_INVOICE", "high", CAT,
            f"Invoice {first['invoice_number']} submitted {len(g)} times "
            f"(total {g['invoice_amount'].sum():,.2f}, rows {', '.join(map(str, g['_row']))})",
            vendor_id=first["vendor_id"], entity_type="invoice", entity_id=first["invoice_number"],
            po_numbers=sorted(g["po_number"].dropna().unique().tolist()),
            duplicate_amount=g["invoice_amount"].iloc[1:].sum()))
    # Keep the first copy of each exact duplicate for every later calculation.
    inv_u = inv.drop_duplicates("_dup_key", keep="first")

    if "invoice_date" in inv_u.columns:
        near = inv_u[inv_u["po_number"].notna() & inv_u["invoice_amount"].notna() & inv_u["invoice_date"].notna()]
        for (po, amt, dt), g in near.groupby(["po_number", "invoice_amount", "invoice_date"]):
            if g["invoice_number"].nunique() > 1:
                out.append(finding(
                    "POSSIBLE_DUPLICATE_INVOICE", "medium", CAT,
                    f"Invoices {', '.join(g['invoice_number'])} on PO {po} share the same amount "
                    f"({amt:,.2f}) and date ({dt:%Y-%m-%d})",
                    vendor_id=g["vendor_id"].iloc[0], entity_type="po", entity_id=po,
                    invoice_numbers=g["invoice_number"].tolist()))

    for _, r in inv_u[inv_u["invoice_amount"].isna() | (inv_u["invoice_amount"] <= 0)].iterrows():
        out.append(finding(
            "INVALID_INVOICE_AMOUNT", "medium", CAT,
            f"Invoice {r['invoice_number']} has an invalid amount ({r['invoice_amount']})",
            vendor_id=r["vendor_id"], entity_type="invoice", entity_id=r["invoice_number"]))

    if not has(data, "purchase_orders"):
        return out, tables
    pos = unique_pos(data["purchase_orders"])

    # --- match each invoice to its PO -------------------------------------- #
    po_cols = ["po_number", "vendor_id", "po_amount"] + (["po_date"] if "po_date" in pos.columns else [])
    m = inv_u.merge(pos[po_cols], on="po_number", how="left", suffixes=("", "_po"), indicator=True)

    for _, r in m[(m["_merge"] == "left_only") & m["po_number"].notna()].iterrows():
        out.append(finding(
            "INVOICE_UNKNOWN_PO", "high", CAT,
            f"Invoice {r['invoice_number']} ({r['invoice_amount']:,.2f}) references PO {r['po_number']}, which does not exist",
            vendor_id=r["vendor_id"], entity_type="invoice", entity_id=r["invoice_number"], po_number=r["po_number"]))

    matched = m[m["_merge"] == "both"]
    mism = matched[matched["vendor_id"].notna() & (matched["vendor_id"] != matched["vendor_id_po"])]
    for _, r in mism.iterrows():
        out.append(finding(
            "INVOICE_VENDOR_MISMATCH", "high", CAT,
            f"Invoice {r['invoice_number']} was billed by {r['vendor_id']} but PO {r['po_number']} belongs to {r['vendor_id_po']}",
            vendor_id=r["vendor_id"], entity_type="invoice", entity_id=r["invoice_number"],
            po_vendor=r["vendor_id_po"]))

    if "po_date" in matched.columns and "invoice_date" in matched.columns:
        early = matched[matched["invoice_date"].notna() & matched["po_date"].notna()
                        & (matched["invoice_date"] < matched["po_date"])]
        for _, r in early.iterrows():
            out.append(finding(
                "INVOICE_BEFORE_PO", "medium", CAT,
                f"Invoice {r['invoice_number']} is dated {r['invoice_date']:%Y-%m-%d}, before PO {r['po_number']} "
                f"was raised on {r['po_date']:%Y-%m-%d}",
                vendor_id=r["vendor_id_po"], entity_type="invoice", entity_id=r["invoice_number"]))

    # --- cumulative reconciliation per PO --------------------------------- #
    raw_tot = inv.groupby("po_number").agg(invoiced_raw=("invoice_amount", "sum"))
    uniq_tot = inv_u.groupby("po_number").agg(invoice_count=("invoice_number", "nunique"),
                                              invoiced=("invoice_amount", "sum"))
    rec = pos[po_cols].set_index("po_number").join(uniq_tot).join(raw_tot).reset_index()
    rec["invoice_count"] = rec["invoice_count"].fillna(0).astype(int)
    rec[["invoiced", "invoiced_raw"]] = rec[["invoiced", "invoiced_raw"]].fillna(0.0)
    rec["balance"] = rec["po_amount"] - rec["invoiced"]
    rec["invoiced_pct"] = rec["invoiced"] / rec["po_amount"].where(rec["po_amount"] > 0) * 100
    limit = rec["po_amount"] * (1 + s.invoice_tolerance_pct / 100)

    rec["status"] = "PARTIAL"
    rec.loc[rec["invoice_count"] == 0, "status"] = "NOT_INVOICED"
    rec.loc[(rec["invoiced"] - rec["po_amount"]).abs() < 0.01, "status"] = "FULLY_INVOICED"
    rec.loc[rec["invoiced"] > limit + 0.01, "status"] = "EXCESS"

    for _, r in rec[rec["status"] == "EXCESS"].iterrows():
        out.append(finding(
            "EXCESS_INVOICE_CLAIM", "high", CAT,
            f"PO {r['po_number']}: {r['invoice_count']} invoice(s) total {r['invoiced']:,.2f} against a PO value of "
            f"{r['po_amount']:,.2f} — excess {-r['balance']:,.2f}",
            vendor_id=r["vendor_id"], entity_type="po", entity_id=r["po_number"],
            po_amount=r["po_amount"], invoiced=r["invoiced"], excess=-r["balance"]))

    tables["po_reconciliation"] = records(rec.sort_values("invoiced_pct", ascending=False, na_position="last"))
    return out, tables
