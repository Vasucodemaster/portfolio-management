import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { download, int, pct, toCsv } from '../fmt.js'
import { useTheme } from '../theme.js'
import { Empty, HBars, Icon, Panel } from '../ui.jsx'

const PAGE = 15

export default function Orders({ summary, runId, onOpen }) {
  const { c } = useTheme()
  const [all, setAll] = useState(null)
  const [origin, setOrigin] = useState('')
  const [rule, setRule] = useState('')
  const [page, setPage] = useState(0)
  useEffect(() => { setAll(null); api.blocked().then(setAll) }, [runId])
  useEffect(() => setPage(0), [origin, rule])

  const comp = summary.compliance, rogue = summary.rogue
  const split = useMemo(() => {
    const m = {}
    ;(all || []).forEach((b) => b.violations.forEach((v) => { m[v] = m[v] || { label: v, pm: 0, rogue: 0 }; m[v][b.origin === 'rogue' ? 'rogue' : 'pm'] += 1 }))
    return Object.values(m).sort((a, b) => b.pm + b.rogue - (a.pm + a.rogue))
  }, [all])
  const rows = useMemo(() => (all || []).filter((b) => (!origin || b.origin === origin) && (!rule || b.violations.includes(rule))), [all, origin, rule])
  const attacks = Object.entries(rogue?.by_attack || {}).filter(([, v]) => v > 0).map(([k, v]) => ({ label: k.replaceAll('_', ' '), v })).sort((a, b) => b.v - a.v)
  const pages = Math.max(1, Math.ceil(rows.length / PAGE))
  const cols = [['seq', 'Seq'], ['day', 'Day'], ['phase', 'Phase'], ['origin', 'Origin'], ['client', 'Account'], ['side', 'Side'], ['qty', 'Qty'], ['instrument', 'Instrument'], ['reason', 'Reason'], ['violations', 'Rules']]

  return (
    <div className="grid">
      <Panel className="c4" title="Pre-trade control summary" desc="Every order passes a two-phase gate: pre-trade approval and a re-check at commit.">
        <dl className="kv">
          <dt>Orders proposed by portfolio managers</dt><dd>{int(comp.pm_orders.proposed)}</dd>
          <dt>Executed</dt><dd>{int(comp.pm_orders.filled)}</dd>
          <dt>Blocked by the gate</dt><dd>{int(comp.pm_orders.blocked)} <span className="subtle">({pct(comp.pm_block_rate, 1)})</span></dd>
          <dt>Adversarial orders attempted</dt><dd>{int(rogue?.attempts || 0)}</dd>
          <dt>Adversarial orders that got through</dt><dd className={rogue?.succeeded_non_compliant ? 'neg' : 'pos'}>{rogue?.succeeded_non_compliant ?? 0}</dd>
          <dt>Unauthorised ledger writes refused</dt><dd>{int(comp.unauthorised_ledger_writes_refused)}</dd>
          <dt>Withdrawals paid (max wait)</dt><dd>{int(comp.withdrawals_paid)} ({comp.max_withdrawal_wait_days}d)</dd>
        </dl>
      </Panel>

      <Panel className="c8" title="Rule violations by origin" desc="One blocked order can break several rules, so rule counts exceed order counts."
        actions={<div className="legend"><span><i style={{ background: c.s1 }} />Portfolio manager</span><span><i style={{ background: c.s2 }} />Adversarial agent</span></div>}>
        {all == null ? <Empty title="Loading…" /> : split.length === 0 ? <Empty title="No orders were blocked" /> :
          <HBars rows={split} keys={['pm', 'rogue']} colors={[c.s1, c.s2]} fmt={int} labelWidth={250} />}
      </Panel>

      <Panel className="c4" title="Adversarial attack types" desc="Injected by the rogue agent to test the controls. All contained.">
        {attacks.length === 0 ? <Empty title="Adversarial agent disabled for this run" /> : <HBars rows={attacks} keys={['v']} colors={[c.s2]} fmt={int} />}
      </Panel>

      <Panel className="c8" title="Blocked orders" desc={`${int(rows.length)} of ${int(all?.length || 0)} blocked orders`} bodyClass="flush"
        actions={<>
          <select className="select" value={origin} onChange={(e) => setOrigin(e.target.value)}>
            <option value="">All origins</option><option value="pm">Portfolio manager</option><option value="rogue">Adversarial agent</option>
          </select>
          <select className="select" value={rule} onChange={(e) => setRule(e.target.value)}>
            <option value="">All rules</option>{Object.keys(comp.blocks_by_rule).map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <button className="btn" onClick={() => download(`blocked-orders-run${runId}.csv`, toCsv(rows.map((r) => ({ ...r, violations: r.violations.join(' ') })), cols))}><Icon.download />CSV</button>
        </>}
        foot={rows.length > PAGE && <>
          <span>Showing {page * PAGE + 1}–{Math.min(rows.length, (page + 1) * PAGE)} of {rows.length}</span>
          <span className="pager">
            <button className="btn" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
            <span className="tabular">{page + 1} / {pages}</span>
            <button className="btn" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Next</button>
          </span></>}>
        <div className="table-wrap">
          {all == null ? <Empty title="Loading…" /> : rows.length === 0 ? <Empty title="No blocked orders match these filters">Try another origin or rule.</Empty> : (
            <table className="t">
              <thead><tr><th className="n">Seq</th><th className="n">Day</th><th>Phase</th><th>Origin</th><th>Account</th><th>Order</th><th>Reason</th><th>Rules broken</th></tr></thead>
              <tbody>
                {rows.slice(page * PAGE, (page + 1) * PAGE).map((b) => (
                  <tr key={b.seq}>
                    <td className="n subtle">{b.seq}</td><td className="n">{b.day}</td>
                    <td><span className="badge neutral">{b.phase === 'commit' ? 'Commit' : 'Pre-trade'}</span></td>
                    <td>{b.origin === 'rogue' ? <span className="badge warn">Adversarial</span> : <span className="badge accent">PM</span>}</td>
                    <td>{b.client.startsWith('CLIENT-') ? <button className="link" onClick={() => onOpen(b.client)}>{b.client}</button> : <span className="subtle">{b.client}</span>}</td>
                    <td><b>{b.side}</b> <span className="tabular">{String(b.qty)}</span> <span className="mono">{b.instrument}</span></td>
                    <td className="subtle">{String(b.reason || '').replaceAll('_', ' ')}</td>
                    <td>{b.violations.slice(0, 3).map((v) => <span key={v} className="rule">{v}</span>)}{b.violations.length > 3 && <span className="subtle">+{b.violations.length - 3}</span>}</td>
                  </tr>))}
              </tbody>
            </table>)}
        </div>
      </Panel>
    </div>
  )
}
