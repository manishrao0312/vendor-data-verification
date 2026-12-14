"""Hardware serial-number checks.

Serial numbers are compared after normalisation (upper case, no spaces/dashes),
so "SN-1001 a" and "sn1001A" count as the same unit.

Rules
  SERIAL_CONFLICT    one serial recorded with different vendor/manufacturer/model/site
  DUPLICATE_SERIAL   same serial recorded more than once with identical details
                     (high when it is billed on more than one PO)
Table
  serial_duplicates  one row per repeated serial with the conflicting values
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..findings import finding, has, records

CAT = "Hardware serials"
ATTRS = ["vendor_id", "manufacturer", "model", "site_id", "po_number"]


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    tables: dict[str, list] = {}
    if not has(data, "hardware"):
        return out, tables
    hw = data["hardware"]
    hw = hw[hw["serial_number"].notna()]
    rows = []

    for serial, g in hw[hw.duplicated("serial_number", keep=False)].groupby("serial_number"):
        values = {a: sorted(g[a].dropna().astype(str).unique().tolist()) for a in ATTRS if a in g.columns}
        conflicts = [a for a in ("vendor_id", "manufacturer", "model", "site_id") if len(values.get(a, [])) > 1]
        multi_po = len(values.get("po_number", [])) > 1
        raw = sorted(g["serial_number_raw"].dropna().unique().tolist()) if "serial_number_raw" in g else []
        vendor = values.get("vendor_id", [None])[0] if values.get("vendor_id") else None
        where = ", ".join(map(str, g["_row"]))
        if conflicts:
            detail = "; ".join(f"{c.replace('_', ' ')}: {' vs '.join(values[c])}" for c in conflicts)
            out.append(finding(
                "SERIAL_CONFLICT", "high", CAT,
                f"Serial {serial} is recorded {len(g)} times with conflicting {detail} (rows {where})",
                vendor_id=vendor, entity_type="serial", entity_id=serial,
                conflicts=conflicts, values=values, raw_forms=raw))
        else:
            out.append(finding(
                "DUPLICATE_SERIAL", "high" if multi_po else "medium", CAT,
                f"Serial {serial} is recorded {len(g)} times"
                + (f" across POs {', '.join(values['po_number'])}" if multi_po else "") + f" (rows {where})",
                vendor_id=vendor, entity_type="serial", entity_id=serial, values=values, raw_forms=raw))
        rows.append({"serial_number": serial, "occurrences": len(g),
                     "conflicts": ", ".join(conflicts) or ("po_number" if multi_po else "none"),
                     **{a: ", ".join(v) for a, v in values.items()}})

    tables["serial_duplicates"] = records(pd.DataFrame(rows)) if rows else []
    return out, tables
