import { useTheme } from './theme.js'
import { RISK_LABEL } from './fmt.js'

const P = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round', viewBox: '0 0 24 24' }
export const Icon = {
  overview: () => <svg {...P}><rect x="3" y="3" width="7" height="9" rx="1" /><rect x="14" y="3" width="7" height="5" rx="1" /><rect x="14" y="12" width="7" height="9" rx="1" /><rect x="3" y="16" width="7" height="5" rx="1" /></svg>,
  accounts: () => <svg {...P}><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" /></svg>,
  orders: () => <svg {...P}><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="m9 12 2 2 4-4" /></svg>,
  audit: () => <svg {...P}><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" /><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" /></svg>,
  check: () => <svg {...P} strokeWidth={2.4}><path d="M20 6 9 17l-5-5" /></svg>,
  x: () => <svg {...P} strokeWidth={2.4}><path d="M18 6 6 18M6 6l12 12" /></svg>,
  shield: () => <svg {...P}><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="m9 12 2 2 4-4" /></svg>,
  play: () => <svg {...P}><path d="m6 4 14 8-14 8z" /></svg>,
  download: () => <svg {...P}><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3" /></svg>,
  back: () => <svg {...P}><path d="M19 12H5M12 19l-7-7 7-7" /></svg>,
  sun: () => <svg {...P}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>,
  moon: () => <svg {...P}><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></svg>,
}

export function Panel({ title, desc, actions, children, className = '', bodyClass = '', foot }) {
  return (
    <section className={`panel ${className}`}>
      {(title || actions) && (
        <header className="panel-head">
          <div><h3 className="panel-title">{title}</h3>{desc && <p className="panel-desc">{desc}</p>}</div>
          {actions && <div className="panel-actions">{actions}</div>}
        </header>
      )}
      <div className={`panel-body ${bodyClass}`}>{children}</div>
      {foot && <footer className="panel-foot">{foot}</footer>}
    </section>
  )
}

export function StatusBadge({ ok, yes = 'Pass', no = 'Fail' }) {
  return <span className={`badge ${ok ? 'good' : 'bad'}`}>{ok ? <Icon.check /> : <Icon.x />}{ok ? yes : no}</span>
}

export function RiskMeter({ score, label = true }) {
  const { c } = useTheme()
  return (
    <span className="risk" title={`Risk ${score} · ${RISK_LABEL[score]}`}>
      <span className="risk-bar">{[1, 2, 3, 4, 5].map((i) => <i key={i} style={i <= score ? { background: c.ramp[score - 1] } : undefined} />)}</span>
      {label && <span className="tabular">{score}<span className="subtle"> · {RISK_LABEL[score]}</span></span>}
    </span>
  )
}

export function Spark({ data, width = 96, height = 24 }) {
  const { c } = useTheme()
  if (!data?.length) return null
  const lo = Math.min(...data, 1), hi = Math.max(...data, 1)
  const x = (i) => (i / (data.length - 1)) * (width - 2) + 1
  const y = (v) => height - 2 - ((v - lo) / (hi - lo || 1)) * (height - 4)
  const pts = data.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  const end = data[data.length - 1]
  return (
    <svg className="spark" width={width} height={height} aria-hidden="true">
      <line x1="1" x2={width - 1} y1={y(1)} y2={y(1)} stroke={c.grid} strokeDasharray="2 2" />
      <polyline points={pts} fill="none" stroke={end >= 1 ? c.s1 : c.s8} strokeWidth="1.5" />
      <circle cx={x(data.length - 1)} cy={y(end)} r="2" fill={end >= 1 ? c.s1 : c.s8} />
    </svg>
  )
}

// Recharts tooltip body: value first, series name second, short line keys.
export function ChartTooltip({ active, payload, label, title, rows }) {
  if (!active || !payload?.length) return null
  const items = rows ? rows(payload[0].payload) : payload.map((p) => ({ color: p.color || p.stroke, value: p.value, name: p.name }))
  return (
    <div className="tooltip">
      <div className="tooltip-title">{title ? title(label, payload[0].payload) : label}</div>
      {items.map((r) => (
        <div className="tooltip-row" key={r.name}><i style={{ background: r.color }} /><b>{r.value}</b><span>{r.name}</span></div>
      ))}
    </div>
  )
}

export function Empty({ title = 'Nothing to show', children }) {
  return <div className="empty"><b>{title}</b>{children}</div>
}

export function Skeleton({ h = 16, w = '100%', style }) {
  return <div className="skeleton" style={{ height: h, width: w, ...style }} />
}

export function LoadingPanels() {
  return (
    <div className="grid">
      {[8, 4, 12].map((s, i) => (
        <section key={i} className={`panel c${s}`}><div className="panel-body" style={{ paddingTop: 16 }}>
          <Skeleton w="30%" h={14} /><Skeleton h={220} style={{ marginTop: 14 }} />
        </div></section>
      ))}
    </div>
  )
}

// Horizontal bar list in plain HTML: one series or a two-part stack with a 2px gap.
export function HBars({ rows, keys, colors, fmt = (v) => v, labelWidth }) {
  const max = Math.max(1, ...rows.map((r) => keys.reduce((s, k) => s + (r[k] || 0), 0)))
  return (
    <div className="hbars">
      {rows.map((r) => {
        const total = keys.reduce((s, k) => s + (r[k] || 0), 0)
        return (
          <div className="hbar" style={labelWidth ? { gridTemplateColumns: `${labelWidth}px 1fr 52px` } : undefined} key={r.label} title={`${r.label}: ${keys.map((k) => `${k} ${r[k] || 0}`).join(', ')}`}>
            <span className="lbl" title={r.label}>{r.label}</span>
            <span className="track">
              {keys.map((k, i) => (r[k] ? <i key={k} style={{ width: `${(r[k] / max) * 100}%`, background: colors[i] }} /> : null))}
            </span>
            <span className="val">{fmt(total)}</span>
          </div>
        )
      })}
    </div>
  )
}
