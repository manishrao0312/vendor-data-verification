"""Vendor, project and site consistency across all sheets.

Rules
  DUPLICATE_VENDOR_ID        vendor ID listed more than once in the vendor master
  DUPLICATE_VENDOR_NAME      same vendor name registered under different IDs
  UNKNOWN_VENDOR             a sheet references a vendor ID not in the vendor master
  INACTIVE_VENDOR_ACTIVITY   blocked/inactive/blacklisted vendor has POs or invoices
  UNKNOWN_SITE               a sheet references a site ID not in the site master
  SITE_VENDOR_MISMATCH       site master assigns the site to a different vendor
  HARDWARE_UNKNOWN_PO        hardware row quotes a PO that does not exist
  HARDWARE_VENDOR_MISMATCH   hardware vendor differs from its PO's vendor
  SITE_PROJECT_MISMATCH      hardware's PO project differs from the site's project
  INVALID_COORDINATES        latitude/longitude outside valid range
"""
from __future__ import annotations

import re

import pandas as pd

from ..config import Settings
from ..findings import finding, has

CAT = "Vendor & location"
INACTIVE = {"inactive", "blocked", "blacklisted", "suspended", "terminated", "debarred"}
VENDOR_SHEETS = ["budgets", "purchase_orders", "invoices", "hardware", "replacements", "distances", "sites"]
SITE_SHEETS = {"hardware": ["site_id"], "replacements": ["site_id"], "installed_base": ["site_id"],
               "distances": ["from_site_id", "to_site_id"]}


def _norm_name(name: str) -> str:
    name = re.sub(r"[^a-z0-9 ]", " ", str(name).lower())
    name = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|co|company|corp|the)\b", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []

    # --- vendor master --------------------------------------------------- #
    if has(data, "vendors"):
        v = data["vendors"]
        known = set(v["vendor_id"].dropna())
        for vid, g in v[v["vendor_id"].notna() & v.duplicated("vendor_id", keep=False)].groupby("vendor_id"):
            out.append(finding("DUPLICATE_VENDOR_ID", "medium", CAT,
                               f"Vendor ID {vid} is listed {len(g)} times in the vendor master",
                               vendor_id=vid, entity_type="vendor", entity_id=vid))
        if "vendor_name" in v.columns:
            vn = v[v["vendor_name"].notna()].assign(_n=lambda x: x["vendor_name"].map(_norm_name))
            for name, g in vn.groupby("_n"):
                ids = sorted(g["vendor_id"].dropna().unique())
                if len(ids) > 1:
                    out.append(finding("DUPLICATE_VENDOR_NAME", "medium", CAT,
                                       f"Vendor '{g['vendor_name'].iloc[0]}' is registered under several IDs: {', '.join(ids)}",
                                       vendor_id=ids[0], entity_type="vendor", entity_id=ids[0], vendor_ids=ids))

        for kind in VENDOR_SHEETS:
            if not has(data, kind) or "vendor_id" not in data[kind].columns:
                continue
            df = data[kind]
            unk = df[df["vendor_id"].notna() & ~df["vendor_id"].isin(known)]
            for vid, g in unk.groupby("vendor_id"):
                out.append(finding("UNKNOWN_VENDOR", "high" if kind in ("purchase_orders", "invoices") else "medium", CAT,
                                   f"{kind.replace('_', ' ').title()} references vendor {vid} ({len(g)} row(s)), "
                                   f"which is not in the vendor master",
                                   vendor_id=vid, entity_type="vendor", entity_id=vid, sheet=kind, rows=g["_row"].tolist()))

        if "status" in v.columns:
            bad = v[v["status"].fillna("").str.lower().isin(INACTIVE)]
            for _, r in bad.iterrows():
                for kind in ("purchase_orders", "invoices"):
                    if has(data, kind) and "vendor_id" in data[kind].columns:
                        n = int((data[kind]["vendor_id"] == r["vendor_id"]).sum())
                        if n:
                            out.append(finding("INACTIVE_VENDOR_ACTIVITY", "high", CAT,
                                               f"Vendor {r['vendor_id']} is '{r['status']}' but has {n} "
                                               f"{kind.replace('_', ' ')} record(s)",
                                               vendor_id=r["vendor_id"], entity_type="vendor",
                                               entity_id=r["vendor_id"], sheet=kind, count=n))

    # --- site master ------------------------------------------------------ #
    if has(data, "sites"):
        st = data["sites"]
        site_idx = st.drop_duplicates("site_id").set_index("site_id")
        for kind, cols in SITE_SHEETS.items():
            if not has(data, kind):
                continue
            df = data[kind]
            for c in cols:
                if c not in df.columns:
                    continue
                unk = df[df[c].notna() & ~df[c].isin(site_idx.index)]
                for sid, g in unk.groupby(c):
                    out.append(finding("UNKNOWN_SITE", "medium", CAT,
                                       f"{kind.replace('_', ' ').title()} references site {sid} ({len(g)} row(s)), "
                                       f"which is not in the site master",
                                       vendor_id=g["vendor_id"].iloc[0] if "vendor_id" in g else None,
                                       entity_type="site", entity_id=sid, sheet=kind))
            if "vendor_id" in site_idx.columns and "vendor_id" in df.columns and "site_id" in df.columns:
                j = df[df["site_id"].isin(site_idx.index)].join(site_idx[["vendor_id"]], on="site_id", rsuffix="_site")
                mm = j[j["vendor_id"].notna() & j["vendor_id_site"].notna() & (j["vendor_id"] != j["vendor_id_site"])]
                for (sid, vid), g in mm.groupby(["site_id", "vendor_id"]):
                    out.append(finding("SITE_VENDOR_MISMATCH", "medium", CAT,
                                       f"{kind.replace('_', ' ').title()} shows vendor {vid} at site {sid}, "
                                       f"but the site is assigned to {g['vendor_id_site'].iloc[0]}",
                                       vendor_id=vid, entity_type="site", entity_id=sid, sheet=kind))

        if {"latitude", "longitude"} <= set(st.columns):
            bad = st[(st["latitude"].abs() > 90) | (st["longitude"].abs() > 180)]
            for _, r in bad.iterrows():
                out.append(finding("INVALID_COORDINATES", "low", CAT,
                                   f"Site {r['site_id']} has invalid coordinates ({r['latitude']}, {r['longitude']})",
                                   vendor_id=r.get("vendor_id"), entity_type="site", entity_id=r["site_id"]))

    # --- hardware vs PO --------------------------------------------------- #
    if has(data, "hardware", "purchase_orders") and "po_number" in data["hardware"].columns:
        hw = data["hardware"]
        po = data["purchase_orders"].drop_duplicates("po_number")
        po_cols = ["po_number", "vendor_id"] + (["project_id"] if "project_id" in po.columns else [])
        j = hw[hw["po_number"].notna()].merge(po[po_cols], on="po_number", how="left",
                                              suffixes=("", "_po"), indicator=True)
        for p, g in j[j["_merge"] == "left_only"].groupby("po_number"):
            out.append(finding("HARDWARE_UNKNOWN_PO", "high", CAT,
                               f"{len(g)} hardware unit(s) reference PO {p}, which does not exist",
                               vendor_id=g["vendor_id"].iloc[0] if "vendor_id" in g else None,
                               entity_type="po", entity_id=p, serials=g["serial_number"].tolist()))
        if "vendor_id" in hw.columns:
            mm = j[(j["_merge"] == "both") & j["vendor_id"].notna() & (j["vendor_id"] != j["vendor_id_po"])]
            for (p, vid), g in mm.groupby(["po_number", "vendor_id"]):
                out.append(finding("HARDWARE_VENDOR_MISMATCH", "high", CAT,
                                   f"{len(g)} hardware unit(s) listed under vendor {vid} but PO {p} belongs to "
                                   f"{g['vendor_id_po'].iloc[0]}",
                                   vendor_id=vid, entity_type="po", entity_id=p, serials=g["serial_number"].tolist()))
        if ("project_id" in po.columns and has(data, "sites") and "project_id" in data["sites"].columns
                and "site_id" in hw.columns):
            sp = data["sites"].drop_duplicates("site_id").set_index("site_id")["project_id"]
            j["site_project"] = j["site_id"].map(sp)
            mm = j[j["project_id"].notna() & j["site_project"].notna() & (j["project_id"] != j["site_project"])]
            for (sid, p), g in mm.groupby(["site_id", "po_number"]):
                out.append(finding("SITE_PROJECT_MISMATCH", "medium", CAT,
                                   f"Hardware at site {sid} was bought on PO {p} (project {g['project_id'].iloc[0]}), "
                                   f"but the site belongs to project {g['site_project'].iloc[0]}",
                                   vendor_id=g["vendor_id"].iloc[0] if "vendor_id" in g else None,
                                   entity_type="site", entity_id=sid))
    return out, {}
