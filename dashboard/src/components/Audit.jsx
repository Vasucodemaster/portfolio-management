import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { int } from '../fmt.js'
import { useTheme } from '../theme.js'
import { HBars, Panel, Skeleton, StatusBadge } from '../ui.jsx'

const KIND = { APPROVE: 'Approvals', FILL: 'Executions', FLOW: 'Cash flows', BLOCK: 'Blocks', OPEN: 'Account openings', PROFILE: 'Profile changes', FLOW_REFUSED: 'Refused flows', UNFILLED: 'Unfilled orders' }

export default function Audit({ summary, runId }) {
  const { c } = useTheme()
  const [a, setA] = useState(null)
  useEffect(() => { setA(null); api.audit().then(setA) }, [runId])
  const v = summary.verification || {}, m = summary.market, rt = summary.runtime
  if (!a) return <div className="panel"><div className="panel-body" style={{ paddingTop: 16 }}><Skeleton h={200} /></div></div>
  return (
    <div className="grid">
      <Panel className="c8" title="Hash-chained audit log" desc="Every decision is appended to a SHA-256 chain. The backend recomputes every hash and back-link when it loads a run, so any edit, deletion or reordering is detected.">
        <dl className="kv left">
          <dt>Chain integrity</dt><dd><StatusBadge ok={a.chain_intact} yes="Intact" no={`Broken at entry ${a.first_bad_entry}`} /></dd>
          <dt>Head matches run summary</dt><dd><StatusBadge ok={a.summary_head === a.head} yes="Match" no="Mismatch" /></dd>
          <dt>Ledger replay parity</dt><dd><StatusBadge ok={!!a.ledger_replay_parity} yes="Reconciled" no="Mismatch" /></dd>
          <dt>Independent audit breaches</dt><dd><StatusBadge ok={a.breaches_independent_audit === 0} yes="0 breaches" no={`${a.breaches_independent_audit} breaches`} /></dd>
          <dt>Fills / buys re-checked</dt><dd className="tabular">{int(v.fills_checked)} / {int(v.buys_checked)}</dd>
          <dt>Entries</dt><dd className="tabular">{int(a.entries)}</dd>
        </dl>
        <div className="panel-desc" style={{ margin: '14px 0 6px' }}>Chain head (SHA-256)</div>
        <div className="hash">{a.head}</div>
      </Panel>
      <Panel className="c4" title="Entries by type">
        <HBars rows={Object.entries(a.by_kind).sort((x, y) => y[1] - x[1]).map(([k, n]) => ({ label: KIND[k] || k, n }))} keys={['n']} colors={[c.s1]} fmt={int} />
      </Panel>
      <Panel className="c4" title="Market data quality" desc="Faults injected into the vendor feed and caught by the data agent." bodyClass="flush">
        <table className="t"><thead><tr><th>Fault</th><th className="n">Injected</th><th className="n">Rejected</th></tr></thead><tbody>
          {[['nan', 'Missing (NaN)'], ['stale', 'Stale'], ['spike', 'Fat-finger spike']].map(([k, l]) => (
            <tr key={k}><td>{l}</td><td className="n">{m.feed_faults_injected?.[k] ?? 0}</td><td className="n">{m.data_rejections?.[k === 'spike' ? 'jump' : k] ?? 0}</td></tr>))}
        </tbody></table>
      </Panel>
      <Panel className="c4" title="Client operations">
        <dl className="kv">
          {Object.entries(summary.flows.by_type).map(([k, n]) => [<dt key={`t${k}`}>{k.replaceAll('_', ' ').toLowerCase().replace(/^./, (x) => x.toUpperCase())}</dt>, <dd key={`d${k}`}>{int(n)}</dd>])}
          <dt>Refused (adversarial) flows</dt><dd>{summary.flows.refused.length}</dd>
        </dl>
      </Panel>
      <Panel className="c4" title="System performance">
        <dl className="kv">
          <dt>Simulation runtime</dt><dd>{rt.seconds?.toFixed(2)} s</dd>
          <dt>Independent verification</dt><dd>{rt.verify_seconds?.toFixed(2)} s</dd>
          <dt>Day latency p50 / p99</dt><dd>{rt.day_p50_ms?.toFixed(1)} / {rt.day_p99_ms?.toFixed(1)} ms</dd>
          <dt>Throughput</dt><dd>{int(Math.round(rt.client_days_per_s || 0))} client-days/s</dd>
        </dl>
      </Panel>
    </div>
  )
}
