import { useEffect, useMemo, useState } from "react";
import Icon from "../icons.jsx";
import { StatusBadge } from "../components/Badges.jsx";
import { money, num } from "../format.js";

// Every billed line with its prices side by side:
//   PO price | price in the description | price billed   ->   should be | billed | difference
// The result comes from the checks in backend/app/validators/po_lines.py, so this page
// and the Findings page can never disagree.

const STEP = 100;
const blank = (v) => v === null || v === undefined;

// Check code -> what to tell the reader.
const PROBLEMS = {
  BILLED_VALUE_MISMATCH: "Billed amount is not quantity × PO price",
  RATE_MISMATCH: "PO price differs from the description",
  OVER_BILLED_QTY: "Billed quantity is more than the PO quantity",
  OVER_BILLED_VALUE: "Billed amount is more than the PO line value",
};

function compare(r) {
  const codes = new Set((r.issues || "").split(", "));
  const problems = Object.keys(PROBLEMS).filter((c) => codes.has(c)).map((c) => PROBLEMS[c]);
  const comparable = !blank(r.expected_billed_value) && !blank(r.billed_value);
  return {
    ...r,
    problems,
    comparable,
    billed_price: r.billed_qty && !blank(r.billed_value) ? r.billed_value / r.billed_qty : null,
    difference: comparable ? r.billed_value - r.expected_billed_value : null,
    amountWrong: codes.has("BILLED_VALUE_MISMATCH"),
    rateWrong: codes.has("RATE_MISMATCH"),
    result: problems.length ? "MISMATCH" : comparable ? "MATCH" : "NOT_CHECKED",
  };
}

export default function PriceComparison({ lines, vendors, go }) {
  const [filter, setFilter] = useState("");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(STEP);
  useEffect(() => setLimit(STEP), [filter, q]);

  const names = useMemo(() => Object.fromEntries(vendors.map((v) => [v.vendor_id, v.vendor_name])), [vendors]);
  const rows = useMemo(() => {
    const rank = { MISMATCH: 0, NOT_CHECKED: 1, MATCH: 2 };
    return lines.filter((r) => r.billed_qty || r.billed_value).map(compare).sort((a, b) => rank[a.result] - rank[b.result]);
  }, [lines]);

  const needle = q.trim().toLowerCase();
  const shown = rows.filter((r) => (!filter || r.result === filter) &&
    (!needle || [r.vendor_id, names[r.vendor_id], r.po_number, r.invoice_list, r.description]
      .some((t) => String(t || "").toLowerCase().includes(needle))));
  const count = (key) => rows.filter((r) => r.result === key).length;

  const comparable = rows.filter((r) => r.comparable);
  const sum = (list, key) => list.reduce((t, r) => t + r[key], 0);
  const wrong = comparable.filter((r) => r.amountWrong);
  // Extra and short billing are kept apart so that one cannot hide the other.
  const extra = sum(wrong.filter((r) => r.difference > 0), "difference");
  const short = -sum(wrong.filter((r) => r.difference < 0), "difference");
  const skipped = rows.length - comparable.length;

  if (!rows.length) return <div className="panel empty-inline">Nothing is billed in this file, so there are no prices to compare.</div>;

  return (
    <div className="stack">
      <section className="panel pc-sum" aria-label="Totals">
        <div><span>Should be billed</span><b>{money(sum(comparable, "expected_billed_value"))}</b><small>billed quantity × PO price</small></div>
        <div><span>Actually billed</span><b>{money(sum(comparable, "billed_value"))}</b><small>Billed Value in the Excel</small></div>
        <div className={extra ? "bad" : ""}>
          <span>Billed extra</span><b>{extra ? "▲ " : "✓ "}{money(extra)}</b>
          <small>{short ? `${money(short)} billed short on other lines` : extra ? "more than the PO price allows" : "no line is over its PO price"}</small>
        </div>
        <div className={count("MISMATCH") ? "bad" : ""}>
          <span>Lines matching</span><b>{count("MATCH")} of {rows.length}</b>
          <small>{skipped ? `${skipped} not in the totals: quantity or price is blank` : "all amounts before GST"}</small>
        </div>
      </section>

      <section className="panel table-panel">
        <div className="toolbar">
          <div className="segmented">
            {[["", "All", rows.length], ["MISMATCH", "Mismatch", count("MISMATCH")], ["MATCH", "Match", count("MATCH")],
              ...(count("NOT_CHECKED") ? [["NOT_CHECKED", "Not checked", count("NOT_CHECKED")]] : [])].map(([key, text, n]) => (
              <button key={key} className={filter === key ? "on" : ""} aria-pressed={filter === key} onClick={() => setFilter(key)}>
                {text} <span className="seg-count">{n}</span>
              </button>
            ))}
          </div>
          <label className="search-box">
            <Icon name="search" size={15} />
            <input placeholder="Vendor, PO or invoice…" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
        </div>
        <div className="table-wrap">
          <table className="pc">
            <thead>
              <tr>
                <th>Item</th>
                <th className="r">PO price</th><th className="r">Price in description</th><th className="r">Price billed</th>
                <th className="r edge">Qty billed</th><th className="r">Should be</th><th className="r">Billed</th><th className="r">Difference</th>
                <th className="edge">Result</th>
              </tr>
            </thead>
            <tbody>
              {shown.slice(0, limit).map((r) => (
                <tr key={`${r.po_number}-${r.excel_row}`} className={r.result === "MISMATCH" ? "row-flagged" : ""}>
                  <td className="pc-item" title={r.description}>
                    <b>{r.line_type === "KM_SURCHARGE" ? "Extra km" : r.slab_km ? `Service up to ${num(r.slab_km)} km` : r.description || "—"}</b>
                    <small>{names[r.vendor_id] || r.vendor_id}</small>
                    <small>
                      <button className="more-link" onClick={() => go("po_line_items", { po: r.po_number })}>PO {r.po_number}</button> · Excel row {r.excel_row}
                    </small>
                    <small>{r.invoice_list ? `Invoice ${r.invoice_list}` : "No invoice number"}</small>
                  </td>
                  <td className="r">{money(r.unit_price)}</td>
                  <td className={`r ${r.rateWrong ? "pc-bad" : ""}`}>{money(r.desc_rate)}</td>
                  <td className={`r ${r.amountWrong ? "pc-bad" : ""}`}>{money(r.billed_price)}</td>
                  <td className="r edge">{num(r.billed_qty)}</td>
                  <td className="r">{money(r.expected_billed_value)}</td>
                  <td className="r">{money(r.billed_value)}</td>
                  <td className={`r ${r.amountWrong ? "pc-bad" : ""}`}>
                    {r.difference > 0 && r.amountWrong ? "+" : ""}{money(r.difference)}
                  </td>
                  <td className="edge pc-result">
                    <StatusBadge value={r.result} />
                    {r.problems.map((p) => <small key={p}>{p}</small>)}
                    {r.result === "NOT_CHECKED" && <small>Quantity or price is blank</small>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {shown.length === 0 && <div className="empty-inline">No lines match.</div>}
        </div>
        {shown.length > limit && (
          <button className="btn ghost pc-more" onClick={() => setLimit(limit + STEP)}>Show more lines ({shown.length - limit} remaining)</button>
        )}
      </section>
      <p className="muted pc-note">
        All three prices come from the uploaded Excel. The vendor's actual invoice documents are not part of this comparison.
      </p>
    </div>
  );
}
