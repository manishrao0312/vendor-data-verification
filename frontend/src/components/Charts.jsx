import { useRef, useState } from "react";
import { checkTitle, money, moneyShort, pct } from "../format.js";
import { SEVERITY } from "./Badges.jsx";

// Floating tooltip that follows the pointer inside a chart container.
function useTooltip() {
  const ref = useRef(null);
  const [tip, setTip] = useState(null);
  const show = (e, content) => {
    const box = ref.current.getBoundingClientRect();
    setTip({ x: e.clientX - box.left, y: e.clientY - box.top, content });
  };
  const node = tip && (
    <div className="tooltip" style={{ left: tip.x, top: tip.y }}>{tip.content}</div>
  );
  return { ref, show, hide: () => setTip(null), node };
}

/** Billed vs ordered for each PO: track = basic PO value, fill = billed. */
export function PoBillingChart({ rows, onSelect }) {
  const t = useTooltip();
  const max = Math.max(...rows.map((r) => r.basic_value || 0), 1);
  return (
    <div className="po-chart" ref={t.ref} onMouseLeave={t.hide}>
      {rows.map((r) => {
        const ordered = (r.basic_value || 0) > 0;
        const trackW = ordered ? Math.max((r.basic_value / max) * 100, 2) : 0;
        const fillW = ordered ? Math.min((r.billed_value || 0) / r.basic_value, 1) * 100 : 0;
        const tip = (
          <>
            <div className="tooltip-title">PO {r.po_number}</div>
            <div className="tooltip-row"><span>PO date</span><b>{r.po_date || "—"}</b></div>
            <div className="tooltip-row"><span>Basic value</span><b>{money(r.basic_value)}</b></div>
            <div className="tooltip-row"><span>PO value (incl. GST)</span><b>{money(r.po_value)}</b></div>
            <div className="tooltip-row"><span>Billed</span><b>{money(r.billed_value)}</b></div>
            <div className="tooltip-row"><span>Balance</span><b>{money(r.balance_value)}</b></div>
            <div className="tooltip-row"><span>Invoices</span><b>{r.invoices || "—"}</b></div>
          </>
        );
        return (
          <button key={r.po_number} className="po-row" onClick={() => onSelect?.(r.po_number)}
                  onMouseMove={(e) => t.show(e, tip)}>
            <span className="po-name">
              <b>{r.po_number}</b>
              <small>{r.po_date}{r.flagged_lines ? <span className="po-flag"> · ▲ {r.flagged_lines} flagged</span> : null}</small>
            </span>
            <span className="po-bar">
              {ordered ? (
                <span className="po-track" style={{ width: `${trackW}%` }}>
                  <span className={`po-fill ${r.flagged_lines ? "flagged" : ""}`} style={{ width: `${fillW}%` }} />
                </span>
              ) : (
                <span className="po-empty">Rate card only · nothing ordered</span>
              )}
            </span>
            <span className="po-val">
              {ordered ? (
                <>
                  <b>{moneyShort(r.billed_value)}</b> <span className="muted">of {moneyShort(r.basic_value)}</span>
                  <small>{pct(r.billed_pct)} billed</small>
                </>
              ) : <span className="muted">—</span>}
            </span>
          </button>
        );
      })}
      {t.node}
    </div>
  );
}

/** Horizontal bars, one series: number of findings per check, worst severity shown by icon. */
export function CheckBars({ findings, onSelect }) {
  const t = useTooltip();
  const by = {};
  findings.forEach((f) => {
    const e = (by[f.check] ||= { check: f.check, count: 0, sev: f.severity, category: f.category });
    e.count += 1;
    if (["high", "medium", "low"].indexOf(f.severity) < ["high", "medium", "low"].indexOf(e.sev)) e.sev = f.severity;
  });
  const rows = Object.values(by).sort((a, b) => b.count - a.count);
  const max = Math.max(...rows.map((r) => r.count), 1);
  if (!rows.length) return <p className="muted">No findings.</p>;
  return (
    <div className="check-bars" ref={t.ref} onMouseLeave={t.hide}>
      {rows.map((r) => (
        <button key={r.check} className="check-row" onClick={() => onSelect?.(r.check)}
                onMouseMove={(e) => t.show(e, (
                  <>
                    <div className="tooltip-title">{checkTitle(r.check)}</div>
                    <div className="tooltip-row"><span>Category</span><b>{r.category}</b></div>
                    <div className="tooltip-row"><span>Findings</span><b>{r.count}</b></div>
                    <div className="tooltip-row"><span>Worst severity</span><b>{SEVERITY[r.sev].text}</b></div>
                  </>
                ))}>
          <span className="check-label">
            <span className={`sev-icon sev-${r.sev}`} aria-hidden="true">{SEVERITY[r.sev].icon}</span>
            {checkTitle(r.check)}
          </span>
          <span className="check-track">
            <span className="check-fill" style={{ width: `${(r.count / max) * 100}%` }} />
          </span>
          <span className="check-count">{r.count}</span>
        </button>
      ))}
      {t.node}
    </div>
  );
}
