"""Excel ingestion and data cleaning.

Reads one or more workbooks, recognises each sheet as one of the known datasets
(by sheet name, falling back to its columns), maps column headers onto canonical
names and normalises identifiers, serial numbers, amounts and dates.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Iterable
from xml.etree import ElementTree

import openpyxl
import pandas as pd

from .config import Settings
from .findings import finding

# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #

SHEET_ALIASES: dict[str, list[str]] = {
    "po_lines": ["po lines", "po claimed details", "po claims", "claimed details", "po line items"],
    "vendors": ["vendors", "vendor", "vendor master", "vendor details", "vendor list"],
    "budgets": ["budgets", "budget", "budget allocation", "allocation", "allocated budget"],
    "purchase_orders": ["purchase orders", "purchase order", "po", "pos", "po details"],
    "invoices": ["invoices", "invoice", "invoice details", "bills"],
    "hardware": ["hardware", "hardware register", "serial numbers", "serials", "assets", "hardware purchased"],
    "replacements": ["replacements", "replacement", "hardware replacement", "replacement records"],
    "installed_base": ["installed base", "existing hardware", "site assets", "old hardware", "tower assets"],
    "sites": ["sites", "site", "site master", "locations", "towers", "site details"],
    "distances": ["distances", "distance", "distance claims", "travel", "distance verification"],
}

COLUMN_ALIASES: dict[str, list[str]] = {
    # --- PO line / claimed-details sheet (e.g. "Bujjamma_PO_Claimed details.xlsx") ---
    "customer_po_ref": ["customer po reference", "customer po ref", "customer po"],
    "item_description": ["product", "item", "item description", "description", "service description", "line description"],
    "po_qty": ["po qty", "po quantity", "ordered qty", "order qty"],
    "currency": ["currency", "curr"],
    "unit_price": ["unit price", "unit rate", "price"],
    "basic_value": ["basic po value", "basic value", "basic amount", "taxable value"],
    "gst_amount": ["gst", "gst amount", "tax", "tax amount", "total gst"],
    "cgst_amount": ["cgst", "cgst amount"],
    "sgst_amount": ["sgst", "sgst amount", "utgst"],
    "igst_amount": ["igst", "igst amount"],
    "invoice_numbers": ["vendor invoice no", "vendor invoice number", "vendor invoice nos", "invoice nos"],
    "billed_qty": ["billed qty", "billed quantity", "claimed qty", "invoiced qty"],
    "billed_value": ["billed value", "billed amount", "claimed value", "invoiced value"],
    "balance_qty": ["balance qty", "balance quantity", "pending qty"],
    "balance_value": ["balance value", "balance amount", "pending value"],
    # --- generic multi-sheet layout ---
    "vendor_id": ["vendor id", "vendorid", "vendor code", "vendor no", "vendor number", "supplier id"],
    "vendor_name": ["vendor name", "vendor", "supplier name", "supplier", "name"],
    "status": ["status", "vendor status", "active status"],
    "region": ["region", "circle", "zone", "state"],
    "project_id": ["project id", "project", "project code", "project no"],
    "fiscal_year": ["fiscal year", "fy", "financial year", "year"],
    "allocated_budget": ["allocated budget", "budget", "budget amount", "allocation", "allocated amount"],
    "po_number": ["service po no", "service po number", "po number", "po no", "po", "po id", "purchase order", "purchase order number", "po ref"],
    "po_date": ["service po date", "po date", "order date", "purchase order date"],
    "po_type": ["po type", "type", "category", "po category"],
    "po_amount": ["po amount", "po value", "order value", "amount", "po total"],
    "invoice_number": ["invoice number", "invoice no", "invoice id", "bill no", "bill number", "invoice"],
    "invoice_date": ["invoice date", "bill date", "date"],
    "invoice_amount": ["invoice amount", "invoice value", "bill amount", "amount", "claimed amount"],
    "serial_number": ["serial number", "serial no", "serial", "sr no", "s no", "sn"],
    "manufacturer": ["manufacturer", "make", "oem", "brand"],
    "model": ["model", "model no", "model number"],
    "site_id": ["site id", "site", "site code", "tower id", "location id"],
    "site_name": ["site name", "tower name", "location name", "location"],
    "install_date": ["install date", "installation date", "installed on"],
    "replacement_id": ["replacement id", "replacement no", "ticket id", "work order", "wo number"],
    "old_serial": ["old serial", "old serial number", "old serial no", "removed serial", "old sn"],
    "new_serial": ["new serial", "new serial number", "new serial no", "installed serial", "new sn"],
    "replacement_date": ["replacement date", "date of replacement", "date"],
    "evidence_ref": ["evidence", "evidence ref", "photo", "photo ref", "proof", "supporting document", "document ref"],
    "latitude": ["latitude", "lat"],
    "longitude": ["longitude", "lon", "lng", "long"],
    "claim_id": ["claim id", "claim no", "trip id", "claim"],
    "from_site_id": ["from site id", "from site", "origin site", "from location id"],
    "to_site_id": ["to site id", "to site", "destination site", "to location id"],
    "from_location": ["from location", "from", "origin"],
    "to_location": ["to location", "to", "destination"],
    "claimed_km": ["claimed km", "claimed distance", "reported distance", "vendor distance", "distance claimed", "claimed distance km"],
    "verified_km": ["verified km", "verified distance", "actual distance", "measured distance", "gis distance", "verified distance km"],
    "rate_per_km": ["rate per km", "rate", "rate km", "per km rate"],
}

# Columns that each dataset needs to be checked at all.
REQUIRED: dict[str, list[str]] = {
    "po_lines": ["po_number", "po_qty", "unit_price"],
    "vendors": ["vendor_id"],
    "budgets": ["vendor_id", "allocated_budget"],
    "purchase_orders": ["po_number", "vendor_id", "po_amount"],
    "invoices": ["invoice_number", "po_number", "invoice_amount"],
    "hardware": ["serial_number"],
    "replacements": ["site_id", "old_serial", "new_serial"],
    "installed_base": ["site_id", "serial_number"],
    "sites": ["site_id"],
    "distances": ["claimed_km"],
}

# Column signatures used when a sheet name is not recognised.
SIGNATURES: list[tuple[str, set[str]]] = [
    ("po_lines", {"po_number", "po_qty", "billed_qty"}),
    ("replacements", {"old_serial", "new_serial"}),
    ("distances", {"claimed_km"}),
    ("invoices", {"invoice_number"}),
    ("budgets", {"allocated_budget"}),
    ("purchase_orders", {"po_number", "po_amount"}),
    ("hardware", {"serial_number", "manufacturer"}),
    ("installed_base", {"serial_number", "site_id"}),
    ("sites", {"site_id", "latitude"}),
    ("vendors", {"vendor_id", "vendor_name"}),
]

ID_COLUMNS = ["vendor_id", "project_id", "po_number", "invoice_number", "site_id",
              "replacement_id", "claim_id", "from_site_id", "to_site_id", "fiscal_year"]
SERIAL_COLUMNS = ["serial_number", "old_serial", "new_serial"]
AMOUNT_COLUMNS = ["allocated_budget", "po_amount", "invoice_amount", "claimed_km",
                  "verified_km", "rate_per_km", "latitude", "longitude",
                  "po_qty", "unit_price", "basic_value", "gst_amount", "billed_qty",
                  "billed_value", "balance_qty", "balance_value",
                  "cgst_amount", "sgst_amount", "igst_amount"]
DATE_COLUMNS = ["po_date", "invoice_date", "install_date", "replacement_date"]
TEXT_COLUMNS = ["vendor_name", "status", "region", "po_type", "manufacturer", "model",
                "site_name", "evidence_ref", "from_location", "to_location",
                "item_description", "currency", "customer_po_ref", "invoice_numbers"]


def norm_key(text: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


_SHEET_LOOKUP = {norm_key(a): k for k, aliases in SHEET_ALIASES.items() for a in [k, *aliases]}
ALIAS_LOOKUP: dict[str, str] = {}
for _canon, _aliases in COLUMN_ALIASES.items():
    for _a in _aliases:
        ALIAS_LOOKUP.setdefault(norm_key(_a), _canon)
UNIT_WORDS = re.compile(r"\b(inr|rs|in rs|rupees|amt|no of|nos)\b")


def header_variants(col: object) -> list[str]:
    """'Basic PO Value (INR)' -> ['basic po value inr', 'basic po value']."""
    key = norm_key(col)
    no_paren = norm_key(re.sub(r"\(.*?\)|\[.*?\]", " ", str(col)))
    no_units = re.sub(r"\s+", " ", UNIT_WORDS.sub(" ", no_paren)).strip()
    return list(dict.fromkeys(v for v in (key, no_paren, no_units) if v))


def identify_sheet(sheet_name: str, columns: Iterable[str]) -> str | None:
    key = norm_key(sheet_name)
    if key in _SHEET_LOOKUP:
        return _SHEET_LOOKUP[key]
    cols = set(columns)
    for kind, sig in SIGNATURES:
        if sig <= cols:
            return kind
    return None


def map_columns(columns: Iterable[str], kind: str | None) -> dict[str, str]:
    """Map raw headers to canonical names. Exact canonical names win, then aliases.

    Generic aliases such as "amount" or "date" are claimed by whichever canonical
    column suits the sheet kind (e.g. "amount" -> po_amount on a PO sheet).
    """
    preferred = {
        "purchase_orders": {"amount": "po_amount", "date": "po_date", "type": "po_type"},
        "invoices": {"amount": "invoice_amount", "date": "invoice_date", "invoice": "invoice_number"},
        "replacements": {"date": "replacement_date"},
        "budgets": {"budget": "allocated_budget"},
        "vendors": {"name": "vendor_name", "vendor": "vendor_name"},
        "sites": {"name": "site_name", "location": "site_name"},
    }.get(kind or "", {})
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for col in columns:
        key = norm_key(col)
        target = None
        for k in header_variants(col):
            if k.replace(" ", "_") in COLUMN_ALIASES:
                target = k.replace(" ", "_")
            elif k in preferred:
                target = preferred[k]
            else:
                target = ALIAS_LOOKUP.get(k)
            if target:
                break
        if target and target not in used:
            mapping[col] = target
            used.add(target)
        else:
            mapping[col] = key.replace(" ", "_") or str(col)
    return mapping


# --------------------------------------------------------------------------- #
# Cleaning helpers
# --------------------------------------------------------------------------- #

def clean_id(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)) or value is pd.NaT:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = re.sub(r"\s+", "", str(value)).upper()
    if text in {"", "NAN", "NAT", "NONE", "NULL", "-", "NA", "N/A"}:
        return None
    return text


def clean_serial(value: object) -> str | None:
    """Serials are compared ignoring case, spaces, dashes, slashes and dots."""
    text = clean_id(value)
    if text is None:
        return None
    text = re.sub(r"[^A-Z0-9]", "", text)
    return text or None


def clean_amount(series: pd.Series) -> pd.Series:
    def conv(v: object) -> float | None:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        text = str(v).strip()
        neg = text.startswith("(") and text.endswith(")")
        text = re.sub(r"[^0-9.\-]", "", text)
        if text in {"", "-", ".", "-."}:
            return None
        try:
            num = float(text)
        except ValueError:
            return None
        return -num if neg else num
    return series.map(conv).astype("float64")


def clean_text(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


# Columns that real exports often merge down the lines of one PO (vertical merged
# cells). Only these are filled down; amounts are never copied, because a merged
# amount is a PO total and copying it to every line would multiply it.
FILL_DOWN = ["vendor_id", "vendor_name", "region", "po_number", "po_date", "project_id",
             "customer_po_ref", "invoice_numbers", "site_id", "currency"]
TOTAL_RE = re.compile(r"\b(?:grand\s*total|sub\s*total|total)\b", re.I)
HEADER_SCAN_ROWS = 25


def read_sheets(filename: str, content: bytes) -> list[dict]:
    """Read every sheet as raw cells (no header assumed).

    Returns [{name, cells: DataFrame, merges: [(col, first_row, last_row)], hidden}].
    Row/column positions in `cells` are 0-based worksheet positions.
    """
    if filename.lower().endswith(".csv"):
        cells = pd.read_csv(io.BytesIO(content), dtype=object, header=None, keep_default_na=True)
        return [{"name": filename.rsplit(".", 1)[0], "cells": cells, "merges": [], "hidden": False}]
    if filename.lower().endswith((".xlsx", ".xlsm")):
        # Read-only mode is several times faster on big sheets; it does not expose
        # merged cells or hidden state, so those come from the workbook XML.
        meta = xlsx_sheet_meta(content)
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        out = []
        for ws in wb.worksheets:
            m = meta.get(ws.title, {"merges": [], "hidden": False})
            cells = pd.DataFrame(list(ws.values), dtype=object)
            out.append({"name": ws.title, "cells": cells, "merges": m["merges"], "hidden": m["hidden"]})
        wb.close()
        return out
    sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, dtype=object, header=None)
    return [{"name": n, "cells": c, "merges": [], "hidden": False} for n, c in sheets.items()]


def xlsx_sheet_meta(content: bytes) -> dict[str, dict]:
    """{sheet name: {merges: [(col, first_row, last_row)], hidden}} from the .xlsx XML.

    Only vertical merges (one column, several rows) are kept; positions are 0-based.
    """
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          "p": "http://schemas.openxmlformats.org/package/2006/relationships"}
    out: dict[str, dict] = {}
    try:
        z = zipfile.ZipFile(io.BytesIO(content))
        rels = {r.get("Id"): r.get("Target") for r in
                ElementTree.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall("p:Relationship", ns)}
        for sh in ElementTree.fromstring(z.read("xl/workbook.xml")).findall("m:sheets/m:sheet", ns):
            target = rels.get(sh.get(f"{{{ns['r']}}}id"), "")
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
            merges = []
            if path in z.namelist():
                xml = z.read(path).decode("utf-8", errors="ignore")
                for ref in re.findall(r'<(?:\w+:)?mergeCell\s+ref="([A-Z]+\d+:[A-Z]+\d+)"', xml):
                    c1, r1, c2, r2 = openpyxl.utils.cell.range_boundaries(ref)
                    if c1 == c2 and r2 > r1:
                        merges.append((c1 - 1, r1 - 1, r2 - 1))
            out[sh.get("name")] = {"merges": merges, "hidden": sh.get("state", "visible") != "visible"}
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        pass  # fall back to: no merges, all sheets visible
    return out


def find_header_row(cells: pd.DataFrame) -> int | None:
    """The header is the row (within the first 25) with the most recognised column names."""
    best, best_hits = None, 1
    for i in range(min(HEADER_SCAN_ROWS, len(cells))):
        hits = sum(1 for v in cells.iloc[i] if v is not None and not (isinstance(v, float) and pd.isna(v))
                   and any(k in ALIAS_LOOKUP or k.replace(" ", "_") in COLUMN_ALIASES for k in header_variants(v)))
        if hits > best_hits:
            best, best_hits = i, hits
    return best


def frame_from_cells(cells: pd.DataFrame, header_row: int) -> pd.DataFrame:
    headers, seen = [], {}
    for j, v in enumerate(cells.iloc[header_row]):
        name = clean_text(v) if v is not None and not (isinstance(v, float) and pd.isna(v)) else f"column_{j + 1}"
        seen[name] = seen.get(name, 0) + 1
        headers.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    df = cells.iloc[header_row + 1:].copy()
    df.columns = headers
    df["_row"] = df.index + 1  # worksheet row number as Excel shows it
    df["_pos"] = df.index      # 0-based position, used to apply merged cells
    return df


def apply_merges(df: pd.DataFrame, merges: list[tuple[int, int, int]], positions: dict[str, int]) -> None:
    """Fill vertically merged identifier cells (see FILL_DOWN) into every row of the merge."""
    by_col = {v: k for k, v in positions.items()}
    for col_idx, first, last in merges:
        col = by_col.get(col_idx)
        if col not in FILL_DOWN:
            continue
        rows = df["_pos"].between(first, last)
        top = df.loc[df["_pos"] == first, col]
        if len(top):
            df.loc[rows, col] = top.iloc[0]


def clean_frame(df: pd.DataFrame, kind: str, settings: Settings) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c) for c in df.columns]
    for col in df.columns:
        if col in ID_COLUMNS:
            df[col] = df[col].map(clean_id).astype(object)
        elif col in SERIAL_COLUMNS:
            df[col + "_raw"] = df[col].map(clean_text)
            df[col] = df[col].map(clean_serial).astype(object)
        elif col in AMOUNT_COLUMNS:
            df[col] = clean_amount(df[col])
        elif col in DATE_COLUMNS:
            df[col] = pd.to_datetime(df[col], errors="coerce", dayfirst=settings.dayfirst)
        elif col in TEXT_COLUMNS:
            df[col] = df[col].map(clean_text).astype(object)
    # GST split into CGST + SGST / IGST: use their sum as the GST amount.
    parts = [c for c in ("cgst_amount", "sgst_amount", "igst_amount") if c in df.columns]
    if parts and "gst_amount" not in df.columns:
        df["gst_amount"] = df[parts].sum(axis=1, min_count=1)
    return df.reset_index(drop=True)


def non_data_rows(df: pd.DataFrame, kind: str) -> tuple[pd.Series, pd.Series]:
    """(total rows, blank/section rows) - neither is a record to check."""
    key = REQUIRED[kind][0]
    text = df.drop(columns=[c for c in df.columns if c.startswith("_")]).astype(str)
    has_total = text.apply(lambda col: col.str.contains(TOTAL_RE)).any(axis=1)
    key_txt = df[key].astype(str)
    is_total = has_total & (df[key].isna() | key_txt.str.contains("TOTAL", case=False))
    empty = df[REQUIRED[kind]].isna().all(axis=1)
    return is_total, empty & ~is_total


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def load_workbooks(files: list[tuple[str, bytes]], settings: Settings) -> tuple[dict[str, pd.DataFrame], list[dict], list[dict]]:
    """Return (datasets, sheet_report, data_quality_findings)."""
    collected: dict[str, list[pd.DataFrame]] = {}
    report: list[dict] = []
    findings: list[dict] = []

    for filename, content in files:
        for sheet in read_sheets(filename, content):
            sheet_name, cells = sheet["name"], sheet["cells"]
            cells = cells.dropna(axis=1, how="all")
            entry = {"file": filename, "sheet": sheet_name, "rows": 0, "dataset": None, "columns": []}
            report.append(entry)
            if sheet["hidden"]:
                entry["note"] = "Hidden sheet; skipped"
                continue
            if cells.dropna(how="all").empty:
                entry["note"] = "Empty sheet; skipped"
                continue
            header_row = find_header_row(cells)
            if header_row is None:
                entry["note"] = "No recognisable header row; skipped"
                continue
            raw = frame_from_cells(cells, header_row)
            # header name -> worksheet column index (0-based), to apply merged cells later
            positions = dict(zip(raw.columns, cells.columns))
            pre_kind = identify_sheet(sheet_name, [norm_key(c).replace(" ", "_") for c in raw.columns])
            mapping = map_columns([c for c in raw.columns if not c.startswith("_")], pre_kind)
            renamed = raw.rename(columns=mapping)
            positions = {mapping.get(k, k): v for k, v in positions.items()}
            kind = pre_kind or identify_sheet(sheet_name, renamed.columns)
            entry.update(dataset=kind, header_row=header_row + 1,
                         columns=[c for c in renamed.columns if not c.startswith("_")])
            renamed = renamed[~renamed.drop(columns=["_row", "_pos"]).isna().all(axis=1)]
            entry["rows"] = int(len(renamed))
            if kind is None:
                entry["note"] = "Sheet not recognised; skipped"
                continue
            missing = [c for c in REQUIRED[kind] if c not in renamed.columns]
            if missing:
                entry["note"] = f"Missing required columns: {', '.join(missing)}"
                findings.append(finding(
                    "MISSING_COLUMNS", "medium", "Data quality",
                    f"Sheet '{sheet_name}' ({kind}) is missing required column(s): {', '.join(missing)}",
                    entity_type="sheet", entity_id=f"{filename}:{sheet_name}", missing=missing))
                continue
            apply_merges(renamed, sheet["merges"], positions)
            cleaned = clean_frame(renamed, kind, settings)
            is_total, empty = non_data_rows(cleaned, kind)
            notes = []
            if header_row:
                notes.append(f"header found on row {header_row + 1}")
            if is_total.any():
                notes.append(f"{int(is_total.sum())} total row(s) ignored")
            if empty.any():
                notes.append(f"{int(empty.sum())} blank/section row(s) ignored")
            if sheet["merges"]:
                notes.append("merged cells filled down")
            if notes:
                entry["note"] = "; ".join(notes)
            cleaned = cleaned[~is_total & ~empty].drop(columns=["_pos"])
            entry["rows"] = int(len(cleaned))
            cleaned["_source"] = f"{filename}:{sheet_name}"
            collected.setdefault(kind, []).append(cleaned)

    data = {k: pd.concat(v, ignore_index=True) for k, v in collected.items()}

    # Rows missing a key field cannot be matched; report them once here.
    for kind, df in data.items():
        for col in REQUIRED[kind]:
            bad = df[df[col].isna()]
            for _, r in bad.iterrows():
                findings.append(finding(
                    "MISSING_KEY_FIELD", "low", "Data quality",
                    f"{kind.replace('_', ' ').title()} row {r['_row']} ({r['_source']}) has no {col.replace('_', ' ')}",
                    vendor_id=r.get("vendor_id"), entity_type=kind, entity_id=f"{r['_source']}#{r['_row']}",
                    field=col, excel_row=r["_row"]))
    return data, report, findings
