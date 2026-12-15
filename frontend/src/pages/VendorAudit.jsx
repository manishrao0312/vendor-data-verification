import { useEffect, useMemo, useState } from "react";
import Icon from "../icons.jsx";
import { StatusBadge } from "../components/Badges.jsx";
import { checkTitle, money, moneyShort, pct } from "../format.js";

// The audit drawn the way it is worked on paper, always left to right:
//   vendor -> purchase orders (Y) -> invoices (X) -> budget (Z) -> checks
// One vendor per block; the next vendor continues below.

const VERDICTS = [["", "All"], ["FAILED", "Failed"], ["REVIEW", "Review"], ["INCOMPLETE", "Incomplete"], ["PASSED", "Passed"]];
const VENDOR_STEP = 8;
const PO_STEP = 8;
const BILL_STEP = 6;

export default function VendorAudit({ vendors, pos, findings, go }) {
  const [verdict, setVerdict] = useState("");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(VENDOR_STEP);
  useEffect(() => setLimit(VENDOR_STEP), [verdict, q]);

  const posOf = useMemo(() => groupBy(pos, (p) => p.vendor_id), [pos]);
  const findingsOf = useMemo(() => groupBy(findings, (f) => f.vendor_id), [findings]);
  const needle = q.trim().toLowerCase();
  // Search by vendor or project, and also by a PO or invoice number.
  const matches = (v) => [v.vendor_id, v.vendor_name, ...v.projects].some((t) => has(t, needle)) ||
    (posOf.get(v.vendor_id) || []).some((p) => has(p.po_number, needle) || p.bills.some((b) => b.numbers.some((n) => has(n, needle))));
  const shown = vendors.filter((v) => (!verdict || v.verdict === verdict) && (!needle || matches(v)));

  return (
    <div className="stack">
      {vendors.length > 1 && (
        <div className="panel toolbar">
          <div className="segmented">
            {VERDICTS.map(([key, text]) => (
              <button key={key} className={verdict === key ? "on" : ""} aria-pressed={verdict === key} onClick={() => setVerdict(key)}>
                {text} <span className="seg-count">{key ? vendors.filter((v) => v.verdict === key).length : vendors.length}</span>
              </button>
            ))}
          </div>
          <label className="search-box">
            <Icon name="search" size={15} />
            <input placeholder="Vendor, PO or invoice…" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
        </div>
      )}
      {shown.length === 0 && <div className="panel empty-inline">No vendors match.</div>}
      {shown.slice(0, limit).map((v) => (
        <VendorFlow key={v.vendor_id} v={v} pos={posOf.get(v.vendor_id) || []} findings={findingsOf.get(v.vendor_id) || []} go={go} />
      ))}
      {shown.length > limit && (
        <button className="btn ghost" onClick={() => setLimit(limit + VENDOR_STEP)}>Show more vendors ({shown.length - limit} remaining)</button>
      )}
    </div>
  );
}

const has = (text, needle) => String(text || "").toLowerCase().includes(needle);

function groupBy(rows, key) {
  const out = new Map();
  for (const r of rows) {
    const k = key(r);
    if (!out.has(k)) out.set(k, []);
    out.get(k).push(r);
  }
  return out;
}

const poName = (n) => (!n ? "PO not in the files" : /^PO/i.test(n) ? n : `PO ${n}`);

// Findings the drawing already shows through a PO's result or an invoice's mark.
const DRAWN = new Set(["EXCESS_INVOICE_CLAIM", "INVOICE_UNKNOWN_PO", "DUPLICATE_INVOICE", "INVOICE_ACROSS_POS",
  "INVOICE_ACROSS_VENDORS", "BILLED_WITHOUT_INVOICE"]);

/** Every other finding, attached to the PO or the invoice it is about. */
function notesFrom(findings) {
  const po = {}, invoice = {};
  for (const f of findings) {
    if (DRAWN.has(f.check)) continue;
    const number = f.details?.po_number || (f.entity_type === "po" ? f.entity_id : null);
    if (number) (po[number] ||= new Set()).add(checkTitle(f.check));
    else if (f.entity_type === "invoice") (invoice[f.entity_id] ||= new Set()).add(checkTitle(f.check));
  }
  return { po, invoice };
}

// ---------------------------------------------------------- one vendor ----

function VendorFlow({ v, pos, findings, go }) {
  const [limit, setLimit] = useState(PO_STEP);
  const [showIdle, setShowIdle] = useState(false);
  const notes = useMemo(() => notesFrom(findings), [findings]);
  const idle = pos.filter((p) => !p.po_value && !p.invoiced && !p.bills.length);
  const rows = showIdle ? pos : pos.filter((p) => !idle.includes(p));
  const status = Object.fromEntries(v.assertions.map((a) => [a.key, a.status]));
  const overPos = pos.filter((p) => p.status === "EXCEEDED");
  const excess = overPos.reduce((t, p) => t - p.remaining, 0);
  const given = v.budget !== null;

  return (
    <section className="panel vf" aria-label={v.vendor_name || v.vendor_id}>
      <div className="vf-scroll">
        <div className="vf-grid vf-head">
          <Head title="Vendor" />
          <div className="vf-pair">
            <Head title="Purchase orders" value={money(v.po_value)} />
            <Head title="Invoices" value={money(v.invoiced)} status={status.INVOICES_WITHIN_PO}
                  note={overPos.length ? `${money(excess)} over on ${overPos.length} PO${overPos.length > 1 ? "s" : ""}` : `${money(v.po_balance)} left on the POs`} />
          </div>
          <Head title="Budget" value={given ? money(v.budget) : "Not given"} status={given ? status.INVOICES_WITHIN_BUDGET : null}
                note={given ? `${money(Math.abs(v.budget_left))} ${v.budget_left < 0 ? "over" : "left"}` : null} />
          <Head title="Checks" />
        </div>

        <div className="vf-grid vf-body">
          <div className="vf-vendor">
            <b>{v.vendor_name || v.vendor_id}</b>
            <small>{v.vendor_id}{v.projects.length > 0 && <><br />{v.projects.join(", ")}</>}</small>
            <StatusBadge value={v.verdict} />
          </div>

          <div className="vf-flow">
            <ul className="vf-pos">
              {rows.slice(0, limit).map((p) => <PoRow key={p.po_number || "unknown"} p={p} notes={notes} go={go} />)}
              {rows.length === 0 && <li className="vf-row"><div className="vf-box none">Nothing ordered or billed</div></li>}
            </ul>
            <div className="vf-more">
              {rows.length > limit && <button className="more-link" onClick={() => setLimit(limit + PO_STEP)}>{rows.length - limit} more POs</button>}
              {idle.length > 0 && (
                <button className="more-link" onClick={() => setShowIdle(!showIdle)}>
                  {showIdle ? "Hide" : "Show"} {idle.length} empty PO{idle.length > 1 ? "s" : ""}
                </button>
              )}
            </div>
          </div>

          <Budget v={v} status={status} />
          <Checks v={v} findings={findings} go={go} />
        </div>
        <p className="vf-basis">
          {v.amount_basis === "before GST" ? "All amounts are before GST." : "Amounts include GST, because the Invoices sheet has no GST column."}
        </p>
      </div>
    </section>
  );
}

const MARK = { FAIL: "▲", REVIEW: "◆", PASS: "✓", NOT_CHECKED: "○" };

function Head({ title, value, status, note }) {
  return (
    <div>
      <span>{title}</span>
      {value && <b>{value}</b>}
      {note && <small className={`st-${status}`}><i aria-hidden="true">{MARK[status]}</i> {note}</small>}
    </div>
  );
}

// A PO and, on the same line to its right, the invoices billed on it.
function PoRow({ p, notes, go }) {
  const [all, setAll] = useState(false);
  const over = p.status === "EXCEEDED";
  let running = 0;
  const bills = p.bills.map((b) => {
    const before = running;
    running += b.amount;
    return { ...b, crosses: over && before <= p.po_value && running > p.po_value };
  });
  const shown = all ? bills : bills.slice(0, BILL_STEP);
  return (
    <li className="vf-row vf-pair">
      <div className={`vf-box ${over || p.status === "UNKNOWN_PO" ? "bad" : ""}`}>
        <div className="vf-box-head">
          {p.po_number
            ? <button className="more-link" title="Open the Excel lines of this PO" onClick={() => go("po_line_items", { po: p.po_number })}>{poName(p.po_number)}</button>
            : <b>{poName(null)}</b>}
          {(over || p.status === "UNKNOWN_PO" || p.status === "CHECK_GST") && <StatusBadge value={p.status} />}
        </div>
        {p.po_value !== null && (
          <>
            <strong>{money(p.po_value)}</strong>
            <span className="vf-track"><span className={over ? "over" : ""} style={{ width: `${Math.min(100, p.invoiced_pct || 0)}%` }} /></span>
            <small>
              {p.invoiced_pct === null ? "" : `${pct(p.invoiced_pct)} invoiced · `}
              {over ? <b className="error-text">▲ {money(-p.remaining)} over</b> : `${money(p.remaining)} left`}
            </small>
          </>
        )}
        {[...(notes.po[p.po_number] || [])].map((t) => <small key={t} className="vf-mark">◆ {t}</small>)}
      </div>
      <ul className="vf-bills">
        {bills.length === 0 && <li className="vf-box none">No invoices yet</li>}
        {shown.map((b, i) => <Bill key={i} b={b} unknownPo={!p.po_number} notes={notes.invoice} />)}
        {bills.length > shown.length && (
          <li><button className="more-link" onClick={() => setAll(true)}>{bills.length - shown.length} more invoices</button></li>
        )}
      </ul>
    </li>
  );
}

function Bill({ b, unknownPo, notes }) {
  const several = b.numbers.length > 1;
  const marks = [
    unknownPo && (b.po ? `Quotes ${poName(b.po)}` : "No PO number"),
    !b.numbers.length && "No invoice number",
    b.repeated && "Entered more than once",
    b.other_pos.length > 0 && `Also on ${b.other_pos.map(poName).join(", ")}`,
    b.other_vendors.length > 0 && `Also used by vendor ${b.other_vendors.join(", ")}`,
    ...new Set(b.numbers.flatMap((n) => [...(notes[n] || [])].map((t) => (several ? `${t}: ${n}` : t)))),
  ].filter(Boolean);
  return (
    <li className={`vf-box ${b.crosses ? "bad" : marks.length ? "marked" : ""}`}>
      <div className="vf-box-head">
        <span className="vf-nos">{b.numbers.length ? b.numbers.map((n) => <span key={n}>{n}</span>) : "—"}</span>
        <strong>{money(b.amount)}</strong>
      </div>
      <small>
        {several && `One amount for all ${b.numbers.length} · `}
        Excel row {b.rows.slice(0, 5).join(", ")}{b.rows.length > 5 && ` +${b.rows.length - 5}`}{b.date && ` · ${b.date}`}
      </small>
      {b.crosses && <small className="vf-mark error-text">▲ Goes over the PO here</small>}
      {marks.map((m) => <small key={m} className="vf-mark">◆ {m}</small>)}
    </li>
  );
}

// The tall Z column beside all of the vendor's invoices.
function Budget({ v, status }) {
  if (v.budget === null) {
    return (
      <div className="vf-budget">
        <div className="vf-tank none"><span>Add a <b>Budget</b> sheet (Vendor Code, Allocated Budget) to the upload to compare.</span></div>
      </div>
    );
  }
  const scale = Math.max(v.budget, v.po_value, v.invoiced, 1);
  const h = (x) => `${(Math.max(0, x) / scale) * 100}%`;
  const over = status.INVOICES_WITHIN_BUDGET === "FAIL";
  return (
    <div className="vf-budget">
      <div className="vf-tank" role="img" aria-label={`Budget ${money(v.budget)}, POs ${money(v.po_value)}, invoices ${money(v.invoiced)}`}>
        <span className="vf-level po" style={{ height: h(v.po_value) }} />
        <span className={`vf-level inv ${over ? "over" : ""}`} style={{ height: h(v.invoiced) }} />
        <span className="vf-line" style={{ bottom: h(v.budget) }} />
      </div>
      <dl>
        <dt><i className="vf-key line" /> Budget</dt><dd>{moneyShort(v.budget)}</dd>
        <dt><i className="vf-key po" /> POs</dt><dd>{moneyShort(v.po_value)}</dd>
        <dt><i className={`vf-key inv ${over ? "over" : ""}`} /> Invoices</dt><dd>{moneyShort(v.invoiced)}</dd>
      </dl>
    </div>
  );
}

const RANK = { FAIL: 0, REVIEW: 1, NOT_CHECKED: 2, PASS: 3 };
const WORD = { FAIL: "Fail", REVIEW: "Review", PASS: "Pass", NOT_CHECKED: "Not checked" };

function Checks({ v, findings, go }) {
  const list = [...v.assertions].sort((a, b) => RANK[a.status] - RANK[b.status]);
  return (
    <div className="vf-checks">
      <ul>
        {list.map((a) => (
          <li key={a.key} className={`st-${a.status}`}>
            <i aria-hidden="true">{MARK[a.status]}</i>
            {/* a passed check needs only its name; the reason stays available on hover */}
            <div title={a.detail}><b>{a.title}</b>{a.status !== "PASS" && <small><em>{WORD[a.status]}.</em> {a.detail}</small>}</div>
            <span className="sr-only">{WORD[a.status]}</span>
          </li>
        ))}
      </ul>
      {findings.length > 0 && (
        <button className="more-link" onClick={() => go("findings")}>See the {findings.length} finding{findings.length > 1 ? "s" : ""}</button>
      )}
    </div>
  );
}
