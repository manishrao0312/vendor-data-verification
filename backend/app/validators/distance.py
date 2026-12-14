"""Distance claim verification.

Deviation % = (claimed_km - verified_km) / verified_km * 100.
When verified_km is blank but both from/to sites have coordinates in the site
master, an estimate is used: straight-line (haversine) km x road_factor.

Rules
  DISTANCE_OVERCLAIM     deviation above distance_tolerance_pct (high above distance_high_pct)
  DISTANCE_UNVERIFIED    no verified distance and no coordinates to estimate one
  DISTANCE_ESTIMATED     verified distance estimated from coordinates (review)
  INVALID_DISTANCE       claimed distance missing, zero or negative
Table
  distance_verification  one row per claim with verified km, deviation, excess amount
"""
from __future__ import annotations

import math

import pandas as pd

from ..config import Settings
from ..findings import finding, has, records

CAT = "Distance"


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def check(data: dict[str, pd.DataFrame], s: Settings) -> tuple[list[dict], dict]:
    out: list[dict] = []
    tables: dict[str, list] = {}
    if not has(data, "distances"):
        return out, tables
    d = data["distances"].copy()
    for c in ("claim_id", "vendor_id", "verified_km", "from_site_id", "to_site_id", "rate_per_km"):
        if c not in d.columns:
            d[c] = None
    d["claim_id"] = d["claim_id"].fillna("ROW" + d["_row"].astype(str))
    d["verified_km"] = pd.to_numeric(d["verified_km"], errors="coerce")
    d["basis"] = d["verified_km"].map(lambda v: "verified" if pd.notna(v) else None)

    coords = {}
    if has(data, "sites") and {"latitude", "longitude"} <= set(data["sites"].columns):
        st = data["sites"].dropna(subset=["site_id", "latitude", "longitude"])
        coords = {r.site_id: (r.latitude, r.longitude) for r in st.itertuples()}

    def estimate(r):
        if pd.notna(r["verified_km"]):
            return r["verified_km"]
        a, b = coords.get(r["from_site_id"]), coords.get(r["to_site_id"])
        if a and b:
            return round(haversine_km(*a, *b) * s.road_factor, 2)
        return None
    d["verified_km"] = d.apply(estimate, axis=1)
    d.loc[d["basis"].isna() & d["verified_km"].notna(), "basis"] = "estimated"
    d["basis"] = d["basis"].fillna("none")

    d["deviation_km"] = d["claimed_km"] - d["verified_km"]
    d["deviation_pct"] = d["deviation_km"] / d["verified_km"].where(d["verified_km"] > 0) * 100
    d["excess_amount"] = d["deviation_km"].clip(lower=0) * pd.to_numeric(d["rate_per_km"], errors="coerce")

    def status(r) -> str:
        if pd.isna(r["claimed_km"]) or r["claimed_km"] <= 0:
            return "INVALID"
        if pd.isna(r["deviation_pct"]):
            return "UNVERIFIED"
        if r["deviation_pct"] > s.distance_high_pct:
            return "HIGH_DEVIATION"
        if r["deviation_pct"] > s.distance_tolerance_pct:
            return "DEVIATION"
        return "OK"
    d["status"] = d.apply(status, axis=1)

    for _, r in d.iterrows():
        route = " → ".join(str(x) for x in (r.get("from_location") or r["from_site_id"],
                                            r.get("to_location") or r["to_site_id"]) if x)
        label = f"Claim {r['claim_id']}" + (f" ({route})" if route else "")
        common = dict(vendor_id=r["vendor_id"], entity_type="distance", entity_id=r["claim_id"],
                      claimed_km=r["claimed_km"], verified_km=r["verified_km"], basis=r["basis"])
        if r["status"] == "INVALID":
            out.append(finding("INVALID_DISTANCE", "medium", CAT,
                               f"{label}: claimed distance is invalid ({r['claimed_km']})", **common))
        elif r["status"] == "UNVERIFIED":
            out.append(finding("DISTANCE_UNVERIFIED", "low", CAT,
                               f"{label}: no verified distance or site coordinates to check {r['claimed_km']} km", **common))
        elif r["status"] in ("DEVIATION", "HIGH_DEVIATION"):
            amt = f"; potential overclaim {r['excess_amount']:,.2f}" if pd.notna(r["excess_amount"]) else ""
            out.append(finding(
                "DISTANCE_OVERCLAIM", "high" if r["status"] == "HIGH_DEVIATION" else "medium", CAT,
                f"{label}: claimed {r['claimed_km']:,.1f} km vs {r['basis']} {r['verified_km']:,.1f} km "
                f"(+{r['deviation_pct']:.1f}%){amt}",
                deviation_pct=r["deviation_pct"], excess_amount=r["excess_amount"], **common))
        if r["basis"] == "estimated" and r["status"] != "INVALID":
            out.append(finding("DISTANCE_ESTIMATED", "low", CAT,
                               f"{label}: verified distance estimated from site coordinates "
                               f"({r['verified_km']:,.1f} km) — confirm with a measured route", **common))

    cols = ["claim_id", "vendor_id", "from_site_id", "to_site_id", "from_location", "to_location",
            "claimed_km", "verified_km", "basis", "deviation_km", "deviation_pct", "rate_per_km",
            "excess_amount", "status"]
    tables["distance_verification"] = records(d.sort_values("deviation_pct", ascending=False, na_position="last"), cols)
    return out, tables
