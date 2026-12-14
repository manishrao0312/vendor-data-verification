"""PO line-item / claimed-details verification.

Built for sheets laid out like "Bujjamma_PO_Claimed details.xlsx": one row per
PO line with the ordered quantity, rate, values, the vendor invoice number(s)
billed against it, and the billed / balance quantity and value.

Arithmetic rules (each compared within settings.amount_tolerance)
  LINE_VALUE_MISMATCH        Basic PO Value != PO Qty x Unit Price
  GST_MISMATCH               GST != Basic PO Value x gst_rate_pct
  PO_TOTAL_MISMATCH          PO Value != Basic PO Value + GST
  BILLED_VALUE_MISMATCH      Billed Value != Billed Qty x Unit Price
  BALANCE_QTY_MISMATCH       Balance Qty != PO Qty - Billed Qty
  BALANCE_VALUE_MISMATCH     Balance Value != Basic PO Value - Billed Value
Claim rules
  OVER_BILLED_QTY            Billed Qty > PO Qty (includes billing on a 0-qty line)
  OVER_BILLED_VALUE          Billed Value > Basic PO Value
  BILLED_WITHOUT_INVOICE     something billed but no vendor invoice number
  INVOICE_WITHOUT_BILLING    invoice number listed but nothing billed
  RATE_MISMATCH              Unit Price differs from the rate written in the description
  DESCRIPTION_QTY_MISMATCH   "NN Nos." in the description differs from PO Qty
  DUPLICATE_PO_LINE          same PO + description + rate appears twice
  PO_HEADER_INCONSISTENT     one PO number with different vendor/date/project/region
  EXTRA_KM_WITHOUT_BASE_SERVICE  "beyond NNN km" surcharge billed, but the vendor has no
                             replacement in the NNN km slab billed on ANY PO
  EXTRA_KM_ON_SEPARATE_PO    surcharge billed on a PO with no top-slab replacement, while the
                             vendor's top-slab replacements are on other POs (verify per site)
  EXTRA_KM_HIGH_AVERAGE      surcharge km per top-slab replacement above the limit (per PO, or
                             across the vendor when the km sit on a separate PO)
  INVOICE_ACROSS_POS         one invoice number billed against more than one PO
  INVOICE_FORMAT_INCONSISTENT invoice number format differs from the vendor's usual one
Tables
  po_line_items   every line with expected values, parsed rate/qty/slab and issues
  po_summary      one row per PO: values, billed, balance, % billed, invoices, flags
  invoice_summary one row per invoice number: POs and lines it was billed on
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import pandas as pd

from ..config import Settings
from ..findings import finding, has, records, to_jsonable

CAT = "PO claims"

# "Rs. 3,700/-", "Rs 16 per km", "INR 4600", "₹5,800"
RATE_RE = re.compile(r"(?:\brs\.?|\binr\b|₹)\s*([\d,]+(?:\.\d+)?)", re.I)
# "200 Nos.", "50 nos", "30 No."
NOS_RE = re.compile(r"(\d[\d,]*)\s*nos?\b", re.I)
UPTO_RE = re.compile(r"up\s*to\s*(\d+)\s*k\.?m", re.I)
BEYOND_RE = re.compile(r"beyond\s*(\d+)\s*k\.?m", re.I)
# Several invoice numbers in one cell are separated by , ; new line, "&" or "and".
# "/" is NOT a separator: numbers such as BIPL/26-27/006 contain it.
INVOICE_SPLIT_RE = re.compile(r"[,;\n]+|\s+&\s+|&|\s+and\s+", re.I)


# --------------------------------------------------------------------------- #
# Description parsing
# --------------------------------------------------------------------------- #

def parse_description(text: str | None) -> dict:
    """Pull the rate, quantity and distance slab out of a free-text line description.

    "... 10.  Upto 75 kms -  200 Nos. at Rs. 4,600/-."  -> rate 4600, qty 200, slab 75
    " 20. Beyond 150kms - additional charges at Rs. 16 per km." -> rate 16, surcharge above 150
    """
    text = text or ""
    rates = RATE_RE.findall(text)
    nos = NOS_RE.findall(text)
    beyond = BEYOND_RE.search(text)
    upto = UPTO_RE.findall(text)
    return {
        "desc_rate": float(rates[-1].replace(",", "")) if rates else None,
        "desc_qty": float(nos[-1].replace(",", "")) if nos else None,
        "line_type": "KM_SURCHARGE" if (beyond or re.search(r"per\s*km", text, re.I)) else "SERVICE",
        "slab_km": float(upto[-1]) if upto and not beyond else None,
        "surcharge_above_km": float(beyond.group(1)) if beyond else None,
    }


def split_invoices(value) -> list[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return [p.strip().upper() for p in INVOICE_SPLIT_RE.split(str(value)) if p.strip()]


def invoice_pattern(inv: str) -> str:
    """Shape of an invoice number: 26-27-BIPL-001 -> 99-99-AAAA-999."""
    return re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", inv))


def short(text: str | None, n: int = 70) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# --------------------------------------------------------------------------- #

def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    tables: dict[str, list] = {}
    if not has(data, "po_lines"):
        return out, tables

    df = data["po_lines"].copy()
    df = df[df["po_number"].notna()]  # rows without a PO number are reported as MISSING_KEY_FIELD
    if df.empty:
        return out, tables
    for c in ("vendor_id", "vendor_name", "po_date", "project_id", "region", "item_description",
              "basic_value", "gst_amount", "po_amount", "invoice_numbers", "billed_qty",
              "billed_value", "balance_qty", "balance_value", "currency"):
        if c not in df.columns:
            df[c] = None
    for c in ("po_qty", "unit_price", "basic_value", "gst_amount", "po_amount", "billed_qty",
              "billed_value", "balance_qty", "balance_value"):
        df[c] = pd.to_numeric(df[c], errors="coerce")

    parsed = pd.DataFrame(df["item_description"].map(parse_description).tolist(), index=df.index)
    df = pd.concat([df, parsed], axis=1)
    df["_idx"] = df.index
    df["invoices"] = df["invoice_numbers"].map(split_invoices)
    df["line_id"] = df["po_number"].astype(str) + " / row " + df["_row"].astype(str)

    tol = s.amount_tolerance
    gst = s.gst_rate_pct / 100
    df["expected_basic"] = df["po_qty"] * df["unit_price"]
    df["expected_gst"] = df["basic_value"] * gst
    df["expected_po_value"] = df["basic_value"] + df["gst_amount"]
    df["expected_billed_value"] = df["billed_qty"] * df["unit_price"]
    df["expected_balance_qty"] = df["po_qty"] - df["billed_qty"].fillna(0)
    df["expected_balance_value"] = df["basic_value"] - df["billed_value"].fillna(0)

    issues: dict[int, list[str]] = defaultdict(list)

    def flag(r, code, sev, msg, **extra):
        issues[r["_idx"]].append(code)
        out.append(finding(code, sev, CAT, f"PO {r['po_number']} (Excel row {r['_row']}): {msg}",
                           vendor_id=r["vendor_id"], entity_type="po_line", entity_id=r["line_id"],
                           po_number=r["po_number"], excel_row=r["_row"],
                           item=short(r["item_description"], 120), **extra))

    def differs(actual, expected) -> bool:
        return pd.notna(actual) and pd.notna(expected) and abs(actual - expected) > tol

    money = lambda v: f"₹{v:,.2f}" if pd.notna(v) else "blank"  # noqa: E731
    qty = lambda v: f"{v:,.0f}" if pd.notna(v) else "blank"  # noqa: E731

    # --- line-level rules ------------------------------------------------- #
    for r in df.to_dict("records"):
        if differs(r["basic_value"], r["expected_basic"]):
            flag(r, "LINE_VALUE_MISMATCH", "high",
                 f"Basic PO Value {money(r['basic_value'])} ≠ PO Qty {qty(r['po_qty'])} × Unit Price "
                 f"{money(r['unit_price'])} = {money(r['expected_basic'])}",
                 actual=r["basic_value"], expected=r["expected_basic"])
        if differs(r["gst_amount"], r["expected_gst"]):
            flag(r, "GST_MISMATCH", "medium",
                 f"GST {money(r['gst_amount'])} ≠ {s.gst_rate_pct:g}% of {money(r['basic_value'])} = "
                 f"{money(r['expected_gst'])}", actual=r["gst_amount"], expected=r["expected_gst"])
        if differs(r["po_amount"], r["expected_po_value"]):
            flag(r, "PO_TOTAL_MISMATCH", "high",
                 f"PO Value {money(r['po_amount'])} ≠ Basic {money(r['basic_value'])} + GST "
                 f"{money(r['gst_amount'])} = {money(r['expected_po_value'])}",
                 actual=r["po_amount"], expected=r["expected_po_value"])
        if differs(r["billed_value"], r["expected_billed_value"]):
            flag(r, "BILLED_VALUE_MISMATCH", "high",
                 f"Billed Value {money(r['billed_value'])} ≠ Billed Qty {qty(r['billed_qty'])} × Unit Price "
                 f"{money(r['unit_price'])} = {money(r['expected_billed_value'])}",
                 actual=r["billed_value"], expected=r["expected_billed_value"])
        if differs(r["balance_qty"], r["expected_balance_qty"]):
            flag(r, "BALANCE_QTY_MISMATCH", "medium",
                 f"Balance Qty {qty(r['balance_qty'])} ≠ PO Qty {qty(r['po_qty'])} − Billed Qty "
                 f"{qty(r['billed_qty'])} = {qty(r['expected_balance_qty'])}",
                 actual=r["balance_qty"], expected=r["expected_balance_qty"])
        if differs(r["balance_value"], r["expected_balance_value"]):
            flag(r, "BALANCE_VALUE_MISMATCH", "medium",
                 f"Balance Value {money(r['balance_value'])} ≠ Basic {money(r['basic_value'])} − Billed "
                 f"{money(r['billed_value'])} = {money(r['expected_balance_value'])}",
                 actual=r["balance_value"], expected=r["expected_balance_value"])

        billed_qty = r["billed_qty"] if pd.notna(r["billed_qty"]) else 0
        billed_val = r["billed_value"] if pd.notna(r["billed_value"]) else 0
        if pd.notna(r["po_qty"]) and billed_qty > r["po_qty"]:
            excess = billed_qty - r["po_qty"]
            flag(r, "OVER_BILLED_QTY", "high",
                 f"Billed Qty {qty(billed_qty)} exceeds PO Qty {qty(r['po_qty'])} by {qty(excess)}"
                 + (f" (≈ {money(excess * r['unit_price'])})" if pd.notna(r["unit_price"]) else ""),
                 excess_qty=excess, excess_value=excess * r["unit_price"] if pd.notna(r["unit_price"]) else None)
        if pd.notna(r["basic_value"]) and billed_val > r["basic_value"] + tol:
            flag(r, "OVER_BILLED_VALUE", "high",
                 f"Billed Value {money(billed_val)} exceeds Basic PO Value {money(r['basic_value'])} "
                 f"by {money(billed_val - r['basic_value'])}", excess_value=billed_val - r["basic_value"])
        if (billed_val > 0 or billed_qty > 0) and not r["invoices"]:
            flag(r, "BILLED_WITHOUT_INVOICE", "high",
                 f"{money(billed_val)} billed ({qty(billed_qty)} qty) with no vendor invoice number")
        if r["invoices"] and billed_val == 0 and billed_qty == 0:
            flag(r, "INVOICE_WITHOUT_BILLING", "low",
                 f"invoice(s) {', '.join(r['invoices'])} listed but nothing is billed on this line")

        if pd.notna(r["desc_rate"]) and pd.notna(r["unit_price"]) and abs(r["desc_rate"] - r["unit_price"]) > tol:
            flag(r, "RATE_MISMATCH", "high",
                 f"Unit Price {money(r['unit_price'])} differs from the rate in the description "
                 f"({money(r['desc_rate'])})", unit_price=r["unit_price"], description_rate=r["desc_rate"])
        if pd.notna(r["desc_qty"]) and pd.notna(r["po_qty"]):
            if r["po_qty"] > 0 and abs(r["desc_qty"] - r["po_qty"]) > 0.001:
                flag(r, "DESCRIPTION_QTY_MISMATCH", "medium",
                     f"PO Qty {qty(r['po_qty'])} differs from the {qty(r['desc_qty'])} Nos. in the description",
                     po_qty=r["po_qty"], description_qty=r["desc_qty"])

    # --- duplicates and PO header consistency ---------------------------- #
    df["_desc_key"] = df["item_description"].fillna("").str.lower().str.replace(r"\s+", " ", regex=True).str.strip()
    dup = df[df.duplicated(["po_number", "_desc_key", "unit_price"], keep=False)]
    active = (df["po_qty"].fillna(0) != 0) | (df["billed_qty"].fillna(0) != 0) | (df["billed_value"].fillna(0) != 0)
    for _, g in dup.groupby(["po_number", "_desc_key", "unit_price"]):
        if not active.loc[g.index].any():
            continue  # repeated rate-card lines with nothing ordered or billed: no money at stake
        first = g.iloc[0]
        where = f"Excel row {first['_row']}" + (f" of {first['_source']}" if g["_source"].nunique() > 1 else "")
        for _, r in g.iloc[1:].iterrows():
            flag(r, "DUPLICATE_PO_LINE", "medium",
                 f"same line (rate {money(r['unit_price'])}) already appears at {where}; if both are real, "
                 f"the PO quantity and billing are counted twice", first_row=first["_row"])

    header_cols = ["vendor_id", "po_date", "project_id", "region"]
    nuniq = df.groupby("po_number")[header_cols].nunique()
    for po in nuniq.index[(nuniq > 1).any(axis=1)]:
        g = df[df["po_number"] == po]
        diffs = {c: sorted(map(str, g[c].dropna().unique())) for c in header_cols if g[c].dropna().nunique() > 1}
        if diffs:
            r = g.iloc[0]
            flag(r, "PO_HEADER_INCONSISTENT", "high",
                 "lines of the same PO disagree on " + "; ".join(f"{k}: {' vs '.join(v)}" for k, v in diffs.items()),
                 conflicts=diffs)

    # --- distance surcharge vs base replacements -------------------------- #
    # "Beyond 150 km" extra km is only payable on top of replacements billed in the
    # 150 km slab. They are matched on the same PO first, then across the vendor's
    # other POs (some vendors get a separate PO just for extra km).
    sur_all = df[df["line_type"] == "KM_SURCHARGE"]
    default_threshold = sur_all["surcharge_above_km"].dropna().max() if not sur_all.empty else None

    service = df[(df["line_type"] == "SERVICE") & df["slab_km"].notna()]
    slab_cache: dict = {}

    def slab_totals(threshold):
        """Billed replacements in slabs >= threshold, per PO and per vendor (computed once per threshold)."""
        key = None if pd.isna(threshold) else float(threshold)
        if key not in slab_cache:
            top = service if key is None else service[service["slab_km"] >= key]
            top = top[top["billed_qty"].fillna(0) > 0]
            slab_cache[key] = (top.groupby("po_number")["billed_qty"].sum(),
                               top.groupby("vendor_id")["billed_qty"].sum(),
                               top.groupby("vendor_id")["po_number"].agg(lambda x: sorted(set(x))))
        return slab_cache[key]

    v_km_all = df[df["line_type"] == "KM_SURCHARGE"].groupby("vendor_id")["billed_qty"].sum()
    vendor_checked = set()
    for po, sur in sur_all.groupby("po_number"):
        km = sur["billed_qty"].fillna(0).sum()
        if km <= 0:
            continue
        threshold = sur["surcharge_above_km"].dropna().max()
        if pd.isna(threshold):
            threshold = default_threshold
        slab = f"{threshold:g} km" if pd.notna(threshold) else "top"
        r = sur.iloc[0]
        km_value = money(sur["billed_value"].fillna(0).sum())
        per_po, per_vendor, vendor_pos = slab_totals(threshold)
        top_qty = per_po.get(po, 0)
        if top_qty > 0:
            avg = km / top_qty
            if avg > s.max_extra_km_per_replacement:
                flag(r, "EXTRA_KM_HIGH_AVERAGE", "medium",
                     f"{qty(km)} extra km over {qty(top_qty)} replacement(s) in the {slab} slab = {avg:,.1f} km "
                     f"each, above the {s.max_extra_km_per_replacement:g} km review limit",
                     extra_km=km, base_replacements=top_qty, avg_extra_km=avg)
            continue
        vid = r["vendor_id"]
        other_qty = per_vendor.get(vid, 0) if vid else 0   # this PO contributes 0 (top_qty == 0)
        if other_qty == 0:
            flag(r, "EXTRA_KM_WITHOUT_BASE_SERVICE", "high",
                 f"{qty(km)} extra km ({km_value}) billed as a beyond-{slab} surcharge, but the vendor has no "
                 f"replacement in the {slab} slab billed on this or any other PO",
                 extra_km=km, base_replacements=0)
            continue
        other_pos = vendor_pos.get(vid, [])
        flag(r, "EXTRA_KM_ON_SEPARATE_PO", "medium",
             f"{qty(km)} extra km ({km_value}) billed on a PO with no replacement in the {slab} slab; the vendor's "
             f"{qty(other_qty)} replacement(s) in the {slab} slab are on PO {', '.join(other_pos)}. Match each km claim "
             f"to a site and replacement before paying",
             extra_km=km, base_replacements_other_pos=other_qty, other_pos=other_pos)
        # Average across the vendor (all POs), checked once per vendor.
        if vid and vid not in vendor_checked:
            vendor_checked.add(vid)
            v_km = v_km_all.get(vid, 0)
            v_top = per_vendor.get(vid, 0)
            if v_top and v_km / v_top > s.max_extra_km_per_replacement:
                flag(r, "EXTRA_KM_HIGH_AVERAGE", "medium",
                     f"vendor {vid}: {qty(v_km)} extra km over {qty(v_top)} replacement(s) in the {slab} slab on all POs "
                     f"= {v_km / v_top:,.1f} km each, above the {s.max_extra_km_per_replacement:g} km review limit",
                     extra_km=v_km, base_replacements=v_top, avg_extra_km=v_km / v_top, scope="vendor")

    # --- invoice-level rules --------------------------------------------- #
    inv_rows = df[["po_number", "vendor_id", "_row", "invoices", "billed_value", "billed_qty"]].assign(_idx=df.index)
    inv_rows = inv_rows.explode("invoices")
    inv_rows = inv_rows[inv_rows["invoices"].notna()].reset_index(drop=True)
    inv_rows["vendor_id"] = inv_rows["vendor_id"].fillna("?")
    inv_table = []
    for (vkey, inv), g in inv_rows.groupby(["vendor_id", "invoices"]):
        pos = sorted(g["po_number"].dropna().unique())
        vid0 = None if vkey == "?" else vkey
        inv_table.append({"invoice_number": inv, "vendor_id": vid0, "po_numbers": ", ".join(pos),
                          "lines": len(g), "excel_rows": ", ".join(map(str, g["_row"])),
                          "shared_lines": int((df.loc[g["_idx"], "invoices"].map(len) > 1).sum()),
                          "billed_value_of_lines": float(g["billed_value"].fillna(0).sum())})
        if len(pos) > 1:
            out.append(finding("INVOICE_ACROSS_POS", "medium", CAT,
                               f"Invoice {inv} is billed against {len(pos)} POs ({', '.join(pos)}) — "
                               f"confirm it is not claimed twice",
                               vendor_id=vid0, entity_type="invoice", entity_id=inv, po_numbers=pos))
    for vid, g in inv_rows.drop_duplicates(["vendor_id", "invoices"]).groupby("vendor_id"):
        shapes = Counter(g["invoices"].map(invoice_pattern))
        if len(shapes) > 1:
            usual, usual_n = shapes.most_common(1)[0]
            # Only judge "unusual" against a clear habit: >= 3 invoices in the usual
            # format and at least twice as many as the odd one.
            for inv in g["invoices"]:
                pat = invoice_pattern(inv)
                if pat != usual and usual_n >= 3 and shapes[pat] * 2 <= usual_n:
                    out.append(finding("INVOICE_FORMAT_INCONSISTENT", "low", CAT,
                                       f"Invoice {inv} does not follow vendor {vid}'s usual numbering "
                                       f"({usual.replace('9', '#')}) — verify it is a genuine vendor invoice",
                                       vendor_id=None if vid == "?" else vid, entity_type="invoice",
                                       entity_id=inv, pattern=invoice_pattern(inv), usual_pattern=usual))

    # --- tables ------------------------------------------------------------ #
    df["issues"] = [", ".join(dict.fromkeys(issues.get(i, []))) for i in df.index]
    # NOT_ORDERED = rate-card line with PO Qty 0 and nothing billed (no money at stake).
    not_ordered = (df["po_qty"].fillna(0) == 0) & (df["billed_qty"].fillna(0) == 0) & (df["billed_value"].fillna(0) == 0)
    df["status"] = "OK"
    df.loc[not_ordered, "status"] = "NOT_ORDERED"
    df.loc[df["issues"] != "", "status"] = "FLAGGED"
    df["invoice_list"] = df["invoices"].map(", ".join)
    df["description"] = df["item_description"].map(lambda t: short(t, 160))
    df = df.rename(columns={"_row": "excel_row"})
    tables["po_line_items"] = records(df, [
        "excel_row", "vendor_id", "po_number", "po_date", "project_id", "line_type", "slab_km",
        "description", "po_qty", "desc_qty", "unit_price", "desc_rate", "basic_value", "expected_basic",
        "gst_amount", "po_amount", "invoice_list", "billed_qty", "billed_value", "expected_billed_value",
        "balance_qty", "balance_value", "status", "issues"])

    summary = df.groupby("po_number", sort=False).agg(
        vendor_id=("vendor_id", "first"), vendor_name=("vendor_name", "first"), po_date=("po_date", "first"),
        project_id=("project_id", "first"), lines=("excel_row", "count"),
        active_lines=("po_qty", lambda x: int((x > 0).sum())), po_qty=("po_qty", "sum"),
        basic_value=("basic_value", "sum"), gst_amount=("gst_amount", "sum"), po_value=("po_amount", "sum"),
        billed_qty=("billed_qty", "sum"), billed_value=("billed_value", "sum"),
        balance_value=("balance_value", "sum"),
        flagged_lines=("status", lambda x: int((x == "FLAGGED").sum())),
    ).reset_index()
    summary["billed_pct"] = summary["billed_value"] / summary["basic_value"].where(summary["basic_value"] > 0) * 100
    inv_by_po = inv_rows.groupby("po_number")["invoices"].agg(lambda x: ", ".join(dict.fromkeys(x)))
    summary["invoices"] = summary["po_number"].map(inv_by_po).fillna("")
    tables["po_summary"] = records(summary.sort_values("po_date"))
    tables["invoice_summary"] = to_jsonable(inv_table)
    return out, tables
