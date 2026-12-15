// Number / label formatting shared by every page.

const inr = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const inr0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

const blank = (v) => v === null || v === undefined || v === "";

export const money = (v) => (blank(v) ? "—" : `${v < 0 ? "-" : ""}₹${inr.format(Math.abs(v))}`);
export const moneyShort = (v) => {
  if (blank(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `₹${(v / 1e5).toFixed(2)} L`;
  return `₹${inr0.format(v)}`;
};
export const num = (v) => (blank(v) ? "—" : inr.format(v));
export const pct = (v) => (blank(v) ? "—" : `${Number(v).toFixed(1)}%`);
export const label = (key) => key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

// EXTRA_KM_WITHOUT_BASE_SERVICE -> "Extra km without base service"
const UPPER = new Set(["PO", "POS", "GST", "ID", "KM"]);
export const checkTitle = (code) =>
  code
    .split("_")
    .map((w, i) => (UPPER.has(w) ? (w === "POS" ? "POs" : w === "KM" ? "km" : w) : i === 0 ? w[0] + w.slice(1).toLowerCase() : w.toLowerCase()))
    .join(" ");

// Messages name the sheet row for the Excel report; the screen leaves it out.
export const plain = (text) => String(text ?? "")
  .replace(/ \((?:Excel )?rows? [^)]*\)/g, "")
  .replace(/, rows [^)]*(?=\))/g, "")
  .replace(/\bat Excel row \d+/g, "on another line");

export const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.round(mins / 60)} h ago`;
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
};

// Column types by name, so generic tables format themselves.
const MONEY = /(amount|value|budget|committed|invoiced|remaining|excess|price|gst|rate)/;
const PCT = /_pct$/;
const NUM = /(qty|_km|count|lines|occurrences|risk_score|^high$|^medium$|^low$|excel_row)/;

export function formatCell(key, v) {
  if (blank(v)) return "—";
  if (typeof v === "number") {
    if (PCT.test(key)) return pct(v);
    if (key === "excel_row") return String(v);
    if (MONEY.test(key) && !/qty/.test(key)) return money(v);
    return num(v);
  }
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export const isNumericKey = (key) => MONEY.test(key) || PCT.test(key) || NUM.test(key);
