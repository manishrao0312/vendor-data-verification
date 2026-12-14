import { useEffect, useMemo, useState } from "react";
import Icon from "../icons.jsx";
import { formatCell, isNumericKey, label } from "../format.js";
import { StatusBadge } from "./Badges.jsx";

const PAGE_SIZE = 100;

// Generic sortable / searchable table used for every result table.
//   columns   optional list of keys (default: every key in the rows)
//   render    optional { key: (value, row) => node } overrides
//   filters   optional extra controls rendered in the toolbar
//   wide      keys whose text wraps (long descriptions)
export default function DataTable({ rows, columns, render = {}, statusKey = "status", filters = null,
                                    wide = ["description", "issues", "message", "top_checks"], empty = "No records" }) {
  const [sort, setSort] = useState({ key: null, dir: 1 });
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);

  const cols = useMemo(() => {
    if (columns) return columns.filter((c) => rows.some((r) => c in r));
    const keys = [];
    rows.forEach((r) => Object.keys(r).forEach((k) => !keys.includes(k) && keys.push(k)));
    return keys;
  }, [rows, columns]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    let out = needle
      ? rows.filter((r) => cols.some((c) => String(r[c] ?? "").toLowerCase().includes(needle)))
      : rows;
    if (sort.key) {
      out = [...out].sort((a, b) => {
        const x = a[sort.key], y = b[sort.key];
        if (x === y) return 0;
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y))) * sort.dir;
      });
    }
    return out;
  }, [rows, cols, q, sort]);

  const toggle = (key) => setSort((s) => ({ key, dir: s.key === key ? -s.dir : 1 }));
  const pages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE));
  useEffect(() => setPage(0), [q, sort, rows]);
  const visible = shown.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  return (
    <div className="panel table-panel">
      <div className="toolbar">
        <label className="search-box">
          <Icon name="search" size={15} />
          <input placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        {filters}
        <span className="spacer" />
        <span className="muted">{shown.length} of {rows.length} rows</span>
      </div>
      {!shown.length ? (
        <div className="empty-inline">{rows.length ? "No rows match the filters." : empty}</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {cols.map((c) => (
                  <th key={c} onClick={() => toggle(c)} className={isNumericKey(c) ? "num" : ""}>
                    {label(c)}
                    <span className={`sort ${sort.key === c ? "on" : ""}`}>{sort.key === c && sort.dir < 0 ? "↓" : "↑"}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((r, i) => (
                <tr key={i} className={r[statusKey] === "FLAGGED" ? "row-flagged" : r[statusKey] === "NOT_ORDERED" ? "row-dim" : ""}>
                  {cols.map((c) => (
                    <td key={c} className={typeof r[c] === "number" ? "num" : wide.includes(c) ? "wrap" : ""}
                        title={wide.includes(c) && typeof r[c] === "string" ? r[c] : undefined}>
                      {render[c]
                        ? render[c](r[c], r)
                        : c === statusKey || c === "verification"
                          ? <StatusBadge value={r[c]} />
                          : wide.includes(c) ? <span className="clamp">{formatCell(c, r[c])}</span>
                          : formatCell(c, r[c])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <div className="pager">
          <button className="btn ghost sm" disabled={page === 0} onClick={() => setPage(page - 1)}>‹ Prev</button>
          <span className="muted">
            Rows {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, shown.length)} of {shown.length} · page {page + 1} of {pages}
          </span>
          <button className="btn ghost sm" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Next ›</button>
        </div>
      )}
    </div>
  );
}
