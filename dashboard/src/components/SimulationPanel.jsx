import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { Icon } from '../ui.jsx'

const FIELDS = [
  ['seed', 'Seed', 1], ['clients', 'Accounts', 1], ['days', 'Trading days', 1],
  ['fault_rate', 'Bad-data rate', 0.01], ['rogue_rate', 'Adversarial rate', 0.05],
]

export default function SimulationPanel({ onFinished }) {
  const [open, setOpen] = useState(false)
  const [cfg, setCfg] = useState({ seed: 7, clients: 50, days: 504, fault_rate: 0.01, rogue_rate: 0.2, mode: 'adaptive' })
  const [job, setJob] = useState(null)
  const [err, setErr] = useState(null)
  const timer = useRef(null)

  const poll = () => {
    clearTimeout(timer.current)
    timer.current = setTimeout(async () => {
      const s = await api.simStatus().catch(() => null)
      if (!s) return poll()
      setJob(s)
      if (s.state === 'running') poll()
      else if (s.state === 'done') { onFinished(); setOpen(false) }
    }, 700)
  }
  useEffect(() => { api.simStatus().then((s) => { setJob(s); if (s.state === 'running') poll() }).catch(() => {}); return () => clearTimeout(timer.current) }, [])

  const run = async (e) => {
    e.preventDefault(); setErr(null)
    try { setJob(await api.simulate(cfg)); poll() } catch (x) { setErr(x.message) }
  }
  const running = job?.state === 'running'

  return (
    <div className="sim">
      <button className="btn primary" onClick={() => setOpen(!open)} disabled={running}><Icon.play />{running ? 'Simulating…' : 'Run simulation'}</button>
      {running && <div className="progress" />}
      {open && (
        <form className="sim-pop" onSubmit={run}>
          <div className="panel-head"><div><h3 className="panel-title">New simulation run</h3>
            <p className="panel-desc">Runs in the backend (about 5 s for 50 × 504). Kept in memory; results/ is not overwritten.</p></div></div>
          <div className="sim-grid">
            {FIELDS.map(([k, l, step]) => (
              <label className="field" key={k}>{l}
                <input className="input" type="number" step={step} value={cfg[k]} onChange={(e) => setCfg({ ...cfg, [k]: Number(e.target.value) })} />
              </label>))}
            <label className="field">Strategy
              <select className="select" value={cfg.mode} onChange={(e) => setCfg({ ...cfg, mode: e.target.value })}>
                <option value="adaptive">Adaptive</option><option value="static">Static</option>
              </select>
            </label>
          </div>
          <div className="sim-foot">
            {err ? <span className="neg" style={{ fontSize: 12 }}>{err}</span> : job?.state === 'error' ? <span className="neg" style={{ fontSize: 12 }}>{job.error}</span> : <span className="subtle" style={{ fontSize: 12 }}>Limits: 1–200 accounts, 30–504 days</span>}
            <button type="button" className="btn" style={{ marginLeft: 'auto' }} onClick={() => setOpen(false)}>Cancel</button>
            <button className="btn primary" type="submit" disabled={running}>{running ? 'Running…' : 'Start run'}</button>
          </div>
        </form>
      )}
    </div>
  )
}
