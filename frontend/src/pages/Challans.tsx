import { useState, type FormEvent } from 'react'
import { useOutletContext } from 'react-router-dom'
import { FileArchive, FileSpreadsheet, Mail, Plus, Printer, Share2, Trash2, Upload } from 'lucide-react'
import { api, download } from '../api'
import type { Ctx } from '../nav'
import type { Challan, Project } from '../types'
import { Modal, dmy, monthName, rupees, useApi } from '../ui'
import ChallanForm from './ChallanForm'
import ChallanPrint, { savedColumns } from './ChallanPrint'

/** What a challan can be in each workspace. */
export const WS_CATEGORIES: Record<string, [string, string][]> = {
  canteen: [['dry', 'Dry'], ['wet', 'Wet']],
  gat1: [['ration', 'Ration']],
  gat2: [['vegetable', 'Vegetable']],
}

/** Month and jail pickers shared by the challan and CC pages. Starts on the newest month with challans. */
export function useFilters(ws: string) {
  const months = useApi<string[]>(`/ws/${ws}/challan-months`)
  const projects = useApi<Project[]>('/projects')
  const [month, setMonth] = useState<string | null>(null)
  const [jail, setJail] = useState('')
  const m = month ?? months.data?.[0] ?? ''
  const jails = (projects.data ?? []).filter((p) => p.workspaces.includes(ws))
  const query = new URLSearchParams({ ...(m && { month: m }), ...(jail && { project_id: jail }) }).toString()
  const bar = (
    <>
      <select aria-label="Month" value={m} onChange={(e) => setMonth(e.target.value)}>
        <option value="">All months</option>
        {months.data?.map((x) => <option key={x} value={x}>{monthName(x)}</option>)}
      </select>
      <select aria-label="Jail" value={jail} onChange={(e) => setJail(e.target.value)}>
        <option value="">All jails</option>
        {jails.map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}
      </select>
    </>
  )
  return { ready: months.data != null, query, bar, month: m, jail, jails, reloadMonths: months.reload }
}

export default function Challans() {
  const { workspace, company } = useOutletContext<Ctx>()
  const ws = workspace.id
  const f = useFilters(ws)
  const [cat, setCat] = useState('')
  const query = f.query + (cat ? `&category=${cat}` : '')
  const list = useApi<Challan[]>(f.ready ? `/ws/${ws}/challans?${query}` : null)
  const [editing, setEditing] = useState<string | null>(null) // challan id or 'new'
  const [printing, setPrinting] = useState<string | null>(null)
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState('')
  const [ticked, setTicked] = useState<string[]>([])
  const [sharing, setSharing] = useState<File[] | null>(null) // PDFs made, waiting for a tap to share
  const [emailing, setEmailing] = useState(false)
  const [busy, setBusy] = useState(false)
  const rows = list.data ?? []
  const picked = rows.filter((c) => ticked.includes(c.id)).map((c) => c.id) // only what the filters show
  const allTicked = rows.length > 0 && picked.length === rows.length
  const tick = (id: string) => setTicked((t) => (t.includes(id) ? t.filter((x) => x !== id) : [...t, id]))
  const total = (k: 'delivered_value' | 'final_value' | 'cc_value') => rows.reduce((a, c) => a + c[k], 0)
  const cats = WS_CATEGORIES[ws] ?? []

  const refresh = () => Promise.all([list.reload(), f.reloadMonths()])
  // the ticked DCs' printed challans as PDFs, with the columns picked on the print view
  const pdfs = { method: 'POST', body: JSON.stringify({ ids: picked, columns: savedColumns() }) }
  const run = async (job: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    await job().catch((e) => setError(e.message))
    setBusy(false)
  }
  const zip = () => run(() => download(`/ws/${ws}/challans/pdfs`, 'Challans.zip', pdfs))
  const shareFiles = (files: File[]) => navigator.share({ files, title: 'Delivery challans' }).then(() => setSharing(null), (e) => {
    if (e.name === 'NotAllowedError') setSharing(files) // making the PDFs took too long after the tap: one more tap shares them
    else if (e.name !== 'AbortError') setError(e.message)
  })
  const share = () => {
    if (!navigator.canShare?.({ files: [new File([''], 'x.pdf', { type: 'application/pdf' })] })) return zip()
    return run(async () => {
      const got = await api<{ name: string; pdf: string }[]>(`/ws/${ws}/challans/pdf-files`, pdfs)
      await shareFiles(got.map((f) => new File([Uint8Array.from(atob(f.pdf), (ch) => ch.charCodeAt(0))], f.name,
        { type: 'application/pdf' })))
    })
  }
  const remove = async (c: Challan) => {
    if (!confirm(`Delete DC ${c.number} of ${dmy(c.date)}? Its CC goes too.`)) return
    await api(`/ws/${ws}/challans/${c.id}`, { method: 'DELETE' }).catch((e) => setError(e.message))
    refresh()
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Delivery Challans</h1>
        <div className="actions">
          <button className="btn" onClick={() => setImporting(true)}><Upload size={15} /> Load old workbook</button>
          <button className="btn" onClick={() => download(`/ws/${ws}/challans-export?${query}`,
            `Challans ${f.month ? monthName(f.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Delivery Challan</button>
        </div>
      </div>
      <div className="form-row filters">
        {f.bar}
        {cats.length > 1 && (
          <div className="chips flat">
            {[['', 'All'], ...cats].map(([v, l]) => (
              <button key={v} className={`chip${cat === v ? ' on' : ''}`} onClick={() => setCat(v)}>{l}</button>
            ))}
          </div>
        )}
      </div>
      {(error || list.error) && <p className="error" role="alert">{error || list.error}</p>}
      {picked.length > 0 && (
        <div className="form-row bulk-bar">
          <b>{picked.length} ticked</b>
          <button className="btn" disabled={busy} onClick={zip}><FileArchive size={15} /> Download PDFs</button>
          <button className="btn" disabled={busy} onClick={share}><Share2 size={15} /> Share</button>
          <button className="btn" disabled={busy} onClick={() => setEmailing(true)}><Mail size={15} /> Email</button>
          {sharing && <button className="pill blue" onClick={() => shareFiles(sharing)}><Share2 size={15} /> Share {sharing.length} PDFs now</button>}
          {busy && <span className="muted">Making the PDFs…</span>}
          <span className="spacer" />
          <button className="link-btn" onClick={() => { setTicked([]); setSharing(null) }}>Clear</button>
        </div>
      )}

      <div className="grid-4">
        <div className="card"><div className="card-label">Challans</div><div className="tile-value">{rows.length}</div></div>
        <div className="card"><div className="card-label">Delivered value</div><div className="tile-value">{rupees(total('delivered_value'))}</div></div>
        <div className="card"><div className="card-label">Final value (GST extra)</div><div className="tile-value">{rupees(total('final_value'))}</div></div>
        <div className="card"><div className="card-label">CC (delivered − accepted)</div><div className="tile-value neg">{rupees(total('cc_value'))}</div></div>
      </div>

      <div className="card scroll-x">
        <table className="table hover">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Tick all" checked={allTicked}
                onChange={() => setTicked(allTicked ? [] : rows.map((c) => c.id))} /></th>
              <th>Date</th><th>DC no</th><th>Jail</th><th>Type</th><th>Order no</th><th className="right">Items</th>
              <th className="right">Delivered</th><th className="right">Final</th><th className="right">CC</th><th />
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id} onClick={() => setEditing(c.id)}>
                <td onClick={(e) => e.stopPropagation()}>
                  <input type="checkbox" aria-label={`Tick DC ${c.number}`} checked={ticked.includes(c.id)} onChange={() => tick(c.id)} />
                </td>
                <td>{dmy(c.date)}</td><td>{c.number}</td><td>{c.jail}</td><td className="cap">{c.category}</td>
                <td>{c.order_no ?? ''}</td><td className="right">{c.line_count}</td>
                <td className="right">{rupees(c.delivered_value)}</td><td className="right">{rupees(c.final_value)}</td>
                <td className={`right${c.cc_value ? ' neg' : ''}`}>{c.cc_value ? rupees(c.cc_value) : ''}</td>
                <td className="right nowrap" onClick={(e) => e.stopPropagation()}>
                  <button className="icon-btn" title="Print" aria-label={`Print DC ${c.number}`} onClick={() => setPrinting(c.id)}><Printer size={16} /></button>
                  <button className="icon-btn" title="Delete" aria-label={`Delete DC ${c.number}`} onClick={() => remove(c)}><Trash2 size={16} /></button>
                </td>
              </tr>
            ))}
            {list.data && !rows.length && (
              <tr><td colSpan={11} className="muted">No challans here yet. Add one, or load an old month's workbook.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {editing && (
        <ChallanForm ws={ws} id={editing} companyId={company?.id ?? null} onClose={() => setEditing(null)}
          onSaved={(saved, print) => { setEditing(null); refresh(); if (print) setPrinting(saved.id) }} />
      )}
      {printing && <ChallanPrint ws={ws} id={printing} onClose={() => setPrinting(null)} />}
      {importing && <LoadWorkbook onClose={() => setImporting(false)} onDone={refresh} />}
      {emailing && <EmailChallans ws={ws} ids={picked} onClose={() => setEmailing(false)} />}
    </div>
  )
}

const EMAIL_KEY = 'dc-email-to'

/** Emails the ticked DCs' challans from the business Gmail, each one its own PDF. */
function EmailChallans({ ws, ids, onClose }: { ws: string; ids: string[]; onClose: () => void }) {
  const [to, setTo] = useState(localStorage.getItem(EMAIL_KEY) ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState<string[] | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = await api<{ files: string[] }>(`/ws/${ws}/challans/email`, {
        method: 'POST', body: JSON.stringify({ ids, to, columns: savedColumns() }),
      })
      localStorage.setItem(EMAIL_KEY, to)
      setSent(r.files)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={`Email ${ids.length} DC${ids.length === 1 ? '' : 's'}`} onClose={onClose}>
      {sent ? (
        <>
          <p>Sent to {to}, {sent.length} PDF{sent.length === 1 ? '' : 's'}:</p>
          <p className="muted">{sent.join(', ')}</p>
          <div className="modal-foot"><button className="pill blue" onClick={onClose}>Done</button></div>
        </>
      ) : (
        <form onSubmit={submit}>
          <label className="dc-remark"><span>Send to</span>
            <input type="email" required autoFocus value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
          <p className="muted">From the business Gmail (Settings → Email &amp; AI); each printed challan goes as its own PDF.</p>
          {error && <p className="error" role="alert">{error}</p>}
          <div className="modal-foot">
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button className="pill blue" disabled={busy}>{busy ? 'Sending…' : 'Send'}</button>
          </div>
        </form>
      )}
    </Modal>
  )
}

type SheetResult = { sheet: string; workspace: string; challans: number; lines: number; notes: string[] }
type MoneyResult = { sheet: string; fund: string; entries: number; paired: number; notes: string[]; balance?: number; sheet_balance: number | null }
type LoadResult = {
  sheets: SheetResult[]; items_added: string[]; settlements: { jail: string; date: string; amount: number }[]; money: MoneyResult[]
}

/** Loads an old monthly workbook (SEP-2026.xlsx ...): its delivery sheets become challans in all three workspaces. */
export function LoadWorkbook({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<LoadResult | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!file) return
    setBusy(true)
    setError('')
    try {
      const body = new FormData()
      body.append('file', file)
      setResult(await api<LoadResult>('/import/challan-workbook', { method: 'POST', body }))
      dispatchEvent(new Event('item-rates')) // it can change tender rates: the sidebar's count
      onDone()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Load an old month's workbook" onClose={onClose}>
      {!result ? (
        <form onSubmit={submit}>
          <p className="muted">
            Choose a monthly workbook such as SEP-2026.xlsx. Its DRY CANTEEN, WET CANTEEN, RATION and GAT NO.2 sheets
            become challans in Canteen, Gat 1 and Gat 2; the amount settled under the CC sheet's total becomes a CC
            settlement. PAYMENTSHEET and DAILY EXPENSE become the funds' entries (Cash &amp; Bank), each balance checked
            against the sheet's. Load the rate sheet under Items first, so canteen items keep their HSN and GST.
          </p>
          <input type="file" accept=".xlsx" aria-label="Workbook" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          {error && <p className="error" role="alert">{error}</p>}
          <div className="modal-foot">
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button className="pill blue" disabled={!file || busy}>{busy ? 'Loading…' : 'Load'}</button>
          </div>
        </form>
      ) : (
        <>
          <table className="table">
            <thead><tr><th>Sheet</th><th className="right">Challans</th><th className="right">Lines</th><th>Notes</th></tr></thead>
            <tbody>
              {result.sheets.map((s) => (
                <tr key={s.sheet}>
                  <td>{s.sheet}</td><td className="right">{s.challans}</td><td className="right">{s.lines}</td>
                  <td className="muted">{s.notes.join('; ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.money.length > 0 && (
            <table className="table">
              <thead><tr><th>Money sheet</th><th className="right">Entries</th><th className="right">Balance</th>
                <th className="right">Sheet says</th><th>Notes</th></tr></thead>
              <tbody>
                {result.money.map((s) => (
                  <tr key={s.sheet}>
                    <td>{s.sheet}</td><td className="right">{s.entries}{s.paired > 0 && <small className="tag">+{s.paired} paired</small>}</td>
                    <td className="right">{s.balance == null ? '' : rupees(s.balance)}</td>
                    <td className="right">{s.sheet_balance == null ? '' : rupees(s.sheet_balance)}</td>
                    <td className="muted">{s.notes.join('; ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {result.settlements.map((s) => (
            <p key={s.date} className="muted">CC settled for {s.jail}: {rupees(s.amount)} on {dmy(s.date)}</p>
          ))}
          {result.items_added.length > 0 && (
            <details>
              <summary className="muted">{result.items_added.length} new items added (set their GST and HSN under Items)</summary>
              <p className="muted">{result.items_added.join(', ')}</p>
            </details>
          )}
          <div className="modal-foot"><button className="pill blue" onClick={onClose}>Done</button></div>
        </>
      )}
    </Modal>
  )
}
