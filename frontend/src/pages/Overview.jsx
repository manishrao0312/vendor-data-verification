import Icon from "../icons.jsx";
import { money, moneyShort, num, pct } from "../format.js";
import { CheckBars, PoBillingChart } from "../components/Charts.jsx";
import { FindingCard } from "../components/Findings.jsx";
import { SEVERITY } from "../components/Badges.jsx";

function Kpi({ icon, title, value, children, tone = "" }) {
  return (
    <div className={`kpi ${tone}`}>
      <div className="kpi-head"><span className="kpi-icon"><Icon name={icon} size={16} /></span>{title}</div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-sub">{children}</div>
    </div>
  );
}

export default function Overview({ run, findings, tables, go }) {
  const s = run.summary;
  const t = s.totals;
  const billedPct = t.po_basic_value ? (t.billed_value / t.po_basic_value) * 100 : null;
  const sev = s.by_severity;
  const attention = findings.filter((f) => f.severity !== "low").slice(0, 4);
  const lowCount = findings.filter((f) => f.severity === "low").length;
  const allPos = tables.po_summary || [];
  // With many POs, chart the 12 largest by value; the PO Summary page lists all of them.
  const PO_CHART_MAX = 12;
  const poRows = allPos.length > PO_CHART_MAX
    ? [...allPos].sort((a, b) => (b.basic_value || 0) - (a.basic_value || 0)).slice(0, PO_CHART_MAX)
    : allPos;

  return (
    <div className="stack">
      <section className="kpis">
        <Kpi icon="po" title="PO value (incl. GST)" value={moneyShort(t.po_value)}>
          {num(t.purchase_orders)} POs · {num(t.po_lines)} lines · basic {moneyShort(t.po_basic_value)}
        </Kpi>
        <Kpi icon="receipt" title="Billed / claimed" value={moneyShort(t.billed_value)}>
          <span className="kpi-meter"><span style={{ width: `${Math.min(billedPct || 0, 100)}%` }} /></span>
          {billedPct !== null ? `${pct(billedPct)} of basic value` : `${num(t.invoices)} invoices`}
        </Kpi>
        <Kpi icon="wallet" title="Balance to bill" value={moneyShort(t.balance_value)}>
          {num(t.invoices)} invoices on record
        </Kpi>
        <Kpi icon="alert" title="Findings" value={num(s.total_findings)} tone={sev.high ? "kpi-alert" : ""}>
          <span className="sev-line">
            {["high", "medium", "low"].map((k) => (
              <span key={k} className="sev-count">
                <span className={`sev-icon sev-${k}`} aria-hidden="true">{SEVERITY[k].icon}</span>
                {sev[k] || 0} {SEVERITY[k].text.toLowerCase()}
              </span>
            ))}
          </span>
        </Kpi>
      </section>

      {(t.over_billed_value > 0 || t.duplicate_invoice_amount > 0) && (
        <div className="alert big">
          <Icon name="alert" size={18} />
          <span><b>{money(t.over_billed_value + t.duplicate_invoice_amount)}</b> claimed beyond PO value or through duplicate invoices.</span>
        </div>
      )}

      <section className="grid-2">
        <div className="panel">
          <div className="panel-head">
            <h3>Needs attention</h3>
            <button className="btn ghost sm" onClick={() => go("findings")}>All findings <Icon name="chevron" size={14} /></button>
          </div>
          {attention.length ? (
            <div className="stack-sm">
              {attention.map((f) => <FindingCard key={f.finding_no} f={f} defaultOpen />)}
              {lowCount > 0 && (
                <button className="more-link" onClick={() => go("findings")}>
                  + {lowCount} low-severity finding{lowCount > 1 ? "s" : ""} to review
                </button>
              )}
            </div>
          ) : (
            <div className="empty-inline good-text"><Icon name="check" /> Nothing high or medium. {lowCount ? `${lowCount} low-severity item(s).` : ""}</div>
          )}
        </div>
        <div className="panel">
          <div className="panel-head"><h3>Findings by check</h3></div>
          <CheckBars findings={findings} onSelect={(c) => go("findings", { check: c })} />
        </div>
      </section>

      {poRows.length > 0 && (
        <section className="panel">
          <div className="panel-head">
            <div>
              <h3>Billing progress by PO{allPos.length > PO_CHART_MAX ? ` (largest ${PO_CHART_MAX} of ${allPos.length})` : ""}</h3>
              <p className="muted">Bar length = basic PO value · filled part = billed. Click a PO to open its lines.</p>
            </div>
            <button className="btn ghost sm" onClick={() => go("po_summary")}>
              {allPos.length > PO_CHART_MAX ? `All ${allPos.length} POs` : "PO table"} <Icon name="chevron" size={14} />
            </button>
          </div>
          <PoBillingChart rows={poRows} onSelect={(po) => go("po_line_items", { po })} />
        </section>
      )}

      <details className="panel sheets">
        <summary><Icon name="file" size={15} /> Sheets read from {run.files.join(", ")}</summary>
        <ul>
          {run.sheets.map((sh, i) => (
            <li key={i}>
              <b>{sh.sheet}</b> · {sh.rows} rows →{" "}
              {sh.dataset ? <code>{sh.dataset}</code> : <span className="error-text">not recognised</span>}
              {sh.note && <span className="muted"> · {sh.note}</span>}
              <div className="muted cols">{sh.columns.join(" · ")}</div>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
