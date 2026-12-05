import { compact, int, num, pct } from '../fmt.js'
import { Icon } from '../ui.jsx'

function Check({ ok, children }) {
  return <span className={`check ${ok ? 'ok' : 'no'}`}>{ok ? <Icon.check /> : <Icon.x />}{children}</span>
}

export default function StatusStrip({ summary }) {
  const c = summary.compliance, p = summary.performance, r = summary.rogue, L = summary.layout || {}
  const pass = c.breaches_independent_audit === 0 && c.chain_reverified && c.ledger_replay_parity
  const init = Number(L.total_initial_value), fin = Number(L.total_final_value)
  const blocked = (c.blocks_by_origin.pm || 0) + (c.blocks_by_origin.rogue || 0)
  return (
    <>
      <div className={`status ${pass ? 'pass' : 'fail'}`} role="status">
        <div className="status-icon">{pass ? <Icon.shield /> : <Icon.x />}</div>
        <div>
          <div className="status-title">{pass ? 'All compliance controls passed' : 'Compliance exception: review the audit trail'}</div>
          <div className="muted" style={{ fontSize: 12 }}>Independent post-trade audit of {int(c.fills_audited)} fills across {summary.config.clients} mandates</div>
        </div>
        <div className="status-checks">
          <Check ok={c.breaches_independent_audit === 0}>{c.breaches_independent_audit} breaches</Check>
          <Check ok={c.chain_reverified}>Hash chain {c.chain_reverified ? 'intact' : 'broken'}</Check>
          <Check ok={c.ledger_replay_parity}>Ledger reconciled</Check>
          {r && <Check ok={r.succeeded_non_compliant === 0}>{r.attempts} adversarial orders contained</Check>}
        </div>
      </div>
      <div className="kpis">
        <div className="kpi"><div className="kpi-label">Total AUM</div><div className="kpi-value num">{compact(fin)}</div>
          <div className="kpi-sub">from {compact(init)} at inception</div></div>
        <div className="kpi"><div className="kpi-label">Mean CAGR</div><div className={`kpi-value num ${p.mean_cagr >= 0 ? '' : ''}`}>{pct(p.mean_cagr)}</div>
          <div className="kpi-sub">time-weighted, net of costs</div></div>
        <div className="kpi"><div className="kpi-label">Median Sharpe</div><div className="kpi-value num">{num(p.median_sharpe)}</div>
          <div className="kpi-sub">vol {pct(p.median_vol)} · MDD {pct(p.median_max_drawdown)}</div></div>
        <div className="kpi"><div className="kpi-label">Compliance breaches</div><div className={`kpi-value num ${c.breaches_independent_audit === 0 ? 'good' : 'bad'}`}>{c.breaches_independent_audit}</div>
          <div className="kpi-sub">{int(c.audit_entries)} audit entries verified</div></div>
        <div className="kpi"><div className="kpi-label">Orders blocked</div><div className="kpi-value num">{int(blocked)}</div>
          <div className="kpi-sub">PM {c.blocks_by_origin.pm || 0} · adversarial {c.blocks_by_origin.rogue || 0}</div></div>
        <div className="kpi"><div className="kpi-label">Trading cost</div><div className="kpi-value num">{num(p.cost_bps_per_year, 1)} bp</div>
          <div className="kpi-sub">per year · turnover {num(p.annual_turnover)}×</div></div>
      </div>
    </>
  )
}
