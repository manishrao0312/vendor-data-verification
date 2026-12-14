import { useEffect, useRef, useState } from "react";
import Icon from "../icons.jsx";
import { api } from "../api.js";

const SETTING_INFO = {
  gst_rate_pct: ["GST rate", "%", "Expected GST on the basic PO value"],
  amount_tolerance: ["Rounding tolerance", "₹", "Differences up to this are ignored"],
  max_extra_km_per_replacement: ["Extra km per replacement", "km", "Beyond-150 km surcharge limit per site"],
  invoice_tolerance_pct: ["Invoice over PO allowed", "%", "Invoices may exceed the PO by this much"],
  budget_warn_pct: ["Budget warning at", "%", "Warn when POs use this much of a budget"],
  distance_tolerance_pct: ["Distance tolerance", "%", "Claimed km above verified km → medium"],
  distance_high_pct: ["Distance high-risk at", "%", "Claimed km above verified km → high"],
  road_factor: ["Road factor", "×", "Straight-line km × this when no verified km"],
  dayfirst: ["Dates are day-first", "", "Read 03/04/2026 as 3 April"],
};

/** Drag-and-drop file picker; used in the dialog and on the empty start page. */
export function Dropzone({ files, setFiles, big = false }) {
  const [drag, setDrag] = useState(false);
  const input = useRef();
  const add = (list) => {
    const ok = Array.from(list).filter((f) => /\.(xlsx|xlsm|xls|csv)$/i.test(f.name));
    setFiles((prev) => [...prev, ...ok.filter((f) => !prev.some((p) => p.name === f.name))]);
  };
  return (
    <>
      <div className={`dropzone ${drag ? "drag" : ""} ${big ? "big" : ""}`}
           onClick={() => input.current.click()}
           onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
           onDragLeave={() => setDrag(false)}
           onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files); }}>
        <input ref={input} type="file" multiple accept=".xlsx,.xlsm,.xls,.csv" hidden
               onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
        <div className="drop-icon"><Icon name="upload" size={22} /></div>
        <div><b>Drop Excel files here</b> or <span className="link-text">browse</span></div>
        <div className="muted">.xlsx · .xls · .csv. PO claimed details, budgets, invoices, hardware, replacements, distances</div>
      </div>
      {files.length > 0 && (
        <ul className="file-chips">
          {files.map((f) => (
            <li key={f.name}>
              <Icon name="file" size={15} />
              <span className="file-name">{f.name}</span>
              <span className="muted">{(f.size / 1024).toFixed(1)} KB</span>
              <button className="icon-btn" title="Remove" onClick={() => setFiles(files.filter((x) => x !== f))}>
                <Icon name="x" size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function useUpload(onDone) {
  const [files, setFiles] = useState([]);
  const [settings, setSettings] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { api.defaultSettings().then(setSettings).catch(() => {}); }, []);
  const submit = async () => {
    setBusy(true); setError("");
    try {
      const run = await api.upload(files, settings || {});
      setFiles([]);
      onDone(run);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return { files, setFiles, settings, setSettings, busy, error, submit };
}

export function SettingsGrid({ settings, setSettings }) {
  if (!settings) return null;
  return (
    <div className="settings-grid">
      {Object.entries(settings).map(([k, v]) => {
        const [title, unit, help] = SETTING_INFO[k] || [k, "", ""];
        return (
          <label key={k} className="setting">
            <span className="setting-text">
              <b>{title}</b>
              <small>{help}</small>
            </span>
            {typeof v === "boolean" ? (
              <input type="checkbox" className="switch" checked={v}
                     onChange={(e) => setSettings({ ...settings, [k]: e.target.checked })} />
            ) : (
              <span className="unit-input">
                <input type="number" step="any" value={v}
                       onChange={(e) => setSettings({ ...settings, [k]: e.target.value === "" ? "" : Number(e.target.value) })} />
                {unit && <span>{unit}</span>}
              </span>
            )}
          </label>
        );
      })}
    </div>
  );
}

export default function UploadDialog({ onClose, onDone }) {
  const u = useUpload((run) => { onDone(run); onClose(); });
  const [showSettings, setShowSettings] = useState(false);
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && !u.busy && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [u.busy, onClose]);

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !u.busy && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="upload-title">
        <div className="modal-head">
          <div>
            <h2 id="upload-title">New verification</h2>
            <p className="muted">Files are checked, then results are saved to MongoDB.</p>
          </div>
          <button className="icon-btn" onClick={onClose} disabled={u.busy} title="Close"><Icon name="x" /></button>
        </div>
        <Dropzone files={u.files} setFiles={u.setFiles} />
        <button className="disclosure" onClick={() => setShowSettings(!showSettings)}>
          <Icon name="settings" size={15} /> Tolerances
          <Icon name="chevron" size={14} className={`chev ${showSettings ? "open" : ""}`} />
        </button>
        {showSettings && <SettingsGrid settings={u.settings} setSettings={u.setSettings} />}
        {u.error && <div className="alert"><Icon name="alert" size={16} /> {u.error}</div>}
        <div className="modal-foot">
          <button className="btn ghost" onClick={onClose} disabled={u.busy}>Cancel</button>
          <button className="btn primary" disabled={!u.files.length || u.busy} onClick={u.submit}>
            {u.busy ? <><span className="spinner" /> Verifying…</> : <><Icon name="shield" size={16} /> Run verification</>}
          </button>
        </div>
      </div>
    </div>
  );
}
