import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from './api.js'
import { PALETTES, ThemeContext } from './theme.js'
import { Icon, LoadingPanels } from './ui.jsx'
import StatusStrip from './components/StatusStrip.jsx'
import Overview from './components/Overview.jsx'
import AccountsTable from './components/AccountsTable.jsx'
import AccountDetail from './components/AccountDetail.jsx'
import Orders from './components/Orders.jsx'
import Audit from './components/Audit.jsx'
import SimulationPanel from './components/SimulationPanel.jsx'

const VIEWS = [
  ['overview', 'Portfolio overview', Icon.overview],
  ['accounts', 'Client accounts', Icon.accounts],
  ['orders', 'Compliance & orders', Icon.orders],
  ['audit', 'Audit trail', Icon.audit],
]

function initialTheme() {
  const saved = localStorage.getItem('atlas-theme')
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export default function App() {
  const [mode, setMode] = useState(initialTheme)
  const [summary, setSummary] = useState(null)
  const [accounts, setAccounts] = useState([])
  const [view, setView] = useState('overview')
  const [selected, setSelected] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => { document.documentElement.dataset.theme = mode; localStorage.setItem('atlas-theme', mode) }, [mode])
  const theme = useMemo(() => ({ mode, c: PALETTES[mode], setMode }), [mode])

  const load = useCallback(async () => {
    try {
      const [s, a] = await Promise.all([api.summary(), api.accounts()])
      setSummary(s); setAccounts(a); setError(null)
      setSelected((cur) => (cur && a.some((x) => x.id === cur) ? cur : null))
    } catch (e) { setError(e.message) }
  }, [])
  useEffect(() => { load() }, [load])

  const open = (id) => { setSelected(id); setView('accounts'); window.scrollTo(0, 0) }
  const go = (v) => { setView(v); if (v !== 'accounts') setSelected(null); window.scrollTo(0, 0) }
  const title = selected && view === 'accounts' ? selected : VIEWS.find((v) => v[0] === view)[1]
  const cfg = summary?.config
  const blocked = summary ? (summary.compliance.blocks_by_origin.pm || 0) + (summary.compliance.blocks_by_origin.rogue || 0) : null

  return (
    <ThemeContext.Provider value={theme}>
      <div className="shell">
        <aside className="sidebar">
          <div className="brand">
            <div className="brand-mark">A</div>
            <div><div className="brand-name">AtlasWealth</div><div className="brand-sub">Portfolio Oversight</div></div>
          </div>
          <nav className="nav">
            <div className="nav-label">Monitor</div>
            {VIEWS.map(([k, label, I]) => (
              <button key={k} className={view === k ? 'active' : ''} onClick={() => go(k)}>
                <I />{label}
                {k === 'accounts' && cfg && <span className="count">{cfg.clients}</span>}
                {k === 'orders' && blocked != null && <span className="count">{blocked}</span>}
              </button>
            ))}
          </nav>
          <div className="sidebar-foot">
            {summary && <>
              <div className="row"><span>Run</span><b className="tabular">#{summary.run_id}</b></div>
              <div className="row"><span>Source</span><b>{summary.source.startsWith('files') ? 'results/' : 'Live run'}</b></div>
              <div className="row"><span>Audit head</span><b className="mono">{summary.compliance.audit_head.slice(0, 10)}…</b></div>
            </>}
            <div className="theme-toggle" role="group" aria-label="Theme">
              <button className={mode === 'light' ? 'on' : ''} onClick={() => setMode('light')}>Light</button>
              <button className={mode === 'dark' ? 'on' : ''} onClick={() => setMode('dark')}>Dark</button>
            </div>
          </div>
        </aside>

        <div className="main">
          <header className="topbar">
            <div>
              <div className="crumbs">AtlasWealth <span className="subtle">/</span> <b>{view === 'accounts' && selected ? 'Client accounts' : 'Monitor'}</b></div>
              <h1 className="page-title">{title}</h1>
            </div>
            {cfg && (
              <div className="context">
                <span className="chip">Accounts <b>{cfg.clients}</b></span>
                <span className="chip">Horizon <b>{Math.round(cfg.days / 21)} mo</b> <span className="subtle">({cfg.days} days)</span></span>
                <span className="chip">Seed <b>{cfg.seed}</b></span>
                <span className="chip">Strategy <b>{cfg.mode}</b></span>
                <span className="chip">Instruments <b>{cfg.instruments}</b></span>
              </div>
            )}
            <SimulationPanel onFinished={load} />
          </header>

          <main className="content">
            {error && <div className="banner">Cannot reach the backend: {error}. Start it with <code>make dashboard</code>.</div>}
            {!summary && !error && <LoadingPanels />}
            {summary && <>
              <StatusStrip summary={summary} accounts={accounts} />
              {view === 'overview' && <Overview summary={summary} accounts={accounts} onOpen={open} />}
              {view === 'accounts' && (selected
                ? <AccountDetail id={selected} runId={summary.run_id} onBack={() => setSelected(null)} />
                : <AccountsTable accounts={accounts} onOpen={open} runId={summary.run_id} />)}
              {view === 'orders' && <Orders summary={summary} runId={summary.run_id} onOpen={open} />}
              {view === 'audit' && <Audit summary={summary} runId={summary.run_id} />}
            </>}
          </main>
        </div>
      </div>
    </ThemeContext.Provider>
  )
}
