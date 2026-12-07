import { useEffect, useState, type FormEvent } from 'react'
import { useOutletContext } from 'react-router-dom'
import { FileSpreadsheet, Plus, Printer, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import type { Company, Ctx } from '../nav'
import type { Party, Project, PurchaseBill, PurchaseDoc, PurchaseDocDetail } from '../types'
import { Modal, dmy, monthName, rupees, today, useApi, useWsItems } from '../ui'
import { DocPrint, ItemLines, blankLine, toRows, useLines, type LineRow } from './Docs'
import { useMonth } from './Money'

type Kind = 'order' | 'return'
const NAME = { order: 'Purchase Order', return: 'Purchase Return / Dr. Note' }

export const PurchaseOrders = () => <PurchaseDocs kind="order" />
export const PurchaseReturns = () => <PurchaseDocs kind="return" />

/** Purchase orders to vendors, or returns (debit notes) against their bills, which cut what is owed. */
function PurchaseDocs({ kind }: { kind: Kind }) {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const m = useMonth(`/ws/${ws}/purchase-doc-months/${kind}`)
  const parties = useApi<Party[]>('/parties')
  const [vendor, setVendor] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [printing, setPrinting] = useState<string | null>(null)
  const [error, setError] = useState('')
  const q = new URLSearchParams({ ...(m.month && { month: m.month }), ...(vendor && { party_id: vendor }) }).toString()
  const list = useApi<PurchaseDoc[]>(m.ready ? `/ws/${ws}/purchase-docs/${kind}?${q}` : null)
  const rows = list.data ?? []
  const reload = () => Promise.all([list.reload(), m.reload()])
  const remove = async (d: PurchaseDoc) => {
    if (!confirm(`Delete ${NAME[kind].toLowerCase()} ${d.number}?`)) return
    await api(`/ws/${ws}/purchase-docs/${kind}/${d.id}`, { method: 'DELETE' }).then(reload).catch((e) => setError(e.message))
  }
  const total = Math.round(rows.reduce((a, r) => a + r.total, 0) * 100) / 100

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>{NAME[kind]}</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/ws/${ws}/purchase-docs-export/${kind}?${q}`,
            `${kind === 'order' ? 'Purchase orders' : 'Purchase returns'} ${m.month ? monthName(m.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> {kind === 'order' ? 'Add Order' : 'Add Return'}</button>
        </div>
      </div>
      <div className="form-row filters">
        {m.select}
        <select aria-label="Vendor" value={vendor} onChange={(e) => setVendor(e.target.value)}>
          <option value="">All vendors</option>
          {parties.data?.filter((p) => p.type === 'vendor').map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>
      {(error || list.error) && <p className="error" role="alert">{error || list.error}</p>}
      <div className="grid-4">
        <div className="card"><div className="card-label">{kind === 'order' ? 'Ordered' : 'Returned'} {m.month && `in ${monthName(m.month)}`}</div>
          <div className="tile-value">{rupees(total)}</div></div>
      </div>
      <div className="card scroll-x">
        <table className="table hover">
          <thead>
            <tr><th>Date</th><th>No</th><th>Vendor</th>{kind === 'return' && <th>Against bill</th>}<th>For</th>
              <th className="right">Items</th><th className="right">Total</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.id} onClick={() => setEditing(d.id)}>
                <td>{dmy(d.date)}</td><td>{d.number}</td><td>{d.vendor}</td>{kind === 'return' && <td>{d.bill_no}</td>}
                <td>{d.company}</td><td className="right">{d.line_count}</td><td className="right nowrap">{rupees(d.total)}</td>
                <td className="right nowrap" onClick={(e) => e.stopPropagation()}>
                  <button className="icon-btn" title="Print" aria-label={`Print ${d.number}`} onClick={() => setPrinting(d.id)}><Printer size={15} /></button>
                  <button className="icon-btn" title="Delete" aria-label={`Delete ${d.number}`} onClick={() => remove(d)}><Trash2 size={15} /></button>
                </td>
              </tr>
            ))}
            {list.data && !rows.length && <tr><td colSpan={8} className="muted">Nothing here yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {editing && <DocForm ws={ws} kind={kind} id={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />}
      {printing && <DocPrinter ws={ws} kind={kind} id={printing} onClose={() => setPrinting(null)} />}
    </div>
  )
}

function DocPrinter({ ws, kind, id, onClose }: { ws: string; kind: Kind; id: string; onClose: () => void }) {
  const d = useApi<PurchaseDocDetail>(`/ws/${ws}/purchase-docs/${kind}/${id}`).data
  if (!d) return null
  const gst = d.lines.reduce((a, l) => a + l.gst, 0)
  return (
    <DocPrint title={kind === 'order' ? 'Purchase Order' : 'Debit Note'} from={d.company ?? ''}
      fileName={`${kind === 'order' ? 'PO' : 'DN'}${d.number}_${d.vendor ?? ''}`.replace(/[\\/:*?"<>|]/g, '-')}
      to={{ label: kind === 'order' ? 'To' : 'Returned to', name: d.vendor ?? '', address: d.vendor_address, gstin: d.vendor_gstin }}
      meta={[['No', d.number], ['Date', dmy(d.date)], ...(d.bill_no ? [['Against bill', d.bill_no] as [string, string]] : []),
        ...(d.supply_to ? [['Supply to', d.supply_to] as [string, string]] : [])]}
      lines={d.lines} totals={[['Taxable', Math.round((d.total - gst) * 100) / 100], ['GST', Math.round(gst * 100) / 100], ['Total', d.total]]}
      note={d.remark ?? undefined} onClose={onClose} />
  )
}

function DocForm({ ws, kind, id, onClose, onSaved }: { ws: string; kind: Kind; id: string; onClose: () => void; onSaved: () => void }) {
  const { company } = useOutletContext<Ctx>()
  const items = useWsItems()
  const parties = useApi<Party[]>('/parties')
  const companies = useApi<Company[]>('/companies')
  const [head, setHead] = useState<Record<string, string>>({ date: today() })
  const [rows, setRows] = useState<LineRow[]>([blankLine()])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const bills = useApi<PurchaseBill[]>(kind === 'return' && head.party_id ? `/ws/${ws}/purchase-bills?party_id=${head.party_id}` : null)
  const jails = useApi<Project[]>(kind === 'order' ? '/projects' : null)
  const orders = useApi<PurchaseDoc[]>(kind === 'order' ? `/ws/${ws}/purchase-docs/order` : null)
  const supplyTo = [...new Set([...(jails.data ?? []).map((j) => j.name), ...(orders.data ?? []).map((o) => o.supply_to ?? '')])].filter(Boolean)
  const lines = useLines(rows, items.data)
  const setH = (k: string, v: string) => setHead((h) => ({ ...h, [k]: v }))

  useEffect(() => {
    if (id === 'new') return
    api<PurchaseDocDetail>(`/ws/${ws}/purchase-docs/${kind}/${id}`).then((d) => {
      setHead({ number: d.number, party_id: d.party_id, date: d.date, company_id: d.company_id, bill_id: d.bill_id ?? '', supply_to: d.supply_to ?? '', remark: d.remark ?? '' })
      setRows(toRows(d.lines))
    }).catch((e) => setError(e.message))
  }, [ws, kind, id])

  const save = async (e: FormEvent) => {
    e.preventDefault()
    const p = lines.payload()
    if ('error' in p) return setError(p.error)
    setBusy(true)
    setError('')
    try {
      await api(id === 'new' ? `/ws/${ws}/purchase-docs/${kind}` : `/ws/${ws}/purchase-docs/${kind}/${id}`, {
        method: id === 'new' ? 'POST' : 'PUT',
        body: JSON.stringify({ ...head, company_id: head.company_id || company?.id, ...p }),
      })
      onSaved()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={`${NAME[kind]}${id !== 'new' && head.number ? ` ${head.number}` : ''}`} onClose={onClose}>
      <form className="dc-form" onSubmit={save}>
        <div className="dc-head">
          <label><span>Vendor *</span>
            <select required value={head.party_id ?? ''} onChange={(e) => setHead((h) => ({ ...h, party_id: e.target.value, bill_id: '' }))}>
              <option value="" disabled>Choose</option>
              {parties.data?.filter((p) => p.type === 'vendor').map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label><span>No</span><input value={head.number ?? ''} placeholder="next number" onChange={(e) => setH('number', e.target.value)} /></label>
          <label><span>Date *</span><input type="date" required value={head.date ?? ''} onChange={(e) => setH('date', e.target.value)} /></label>
          <label><span>For</span>
            <select value={head.company_id || company?.id || ''} onChange={(e) => setH('company_id', e.target.value)}>
              {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          {kind === 'order' && (
            <label><span>Supply to</span>
              <input list="supply-to" value={head.supply_to ?? ''} onChange={(e) => setH('supply_to', e.target.value)} />
              <datalist id="supply-to">{supplyTo.map((s) => <option key={s} value={s} />)}</datalist>
            </label>
          )}
          {kind === 'return' && (
            <label><span>Against bill</span>
              <select value={head.bill_id ?? ''} onChange={(e) => setH('bill_id', e.target.value)}>
                <option value="">—</option>
                {bills.data?.map((b) => <option key={b.id} value={b.id}>{b.bill_no} · {dmy(b.date)} · {rupees(b.total)}</option>)}
              </select>
            </label>
          )}
        </div>
        <ItemLines rows={rows} setRows={setRows} items={items.data} lines={lines} />
        <label className="dc-remark"><span>Remark</span>
          <textarea rows={2} value={head.remark ?? ''} onChange={(e) => setH('remark', e.target.value)} /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="pill blue" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  )
}
