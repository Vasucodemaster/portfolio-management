import { useMemo, useState } from 'react'
import { compact, download, int, num, pct, RISK_LABEL, signedPct, toCsv } from '../fmt.js'
import { Empty, Icon, Panel, RiskMeter, Spark } from '../ui.jsx'

const COLS = [
  ['id', 'Account', 'l'], ['risk_score', 'Risk', 'l'], ['final_value', 'Market value', 'n'],
  ['net_flows', 'Net flows', 'n'], ['pnl', 'Inv. P&L', 'n'], ['cagr', 'CAGR', 'n'], ['vol', 'Vol / target', 'n'],
  ['sharpe', 'Sharpe', 'n'], ['max_drawdown', 'Max DD', 'n'], ['fills', 'Fills', 'n'], ['blocked_pm', 'Blocks PM / adv.', 'n'],
  ['breaches', 'Status', 'l'],
]
const FMT = { initial_value: compact, final_value: compact, net_flows: compact, pnl: compact, cagr: signedPct, vol: (v) => pct(v, 1),
  target_vol: (v) => pct(v, 1), sharpe: num, max_drawdown: (v) => pct(v, 1), fills: int, blocked_pm: int, blocked_rogue: int }

export default function AccountsTable({ accounts, onOpen, runId }) {
  const [sort, setSort] = useState(['id', 1])
  const [risk, setRisk] = useState('')
  const [q, setQ] = useState('')
  const [soph, setSoph] = useState('')

  const rows = useMemo(() => {
    const [k, dir] = sort
    return accounts
      .filter((a) => !risk || a.risk_score === Number(risk))
      .filter((a) => !q || a.id.toLowerCase().includes(q.trim().toLowerCase()))
      .filter((a) => !soph || String(a.sophisticated) === soph)
      .sort((a, b) => (a[k] > b[k] ? 1 : a[k] < b[k] ? -1 : 0) * dir)
  }, [accounts, sort, risk, q, soph])

  const tot = rows.reduce((t, a) => ({ init: t.init + a.initial_value, fin: t.fin + a.final_value, flows: t.flows + a.net_flows, pnl: t.pnl + a.pnl, fills: t.fills + a.fills }), { init: 0, fin: 0, flows: 0, pnl: 0, fills: 0 })
  const click = (k) => setSort(([sk, d]) => [k, sk === k ? -d : k === 'id' ? 1 : -1])
  const exportCsv = () => download(`accounts-run${runId}.csv`, toCsv(rows, [['initial_value', 'Initial value'], ...COLS.filter(([k]) => k !== 'breaches' && k !== 'blocked_pm'), ['target_vol', 'Target vol'], ['blocked_pm', 'PM blocks'], ['blocked_rogue', 'Adversarial blocks']]))

  return (
    <Panel title="Client mandates" desc={`${rows.length} of ${accounts.length} accounts. Click a row for the full portfolio.`} bodyClass="flush"
      actions={<>
        <input className="input search" placeholder="Search account" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="select" value={risk} onChange={(e) => setRisk(e.target.value)}>
          <option value="">All risk profiles</option>
          {[1, 2, 3, 4, 5].map((r) => <option key={r} value={r}>{r} · {RISK_LABEL[r]}</option>)}
        </select>
        <select className="select" value={soph} onChange={(e) => setSoph(e.target.value)}>
          <option value="">All investor types</option><option value="true">Sophisticated</option><option value="false">Retail</option>
        </select>
        <button className="btn" onClick={exportCsv}><Icon.download />Export CSV</button>
      </>}
      foot={<><span>Values in INR. Inv. P&amp;L = market value − initial − net flows.</span><span style={{ marginLeft: 'auto' }}>Sorted by {COLS.find((x) => x[0] === sort[0])[1]} {sort[1] > 0 ? 'ascending' : 'descending'}</span></>}>
      <div className="table-wrap tall">
        {rows.length === 0 ? <Empty title="No accounts match these filters">Clear the search or choose another risk profile.</Empty> : (
          <table className="t clickable">
            <thead><tr>
              {COLS.map(([k, l, a]) => (
                <th key={k} onClick={() => click(k)} className={`sortable ${a === 'n' ? 'n' : ''} ${sort[0] === k ? 'sorted' : ''}`}>
                  {l}<span className="arrow">{sort[0] === k ? (sort[1] > 0 ? '↑' : '↓') : ''}</span>
                </th>))}
              <th>2-yr trend</th>
            </tr></thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id} onClick={() => onOpen(a.id)}>
                  {COLS.map(([k, , al]) => {
                    if (k === 'id') return <td key={k} className="id">{a.id}</td>
                    if (k === 'risk_score') return <td key={k}><RiskMeter score={a.risk_score} label={false} /> <span className="tabular subtle">{a.risk_score}</span></td>
                    if (k === 'breaches') return <td key={k}>{a.breaches === 0 ? <span className="badge good"><Icon.check />OK</span> : <span className="badge bad">Review</span>}</td>
                    if (k === 'blocked_pm') return <td key={k} className="n">{a.blocked_pm} <span className="subtle">/ {a.blocked_rogue}</span></td>
                    if (k === 'vol') return <td key={k} className="n">{pct(a.vol, 1)} <span className="subtle">/ {pct(a.target_vol, 0)}</span></td>
                    const cls = k === 'cagr' || k === 'pnl' ? (a[k] >= 0 ? 'pos' : 'neg') : ''
                    return <td key={k} className={`${al === 'n' ? 'n' : ''} ${cls}`}>{FMT[k] ? FMT[k](a[k]) : a[k]}</td>
                  })}
                  <td><Spark data={a.spark} /></td>
                </tr>))}
            </tbody>
            <tfoot>
              <tr>
                <td className="id" style={{ borderTop: '1px solid var(--border-strong)' }}>Total</td><td style={{ borderTop: '1px solid var(--border-strong)' }} />
                {[tot.fin, tot.flows, tot.pnl].map((v, i) => <td key={i} className={`n ${i === 2 ? (v >= 0 ? 'pos' : 'neg') : ''}`} style={{ borderTop: '1px solid var(--border-strong)', fontWeight: 600 }}>{compact(v)}</td>)}
                <td colSpan={4} style={{ borderTop: '1px solid var(--border-strong)' }} /><td className="n" style={{ borderTop: '1px solid var(--border-strong)', fontWeight: 600 }}>{int(tot.fills)}</td>
                <td colSpan={3} style={{ borderTop: '1px solid var(--border-strong)' }} />
              </tr>
            </tfoot>
          </table>)}
      </div>
    </Panel>
  )
}
