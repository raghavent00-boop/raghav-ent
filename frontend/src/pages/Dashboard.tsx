import { useEffect, useRef, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { ArrowDown, ArrowUp, BarChart3, ChevronRight, LineChart } from 'lucide-react'
import { WORKSPACES, type Ctx } from '../nav'
import type { DashboardData, DashSplit } from '../types'
import { dmy, monthName, rupees, useApi } from '../ui'

const pct = (n: number | null | undefined) => (n == null ? '—' : `${n}%`)
const REPORTS: [string, string][] = [['sale', 'Sale invoices'], ['all', 'All transactions'], ['daybook', 'Day book'],
  ['monthly', 'Monthly summary'], ['item-margin', 'Margin by item'], ['cc', 'CC report'], ['pnl', 'Profit and loss'],
  ['party-statement', 'Party statement']]

/** Sales are DC final values (GST extra); purchases are delivered qty × purchase rate, as on the monthly sheets. */
export default function Dashboard() {
  const { workspace, company } = useOutletContext<Ctx>()
  const overall = workspace.id === 'overall'
  const [month, setMonth] = useState('')
  const dash = useApi<DashboardData>(`${overall ? '' : `/ws/${workspace.id}`}/dashboard${month ? `?month=${month}` : ''}`)
  const d = dash.data
  const of = (cat: string) => d?.split.filter((s) => s.category === cat).reduce((a, s) => a + s.sales, 0) ?? 0
  const m = d ? monthName(d.month) : ''

  return (
    <div className="dash">
      <div className="dash-title">
        <h1>{overall ? 'Overall dashboard' : `${workspace.label} dashboard`}</h1>
        <span className="muted">
          {overall ? 'Canteen, Gat 1 and Gat 2 together' : workspace.note} · {company?.name ?? ''}
        </span>
        <span className="spacer" />
        {d && (
          <select aria-label="Month" value={d.month} onChange={(e) => setMonth(e.target.value)}>
            {[...new Set([d.month, ...d.months])].sort().reverse().map((x) => <option key={x} value={x}>{monthName(x)}</option>)}
          </select>
        )}
      </div>
      {dash.error && <p className="error" role="alert">{dash.error}</p>}

      <div className="grid-2">
        <div className="card">
          <div className="card-row">
            <div>
              <div className="card-label">Total receivable</div>
              <div className="card-value">{rupees(d?.receivable ?? 0)}</div>
            </div>
            <span className="badge green"><ArrowDown size={18} /></span>
          </div>
          <div className="muted">Sale invoices not yet paid · DCs not invoiced yet: {rupees(d?.not_invoiced ?? 0)}</div>
        </div>
        <div className="card">
          <div className="card-row">
            <div>
              <div className="card-label">Total payable</div>
              <div className="card-value">{rupees(d?.payable ?? 0)}</div>
            </div>
            <span className="badge red"><ArrowUp size={18} /></span>
          </div>
          <div className="muted">To vendors, all workspaces: bills less payments and returns</div>
        </div>
      </div>

      <div className="card">
        <div className="card-row">
          <div>
            <div className="card-label">Sales in {m} (DC final value, GST extra)</div>
            <div className="card-value">{rupees(d?.sales ?? 0)}</div>
            {workspace.id === 'canteen' && <div className="muted">Dry {rupees(of('dry'))} · Wet {rupees(of('wet'))}</div>}
          </div>
        </div>
        {d && (d.by_day.length ? <SalesChart month={d.month} days={d.by_day} /> : (
          <div className="chart-empty">
            <LineChart size={36} />
            <p>No delivery challans in {m}.</p>
          </div>
        ))}
        {!!d?.split.length && <SplitBars split={d.split} />}
      </div>

      <div className="grid-4">
        <Tile label={`Purchases in ${m}`} value={rupees(d?.bought ?? 0)}
          sub={`Delivered qty × purchase rate · bills entered ${rupees(d?.bills ?? 0)}`} />
        <Tile label="Margin" value={pct(d?.margin)} sub="On sales whose DC line has a purchase rate" />
        <Tile label="CC pending" value={rupees(d?.cc_pending ?? 0)} sub={`All months, after settlements · ${m}: ${rupees(d?.cc ?? 0)}`} />
        <Tile label={`Delivery challans in ${m}`} value={String(d?.dc_count ?? 0)} />
      </div>

      {d && (
        <div className="card">
          <div className="card-row">
            <div className="card-label">Sales and purchases, last 6 months</div>
            <span className="legend"><i className="key" />Sales<i className="key alt" />Purchases</span>
          </div>
          {d.trend.some((t) => t.sales || t.bought) ? <TrendChart trend={d.trend} month={d.month} /> : (
            <div className="chart-empty">
              <BarChart3 size={36} />
              <p>No delivery challans in the 6 months to {m}.</p>
            </div>
          )}
        </div>
      )}

      {overall ? (
        <div className="card scroll-x">
          <div className="card-label">By workspace, {m}</div>
          <table className="table">
            <thead>
              <tr><th>Workspace</th><th className="right">Sales</th><th className="right">Purchases</th>
                <th className="right">Margin</th><th className="right">CC pending</th><th className="right">Receivable</th></tr>
            </thead>
            <tbody>
              {WORKSPACES.filter((w) => w.id !== 'overall').map((w) => {
                const p = d?.workspaces?.[w.id]
                return (
                  <tr key={w.id}>
                    <td><Link to={`/${w.id}`}>{w.label}</Link> <span className="muted">{w.note}</span></td>
                    <td className="right">{rupees(p?.sales ?? 0)}</td><td className="right">{rupees(p?.bought ?? 0)}</td>
                    <td className="right">{pct(p?.margin)}</td><td className="right">{rupees(p?.cc_pending ?? 0)}</td>
                    <td className="right">{rupees(p?.receivable ?? 0)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="card">
          <div className="card-label">Most used reports</div>
          <div className="grid-4">
            {REPORTS.map(([key, label]) => (
              <Link key={key} to={`/${workspace.id}/reports?r=${key}`} className="report-link">
                {label} <ChevronRight size={16} />
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="card tile">
      <div className="card-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  )
}

/** ₹ in lakh / crore for axis ticks: 0, 5L, 1Cr */
const compact = (v: number) =>
  v >= 1e7 ? `${+(v / 1e7).toFixed(2)}Cr` : v >= 1e5 ? `${+(v / 1e5).toFixed(2)}L` : v >= 1e3 ? `${+(v / 1e3).toFixed(1)}K` : String(v)

function niceStep(max: number, ticks: number) {
  const raw = max / ticks
  const mag = 10 ** Math.floor(Math.log10(raw))
  return ([1, 2, 2.5, 5, 10].find((s) => s * mag >= raw) ?? 10) * mag
}

/** The chart box and its width, kept up to date as the window resizes. */
function useWidth() {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(800)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [box, width] as const
}

/** A column from the baseline up to yy, 4px rounded at the top only. */
function column(x: number, bw: number, yy: number, base: number) {
  const r = Math.min(4, base - yy, bw / 2)
  return `M${x},${base}V${yy + r}Q${x},${yy} ${x + r},${yy}H${x + bw - r}Q${x + bw},${yy} ${x + bw},${yy + r}V${base}Z`
}

/** One column per day of the month; hover or focus a day for its value. */
function SalesChart({ month, days }: { month: string; days: { date: string; sales: number }[] }) {
  const [box, width] = useWidth()
  const [hover, setHover] = useState<number | null>(null)

  const [y, mo] = month.split('-').map(Number)
  const n = new Date(y, mo, 0).getDate()
  const byDay = new Map(days.map((d) => [Number(d.date.slice(8)), d.sales]))
  const values = Array.from({ length: n }, (_, i) => byDay.get(i + 1) ?? 0)
  const max = Math.max(...values)
  const step = niceStep(max || 1, 4)
  const top = Math.ceil(max / step) * step || step
  const H = 230, L = 52, R = 8, T = 24, B = 24
  const pw = Math.max(width - L - R, 100), ph = H - T - B
  const slot = pw / n, bw = Math.max(Math.min(24, slot - 2), 2)
  const yOf = (v: number) => T + ph - (v / top) * ph
  const peak = values.indexOf(max)
  const date = (i: number) => `${month}-${String(i + 1).padStart(2, '0')}`

  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, k) => k * step)
  const tipX = hover == null ? 0 : Math.min(Math.max(L + (hover + 0.5) * slot, 70), width - 70)

  return (
    <div className="chart" ref={box}>
      <svg width={width} height={H} role="img" aria-label={`Sales by day, ${monthName(month)}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={L + pw} y1={yOf(t)} y2={yOf(t)} className="grid" />
            <text x={L - 8} y={yOf(t) + 4} textAnchor="end" className="tick">{t ? `₹${compact(t)}` : '0'}</text>
          </g>
        ))}
        {values.map((v, i) => (
          <g key={i}>
            {v > 0 && <path d={column(L + i * slot + (slot - bw) / 2, bw, yOf(v), T + ph)} className={`bar${hover === i ? ' on' : ''}`} />}
            {(i === 0 || (i + 1) % 5 === 0) && (
              <text x={L + (i + 0.5) * slot} y={H - 6} textAnchor="middle" className="tick">{i + 1}</text>
            )}
            <rect x={L + i * slot} y={T} width={slot} height={ph} fill="transparent" tabIndex={v ? 0 : -1}
              aria-label={`${dmy(date(i))}: ${rupees(v)}`} onPointerEnter={() => setHover(i)}
              onPointerLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
          </g>
        ))}
        {max > 0 && (
          <text x={Math.min(Math.max(L + (peak + 0.5) * slot, L + 30), L + pw - 30)} y={yOf(max) - 7}
            textAnchor="middle" className="peak">{`₹${compact(max)}`}</text>
        )}
      </svg>
      {hover != null && (
        <div className="chart-tip" style={{ left: tipX, top: Math.max(yOf(values[hover]) - 54, 0) }}>
          <strong>{rupees(values[hover])}</strong>
          <span>{dmy(date(hover))}</span>
        </div>
      )}
      <details className="chart-table">
        <summary>Days as a table</summary>
        <table className="table compact">
          <thead><tr><th>Date</th><th className="right">Sales</th></tr></thead>
          <tbody>{days.map((d) => <tr key={d.date}><td>{dmy(d.date)}</td><td className="right">{rupees(d.sales)}</td></tr>)}</tbody>
        </table>
      </details>
    </div>
  )
}

/** Sales and purchases side by side for each month; hover or focus a month for both figures. */
function TrendChart({ trend, month }: { trend: DashboardData['trend']; month: string }) {
  const [box, width] = useWidth()
  const [hover, setHover] = useState<number | null>(null)
  const max = Math.max(...trend.flatMap((t) => [t.sales, t.bought]))
  const step = niceStep(max || 1, 4)
  const top = Math.ceil(max / step) * step || step
  const H = 230, L = 52, R = 8, T = 16, B = 24
  const pw = Math.max(width - L - R, 100), ph = H - T - B, base = T + ph
  const slot = pw / trend.length, bw = Math.max(Math.min(24, (slot - 14) / 2), 2)
  const yOf = (v: number) => base - (v / top) * ph
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, k) => k * step)
  const label = (ym: string) => slot < 70 ? new Date(`${ym}-01T00:00`).toLocaleDateString('en-IN', { month: 'short' }) : monthName(ym)
  const h = hover == null ? null : trend[hover]
  const tipX = hover == null ? 0 : Math.min(Math.max(L + (hover + 0.5) * slot, 80), width - 80)

  return (
    <div className="chart" ref={box}>
      <svg width={width} height={H} role="img" aria-label="Sales and purchases by month, last 6 months">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={L + pw} y1={yOf(t)} y2={yOf(t)} className="grid" />
            <text x={L - 8} y={yOf(t) + 4} textAnchor="end" className="tick">{t ? `₹${compact(t)}` : '0'}</text>
          </g>
        ))}
        {trend.map((t, i) => {
          const mid = L + (i + 0.5) * slot, on = hover === i ? ' on' : ''
          return (
            <g key={t.month}>
              {t.sales > 0 && <path d={column(mid - bw - 1, bw, yOf(t.sales), base)} className={`bar${on}`} />}
              {t.bought > 0 && <path d={column(mid + 1, bw, yOf(t.bought), base)} className={`bar alt${on}`} />}
              <text x={mid} y={H - 6} textAnchor="middle" className={`tick${t.month === month ? ' sel' : ''}`}>{label(t.month)}</text>
              <rect x={L + i * slot} y={T} width={slot} height={ph} fill="transparent" tabIndex={0}
                aria-label={`${monthName(t.month)}: sales ${rupees(t.sales)}, purchases ${rupees(t.bought)}`}
                onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}
                onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
            </g>
          )
        })}
      </svg>
      {h && (
        <div className="chart-tip" style={{ left: tipX, top: Math.max(yOf(Math.max(h.sales, h.bought)) - 82, 0) }}>
          <span>{monthName(h.month)}</span>
          <div className="tip-row"><i className="key line" /><strong>{rupees(h.sales)}</strong><span>Sales</span></div>
          <div className="tip-row"><i className="key line alt" /><strong>{rupees(h.bought)}</strong><span>Purchases</span></div>
        </div>
      )}
      <details className="chart-table">
        <summary>Months as a table</summary>
        <table className="table compact">
          <thead><tr><th>Month</th><th className="right">Sales</th><th className="right">Purchases</th></tr></thead>
          <tbody>
            {trend.map((t) => (
              <tr key={t.month}>
                <td>{monthName(t.month)}</td><td className="right">{rupees(t.sales)}</td><td className="right">{rupees(t.bought)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  )
}

/** The month's sales by jail and type: the split table with a bar beside each row's figure. */
function SplitBars({ split }: { split: DashSplit[] }) {
  const [hover, setHover] = useState<number | null>(null)
  // stable sort: in Overall a jail's types (dry, wet, ration, vegetable) end up together
  const rows = [...split].sort((a, b) => (a.jail ?? '').localeCompare(b.jail ?? ''))
  const max = Math.max(...rows.map((s) => s.sales)) || 1
  const total = rows.reduce((a, s) => a + s.sales, 0)
  return (
    <table className="table compact split-table">
      <thead>
        <tr><th>Jail</th><th>Type</th><th className="split-cell" /><th className="right">Sales</th><th className="right">Margin</th></tr>
      </thead>
      <tbody>
        {rows.map((s, i) => (
          <tr key={`${s.jail}${s.category}`} tabIndex={0} onPointerEnter={() => setHover(i)}
            onPointerLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}>
            <td>{s.jail}</td><td className="cap">{s.category}</td>
            <td className="split-cell">
              <span className={`split-bar${hover === i ? ' on' : ''}`} style={{ width: `${(s.sales / max) * 100}%` }} />
              {hover === i && (
                <div className="chart-tip" style={{ left: `${(s.sales / max) * 50}%` }}>
                  <strong>{rupees(s.sales)}</strong>
                  <span>{pct(total ? Math.round((s.sales / total) * 1000) / 10 : null)} of the month's sales</span>
                </div>
              )}
            </td>
            <td className="right">{rupees(s.sales)}</td><td className="right">{pct(s.margin)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
