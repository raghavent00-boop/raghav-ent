import { useEffect, useState, type FormEvent } from 'react'
import { useOutletContext } from 'react-router-dom'
import { Check, FileSpreadsheet, Paperclip, Plus, Sparkles, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import { save as send } from '../outbox'
import type { Company, Ctx } from '../nav'
import type { BillDraft, Party, Project, PurchaseBill, PurchaseBillDetail } from '../types'
import { FileField, Modal, dmy, monthName, rupees, today, useApi, useWsItems } from '../ui'
import { useMonth } from './Money'

/** Purchase bills of this workspace. Each line keeps the vendor's name for the item; unmatched names are flagged. */
export default function PurchaseBills() {
  const { workspace, company } = useOutletContext<Ctx>()
  const ws = workspace.id
  const m = useMonth(`/ws/${ws}/purchase-months`)
  const parties = useApi<Party[]>('/parties')
  const [vendor, setVendor] = useState('')
  const [editing, setEditing] = useState<string | null>(null) // bill id or 'new'
  const [error, setError] = useState('')
  const q = new URLSearchParams({ ...(m.month && { month: m.month }), ...(vendor && { party_id: vendor }) }).toString()
  const list = useApi<PurchaseBill[]>(m.ready ? `/ws/${ws}/purchase-bills?${q}` : null)
  const rows = list.data ?? []
  const total = (k: 'total' | 'paid' | 'balance') => rows.reduce((a, b) => a + b[k], 0)
  const unmatched = rows.reduce((a, b) => a + b.unmatched, 0)
  const reload = () => Promise.all([list.reload(), m.reload()])
  const remove = async (b: PurchaseBill) => {
    if (!confirm(`Delete ${b.vendor} bill ${b.bill_no} of ${dmy(b.date)}?`)) return
    await api(`/ws/${ws}/purchase-bills/${b.id}`, { method: 'DELETE' }).then(reload).catch((e) => setError(e.message))
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Purchase Bills</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/ws/${ws}/purchase-bills-export?${q}`,
            `Purchase bills ${m.month ? monthName(m.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Purchase</button>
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
        <div className="card"><div className="card-label">Purchases {m.month && `in ${monthName(m.month)}`}</div>
          <div className="tile-value">{rupees(Math.round(total('total') * 100) / 100)}</div></div>
        <div className="card"><div className="card-label">Paid</div><div className="tile-value pos">{rupees(total('paid'))}</div></div>
        <div className="card"><div className="card-label">Unpaid</div><div className="tile-value neg">{rupees(Math.round(total('balance') * 100) / 100)}</div></div>
        <div className="card"><div className="card-label">Item names not matched</div>
          <div className={`tile-value${unmatched ? ' neg' : ''}`}>{unmatched}</div></div>
      </div>

      <div className="card scroll-x">
        <table className="table hover">
          <thead>
            <tr><th>Date</th><th>Vendor</th><th>Bill no</th><th>Billed to</th><th>Purchased for</th><th className="right">Items</th>
              <th className="right">Total</th><th className="right">Paid</th><th className="right">Balance</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((b) => (
              <tr key={b.id} onClick={() => setEditing(b.id)}>
                <td>{dmy(b.date)}</td><td>{b.vendor}</td><td>{b.bill_no}</td><td>{b.company}</td><td>{b.jail}</td>
                <td className="right">{b.line_count}{b.unmatched > 0 && <small className="tag red">{b.unmatched} not matched</small>}</td>
                <td className="right">{rupees(b.total)}</td><td className="right">{rupees(b.paid)}</td>
                <td className={`right${b.balance > 0 ? ' neg' : ''}`}>{rupees(b.balance)}</td>
                <td className="right nowrap" onClick={(e) => e.stopPropagation()}>
                  {b.attachment && (
                    <button className="icon-btn" title="Bill photo" aria-label={`Attached bill ${b.bill_no}`}
                      onClick={() => download(`/attachments/${b.attachment}`, b.attachment!)}><Paperclip size={15} /></button>
                  )}
                  <button className="icon-btn" title="Delete" aria-label={`Delete bill ${b.bill_no}`} onClick={() => remove(b)}><Trash2 size={15} /></button>
                </td>
              </tr>
            ))}
            {list.data && !rows.length && <tr><td colSpan={10} className="muted">No purchase bills here yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {editing && (
        <PurchaseForm ws={ws} id={editing} companyId={company?.id ?? null} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); reload() }} />
      )}
    </div>
  )
}

type Row = { vendor_item: string; item: string; qty: string; rate: string; gst_rate: string; unsure?: boolean }
const blank = (): Row => ({ vendor_item: '', item: '', qty: '', rate: '', gst_rate: '' })
const key = (s: string) => s.toUpperCase().replace(/\s+/g, '')
const round2 = (n: number) => Math.round(n * 100) / 100

/** Vyapar-style purchase form: vendor and bill on top, the bill's lines below. */
function PurchaseForm({ ws, id, companyId, onClose, onSaved }: {
  ws: string; id: string; companyId: string | null; onClose: () => void; onSaved: () => void
}) {
  const items = useWsItems()
  const parties = useApi<Party[]>('/parties')
  const companies = useApi<Company[]>('/companies')
  const jails = useApi<Project[]>('/projects')
  const autoNo = ws === 'gat2' // Gat 2 numbers its own bills; elsewhere it is the vendor's number
  const [head, setHead] = useState<Record<string, string>>({ date: today() })
  const [rows, setRows] = useState<Row[]>([blank()])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reading, setReading] = useState(false)
  const [note, setNote] = useState('')
  const [version, setVersion] = useState<string>()
  const vendorNames = useApi<{ vendor_name: string; item_name: string }[]>(head.party_id ? `/parties/${head.party_id}/item-names` : null)

  useEffect(() => {
    if (id === 'new') {
      // offline this fails quietly: a blank Gat 2 number is filled in by the server
      api<{ bill_no: string | null; project_id: string | null }>(`/ws/${ws}/purchase-bill-defaults`).then((d) =>
        setHead((h) => ({ bill_no: d.bill_no ?? '', project_id: d.project_id ?? '', ...h }))).catch(() => {})
      return
    }
    api<PurchaseBillDetail>(`/ws/${ws}/purchase-bills/${id}`).then((b) => {
      setVersion(b.version)
      setHead({ party_id: b.party_id, bill_no: b.bill_no, date: b.date, company_id: b.company_id, project_id: b.project_id ?? '',
        round_off: b.round_off ? String(b.round_off) : '', remark: b.remark ?? '', attachment: b.attachment ?? '' })
      setRows(b.lines.map((l) => ({ vendor_item: l.vendor_item, item: l.item_name ?? '', qty: String(l.qty),
        rate: String(l.rate), gst_rate: String(l.gst_rate) })))
    }).catch((e) => setError(e.message))
  }, [ws, id])

  const byName = new Map((items.data ?? []).map((i) => [i.name, i]))
  const byKey = new Map((items.data ?? []).map((i) => [key(i.name), i]))
  const mapped = new Map((vendorNames.data ?? []).map((v) => [v.vendor_name.toLowerCase(), v.item_name]))
  const picked = (r: Row) => byName.get(r.item.trim().toUpperCase())
  // what the server will match a line to when no item is picked: the vendor's learned name, else the item's own name
  const match = (r: Row) => picked(r) ?? byName.get(mapped.get(r.vendor_item.trim().toLowerCase()) ?? '') ?? byKey.get(key(r.vendor_item))
  const gstOf = (r: Row) => (r.gst_rate === '' ? match(r)?.gst_rate ?? 0 : Number(r.gst_rate))
  const value = (r: Row) => {
    const taxable = round2(Number(r.qty) * Number(r.rate))
    return taxable + round2(taxable * gstOf(r) / 100)
  }
  const total = round2(rows.reduce((a, r) => a + value(r), 0) + Number(head.round_off || 0))
  const setH = (k: string, v: string) => setHead((h) => ({ ...h, [k]: v }))
  const setR = (i: number, k: keyof Row, v: string) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)))

  /** Fills the bill from its photo or PDF; lines the AI is unsure of stay orange until checked. */
  const read = async () => {
    if (rows.some((r) => r.vendor_item || r.item) && !confirm('Replace the lines with what the AI reads?')) return
    setReading(true)
    setError('')
    setNote('')
    try {
      const d = await api<BillDraft>(`/ws/${ws}/purchase-bills/read`, { method: 'POST', body: JSON.stringify({ attachment: head.attachment }) })
      const names = new Map((items.data ?? []).map((i) => [i.id, i.name]))
      setHead((h) => ({ ...h, ...(d.party_id && { party_id: d.party_id }), ...(d.bill_no && { bill_no: d.bill_no }),
        ...(d.date && { date: d.date }), ...(d.company_id && { company_id: d.company_id }), round_off: d.round_off ? String(d.round_off) : '' }))
      setRows(d.lines.length ? d.lines.map((l) => ({ vendor_item: l.vendor_item, item: l.item_id ? names.get(l.item_id) ?? '' : '',
        qty: String(l.qty), rate: String(l.rate), gst_rate: l.gst_rate == null ? '' : String(l.gst_rate), unsure: !l.sure || undefined })) : [blank()])
      const unsure = d.lines.filter((l) => !l.sure).length
      setNote(`Read ${d.lines.length} lines${d.party_id ? '' : `; vendor "${d.vendor ?? '?'}"${d.gstin ? ` (${d.gstin})` : ''} is not in Parties, pick or add it`}` +
        `${unsure ? `; ${unsure} in orange need a look` : ''}.`)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setReading(false)
    }
  }

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    if (rows.some((r) => r.unsure)) return setError('Check the orange lines first: fix the item, or tick it if it is right')
    const used = rows.filter((r) => r.vendor_item.trim() || r.item.trim())
    const wrong = used.find((r) => r.item.trim() && !picked(r))
    if (wrong) return setError(`"${wrong.item}" is not in your item list. Pick from the list, or leave it blank to flag it.`)
    if (!used.length) return setError('Add at least one line')
    setBusy(true)
    try {
      const vendor = parties.data?.find((p) => p.id === head.party_id)?.name ?? ''
      await send(id === 'new' ? `/ws/${ws}/purchase-bills` : `/ws/${ws}/purchase-bills/${id}`, id === 'new' ? 'POST' : 'PUT', {
        ...head, company_id: head.company_id || companyId, round_off: head.round_off || 0,
        lines: used.map((r) => ({ vendor_item: r.vendor_item.trim() || r.item, item_id: picked(r)?.id ?? null,
          qty: r.qty, rate: r.rate, gst_rate: r.gst_rate })),
      }, `Bill ${head.bill_no ?? ''} · ${vendor} · ${dmy(head.date)} · ${rupees(total)}`, version)
      onSaved()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={id === 'new' ? 'Purchase Bill' : `Purchase Bill ${head.bill_no ?? ''}`} onClose={onClose}>
      <form className="dc-form" onSubmit={save}>
        <div className="ai-read">
          <span className="muted">Bill photo / PDF</span>
          <FileField label="Bill photo or PDF" value={head.attachment ?? ''} set={(v) => setH('attachment', v ?? '')} />
          <button type="button" className="pill blue" disabled={reading || !head.attachment} onClick={read}>
            <Sparkles size={15} /> {reading ? 'Reading… (up to a minute)' : 'Read with AI'}
          </button>
        </div>
        <div className="dc-head">
          <label><span>Vendor *</span>
            <select required value={head.party_id ?? ''} onChange={(e) => setH('party_id', e.target.value)}>
              <option value="" disabled>Choose</option>
              {parties.data?.filter((p) => p.type === 'vendor').map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label><span>Bill no{autoNo ? '' : ' *'}</span><input required={!autoNo} value={head.bill_no ?? ''}
            placeholder={autoNo ? 'next number' : ''} onChange={(e) => setH('bill_no', e.target.value)} /></label>
          <label><span>Bill date *</span><input type="date" required value={head.date ?? ''} onChange={(e) => setH('date', e.target.value)} /></label>
          <label><span>Billed to</span>
            <select value={head.company_id || companyId || ''} onChange={(e) => setH('company_id', e.target.value)}>
              {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label><span>Purchased for</span>
            <select value={head.project_id ?? ''} onChange={(e) => setH('project_id', e.target.value)}>
              <option value="">—</option>
              {jails.data?.filter((j) => j.workspaces.includes(ws) || j.id === head.project_id)
                .map((j) => <option key={j.id} value={j.id}>{j.name}</option>)}
            </select>
          </label>
        </div>

        <div className="scroll-x">
          <table className="table dc-lines">
            <thead>
              <tr><th>#</th><th className="item-col">Name on vendor's bill</th><th className="item-col">Your item</th><th>Qty</th>
                <th>Unit</th><th>Rate</th><th>GST %</th><th className="right">Amount</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const m = match(r)
                return (
                  <tr key={i} className={r.unsure ? 'unsure' : ''}>
                    <td className="muted">{i + 1}</td>
                    <td className="item-col"><input value={r.vendor_item} aria-label={`Vendor's item name row ${i + 1}`}
                      onChange={(e) => setR(i, 'vendor_item', e.target.value)} /></td>
                    <td className="item-col">
                      <input list="purchase-items" value={r.item} aria-label={`Your item row ${i + 1}`}
                        placeholder={m ? `→ ${m.name}` : ''} onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, item: e.target.value, unsure: undefined } : x)))} />
                      {!m && r.vendor_item.trim() && <small className="tag red">not matched</small>}
                    </td>
                    <td><input type="number" step="any" min={0} required={!!r.vendor_item.trim()} value={r.qty}
                      aria-label={`Qty row ${i + 1}`} onChange={(e) => setR(i, 'qty', e.target.value)} /></td>
                    <td className="muted">{m?.unit ?? ''}</td>
                    <td><input type="number" step="any" min={0} required={!!r.vendor_item.trim()} value={r.rate}
                      aria-label={`Rate row ${i + 1}`} onChange={(e) => setR(i, 'rate', e.target.value)} /></td>
                    <td className="narrow"><input type="number" step="any" min={0} max={100} value={r.gst_rate}
                      placeholder={m ? String(m.gst_rate) : '0'} aria-label={`GST row ${i + 1}`} onChange={(e) => setR(i, 'gst_rate', e.target.value)} /></td>
                    <td className="right nowrap">{rupees(round2(value(r)))}</td>
                    <td className="nowrap">
                      {r.unsure && <button type="button" className="icon-btn" title="Looks right" aria-label={`Accept row ${i + 1}`}
                        onClick={() => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, unsure: undefined } : x)))}><Check size={15} /></button>}
                      <button type="button" className="icon-btn" aria-label={`Remove row ${i + 1}`}
                      onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((_, j) => j !== i) : [blank()]))}><Trash2 size={15} /></button></td>
                  </tr>
                )
              })}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={2}><button type="button" className="btn" onClick={() => setRows((rs) => [...rs, blank()])}><Plus size={14} /> Add row</button></td>
                <td colSpan={4} className="right muted">Round off</td>
                <td className="narrow"><input type="number" step="0.01" value={head.round_off ?? ''} aria-label="Round off"
                  onChange={(e) => setH('round_off', e.target.value)} /></td>
                <td className="right nowrap"><b>{rupees(total)}</b></td><td />
              </tr>
            </tfoot>
          </table>
          <datalist id="purchase-items">{items.data?.filter((i) => i.active).map((i) => <option key={i.id} value={i.name} />)}</datalist>
        </div>
        <p className="muted">Leave "Your item" blank to use the vendor's learned name; a pick is remembered for this vendor.</p>

        <div className="dc-head">
          <label className="dc-remark"><span>Remark</span>
            <textarea rows={2} value={head.remark ?? ''} onChange={(e) => setH('remark', e.target.value)} /></label>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {note && <p className="ok-note" role="status">{note}</p>}
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="pill blue" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  )
}
