// Severity and status always carry an icon + text, never colour alone.

export const SEVERITY = {
  high: { icon: "▲", text: "High" },
  medium: { icon: "◆", text: "Medium" },
  low: { icon: "●", text: "Low" },
};

export function SeverityBadge({ value }) {
  const s = SEVERITY[value] || { icon: "•", text: value };
  return (
    <span className={`badge sev-${value}`}>
      <span className="badge-icon" aria-hidden="true">{s.icon}</span>
      {s.text}
    </span>
  );
}

const STATUS = {
  MATCH: ["good", "✓"], MISMATCH: ["critical", "▲"],
  PASS: ["good", "✓"], PASSED: ["good", "✓"], FAIL: ["critical", "▲"], FAILED: ["critical", "▲"],
  UNKNOWN_PO: ["critical", "▲"], CHECK_GST: ["serious", "◆"], REVIEW: ["serious", "◆"], INCOMPLETE: ["warning", "●"], NOT_CHECKED: ["neutral", "○"],
  OK: ["good", "✓"], VERIFIED: ["good", "✓"], FULLY_INVOICED: ["good", "✓"],
  FLAGGED: ["critical", "▲"], EXCESS: ["critical", "▲"], EXCEEDED: ["critical", "▲"], HIGH_DEVIATION: ["critical", "▲"],
  DEVIATION: ["serious", "◆"], NO_BUDGET: ["serious", "◆"], INVALID: ["serious", "◆"],
  NEAR_LIMIT: ["warning", "●"], UNVERIFIED: ["warning", "●"],
  NOT_ORDERED: ["neutral", "○"], NOT_INVOICED: ["neutral", "○"], PARTIAL: ["info", "◐"],
};

export function StatusBadge({ value }) {
  if (!value) return "—";
  const [tone, icon] = STATUS[value] || ["neutral", "•"];
  return (
    <span className={`badge tone-${tone}`}>
      <span className="badge-icon" aria-hidden="true">{icon}</span>
      {value.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase()).replace(/\b(po|gst)\b/, (w) => w.toUpperCase())}
    </span>
  );
}

// Thin progress meter: the number beside it carries the value.
export function Meter({ value, width = 90 }) {
  if (value === null || value === undefined) return <span className="muted">—</span>;
  const w = Math.max(0, Math.min(100, value));
  return (
    <span className="meter">
      <span className="meter-track" style={{ width }}>
        <span className={`meter-fill ${value > 100 ? "over" : ""}`} style={{ width: `${w}%` }} />
      </span>
      <span className="meter-num">{value.toFixed(1)}%</span>
    </span>
  );
}
