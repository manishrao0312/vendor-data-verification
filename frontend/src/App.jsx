import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import Icon from "./icons.jsx";
import { when } from "./format.js";
import Overview from "./pages/Overview.jsx";
import VendorAudit from "./pages/VendorAudit.jsx";
import PriceComparison from "./pages/PriceComparison.jsx";
import FindingsPage from "./components/Findings.jsx";
import DataTable from "./components/DataTable.jsx";
import UploadDialog, { Dropzone, SettingsGrid, useUpload } from "./components/UploadPanel.jsx";
import { Meter } from "./components/Badges.jsx";

// Sidebar pages. Table pages appear only when the run produced that table.
const PAGES = [
  { key: "vendor_audit", title: "Vendor Audit", icon: "shield", desc: "Vendor → POs → invoices → budget → checks" },
  { key: "prices", from: "po_line_items", title: "Price Comparison", icon: "scale", desc: "PO price vs description price vs billed price" },
  { key: "overview", title: "Overview", icon: "overview", always: true },
  { key: "findings", title: "Findings", icon: "alert", always: true },
  { key: "po_summary", title: "PO Summary", icon: "po", desc: "One row per purchase order",
    columns: ["po_number", "po_date", "project_id", "lines", "active_lines", "po_qty", "basic_value", "gst_amount",
              "po_value", "billed_qty", "billed_value", "billed_pct", "balance_value", "invoices", "flagged_lines"],
    render: { billed_pct: (v) => <Meter value={v} /> } },
  { key: "po_line_items", title: "Line Items", icon: "list", desc: "Every PO line, recomputed",
    columns: ["po_number", "line_type", "slab_km", "description", "po_qty", "unit_price", "desc_rate",
              "basic_value", "po_amount", "invoice_list", "billed_qty", "billed_value", "balance_qty",
              "balance_value", "status", "issues"],
    render: {
      line_type: (v) => (v === "KM_SURCHARGE" ? "Extra km" : "Service"),
      slab_km: (v, r) => (v ? `Upto ${v} km` : r.line_type === "KM_SURCHARGE" ? "Beyond slab" : "—"),
    } },
  { key: "invoice_summary", title: "Invoices", icon: "receipt", desc: "Where each invoice number was billed",
    columns: ["invoice_number", "vendor_id", "po_numbers", "lines", "shared_lines", "billed_value_of_lines"] },
  { key: "budget_utilization", title: "Budget", icon: "wallet", render: { utilization_pct: (v) => <Meter value={v} /> } },
  { key: "po_reconciliation", title: "PO vs Invoices", icon: "scale", render: { invoiced_pct: (v) => <Meter value={v} /> } },
  { key: "serial_duplicates", title: "Serials", icon: "chip" },
  { key: "replacement_status", title: "Replacements", icon: "swap", statusKey: "verification" },
  { key: "distance_verification", title: "Distance", icon: "route" },
  { key: "vendor_risk", title: "Vendor Risk", icon: "users", desc: "Weighted score: high 10 · medium 4 · low 1" },
];

function useTheme() {
  const [theme, setTheme] = useState(() => new URLSearchParams(window.location.search).get("theme") ||
    localStorage.getItem("theme") ||
    (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))];
}

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [health, setHealth] = useState(null);
  const [runs, setRuns] = useState(null);
  const [run, setRun] = useState(null);
  const [findings, setFindings] = useState([]);
  const [tables, setTables] = useState({});
  const [page, setPage] = useState("overview");
  const [showHistory, setShowHistory] = useState(false);
  const [params, setParams] = useState({});
  const [loading, setLoading] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [toast, setToast] = useState(null);

  const notify = useCallback((text, tone = "good") => {
    setToast({ text, tone, id: Date.now() });
    setTimeout(() => setToast((t) => (t && Date.now() - t.id >= 3900 ? null : t)), 4000);
  }, []);

  const refreshRuns = () => api.listRuns().then(setRuns).catch((e) => { setRuns([]); notify(e.message, "critical"); });

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ status: "down" }));
    refreshRuns();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const openRun = async (id, keepPage = false) => {
    setLoading(true);
    try {
      const [r, f, t] = await Promise.all([api.getRun(id), api.getFindings(id), api.getTables(id)]);
      setRun(r); setFindings(f); setTables(t);
      // Runs saved before the vendor audit existed open on the overview.
      if (!keepPage) { setPage(t.vendor_audit?.length ? "vendor_audit" : "overview"); setParams({}); }
    } catch (e) {
      notify(e.message, "critical");
    } finally {
      setLoading(false);
    }
  };

  // The app always starts blank: nothing is loaded until you upload a file
  // (or deliberately open a previous run from the sidebar).
  const closeRun = () => { setRun(null); setFindings([]); setTables({}); setPage("overview"); setParams({}); };

  const afterUpload = (r) => {
    notify(`Verified ${r.files.join(", ")}: ${r.summary.total_findings} finding(s)`);
    refreshRuns();
    openRun(r.run_id);
  };

  const remove = async () => {
    if (!run || !confirm("Delete this run and its stored results from MongoDB?")) return;
    await api.deleteRun(run.run_id);
    setRun(null); setFindings([]); setTables({});
    notify("Run deleted");
    refreshRuns();
  };

  const go = (key, p = {}) => { setPage(key); setParams(p); window.scrollTo({ top: 0 }); };

  const pages = PAGES.filter((p) => p.always || tables[p.from || p.key]?.length);
  const current = PAGES.find((p) => p.key === page);
  const dbOk = health?.status === "ok";
  const flaggedLines = (tables.po_line_items || []).filter((r) => r.status === "FLAGGED").length;
  const badge = (key) => key === "findings" ? findings.length : key === "po_line_items" ? flaggedLines || null
    : key === "overview" ? null : tables[key]?.length;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand" role="button" title="Start a new verification" onClick={closeRun}>
          <span className="logo"><Icon name="shield" size={18} /></span>
          <div><b>VendorVerify</b><small>Claims & PO audit</small></div>
        </div>
        <button className="btn primary block" onClick={() => setUploadOpen(true)}>
          <Icon name="upload" size={16} /> New verification
        </button>
        {run && (
          <nav className="nav">
            <div className="nav-label">This run</div>
            {pages.map((p) => (
              <button key={p.key} className={`nav-item ${page === p.key ? "active" : ""}`} onClick={() => go(p.key)}>
                <Icon name={p.icon} size={16} />
                <span>{p.title}</span>
                {badge(p.key) ? <span className={`nav-badge ${p.key === "findings" && findings.some((f) => f.severity === "high") ? "hot" : ""}`}>{badge(p.key)}</span> : null}
              </button>
            ))}
          </nav>
        )}
        {runs?.length > 0 && (
          <div className="history">
            <button className="nav-label history-toggle" onClick={() => setShowHistory(!showHistory)}>
              <Icon name="history" size={13} /> Previous runs ({runs.length})
              <Icon name="chevron" size={12} className={`chev ${showHistory ? "open" : ""}`} />
            </button>
            {showHistory && runs.slice(0, 8).map((r) => (
              <button key={r.run_id} className={`history-item ${run?.run_id === r.run_id ? "active" : ""}`}
                      onClick={() => openRun(r.run_id)}>
                <span className="history-file">{r.files.join(", ")}</span>
                <span className="history-meta">
                  {when(r.created_at)} · {r.summary?.total_findings ?? 0} findings
                  {r.summary?.by_severity?.high ? <span className="hot-dot"> · ▲ {r.summary.by_severity.high}</span> : null}
                </span>
              </button>
            ))}
          </div>
        )}
        <div className={`db-status ${dbOk ? "ok" : "down"}`}>
          <Icon name="db" size={14} />
          {health === null ? "Checking MongoDB…" : dbOk ? "MongoDB connected" : "MongoDB not reachable"}
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div>
            <h1>{run ? current.title : "Vendor data verification"}</h1>
            {run && (
              <p className="muted">
                {current.desc ? `${current.desc} · ` : ""}{run.files.join(", ")} · checked {when(run.created_at)}
              </p>
            )}
          </div>
          <div className="top-actions">
            {run && (
              <>
                <a className="btn ghost" href={api.reportUrl(run.run_id)}><Icon name="download" size={16} /> Excel report</a>
                <button className="icon-btn" title="Delete run" onClick={remove}><Icon name="trash" size={16} /></button>
              </>
            )}
            <button className="icon-btn" title="Toggle theme" onClick={toggleTheme}>
              <Icon name={theme === "dark" ? "sun" : "moon"} size={16} />
            </button>
          </div>
        </header>

        {!dbOk && health !== null && (
          <div className="alert"><Icon name="alert" size={16} /> MongoDB is not reachable. Start the MongoDB service (the one Compass connects to) and reload.</div>
        )}

        {loading && !run ? (
          <Skeleton />
        ) : !run ? (
          <Welcome onDone={afterUpload} />
        ) : (
          <div className={loading ? "fading" : ""}>
            {page === "vendor_audit" && (
              <VendorAudit vendors={tables.vendor_audit || []} pos={tables.vendor_audit_pos || []} findings={findings} go={go} />
            )}
            {page === "prices" && <PriceComparison lines={tables.po_line_items || []} vendors={tables.vendor_audit || []} go={go} />}
            {page === "overview" && <Overview run={run} findings={findings} tables={tables} go={go} />}
            {page === "findings" && <FindingsPage findings={findings} initialCheck={params.check || ""} />}
            {page === "po_line_items" && <LineItems rows={tables.po_line_items || []} cfg={current} initialPo={params.po} />}
            {!["vendor_audit", "prices", "overview", "findings", "po_line_items"].includes(page) && (
              <DataTable key={page} rows={tables[page] || []} columns={current.columns} render={current.render}
                         statusKey={current.statusKey || "status"} />
            )}
          </div>
        )}
      </main>

      {uploadOpen && <UploadDialog onClose={() => setUploadOpen(false)} onDone={afterUpload} />}
      {toast && (
        <div key={toast.id} className={`toast tone-${toast.tone}`}>
          <Icon name={toast.tone === "good" ? "check" : "alert"} size={16} /> {toast.text}
        </div>
      )}
    </div>
  );
}

function LineItems({ rows, cfg, initialPo }) {
  const [po, setPo] = useState(initialPo || "");
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  const [hideUnordered, setHideUnordered] = useState(true);
  useEffect(() => setPo(initialPo || ""), [initialPo]);
  const pos = [...new Set(rows.map((r) => r.po_number))];
  const shown = rows.filter((r) => (!po || r.po_number === po) && (!onlyFlagged || r.status === "FLAGGED") &&
    (!hideUnordered || r.status !== "NOT_ORDERED"));
  const unordered = rows.filter((r) => r.status === "NOT_ORDERED").length;
  return (
    <DataTable rows={shown} columns={cfg.columns} render={cfg.render} filters={
      <>
        <select value={po} onChange={(e) => setPo(e.target.value)}>
          <option value="">All POs</option>
          {pos.map((p) => <option key={p}>{p}</option>)}
        </select>
        <label className="toggle"><input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} /> Flagged only</label>
        <label className="toggle"><input type="checkbox" checked={hideUnordered} onChange={(e) => setHideUnordered(e.target.checked)} /> Hide {unordered} zero-qty lines</label>
      </>
    } />
  );
}

function Welcome({ onDone }) {
  const u = useUpload(onDone);
  const [show, setShow] = useState(false);
  return (
    <div className="welcome panel">
      <div className="welcome-icon"><Icon name="shield" size={30} /></div>
      <h2>Verify vendor claims in seconds</h2>
      <p className="muted">Upload a PO claimed-details workbook, or budgets, invoices, hardware, replacement and distance sheets.
        Every line is recomputed and cross-checked, and the results are saved to MongoDB.</p>
      <Dropzone files={u.files} setFiles={u.setFiles} big />
      <button className="disclosure" onClick={() => setShow(!show)}>
        <Icon name="settings" size={15} /> Tolerances <Icon name="chevron" size={14} className={`chev ${show ? "open" : ""}`} />
      </button>
      {show && <SettingsGrid settings={u.settings} setSettings={u.setSettings} />}
      {u.error && <div className="alert"><Icon name="alert" size={16} /> {u.error}</div>}
      <button className="btn primary lg" disabled={!u.files.length || u.busy} onClick={u.submit}>
        {u.busy ? <><span className="spinner" /> Verifying…</> : <><Icon name="shield" size={16} /> Run verification</>}
      </button>
    </div>
  );
}

function Skeleton() {
  return (
    <div className="stack">
      <div className="kpis">{[0, 1, 2, 3].map((i) => <div key={i} className="kpi skeleton" />)}</div>
      <div className="grid-2"><div className="panel skeleton tall" /><div className="panel skeleton tall" /></div>
    </div>
  );
}
