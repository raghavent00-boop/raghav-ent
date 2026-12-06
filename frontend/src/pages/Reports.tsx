import { useState } from 'react'
import { useOutletContext, useSearchParams } from 'react-router-dom'
import { FileSpreadsheet, Printer, Share2 } from 'lucide-react'
import { blob, download } from '../api'
import type { Ctx } from '../nav'
import type { Cell, Party, Project, ReportDef, ReportOut } from '../types'
import { Split, dmy, monthName, today, useApi } from '../ui'
import { WS_CATEGORIES } from './Challans'

const first = (ym: string) => `${ym}-01`
const last = (ym: string) => {
  const [y, m] = ym.split('-').map(Number)
  return new Date(y, m, 0).toLocaleDateString('en-CA')
}
const ISO = /^\d{4}-\d{2}-\d{2}$/

function show(c: Cell, head: string) {
  if (c == null) return ''
  if (typeof c === 'number') return head.includes('%') ? `${c}%` : c.toLocaleString('en-IN', { maximumFractionDigits: 3 })
  return ISO.test(c) ? dmy(c) : c
}

/** Every report: a date range, the filters it takes, Excel, print and share. */
export default function Reports() {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const [params, setParams] = useSearchParams()
  const defs = useApi<ReportDef[]>(`/ws/${ws}/reports`)
  const months = useApi<string[]>(`/ws/${ws}/challan-months`)
  const projects = useApi<Project[]>('/projects')
  const parties = useApi<Party[]>('/parties')
  const [period, setPeriod] = useState<[string, string] | null>(null)
  const [day, setDay] = useState(today())
  const [jail, setJail] = useState('')
  const [category, setCategory] = useState('')
  const [party, setParty] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState('')

  const key = params.get('r') ?? 'sale'
  const def = defs.data?.find((d) => d.key === key)
  const has = (f: string) => !!def?.filters.includes(f)
  const newest = months.data?.[0] ?? today().slice(0, 7)
  const oldest = months.data?.at(-1) ?? newest
  const [start, end] = has('day') ? [day, day] : period ?? (has('wide') ? [first(oldest), last(newest)] : [first(newest), last(newest)])
  const cats = WS_CATEGORIES[ws] ?? []
  const query = new URLSearchParams({
    start, end, ...(has('jail') && jail && { project_id: jail }), ...(has('category') && category && { category }),
    ...(has('party') && party && { party_id: party }),
  }).toString()
  const ready = def && months.data && (!has('party') || party)
  const report = useApi<ReportOut>(ready ? `/ws/${ws}/reports/${key}?${query}` : null)
  const r = report.data?.title === def?.title ? report.data : null
  const pickedMonth = months.data?.find((m) => start === first(m) && end === last(m)) ?? ''
  const fileName = def ? `${def.title} ${workspace.label} ${dmy(start)} to ${dmy(end)}.xlsx`.replaceAll('/', '-') : ''
  const excel = `/ws/${ws}/reports/${key}?${query}&excel=true`

  const run = async (job: () => Promise<unknown>) => {
    setError('')
    setNote('')
    await job().catch((e) => setError(e.message))
  }
  const share = () => run(async () => {
    const file = new File([await blob(excel)], fileName, { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
    if (navigator.canShare?.({ files: [file] })) {
      await navigator.share({ files: [file], title: def?.title }).catch((e) => { if (e.name !== 'AbortError') throw e })
    } else {
      await download(excel, fileName)
      setNote('This browser cannot share files, so the Excel was saved instead: attach it in WhatsApp or email.')
    }
  })

  const groups = [...new Set(defs.data?.map((d) => d.group))]
  const list = (
    <div className="list-rows">
      {groups.map((g) => (
        <div key={g}>
          <div className="list-head"><span>{g}</span></div>
          {defs.data?.filter((d) => d.group === g).map((d) => (
            <button key={d.key} className={`list-row${d.key === key ? ' on' : ''}`} onClick={() => setParams({ r: d.key })}>
              <span>{d.title}</span>
            </button>
          ))}
        </div>
      ))}
    </div>
  )
  const numeric = r?.heads.map((_, i) => r.rows.some((row) => typeof row[i] === 'number') || typeof r.total?.[i] === 'number')

  const detail = (
    <div className="card report">
      <div className="detail-head">
        <div>
          <h2>{def?.title ?? 'Reports'}</h2>
          <div className="muted">{workspace.label} · {start === end ? dmy(start) : `${dmy(start)} to ${dmy(end)}`}</div>
        </div>
        <div className="actions">
          <button className="btn" disabled={!r} onClick={() => run(() => download(excel, fileName))}><FileSpreadsheet size={15} /> Excel</button>
          <button className="btn" disabled={!r} onClick={() => window.print()}><Printer size={15} /> Print</button>
          <button className="btn" disabled={!r} onClick={share}><Share2 size={15} /> Share</button>
        </div>
      </div>
      <div className="form-row filters">
        {has('day') ? (
          <label className="inline">Date <input type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} /></label>
        ) : (
          <>
            <select aria-label="Month" value={pickedMonth} onChange={(e) => e.target.value && setPeriod([first(e.target.value), last(e.target.value)])}>
              <option value="">Custom dates</option>
              {months.data?.map((m) => <option key={m} value={m}>{monthName(m)}</option>)}
            </select>
            <label className="inline">From <input type="date" value={start} onChange={(e) => e.target.value && setPeriod([e.target.value, end])} /></label>
            <label className="inline">To <input type="date" value={end} onChange={(e) => e.target.value && setPeriod([start, e.target.value])} /></label>
          </>
        )}
        {has('jail') && (
          <select aria-label="Jail" value={jail} onChange={(e) => setJail(e.target.value)}>
            <option value="">All jails</option>
            {projects.data?.filter((p) => p.workspaces.includes(ws)).map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}
          </select>
        )}
        {has('category') && cats.length > 1 && (
          <select aria-label="Type" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All types</option>
            {cats.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
        )}
        {has('party') && (
          <select aria-label="Party" value={party} onChange={(e) => setParty(e.target.value)}>
            <option value="">Pick a party</option>
            {parties.data?.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.type})</option>)}
          </select>
        )}
      </div>
      {(error || report.error || defs.error) && <p className="error" role="alert">{error || report.error || defs.error}</p>}
      {note && <p className="ok-note" role="status">{note}</p>}
      {has('party') && !party && <p className="muted">Pick a party to see its statement.</p>}
      {r && (
        <div className="scroll-x">
          <table className="table compact">
            <thead><tr>{r.heads.map((h, i) => <th key={i} className={numeric?.[i] ? 'right' : ''}>{h}</th>)}</tr></thead>
            <tbody>
              {r.rows.map((row, j) => (
                <tr key={j}>{row.map((c, i) => <td key={i} className={numeric?.[i] ? 'right nowrap' : ''}>{show(c, r.heads[i])}</td>)}</tr>
              ))}
              {!r.rows.length && <tr><td colSpan={r.heads.length} className="muted center">Nothing in these dates.</td></tr>}
            </tbody>
            {r.total && (
              <tfoot><tr>{r.total.map((c, i) => <td key={i} className={numeric?.[i] ? 'right nowrap' : ''}>{show(c, r.heads[i])}</td>)}</tr></tfoot>
            )}
          </table>
          {r.note && <p className="muted">{r.note}</p>}
        </div>
      )}
    </div>
  )

  return (
    <div className="page wide-page report-page">
      <Split list={list} detail={detail} />
    </div>
  )
}
