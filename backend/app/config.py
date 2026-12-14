"""Runtime configuration and default verification tolerances."""
from __future__ import annotations

import os
from dataclasses import dataclass, asdict


@dataclass
class Settings:
    # Distance: flag when claimed exceeds verified by more than these percentages.
    distance_tolerance_pct: float = 10.0
    distance_high_pct: float = 25.0
    # Multiplier applied to straight-line (haversine) distance when no verified
    # distance is supplied and both sites have coordinates.
    road_factor: float = 1.3
    # Invoices may exceed the PO by this percentage before being flagged.
    invoice_tolerance_pct: float = 0.0
    # Budget utilisation (PO commitments / allocation) that triggers a warning.
    budget_warn_pct: float = 90.0
    # Parse ambiguous dates such as 03/04/2025 as day-first.
    dayfirst: bool = True
    # PO line checks: GST rate applied on the basic value, and the rounding
    # difference (in currency units) tolerated in any arithmetic comparison.
    gst_rate_pct: float = 18.0
    amount_tolerance: float = 1.0
    # "Beyond 150 km" surcharge: flag when the extra km billed per 150-km-slab
    # replacement on the same PO averages more than this.
    max_extra_km_per_replacement: float = 100.0

    def to_dict(self) -> dict:
        return asdict(self)


MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
# Same connection string you use in MongoDB Compass.
MONGO_DB = os.getenv("MONGO_DB", "vendor_verification")
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")

SEVERITY_WEIGHT = {"high": 10, "medium": 4, "low": 1}
