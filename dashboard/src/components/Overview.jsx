import { Area, AreaChart, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { compact, dayAxis, int, monthLabel, num, pct, RISK_LABEL, signedPct } from '../fmt.js'
import { axisProps, gridProps, useTheme } from '../theme.js'
import { ChartTooltip, HBars, Panel, RiskMeter, Spark } from '../ui.jsx'

const REGIMES = ['calm', 'normal', 'stress', 'crisis']

function Movers({ title, rows, onOpen }) {
  return (
    <Panel title={title} className="c6" bodyClass="flush">
      <div className="table-wrap">
        <table className="t clickable">
          <thead><tr><th>Account</th><th>Risk</th><th className="n">Market value</th><th className="n">CAGR</th><th className="n">Sharpe</th><th>Trend</th></tr></thead>
          <tbody>{rows.map((a) => (
            <tr key={a.id} onClick={() => onOpen(a.id)}>
              <td className="id">{a.id}</td><td><RiskMeter score={a.risk_score} label={false} /></td>
              <td className="n">{compact(a.final_value)}</td>
              <td className={`n ${a.cagr >= 0 ? 'pos' : 'neg'}`}>{signedPct(a.cagr)}</td>
              <td className="n">{num(a.sharpe)}</td><td><Spark data={a.spark} /></td>
            </tr>))}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

export default function Overview({ summary, accounts, onOpen }) {
  const { c } = useTheme()
  const s = summary.series, p = summary.performance
  const data = s.total_nav.map((v, d) => ({ day: d, nav: v, flows: s.total_flows_cum[d], median: s.median_growth[d], band: [s.p10_growth[d], s.p90_growth[d]] }))
  const navMin = Math.min(...s.total_nav), navMax = Math.max(...s.total_nav), pad = (navMax - navMin) * 0.15 || navMax * 0.02
  const byRisk = Object.entries(p.by_risk_score).map(([k, v]) => ({ risk: Number(k), ...v }))
  const totalDays = Object.values(summary.market.regime_days || {}).reduce((a, b) => a + b, 0) || 1
  const regimes = REGIMES.map((k) => ({ label: k[0].toUpperCase() + k.slice(1), days: summary.market.regime_days?.[k] || 0 }))
  const sorted = [...accounts].sort((a, b) => b.cagr - a.cagr)

  return (
    <div className="grid">
      <Panel className="c7" title="Assets under management" desc="Aggregate NAV of all mandates at validated end-of-day prices. Hover for cumulative net client flows.">
        <ResponsiveContainer width="100%" height={270}>
          <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <defs><linearGradient id="aum" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={c.s1} stopOpacity={0.22} /><stop offset="100%" stopColor={c.s1} stopOpacity={0.01} /></linearGradient></defs>
            <CartesianGrid {...gridProps(c)} />
            <XAxis {...dayAxis(data.length)} {...axisProps(c)} />
            <YAxis {...axisProps(c)} axisLine={false} tickFormatter={compact} width={78} domain={[navMin - pad, navMax + pad]} />
            <Tooltip cursor={{ stroke: c.axis, strokeWidth: 1 }} content={<ChartTooltip title={(d) => `Day ${d} · ${monthLabel(d)}`}
              rows={(r) => [{ name: 'Total NAV', value: compact(r.nav), color: c.s1 }, { name: 'Cum. net client flows', value: compact(r.flows), color: c.axis }]} />} />
            <Area isAnimationActive={false} dataKey="nav" name="Total NAV" stroke={c.s1} strokeWidth={2} fill="url(#aum)" />
          </AreaChart>
        </ResponsiveContainer>
      </Panel>

      <Panel className="c5" title="Performance by risk profile" desc="Realised volatility tracks each mandate's target." bodyClass="flush">
        <div className="table-wrap"><table className="t">
          <thead><tr><th>Profile</th><th className="n">#</th><th className="n">Target σ</th><th className="n">Realised σ</th><th className="n">Sharpe</th><th className="n">Max DD</th></tr></thead>
          <tbody>{byRisk.map((r) => (
            <tr key={r.risk}><td><RiskMeter score={r.risk} /></td><td className="n">{r.n}</td><td className="n">{pct(r.target_vol, 1)}</td>
              <td className="n">{pct(r.realised_vol, 1)}</td><td className="n">{num(r.sharpe)}</td><td className="n neg">{pct(r.max_dd, 1)}</td></tr>))}
          </tbody>
        </table></div>
      </Panel>

      <Panel className="c7" title="Growth of ₹1 across mandates" desc="Flow-adjusted, time-weighted. Median account with the 10th–90th percentile range."
        actions={<div className="legend"><span><i className="line" style={{ background: c.s1 }} />Median</span><span><i style={{ background: c.band }} />P10–P90 range</span></div>}>
        <ResponsiveContainer width="100%" height={250}>
          <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid {...gridProps(c)} />
            <XAxis {...dayAxis(data.length)} {...axisProps(c)} />
            <YAxis {...axisProps(c)} axisLine={false} domain={['auto', 'auto']} tickFormatter={(v) => v.toFixed(2)} width={48} />
            <Tooltip cursor={{ stroke: c.axis }} content={<ChartTooltip title={(d) => `Day ${d} · ${monthLabel(d)}`}
              rows={(r) => [{ name: 'Median', value: r.median.toFixed(3), color: c.s1 }, { name: 'P90', value: r.band[1].toFixed(3), color: c.band }, { name: 'P10', value: r.band[0].toFixed(3), color: c.band }]} />} />
            <Area isAnimationActive={false} dataKey="band" name="P10–P90" fill={c.band} stroke="none" />
            <Line isAnimationActive={false} dataKey="median" name="Median" stroke={c.s1} dot={false} strokeWidth={2} />
          </ComposedChart>
        </ResponsiveContainer>
      </Panel>

      <Panel className="c5" title="Market regimes" desc="Simulated trading days by volatility regime, and mandates by risk profile.">
        <HBars rows={regimes.map((r) => ({ label: `${r.label} · ${pct(r.days / totalDays, 0)}`, d: r.days }))} keys={['d']} colors={[c.s1]} fmt={(v) => `${int(v)}d`} />
        <div className="panel-desc" style={{ margin: '18px 0 8px' }}>Mandates by risk profile</div>
        <HBars rows={byRisk.map((r) => ({ label: `${r.risk} · ${RISK_LABEL[r.risk]}`, n: r.n }))} keys={['n']} colors={[c.s1]} fmt={int} />
      </Panel>

      <Movers title="Top performers" rows={sorted.slice(0, 5)} onOpen={onOpen} />
      <Movers title="Bottom performers" rows={sorted.slice(-5).reverse()} onOpen={onOpen} />
    </div>
  )
}
