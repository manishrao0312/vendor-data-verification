// Thin wrapper around the FastAPI backend (proxied at /api by vite.config.js).

async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, options);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      const d = body.detail;
      msg = typeof d === "string" ? d : d?.message || JSON.stringify(d);
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
  health: () => request("/health"),
  defaultSettings: () => request("/settings"),
  listRuns: () => request("/runs"),
  getRun: (id) => request(`/runs/${id}`),
  getFindings: (id) => request(`/runs/${id}/findings`),
  getTables: (id) => request(`/runs/${id}/tables`),
  deleteRun: (id) => request(`/runs/${id}`, { method: "DELETE" }),
  reportUrl: (id) => `/api/runs/${id}/report`,
  upload: (files, settings) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    form.append("settings", JSON.stringify(settings));
    return request("/runs", { method: "POST", body: form });
  },
};
