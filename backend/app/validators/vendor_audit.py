"""One audit card per vendor: budget (Z) -> purchase orders (Y) -> invoices (X).

The question an auditor asks for each vendor is: do the invoices (x1 + x2 + ... + xn)
stay inside each PO (y) and inside the approved budget (z), and is any invoice used twice?

Where the numbers come from
  Y  POs       the PO claimed-details sheet, plus POs found only in a Purchase Orders sheet
  X  invoices  the Invoices sheet when the vendor has rows there (real invoice amounts),
               otherwise the Billed Value of the claimed-details lines
  Z  budget    the Budget sheet. Without one the budget assertions are NOT_CHECKED, never passed.

Claimed-details lines that quote several invoice numbers give one amount for all of them.
That amount stays with the group; it is not split between the invoices by guesswork.

GST: claimed-details billing is before GST. Invoices-sheet amounts are before GST when the sheet
has a GST column; without one they are taken as including GST, and an amount that only fits the
PO because of that assumption is marked REVIEW.

Tables
  vendor_audit      one row per vendor: totals, verdict and the list of assertions
  vendor_audit_pos  one row per vendor + PO, with the invoices billed on it
Findings, only when there is no Purchase Orders sheet (with one, budget_po and invoices report them)
  BUDGET_EXCEEDED, INVOICED_OVER_BUDGET, BUDGET_NEAR_LIMIT, PO_WITHOUT_BUDGET,
  EXCESS_INVOICE_CLAIM, INVOICE_UNKNOWN_PO
Finding raised always
  INVOICE_ACROSS_VENDORS    same invoice number and same amount claimed by two vendors
"""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from ..config import Settings
from ..findings import col, finding, has, to_jsonable
from .budget_po import unique_pos
from .po_lines import split_invoices

CAT = "Vendor audit"
NO_VENDOR = "(no vendor code)"

PASS, FAIL, REVIEW, NOT_CHECKED = "PASS", "FAIL", "REVIEW", "NOT_CHECKED"

# Findings of the PO-line checker that mean "the sheet's own arithmetic is wrong".
LINE_CHECKS = {
    "LINE_VALUE_MISMATCH", "GST_MISMATCH", "PO_TOTAL_MISMATCH", "BILLED_VALUE_MISMATCH", "BALANCE_QTY_MISMATCH",
    "BALANCE_VALUE_MISMATCH", "RATE_MISMATCH", "DESCRIPTION_QTY_MISMATCH", "OVER_BILLED_QTY", "OVER_BILLED_VALUE",
}
# Findings already expressed by one of the card's own assertions.
CARD_CHECKS = {
    "BUDGET_EXCEEDED", "INVOICED_OVER_BUDGET", "BUDGET_NEAR_LIMIT", "PO_WITHOUT_BUDGET", "EXCESS_INVOICE_CLAIM",
    "DUPLICATE_INVOICE", "INVOICE_ACROSS_POS", "INVOICE_ACROSS_VENDORS", "BILLED_WITHOUT_INVOICE", "INVOICE_UNKNOWN_PO",
}


def money(v: float) -> str:
    """Indian digit grouping: 3355000 -> ₹33,55,000"""
    whole, dec = f"{abs(v):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    parts = [tail]
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if v < 0 else "") + "₹" + ",".join(parts) + ("" if dec == "00" else f".{dec}")


def assertion(key: str, title: str, status: str, detail: str, **numbers) -> dict:
    return {"key": key, "title": title, "status": status, "detail": detail, **numbers}


def number(df: pd.DataFrame, name: str) -> pd.Series:
    return pd.to_numeric(col(df, name), errors="coerce")


def blank_to_none(value):
    return None if value is None or pd.isna(value) else value


def vid(value) -> str:
    return NO_VENDOR if blank_to_none(value) is None else str(value)


def first_text(data: dict, column: str) -> dict[str, str]:
    """{vendor_id: first value of `column`} from any sheet that has it."""
    out: dict[str, str] = {}
    for df in data.values():
        if {"vendor_id", column} <= set(df.columns):
            rows = df[["vendor_id", column]].dropna().drop_duplicates("vendor_id")
            for v, text in rows.itertuples(index=False):
                out.setdefault(str(v), str(text))
    return out


# --------------------------------------------------------------------------- #
# Collect Y (POs) and X (bills)
# --------------------------------------------------------------------------- #

def collect_pos(data: dict) -> dict[tuple[str, str], dict]:
    """{(vendor, po): {value, value_gst, ...}}; value is before GST when the sheet gives it."""
    pos: dict[tuple[str, str], dict] = {}
    if has(data, "po_lines"):
        df = data["po_lines"]
        df = df[df["po_number"].notna()]
        basic = number(df, "basic_value").fillna(number(df, "po_qty") * number(df, "unit_price"))
        work = pd.DataFrame({
            "vendor": col(df, "vendor_id").map(vid), "po": df["po_number"], "basic": basic,
            "gross": number(df, "po_amount").fillna(basic), "date": col(df, "po_date"),
            "project": col(df, "project_id")})
        for (v, po), g in work.groupby(["vendor", "po"], sort=False):
            pos[(v, po)] = {"value": float(g["basic"].sum()), "value_gst": float(g["gross"].sum()),
                            "po_date": next(iter(g["date"].dropna()), None),
                            "project_id": next(iter(g["project"].dropna()), None), "from_claims": True}
    if has(data, "purchase_orders"):
        known = {po for _, po in pos}
        df = unique_pos(data["purchase_orders"])
        for v, po, amt, dt, pr in zip(df["vendor_id"], df["po_number"], number(df, "po_amount").fillna(0),
                                      col(df, "po_date"), col(df, "project_id")):
            if po not in known:
                pos[(vid(v), po)] = {"value": float(amt), "value_gst": float(amt), "po_date": blank_to_none(dt),
                                     "project_id": blank_to_none(pr), "from_claims": False}
    return pos


def claim_bills(data: dict) -> list[dict]:
    """Billed lines of the claimed-details sheet, grouped by PO + the invoice numbers they quote."""
    if not has(data, "po_lines"):
        return []
    df = data["po_lines"]
    df = df[df["po_number"].notna()]
    amounts = number(df, "billed_value").fillna(number(df, "billed_qty") * number(df, "unit_price")).fillna(0)
    groups: dict[tuple, dict] = {}
    for v, po, inv, amt, row in zip(col(df, "vendor_id"), df["po_number"], col(df, "invoice_numbers"),
                                    amounts, df["_row"]):
        numbers = tuple(dict.fromkeys(split_invoices(inv)))
        if not numbers and not amt:
            continue  # an ordered line with nothing billed on it
        b = groups.setdefault((vid(v), po, numbers), {"vendor": vid(v), "po": po, "numbers": list(numbers),
                                                      "amount": 0.0, "rows": [], "date": None})
        b["amount"] += float(amt)
        b["rows"].append(int(row))
    return list(groups.values())


def sheet_bills(data: dict, pos: dict) -> list[dict]:
    """One bill per row of the Invoices sheet (repeated rows stay: each one is a claim)."""
    if not has(data, "invoices"):
        return []
    df = data["invoices"]
    owner = {po: v for v, po in pos}
    out = []
    for v, po, inv, amt, gst, dt, row in zip(
            col(df, "vendor_id"), df["po_number"], df["invoice_number"], number(df, "invoice_amount").fillna(0),
            number(df, "gst_amount"), col(df, "invoice_date"), df["_row"]):
        po = blank_to_none(po)
        out.append({"vendor": owner.get(po) or vid(v), "po": po, "numbers": [inv] if pd.notna(inv) else [],
                    "amount": float(amt), "rows": [int(row)], "date": blank_to_none(dt),
                    "gst_separate": pd.notna(gst)})
    return out


def bill_row(b: dict, repeated: dict, by_number: dict, is_sheet: bool) -> dict:
    """One invoice (or invoices billed together) on a PO, with its duplicate marks."""
    return {"numbers": b["numbers"], "po": b["po"], "amount": b["amount"], "rows": b["rows"], "date": b["date"],
            # A repeated row in the Invoices sheet is a second claim even on the same PO.
            "repeated": is_sheet and any(len(repeated[n]) > 1 for n in b["numbers"]),
            "other_pos": sorted({o["po"] for n in b["numbers"] for o in repeated[n]
                                 if o["po"] and o["po"] != b["po"]}),
            "other_vendors": sorted({o for n in b["numbers"] for o in by_number[n] if o != b["vendor"]})}


# --------------------------------------------------------------------------- #
# Assertions
# --------------------------------------------------------------------------- #

def limit_status(low: float, high: float, limit: float, tol: float) -> str:
    """Compare an amount before GST (low) and with GST (high) to a budget.

    Sheets rarely say whether a budget includes GST. Over it either way = FAIL,
    over it only once GST is added = REVIEW.
    """
    if low > limit + tol:
        return FAIL
    return REVIEW if high > limit + tol else PASS


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    if not any(has(data, k) for k in ("po_lines", "purchase_orders", "invoices")):
        return out, {}
    tol = s.amount_tolerance
    pos = collect_pos(data)
    from_sheet = sheet_bills(data, pos)
    sheet_vendors = {b["vendor"] for b in from_sheet}
    gst_vendors = sheet_vendors - {b["vendor"] for b in from_sheet if b["gst_separate"]}  # amounts include GST
    claims = claim_bills(data)
    bills = from_sheet + [b for b in claims if b["vendor"] not in sheet_vendors]

    budgets: dict[str, list[tuple]] = defaultdict(list)  # vendor -> [(project or None, amount)]
    if has(data, "budgets"):
        df = data["budgets"]
        for v, pr, amt in zip(df["vendor_id"], col(df, "project_id"), number(df, "allocated_budget")):
            if pd.notna(v) and pd.notna(amt):
                budgets[str(v)].append((blank_to_none(pr), float(amt)))

    pos_of, bills_of = defaultdict(dict), defaultdict(list)
    for (v, po), p in pos.items():
        pos_of[v][po] = p
    for b in bills:
        bills_of[b["vendor"]].append(b)

    # Invoice number -> {vendor: {amounts}}, to spot one invoice used by two vendors.
    # Only an invoice billed on its own has a known amount.
    by_number: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for b in bills:
        for n in b["numbers"]:
            amounts = by_number[n][b["vendor"]]
            if len(b["numbers"]) == 1 and b["amount"] > 0:
                amounts.add(round(b["amount"], 2))

    names = first_text(data, "vendor_name")
    own = not has(data, "purchase_orders")  # with that sheet budget_po / invoices report these
    cards, po_rows = [], []

    for v in sorted(set(pos_of) | set(bills_of) | set(budgets)):
        vpos, vbills, is_sheet = pos_of[v], bills_of[v], v in sheet_vendors
        with_tax = v in gst_vendors
        who = f"{names[v]} ({v})" if v in names else f"vendor {v}"

        def report(code, sev, msg, entity_type="vendor", entity_id=None, vendor=v, **details):
            out.append(finding(code, sev, CAT, msg, vendor_id=None if vendor == NO_VENDOR else vendor,
                               entity_type=entity_type, entity_id=entity_id or vendor, **details))

        repeated: dict[str, list] = defaultdict(list)  # invoice number -> the bills that quote it
        po_invoiced: dict[str, float] = defaultdict(float)
        for b in vbills:
            po_invoiced[b["po"]] += b["amount"]
            for n in b["numbers"]:
                repeated[n].append(b)
        orphan = [b for b in vbills if b["po"] not in vpos]
        bills_on = defaultdict(list)
        for b in vbills:
            bills_on[b["po"]].append(bill_row(b, repeated, by_number, is_sheet))

        # ---- per PO: invoices <= PO value ------------------------------- #
        over_pos, unsure_pos, vendor_rows = [], [], []
        for po, p in vpos.items():
            limit = p["value_gst"] if with_tax else p["value"]  # compare like with like
            invoiced = po_invoiced.get(po, 0.0)
            over = invoiced - limit
            if over > limit * s.invoice_tolerance_pct / 100 + tol:
                status = "EXCEEDED"
                over_pos.append((po, invoiced, limit, over))
                if own and is_sheet:
                    report("EXCESS_INVOICE_CLAIM", "high",
                           f"PO {po}: invoices total {money(invoiced)} against a PO value of {money(limit)}, "
                           f"excess {money(over)}", "po", po, po_amount=limit, invoiced=invoiced, excess=over)
            elif not invoiced:
                status = "NOT_INVOICED"
            elif invoiced > p["value"] * (1 + s.invoice_tolerance_pct / 100) + tol:
                status = "CHECK_GST"  # fits the PO only if these amounts include GST
                unsure_pos.append((po, invoiced, p["value"], limit))
            else:
                status = "FULLY_INVOICED" if abs(over) <= tol else "PARTIAL"
            vendor_rows.append({
                "vendor_id": v, "po_number": po, "po_date": p["po_date"], "project_id": p["project_id"],
                "po_value": limit, "invoiced": invoiced, "remaining": limit - invoiced,
                "invoiced_pct": invoiced / limit * 100 if limit > 0 else None, "status": status,
                "bills": bills_on[po]})
        if orphan:
            vendor_rows.append({
                "vendor_id": v, "po_number": None, "po_date": None, "project_id": None, "po_value": None,
                "invoiced": sum(b["amount"] for b in orphan), "remaining": None, "invoiced_pct": None,
                "status": "UNKNOWN_PO", "bills": [bill_row(b, repeated, by_number, is_sheet) for b in orphan]})
            for b in orphan if own else []:
                report("INVOICE_UNKNOWN_PO", "high",
                       f"Invoice {', '.join(b['numbers']) or '(no number)'} ({money(b['amount'])}) quotes PO "
                       f"{b['po'] or '(blank)'}, which is not in the uploaded files",
                       "invoice", ", ".join(b["numbers"]) or None, po_number=b["po"], excel_rows=b["rows"])
        order = {"EXCEEDED": 0, "UNKNOWN_PO": 1, "CHECK_GST": 1, "PARTIAL": 2, "FULLY_INVOICED": 2, "NOT_INVOICED": 3}
        vendor_rows.sort(key=lambda r: (order[r["status"]], -r["invoiced"], -(r["po_value"] or 0)))
        po_rows += vendor_rows

        # ---- budget: sum(Y) <= Z and sum(X) <= Z ------------------------- #
        def gst_range(b) -> tuple[float, float]:
            """(before GST, with GST) of a bill, using the GST share of its own PO."""
            p = vpos.get(b["po"])
            share = p["value_gst"] / p["value"] if p and p["value"] > 0 else 1.0
            return (b["amount"] / share, b["amount"]) if with_tax else (b["amount"], b["amount"] * share)

        def scope(name, limit, inside) -> dict:
            """POs and invoices (before, with GST) that one budget amount has to cover."""
            bb = vbills if name is None else [b for b in vbills if b["po"] in inside]
            return {"project": name, "budget": limit,
                    "POs": (sum(p["value"] for p in inside.values()), sum(p["value_gst"] for p in inside.values())),
                    "Invoices": (sum(gst_range(b)[0] for b in bb), sum(gst_range(b)[1] for b in bb))}

        rows = budgets.get(v, [])
        budget = sum(a for _, a in rows) if rows else None
        total = scope(None, budget, vpos)
        scopes, unbudgeted = [total], []
        if rows and all(pr for pr, _ in rows):
            # Each project with its own budget must hold by itself, not only the vendor total.
            per_project: dict[str, float] = defaultdict(float)
            for pr, a in rows:
                per_project[pr] += a
            unbudgeted = sorted({p["project_id"] for p in vpos.values() if p["project_id"]} - set(per_project))
            if len(per_project) > 1:  # with one project the vendor total already is that check
                scopes += [scope(pr, a, {po: p for po, p in vpos.items() if p["project_id"] == pr})
                           for pr, a in per_project.items()]

        checks = []
        for key, title, what, code in (
                ("PO_WITHIN_BUDGET", "POs are within the budget", "POs", "BUDGET_EXCEEDED"),
                ("INVOICES_WITHIN_BUDGET", "Invoices are within the budget", "Invoices", "INVOICED_OVER_BUDGET")):
            if budget is None:
                checks.append(assertion(key, title, NOT_CHECKED,
                                        "This vendor has no row in the Budget sheet" if has(data, "budgets")
                                        else "No Budget sheet uploaded, so there is nothing to compare with"))
                continue
            judged = [(sc, limit_status(*sc[what], sc["budget"], tol)) for sc in scopes]
            # A failing project says more than the vendor total, so prefer it.
            failed = [sc for sc, st in judged if st == FAIL and sc["project"]] or \
                     [sc for sc, st in judged if st == FAIL]
            unsure = [sc for sc, st in judged if st == REVIEW]
            sc = (failed or unsure or [total])[0]
            (low, high), z = sc[what], sc["budget"]
            where = f" for project {sc['project']}" if sc["project"] else ""
            used_pct = low / z * 100 if z > 0 else 0
            if failed:
                status = FAIL
                text = (f"{what}{where} total {money(low)}{' before GST' if high > low + tol else ''}, "
                        f"{money(low - z)} over the budget of {money(z)}")
                for f in failed if own else []:
                    amt, lim = f[what][0], f["budget"]
                    report(code, "high",
                           f"{what} for {who}" + (f", project {f['project']}," if f["project"] else "")
                           + f" total {money(amt)}, above the budget of {money(lim)} by {money(amt - lim)}",
                           "budget", allocated=lim, total=amt, excess=amt - lim, project_id=f["project"])
            elif unsure:
                status = REVIEW
                text = (f"{what}{where} total {money(low)} before GST but {money(high)} with GST, over the budget of "
                        f"{money(z)}. Confirm whether the budget includes GST")
            elif what == "POs" and unbudgeted:
                status, text = REVIEW, f"No budget given for project {', '.join(unbudgeted)}"
            else:
                status = PASS
                text = f"{what} total {money(low)} of the {money(z)} budget, {money(z - low)} left"
                if what == "POs" and used_pct >= s.budget_warn_pct:
                    status, text = REVIEW, f"{text} ({used_pct:.1f}% committed)"
                    if own:
                        report("BUDGET_NEAR_LIMIT", "low", f"Budget for {who} is {used_pct:.1f}% committed",
                               "budget", utilization_pct=used_pct)
            checks.append(assertion(key, title, status, text, actual=low, limit=z, difference=low - z))
        if budget is None and own and has(data, "budgets") and vpos:
            report("PO_WITHOUT_BUDGET", "medium",
                   f"{len(vpos)} PO(s) worth {money(total['POs'][0])} for {who} have no allocated budget",
                   "budget", po_committed=total["POs"][0])

        # ---- each PO ------------------------------------------------------ #
        key, title = "INVOICES_WITHIN_PO", "Invoices are within each PO"
        if not vbills:
            checks.append(assertion(key, title, NOT_CHECKED, "Nothing has been invoiced yet"))
        elif over_pos:
            po, x, y, diff = max(over_pos, key=lambda t: t[3])
            checks.append(assertion(
                key, title, FAIL, f"{len(over_pos)} PO(s) over-invoiced. Largest: PO {po}, invoices {money(x)} "
                f"against {money(y)}, {money(diff)} over", actual=x, limit=y, difference=diff))
        elif not vpos:
            checks.append(assertion(key, title, NOT_CHECKED, "No PO of this vendor was uploaded"))
        elif unsure_pos:
            po, x, y, y_gst = unsure_pos[0]
            checks.append(assertion(
                key, title, REVIEW, f"PO {po}: invoices {money(x)} are above the PO value before GST ({money(y)}) but "
                f"inside it with GST ({money(y_gst)}). The Invoices sheet has no GST column, so confirm the amounts "
                f"include GST" + (f" ({len(unsure_pos) - 1} more PO(s))" if len(unsure_pos) > 1 else "")))
        else:
            n = sum(1 for po in vpos if po_invoiced.get(po))
            checks.append(assertion(key, title, PASS, f"All {n} invoiced PO(s) are inside their PO value"))

        # ---- every billed rupee has an invoice on a known PO -------------- #
        key, title = "INVOICE_AND_PO_KNOWN", "Every billed amount has an invoice and a PO"
        unnumbered = sum(b["amount"] for b in vbills if not b["numbers"])
        problems = ([f"{money(unnumbered)} billed with no invoice number"] if unnumbered else []) + \
                   ([f"{len(orphan)} invoice(s) quote a PO that is not in the uploaded files"] if orphan else [])
        if not vbills:
            checks.append(assertion(key, title, NOT_CHECKED, "Nothing has been invoiced yet"))
        else:
            checks.append(assertion(key, title, FAIL if problems else PASS,
                                    "; ".join(problems) or f"{len(repeated)} invoice(s), all linked to a PO"))

        # ---- the same invoice twice, inside this vendor ------------------- #
        key, title = "NO_DUPLICATE_INVOICE", "No invoice is claimed twice"
        if is_sheet:
            twice = [n for n, bs in repeated.items() if len(bs) > 1]
        else:  # one invoice on several lines of a PO is normal; on several POs it needs a look
            twice = [n for n, bs in repeated.items() if len({b["po"] for b in bs}) > 1]
        if not repeated:
            checks.append(assertion(key, title, NOT_CHECKED, "No invoice numbers"))
        elif twice:
            n = twice[0]
            on = ", ".join(sorted({b["po"] or "(no PO)" for b in repeated[n]}))
            more = f"; {len(twice) - 1} more invoice(s) also repeat" if len(twice) > 1 else ""
            checks.append(assertion(key, title, FAIL if is_sheet else REVIEW,
                                    f"Invoice {n} is used {len(repeated[n])} times, on PO {on}{more}"))
        else:
            checks.append(assertion(key, title, PASS, f"{len(repeated)} invoice number(s) checked"))

        # ---- the same invoice under another vendor ------------------------ #
        key, title = "NOT_SHARED_WITH_VENDOR", "No invoice is shared with another vendor"
        shared = {n: sorted(o for o in by_number[n] if o != v) for n in repeated if len(by_number[n]) > 1}
        same = [(n, o) for n, others in shared.items() for o in others if by_number[n][v] & by_number[n][o]]
        if not repeated:
            checks.append(assertion(key, title, NOT_CHECKED, "No invoice numbers"))
        elif shared:
            n = same[0][0] if same else next(iter(shared))
            checks.append(assertion(
                key, title, FAIL if same else REVIEW,
                f"Invoice {n} is also claimed by {', '.join(names.get(o, o) for o in shared[n])}"
                + (" for the same amount" if same
                   else "; the amounts differ or are not known, so it may be a coincidence")))
            for n, o in same:
                if v < o:  # report each pair of vendors once
                    amt = max(by_number[n][v] & by_number[n][o])
                    report("INVOICE_ACROSS_VENDORS", "high",
                           f"Invoice {n} ({money(amt)}) is claimed by two vendors: {who} and {names.get(o, o)} ({o})",
                           "invoice", n, vendors=[v, o], amount=amt)
        else:
            checks.append(assertion(key, title, PASS, "No other vendor in this upload uses these invoice numbers"))

        # ---- claimed-details file against the Invoices sheet -------------- #
        claimed = {n for b in claims if b["vendor"] == v for n in b["numbers"]}
        if is_sheet and claimed:
            missing = sorted(claimed - set(repeated))
            more = f" and {len(missing) - 5} more" if len(missing) > 5 else ""
            checks.append(assertion(
                "CLAIMS_MATCH_INVOICES", "Claimed invoices exist in the Invoices sheet", FAIL if missing else PASS,
                f"Missing from the Invoices sheet: {', '.join(missing[:5])}{more}" if missing
                else f"All {len(claimed)} invoice(s) found"))

        invoiced = sum(b["amount"] for b in vbills)
        po_value = total["POs"][1 if with_tax else 0]
        cards.append({
            "vendor_id": v, "vendor_name": names.get(v),
            "projects": sorted({p["project_id"] for p in vpos.values() if p["project_id"]}),
            "budget": budget, "po_count": len(vpos), "po_value": po_value, "po_value_gst": total["POs"][1],
            "invoice_count": len(repeated), "invoiced": invoiced, "po_balance": po_value - invoiced,
            "budget_left": None if budget is None else budget - invoiced,
            "amount_basis": "with GST" if with_tax else "before GST", "assertions": checks,
            "_from_claims": any(p["from_claims"] for p in vpos.values())})

    return out, {"vendor_audit": cards, "vendor_audit_pos": to_jsonable(po_rows)}


def finish(cards: list[dict], findings: list[dict]) -> list[dict]:
    """Add the assertions that depend on every other checker, then give each vendor a verdict."""
    per_vendor = defaultdict(list)
    for f in findings:
        per_vendor[f["vendor_id"] or NO_VENDOR].append(f)
    rank = {"high": 0, "medium": 1, "low": 2}
    for c in cards:
        mine = sorted(per_vendor[c["vendor_id"]], key=lambda f: rank[f["severity"]])
        lines = [f for f in mine if f["check"] in LINE_CHECKS]
        others = [f for f in mine if f["check"] not in LINE_CHECKS | CARD_CHECKS]
        for key, title, group, ok in (
                ("LINE_ARITHMETIC", "Quantities, rates, GST and balances add up", lines,
                 "Every PO line recalculates correctly"),
                ("OTHER_CHECKS", "No other audit finding is open", others, "Nothing else was flagged")):
            if key == "LINE_ARITHMETIC" and not c["_from_claims"]:
                c["assertions"].append(assertion(key, title, NOT_CHECKED, "No claimed-details lines for this vendor"))
            elif group:
                more = f" (+{len(group) - 1} more)" if len(group) > 1 else ""
                c["assertions"].append(assertion(key, title, FAIL if group[0]["severity"] == "high" else REVIEW,
                                                 group[0]["message"] + more))
            else:
                c["assertions"].append(assertion(key, title, PASS, ok))
        del c["_from_claims"]
        states = [a["status"] for a in c["assertions"]]
        # A vendor is never "passed" while its budget has not been compared.
        c["verdict"] = ("FAILED" if FAIL in states else "REVIEW" if REVIEW in states
                        else "INCOMPLETE" if c["budget"] is None or not c["po_count"] else "PASSED")
        c["assertion_counts"] = {k: states.count(k) for k in (PASS, FAIL, REVIEW, NOT_CHECKED)}
        c["findings"] = len(mine)
    order = {"FAILED": 0, "REVIEW": 1, "INCOMPLETE": 2, "PASSED": 3}
    return to_jsonable(sorted(cards, key=lambda c: (order[c["verdict"]], -c["invoiced"])))
