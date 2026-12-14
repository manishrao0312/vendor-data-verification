import { Fragment, useEffect, useMemo, useState } from "react";
import Icon from "../icons.jsx";
import { checkTitle, formatCell, label } from "../format.js";
import { SEVERITY, SeverityBadge } from "./Badges.jsx";

// One card per discrepancy; expand to see the evidence stored with it.
export function FindingCard({ f, defaultOpen = false, compact = false }) {
  const [open, setOpen] = useState(defaultOpen);
  const d = f.details || {};
  const chips = [
    d.po_number && `PO ${d.po_number}`,
    d.excel_row && `Row ${d.excel_row}`,
    f.entity_type === "invoice" && `Invoice ${f.entity_id}`,
    f.vendor_id && `Vendor ${f.vendor_id}`,
  ].filter(Boolean);
  const evidence = Object.entries(d).filter(([k]) => !["po_number", "excel_row"].includes(k));

  return (
    <article className={`finding sev-border-${f.severity}`}>
      <button className="finding-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={`finding-icon sev-${f.severity}`} aria-hidden="true">{SEVERITY[f.severity]?.icon}</span>
        <span className="finding-main">
          <span className="finding-title">
            {checkTitle(f.check)}
            <SeverityBadge value={f.severity} />
          </span>
          <span className="finding-msg">{f.message}</span>
          {!compact && (
            <span className="chips">
              <span className="chip">{f.category}</span>
              {chips.map((c) => <span key={c} className="chip">{c}</span>)}
              <code className="chip code">{f.check}</code>
            </span>
          )}
        </span>
        {!compact && <Icon name="chevron" className={`chev ${open ? "open" : ""}`} />}
      </button>
      {open && !compact && evidence.length > 0 && (
        <dl className="evidence">
          {evidence.map(([k, v]) => (
            <Fragment key={k}><dt>{label(k)}</dt><dd>{formatCell(k, v)}</dd></Fragment>
          ))}
        </dl>
      )}
    </article>
  );
}

export default function FindingsPage({ findings, initialCheck = "" }) {
  const [sev, setSev] = useState("");
  const [cat, setCat] = useState("");
  const [chk, setChk] = useState(initialCheck);
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(50);
  useEffect(() => setChk(initialCheck), [initialCheck]);
  useEffect(() => setLimit(50), [sev, cat, chk, q]);

  const counts = useMemo(() => {
    const c = { "": findings.length, high: 0, medium: 0, low: 0 };
    findings.forEach((f) => (c[f.severity] += 1));
    return c;
  }, [findings]);
  const categories = useMemo(() => [...new Set(findings.map((f) => f.category))], [findings]);
  const checks = useMemo(() => [...new Set(findings.map((f) => f.check))].sort(), [findings]);

  const shown = findings.filter(
    (f) => (!sev || f.severity === sev) && (!cat || f.category === cat) && (!chk || f.check === chk) &&
      (!q || `${f.message} ${f.entity_id} ${f.vendor_id} ${f.check}`.toLowerCase().includes(q.toLowerCase()))
  );

  if (!findings.length) {
    return (
      <div className="panel empty">
        <div className="empty-icon good"><Icon name="shield" size={28} /></div>
        <h3>No discrepancies found</h3>
        <p className="muted">Every rule passed for this upload.</p>
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="panel toolbar">
        <div className="segmented" role="tablist">
          {["", "high", "medium", "low"].map((s) => (
            <button key={s} className={sev === s ? "on" : ""} onClick={() => setSev(s)}>
              {s && <span className={`sev-icon sev-${s}`} aria-hidden="true">{SEVERITY[s].icon}</span>}
              {s ? SEVERITY[s].text : "All"} <span className="seg-count">{counts[s]}</span>
            </button>
          ))}
        </div>
        <select value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">All categories</option>
          {categories.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select value={chk} onChange={(e) => setChk(e.target.value)}>
          <option value="">All checks</option>
          {checks.map((c) => <option key={c} value={c}>{checkTitle(c)}</option>)}
        </select>
        <label className="search-box">
          <Icon name="search" size={15} />
          <input placeholder="Search PO, invoice, message…" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <span className="spacer" />
        <span className="muted">{shown.length} of {findings.length}</span>
      </div>
      {shown.length ? shown.slice(0, limit).map((f) => <FindingCard key={f.finding_no} f={f} />)
        : <div className="panel empty-inline">No findings match the filters.</div>}
      {shown.length > limit && (
        <button className="btn ghost" onClick={() => setLimit(limit + 50)}>
          Show 50 more ({shown.length - limit} remaining)
        </button>
      )}
    </div>
  );
}
