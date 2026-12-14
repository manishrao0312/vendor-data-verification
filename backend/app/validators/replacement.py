"""Hardware replacement verification (old unit at a tower swapped for a new one).

Rules
  REPLACEMENT_MISSING_SERIAL   old or new serial is blank
  REPLACEMENT_SAME_SERIAL      old serial == new serial (nothing was replaced)
  NEW_SERIAL_NOT_PROCURED      new serial is not in the hardware (purchase) register
  NEW_SERIAL_SITE_MISMATCH     register places the new unit at a different site
  NEW_SERIAL_VENDOR_MISMATCH   register lists a different vendor for the new unit
  NEW_SERIAL_REUSED            same new serial claimed in more than one replacement
  OLD_SERIAL_REPLACED_TWICE    same old serial "removed" in more than one replacement
  RECYCLED_HARDWARE            a unit claimed as new was removed as old elsewhere
  OLD_SERIAL_NOT_AT_SITE       old serial not in the installed-base list for that site
                               (only when an installed-base sheet is supplied)
  REPLACEMENT_BEFORE_PO        replacement dated before the new unit's PO
  MISSING_EVIDENCE             no photo/document reference for the replacement
Table
  replacement_status           one row per replacement with VERIFIED / FLAGGED and reasons
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..findings import finding, has, records

CAT = "Replacements"


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    tables: dict[str, list] = {}
    if not has(data, "replacements"):
        return out, tables
    rep = data["replacements"].copy()
    if "replacement_id" not in rep.columns or rep["replacement_id"].isna().all():
        rep["replacement_id"] = "ROW" + rep["_row"].astype(str)
    rep["replacement_id"] = rep["replacement_id"].fillna("ROW" + rep["_row"].astype(str))
    if "vendor_id" not in rep.columns:
        rep["vendor_id"] = None

    reasons: dict[str, list[str]] = {rid: [] for rid in rep["replacement_id"]}

    def flag(r, code, sev, msg, **extra):
        reasons[r["replacement_id"]].append(code)
        out.append(finding(code, sev, CAT, f"Replacement {r['replacement_id']} at site {r['site_id']}: {msg}",
                           vendor_id=r["vendor_id"], entity_type="replacement",
                           entity_id=r["replacement_id"], site_id=r["site_id"],
                           old_serial=r["old_serial"], new_serial=r["new_serial"], **extra))

    hw = data.get("hardware")
    hw_idx = hw[hw["serial_number"].notna()].drop_duplicates("serial_number").set_index("serial_number") \
        if has(data, "hardware") else pd.DataFrame()
    pos = data["purchase_orders"].drop_duplicates("po_number").set_index("po_number") \
        if has(data, "purchase_orders") else pd.DataFrame()
    base = None
    if has(data, "installed_base"):
        ib = data["installed_base"]
        base = set(zip(ib["site_id"], ib["serial_number"]))

    new_counts = rep["new_serial"].value_counts()
    old_counts = rep["old_serial"].value_counts()
    old_set = set(rep["old_serial"].dropna())

    for _, r in rep.iterrows():
        old, new = r["old_serial"], r["new_serial"]
        if old is None or new is None:
            flag(r, "REPLACEMENT_MISSING_SERIAL", "high",
                 f"{'old' if old is None else 'new'} serial number is missing")
            if new is None:
                continue
        elif old == new:
            flag(r, "REPLACEMENT_SAME_SERIAL", "high", f"old and new serial are identical ({new})")

        if new_counts.get(new, 0) > 1:
            others = rep[(rep["new_serial"] == new) & (rep["replacement_id"] != r["replacement_id"])]
            flag(r, "NEW_SERIAL_REUSED", "high",
                 f"new serial {new} is also claimed in {', '.join(others['replacement_id'])}")
        if old is not None and old_counts.get(old, 0) > 1:
            flag(r, "OLD_SERIAL_REPLACED_TWICE", "high", f"old serial {old} is reported as removed more than once")
        if new in old_set and new != old:
            flag(r, "RECYCLED_HARDWARE", "high",
                 f"serial {new} is claimed as new here but was removed as old hardware in another replacement")

        if not hw_idx.empty:
            if new not in hw_idx.index:
                flag(r, "NEW_SERIAL_NOT_PROCURED", "high", f"new serial {new} is not in the hardware purchase register")
            else:
                h = hw_idx.loc[new]
                if h.get("site_id") and r["site_id"] and h["site_id"] != r["site_id"]:
                    flag(r, "NEW_SERIAL_SITE_MISMATCH", "high",
                         f"hardware register places {new} at site {h['site_id']}")
                if h.get("vendor_id") and r["vendor_id"] and h["vendor_id"] != r["vendor_id"]:
                    flag(r, "NEW_SERIAL_VENDOR_MISMATCH", "medium",
                         f"hardware register lists {new} under vendor {h['vendor_id']}")
                po = h.get("po_number")
                if (po and not pos.empty and po in pos.index and "po_date" in pos.columns
                        and "replacement_date" in rep.columns and pd.notna(r["replacement_date"])
                        and pd.notna(pos.loc[po, "po_date"]) and r["replacement_date"] < pos.loc[po, "po_date"]):
                    flag(r, "REPLACEMENT_BEFORE_PO", "medium",
                         f"replaced on {r['replacement_date']:%Y-%m-%d}, before PO {po} "
                         f"({pos.loc[po, 'po_date']:%Y-%m-%d}) for the new unit")

        if base is not None and old is not None and (r["site_id"], old) not in base:
            flag(r, "OLD_SERIAL_NOT_AT_SITE", "high",
                 f"old serial {old} is not in the installed-base record for this site")

        if "evidence_ref" in rep.columns and not r.get("evidence_ref"):
            flag(r, "MISSING_EVIDENCE", "low", "no supporting photo/document reference")

    rep["issues"] = rep["replacement_id"].map(lambda rid: ", ".join(dict.fromkeys(reasons[rid])))
    rep["verification"] = rep["issues"].map(lambda x: "FLAGGED" if x else "VERIFIED")
    cols = ["replacement_id", "vendor_id", "site_id", "old_serial", "new_serial",
            "replacement_date", "evidence_ref", "verification", "issues"]
    tables["replacement_status"] = records(rep, cols)
    return out, tables
