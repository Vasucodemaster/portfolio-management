// Thin client for the Python backend (src/pms/server.py). All paths are relative, so the same build works
// behind the Vite dev proxy and when served by `python -m pms.server`.
async function req(path, opts = {}) {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts })
  const body = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(body.error || `${r.status} ${r.statusText}`)
  return body
}

export const api = {
  summary: () => req('/api/summary'),
  accounts: () => req('/api/accounts'),
  account: (id) => req(`/api/accounts/${encodeURIComponent(id)}`),
  blocked: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString()
    return req(`/api/orders/blocked${q ? `?${q}` : ''}`)
  },
  audit: () => req('/api/audit'),
  simStatus: () => req('/api/simulate'),
  simulate: (cfg) => req('/api/simulate', { method: 'POST', body: JSON.stringify(cfg) }),
}
