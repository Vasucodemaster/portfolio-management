import { useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../api.js'
import { compact, dayAxis, int, money, monthLabel, num, pct, signedPct } from '../fmt.js'
import { axisProps, gridProps, useTheme } from '../theme.js'
import { ChartTooltip, Empty, HBars, Icon, Panel, RiskMeter, Skeleton } from '../ui.jsx'

const KIND_BADGE = { FILL: 'good', BLOCK: 'bad', FLOW_REFUSED: 'bad', PROFILE: 'warn', FLOW: 'neutral', OPEN: 'accent', UNFILLED: 'neutral' }
const KIND_LABEL = { FILL: 'Executed', BLOCK: 'Blocked', FLOW_REFUSED: 'Flow refused', PROFILE: 'Profile change', FLOW: 'Cash flow', OPEN: 'Account opened', UNFILLED: 'Unfilled' }

export default function AccountDetail({ id, runId, onBack }) {
  const { c } = useTheme()
  const [a, setA] = useState(null)
  const [err, setErr] = useState(null)
  const [metric, setMetric] = useState('value')
  const [kind, setKind] = useState('')
  useEffect(() => { setA(null); setErr(null); api.account(id).then(setA).catch((e) => setErr(e.message)) }, [id, runId])

  const series = useMemo(() => {
    if (!a) return []
    let peak = 1
    return a.series.nav.map((v, d) => {
      const g = a.series.growth[d]; peak = Math.max(peak, g)
      return { day: d, nav: v, growth: g, dd: g / peak - 1, flow: a.series.flows[d] }
    })
  }, [a])

  if (err) return <div className="banner">{err}</div>
  if (!a) return <div className="panel"><div className="panel-body" style={{ paddingTop: 16 }}><Skeleton w="20%" h={22} /><Skeleton h={300} style={{ marginTop: 16 }} /></div></div>

  const p = a.profile
  const byClass = {}
  a.holdings.forEach((h) => { byClass[h.asset_class] = (byClass[h.asset_class] || 0) + h.value })
  const alloc = [...Object.entries(byClass), ['CASH', a.cash_implied]].map(([k, v]) => ({ label: k[0] + k.slice(1).toLowerCase(), w: v / a.final_value }))
    .sort((x, y) => y.w - x.w)
  const events = a.events.filter((e) => !kind || e.kind === kind)
  const kinds = [...new Set(a.events.map((e) => e.kind))]

  return (
    <div className="grid">
      <section className="panel c12">
        <div className="panel-head" style={{ paddingBottom: 14 }}>
          <div className="acct-head">
            <button className="btn" onClick={onBack}><Icon.back />All accounts</button>
            <span className="acct-id">{a.id}</span>
            <RiskMeter score={a.risk_score} />
            <span className="badge neutral">{a.sophisticated ? 'Sophisticated investor' : 'Retail investor'}</span>
            <span className="badge neutral">Horizon {p.horizon_years} yrs</span>
            {a.breaches === 0 ? <span className="badge good"><Icon.check />0 compliance breaches</span> : <span className="badge bad">Review</span>}
          </div>
        </div>
        <div className="facts">
          <div><label>Market value</label><b>{money(a.final_value)}</b></div>
          <div><label>Initial value</label><b>{money(a.initial_value)}</b></div>
          <div><label>Net client flows</label><b>{money(a.net_flows)}</b></div>
          <div><label>Investment P&amp;L</label><b className={a.pnl >= 0 ? 'pos' : 'neg'}>{money(a.pnl)}</b></div>
          <div><label>CAGR</label><b className={a.cagr >= 0 ? 'pos' : 'neg'}>{signedPct(a.cagr)}</b></div>
          <div><label>Volatility / target</label><b>{pct(a.vol, 1)} / {pct(a.target_vol, 1)}</b></div>
          <div><label>Sharpe</label><b>{num(a.sharpe)}</b></div>
          <div><label>Max drawdown</label><b className="neg">{pct(a.max_drawdown, 1)}</b></div>
        </div>
      </section>

      <Panel className="c8" title={metric === 'value' ? 'Market value' : 'Growth of ₹1 (time-weighted)'}
        desc={metric === 'value' ? 'Steps are client deposits and withdrawals.' : 'Strips out client flows: pure investment performance.'}
        actions={<div className="seg"><button className={metric === 'value' ? 'on' : ''} onClick={() => setMetric('value')}>Value</button><button className={metric === 'growth' ? 'on' : ''} onClick={() => setMetric('growth')}>Performance</button></div>}>
        <ResponsiveContainer width="100%" height={250}>
          <LineChart data={series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid {...gridProps(c)} />
            <XAxis {...dayAxis(series.length)} {...axisProps(c)} />
            <YAxis {...axisProps(c)} axisLine={false} domain={['auto', 'auto']} width={metric === 'value' ? 78 : 48}
              tickFormatter={metric === 'value' ? compact : (v) => v.toFixed(2)} />
            {metric === 'growth' && <ReferenceLine y={1} stroke={c.axis} strokeDasharray="3 3" />}
            <Tooltip cursor={{ stroke: c.axis }} content={<ChartTooltip title={(d) => `Day ${d} · ${monthLabel(d)}`}
              rows={(r) => [{ name: 'Market value', value: money(r.nav), color: c.s1 }, { name: 'Growth of ₹1', value: r.growth.toFixed(4), color: c.s1 },
                ...(r.flow ? [{ name: 'Client flow', value: money(r.flow), color: c.axis }] : [])]} />} />
            <Line isAnimationActive={false} type={metric === 'value' ? 'stepAfter' : 'linear'} dataKey={metric === 'value' ? 'nav' : 'growth'} stroke={c.s1} strokeWidth={2} dot={false} />
          </LineChart>
        </ResponsiveContainer>
        <div className="panel-desc" style={{ margin: '10px 0 4px' }}>Drawdown from peak</div>
        <ResponsiveContainer width="100%" height={90}>
          <AreaChart data={series} margin={{ top: 0, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid {...gridProps(c)} />
            <XAxis {...dayAxis(series.length)} {...axisProps(c)} hide />
            <YAxis {...axisProps(c)} axisLine={false} width={metric === 'value' ? 78 : 48} tickFormatter={(v) => pct(v, 0)} domain={['dataMin', 0]} />
            <Tooltip cursor={{ stroke: c.axis }} content={<ChartTooltip title={(d) => `Day ${d}`} rows={(r) => [{ name: 'Drawdown', value: pct(r.dd), color: c.s8 }]} />} />
            <Area isAnimationActive={false} dataKey="dd" stroke={c.s8} strokeWidth={1.5} fill={c.s8} fillOpacity={0.15} />
          </AreaChart>
        </ResponsiveContainer>
      </Panel>

      <Panel className="c4" title="Investment mandate" desc={`Profile v${p.version}${a.profile_history.length ? ` · changed ${a.profile_history.map((h) => `day ${h.day} (${h.cause.replaceAll('_', ' ').toLowerCase()})`).join(', ')}` : ''}`}>
        <dl className="kv">
          <dt>Target volatility</dt><dd>{pct(p.target_vol, 1)}</dd>
          <dt>Max instrument risk rating</dt><dd>{p.max_risk_rating} of 5</dd>
          <dt>Max single position</dt><dd>{pct(p.max_position, 0)}</dd>
          <dt>Max sector weight</dt><dd>{pct(p.max_sector, 0)}</dd>
          <dt>Max growth assets</dt><dd>{pct(p.max_growth, 0)}</dd>
          <dt>Minimum cash</dt><dd>{pct(p.min_cash, 1)}</dd>
          <dt>Minimum ESG score</dt><dd>{p.min_esg}</dd>
          <dt>Excluded sectors</dt><dd>{p.excluded_sectors.join(', ') || 'None'}</dd>
          <dt>Insider-restricted</dt><dd className="mono">{p.restricted_tickers.join(', ') || 'None'}</dd>
          <dt>KYC valid until</dt><dd>Day {p.kyc_expiry_day}</dd>
        </dl>
      </Panel>

      <Panel className="c4" title="Asset allocation" desc="Weights at the final close, cash included.">
        <HBars rows={alloc.map((x) => ({ label: x.label, w: x.w }))} keys={['w']} colors={[c.s1]} fmt={(v) => pct(v, 1)} />
      </Panel>

      <Panel className="c8" title="Holdings" desc="Reconstructed by replaying the audit log; marked at the final close." bodyClass="flush">
        <div className="table-wrap mid">
          {a.holdings.length === 0 ? <Empty title="All cash">No open positions at the end of the horizon.</Empty> : (
            <table className="t">
              <thead><tr><th>Instrument</th><th>Asset class</th><th>Sector</th><th className="n">Risk</th><th className="n">Quantity</th><th className="n">Price</th><th className="n">Market value</th><th className="n">Weight</th></tr></thead>
              <tbody>
                {a.holdings.map((h) => (
                  <tr key={h.ticker}><td className="id mono">{h.ticker}</td><td>{h.asset_class[0] + h.asset_class.slice(1).toLowerCase()}</td><td>{h.sector}</td>
                    <td className="n">{h.risk_rating}</td><td className="n">{int(h.qty)}</td><td className="n">{num(h.price)}</td><td className="n">{money(h.value)}</td><td className="n">{pct(h.weight)}</td></tr>))}
                <tr><td className="id">Cash</td><td colSpan={5} /><td className="n">{money(a.cash_implied)}</td><td className="n">{pct(a.cash_implied / a.final_value)}</td></tr>
              </tbody>
            </table>)}
        </div>
      </Panel>

      <Panel className="c12" title="Activity and compliance log" desc={`Latest ${a.events.length} audit entries for this account, newest first.`} bodyClass="flush"
        actions={<select className="select" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">All events</option>{kinds.map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}</select>}>
        <div className="table-wrap mid">
          {events.length === 0 ? <Empty title="No events of this type" /> : (
            <table className="t">
              <thead><tr><th className="n">Seq</th><th className="n">Day</th><th>Event</th><th>Origin</th><th>Detail</th><th className="n">Price / amount</th><th>Rules</th></tr></thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.seq} className={e.kind === 'BLOCK' || e.kind === 'FLOW_REFUSED' ? 'flag' : ''}>
                    <td className="n subtle">{e.seq}</td><td className="n">{e.day}</td>
                    <td><span className={`badge ${KIND_BADGE[e.kind] || 'neutral'}`}>{KIND_LABEL[e.kind] || e.kind}</span></td>
                    <td>{e.origin === 'rogue' ? <span className="badge warn">Adversarial</span> : e.origin === 'pm' ? 'Portfolio manager' : ''}</td>
                    <td>{e.instrument ? <><b>{e.side}</b> {int(e.qty)} <span className="mono">{e.instrument}</span></> : e.flow ? e.flow.replaceAll('_', ' ').toLowerCase() : e.cause ? e.cause.replaceAll('_', ' ').toLowerCase() : ''}</td>
                    <td className="n">{e.price ? num(e.price) : e.amount != null ? money(e.amount) : ''}</td>
                    <td>{e.violations?.map((v) => <span key={v} className="rule">{v}</span>)}</td>
                  </tr>))}
              </tbody>
            </table>)}
        </div>
      </Panel>
    </div>
  )
}
