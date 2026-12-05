const inr = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })
export const money = (v) => (v == null ? '–' : `${v < 0 ? '−' : ''}₹${inr.format(Math.abs(v))}`)
export const compact = (v) => {
  if (v == null || Number.isNaN(v)) return '–'
  const a = Math.abs(v), s = v < 0 ? '−' : ''
  if (a >= 1e7) return `${s}₹${(a / 1e7).toFixed(2)} Cr`
  if (a >= 1e5) return `${s}₹${(a / 1e5).toFixed(2)} L`
  if (a >= 1e3) return `${s}₹${(a / 1e3).toFixed(1)} K`
  return `${s}₹${a.toFixed(0)}`
}
export const pct = (v, d = 2) => (v == null ? '–' : `${v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(d)}%`)
export const signedPct = (v, d = 2) => (v == null ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(d)}%`)
export const num = (v, d = 2) => (v == null ? '–' : `${v < 0 ? '−' : ''}${Math.abs(Number(v)).toFixed(d)}`)
export const int = (v) => (v == null ? '–' : inr.format(v))
export const RISK_LABEL = { 1: 'Conservative', 2: 'Cautious', 3: 'Balanced', 4: 'Growth', 5: 'Aggressive' }
export const monthLabel = (d) => `M${Math.round(d / 21)}`

// Shared day axis: numeric 0..days-1 with a tick every quarter (63 trading days).
export const dayAxis = (days) => ({
  dataKey: 'day', type: 'number', domain: [0, days - 1], allowDataOverflow: true,
  ticks: Array.from({ length: Math.floor((days - 1) / 63) + 1 }, (_, i) => i * 63),
  tickFormatter: monthLabel,
})

export function toCsv(rows, cols) {
  const esc = (v) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s }
  return [cols.map(([, l]) => esc(l)).join(','), ...rows.map((r) => cols.map(([k]) => esc(r[k])).join(','))].join('\n')
}
export function download(name, text) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' }))
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}
