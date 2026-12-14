"""The single shape every validation rule reports a discrepancy in."""
from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np
import pandas as pd


def to_jsonable(value):
    """Convert pandas/numpy values to plain Python so MongoDB and JSON accept them."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else round(f, 2)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.isoformat()
    return value


def finding(check: str, severity: str, category: str, message: str, *,
            vendor_id=None, entity_type: str | None = None, entity_id=None, **details) -> dict:
    """Build one discrepancy record.

    check     machine code, e.g. EXCESS_INVOICE_CLAIM
    severity  high | medium | low
    category  dashboard group, e.g. "Invoices"
    message   plain-language sentence a reviewer can act on
    details   any extra evidence (amounts, rows, conflicting values)
    """
    return {
        "check": check,
        "severity": severity,
        "category": category,
        "message": message,
        "vendor_id": to_jsonable(vendor_id),
        "entity_type": entity_type,
        "entity_id": to_jsonable(entity_id),
        "details": to_jsonable(details),
    }


def records(df: pd.DataFrame, columns: list[str] | None = None) -> list[dict]:
    """DataFrame -> list of JSON-safe dicts (internal columns starting with _ dropped)."""
    if df is None or df.empty:
        return []
    cols = [c for c in (columns or df.columns) if c in df.columns and not str(c).startswith("_")]
    return [to_jsonable(r) for r in df[cols].to_dict(orient="records")]


def col(df: pd.DataFrame | None, name: str) -> pd.Series:
    """Column if present, else an all-None series (lets rules run on partial data)."""
    if df is None:
        return pd.Series(dtype=object)
    return df[name] if name in df.columns else pd.Series([None] * len(df), index=df.index, dtype=object)


def has(data: dict, *kinds: str) -> bool:
    return all(k in data and not data[k].empty for k in kinds)
