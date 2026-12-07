import { useEffect, useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { useOutletContext } from 'react-router-dom'
import { Check, Download, FileSpreadsheet, Mail, Pencil, Plus, Printer, Sparkles, Trash2, X } from 'lucide-react'
import { api, download, fileUrl } from '../api'
import type { Company, Ctx } from '../nav'
import type { DemandOrder, DemandOrderDetail, OrderDraft, Party, Project, VendorState } from '../types'
import { FileField, Modal, dmy, monthName, qty, rupees, today, useApi, useWsItems } from '../ui'
import { WS_CATEGORIES } from './Challans'
import { useMonth } from './Money'

const STATUS = { pending: 'Pending', partial: 'Partly supplied', completed: 'Completed' }
const VIA = [['whatsapp', 'WhatsApp'], ['email', 'Email'], ['hand', 'By hand'], ['portal', 'Jail portal'], ['other', 'Other']]
const pdfPath = (ws: string, id: string, vendor?: string) => `/ws/${ws}/demand-orders/${id}/pdf${vendor ? `?vendor_id=${vendor}` : ''}`
type Pdf = { path: string; name: string }

/** The vendor order PDF, shown in the page (print it from the viewer's own print button); no pop-up needed. */
function PdfView({ path, name, onClose }: Pdf & { onClose: () => void }) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    let made = ''
    fileUrl(path).then((u) => setUrl((made = u))).catch((e) => setError(e.message))
    return () => { if (made) URL.revokeObjectURL(made) }
  }, [path])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [onClose])
  return createPortal(
    <div className="print-view pdf-view" role="dialog" aria-label={`Order PDF ${name}`}>
      <div className="print-bar">
        <b>Vendor order</b><span className="muted">{name}.pdf</span><span className="spacer" />
        <button className="btn" disabled={!url} onClick={() => Object.assign(document.createElement('a'), { href: url, download: `${name}.pdf` }).click()}>
          <Download size={15} /> Download</button>
        <button className="icon-btn" aria-label="Close" onClick={onClose}><X size={18} /></button>
      </div>
      {error ? <p className="error" role="alert">{error}</p> : url && <iframe className="pdf-frame" src={url} title={name} />}
    </div>,
    document.body,
  )
}

/** The jails' demand orders: read from a photo, each item given a vendor, and each vendor's part emailed. */
export default function DemandOrders() {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const m = useMonth(`/ws/${ws}/demand-order-months`)
  const projects = useApi<Project[]>('/projects')
  const [jail, setJail] = useState('')
  const [status, setStatus] = useState('')
  const [cat, setCat] = useState('')
  const [open, setOpen] = useState<{ id: string; edit?: boolean } | null>(null) // an order id or 'new'
  const [pdf, setPdf] = useState<Pdf | null>(null)
  const [error, setError] = useState('')
  const cats = WS_CATEGORIES[ws] ?? []
  const q = new URLSearchParams({ ...(m.month && { month: m.month }), ...(jail && { project_id: jail }), ...(status && { status_is: status }),
    ...(cat && { category: cat }) }).toString()
  const list = useApi<DemandOrder[]>(m.ready ? `/ws/${ws}/demand-orders?${q}` : null)
  const rows = list.data ?? []
  const reload = () => Promise.all([list.reload(), m.reload()])
  const remove = async (o: DemandOrder) => {
    if (!confirm(`Delete order ${o.number}?${o.vendor_count ? ' Vendors already emailed are not told.' : ''}`)) return
    await api(`/ws/${ws}/demand-orders/${o.id}`, { method: 'DELETE' }).then(reload).catch((e) => setError(e.message))
  }
  const count = (s: string) => rows.filter((r) => r.status === s).length

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Demand Orders</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/ws/${ws}/demand-orders-export?${q}`,
            `Demand orders ${m.month ? monthName(m.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setOpen({ id: 'new', edit: true })}><Plus size={15} /> Add Order</button>
        </div>
      </div>
      <div className="form-row filters">
        {m.select}
        <select aria-label="Jail" value={jail} onChange={(e) => setJail(e.target.value)}>
          <option value="">All jails</option>
          {projects.data?.filter((p) => p.workspaces.includes(ws)).map((p) => <option key={p.id} value={p.id}>{p.code}</option>)}
        </select>
        <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Any status</option>
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {cats.length > 1 && (
          <div className="chips flat">
            {[['', 'All'], ...cats].map(([v, l]) => (
              <button key={v} className={`chip${cat === v ? ' on' : ''}`} onClick={() => setCat(v)}>{l}</button>
            ))}
          </div>
        )}
      </div>
      {(error || list.error) && <p className="error" role="alert">{error || list.error}</p>}
      <div className="grid-4">
        <div className="card"><div className="card-label">Orders {m.month && `in ${monthName(m.month)}`}</div><div className="tile-value">{rows.length}</div></div>
        <div className="card"><div className="card-label">Pending</div><div className="tile-value">{count('pending')}</div></div>
        <div className="card"><div className="card-label">Partly supplied</div><div className="tile-value">{count('partial')}</div></div>
        <div className="card"><div className="card-label">Vendors to email</div><div className="tile-value">{rows.reduce((a, r) => a + r.unsent, 0)}</div></div>
      </div>
      <div className="card scroll-x">
        <table className="table hover">
          <thead>
            <tr><th>Date</th><th>Order no</th><th>Jail</th><th>Type</th><th className="right">Items</th><th>Deliver by</th>
              <th>Status</th><th>Vendors</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((o) => (
              <tr key={o.id} onClick={() => setOpen({ id: o.id })}>
                <td>{dmy(o.order_date)}</td><td>{o.number}</td><td>{o.jail}</td><td className="cap">{o.category}</td>
                <td className="right nowrap">{o.line_count}
                  {o.unsure > 0 && <span className="tag orange">{o.unsure} to check</span>}
                  {o.unmatched > 0 && <span className="tag red">{o.unmatched} no item</span>}</td>
                <td>{o.due_date && dmy(o.due_date)}</td>
                <td><span className={`tag ${o.status === 'completed' ? 'green' : o.status === 'partial' ? 'blue' : ''}`}>{STATUS[o.status]}</span></td>
                <td className="nowrap">{o.vendor_count}{o.unsent > 0 && <span className="tag orange">{o.unsent} to email</span>}
                  {o.no_vendor > 0 && <span className="tag red">{o.no_vendor} no vendor</span>}</td>
                <td className="right nowrap" onClick={(e) => e.stopPropagation()}>
                  <button className="icon-btn" title="Edit" aria-label={`Edit ${o.number}`} onClick={() => setOpen({ id: o.id, edit: true })}>
                    <Pencil size={15} /></button>
                  <button className="icon-btn" title="Print every vendor's order" aria-label={`Print ${o.number}`} disabled={!o.vendor_count}
                    onClick={() => setPdf({ path: pdfPath(ws, o.id), name: o.file_name })}><Printer size={15} /></button>
                  <button className="icon-btn" title="Delete" aria-label={`Delete ${o.number}`} onClick={() => remove(o)}><Trash2 size={15} /></button>
                </td>
              </tr>
            ))}
            {list.data && !rows.length && <tr><td colSpan={9} className="muted">No orders here yet. Add one from a photo of the jail's order.</td></tr>}
          </tbody>
        </table>
      </div>
      {open && <OrderForm ws={ws} id={open.id} edit={!!open.edit} onClose={() => setOpen(null)} onSaved={reload} />}
      {pdf && <PdfView {...pdf} onClose={() => setPdf(null)} />}
    </div>
  )
}

type Row = { written: string; item: string; category: string; qty: string; vendor_id: string; sure: boolean; remark: string; auto?: boolean }
const blankRow = (): Row => ({ written: '', item: '', category: '', qty: '', vendor_id: '', sure: true, remark: '' })
type Buying = Record<string, { purchase_rate: number | null; vendor_id: string | null }>

/** Read the order (photo, PDF or typed), check each line and its vendor, save, then email each vendor its part.
 *  A saved order opens read-only, like Vyapar's saved invoice; Edit unlocks it. */
function OrderForm({ ws, id: firstId, edit, onClose, onSaved }: {
  ws: string; id: string; edit: boolean; onClose: () => void; onSaved: () => void
}) {
  const { company } = useOutletContext<Ctx>()
  const items = useWsItems()
  const parties = useApi<Party[]>('/parties')
  const projects = useApi<Project[]>('/projects')
  const companies = useApi<Company[]>('/companies')
  const cats = WS_CATEGORIES[ws]
  const [id, setId] = useState(firstId)
  const [detail, setDetail] = useState<DemandOrderDetail | null>(null)
  const [editing, setEditing] = useState(firstId === 'new' || edit)
  const [head, setHead] = useState<Record<string, string>>({ order_date: today(), received_date: today() })
  const [rows, setRows] = useState<Row[]>([blankRow()])
  const [saved, setSaved] = useState('') // the form as last saved, to spot unsaved changes
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [pdf, setPdf] = useState<Pdf | null>(null)

  const byName = new Map((items.data ?? []).map((i) => [i.name, i]))
  const byId = new Map((items.data ?? []).map((i) => [i.id, i]))
  const item = (r: Row) => byName.get(r.item.trim().toUpperCase())
  // each line is dry or wet (Canteen): picked by hand, else the item's own type
  const catOf = (r: Row) => r.category || cats.find(([c]) => c === item(r)?.category)?.[0] || cats[0][0]
  const vendors = (parties.data ?? []).filter((p) => p.type === 'vendor')
  const jails = (projects.data ?? []).filter((p) => p.workspaces.includes(ws))
  const places = jails.find((p) => p.id === head.project_id)?.sections?.split(/[,\n]/).map((s) => s.trim()).filter(Boolean) ?? []
  const ids = [...new Set(rows.map((r) => item(r)?.id).filter(Boolean))].sort()
  const buying = useApi<Buying>(ids.length ? `/ws/${ws}/item-buying?${ids.map((i) => `ids=${i}`).join('&')}` : null)
  const dirty = JSON.stringify([head, rows]) !== saved
  const setH = (k: string, v: string) => setHead((h) => ({ ...h, [k]: v }))
  const setR = (i: number, patch: Partial<Row>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  const fill = (d: DemandOrderDetail) => {
    const h = { number: d.number, order_date: d.order_date, due_date: d.due_date ?? '', received_date: d.received_date ?? '',
      received_via: d.received_via ?? '', project_id: d.project_id, company_id: d.company_id,
      delivery_place: d.delivery_place ?? '', remark: d.remark ?? '', attachment: d.attachment ?? '' }
    const rs = d.lines.map((l) => ({ written: l.written ?? '', item: l.item_name ?? '', category: l.category ?? '', qty: String(l.qty),
      vendor_id: l.vendor_id ?? '', sure: l.sure, remark: l.remark ?? '' }))
    setDetail(d)
    setHead(h)
    setRows(rs.length ? rs : [blankRow()])
    setSaved(JSON.stringify([h, rs.length ? rs : [blankRow()]]))
  }
  useEffect(() => {
    if (firstId !== 'new') api<DemandOrderDetail>(`/ws/${ws}/demand-orders/${firstId}`).then(fill).catch((e) => setError(e.message))
  }, [ws, firstId]) // eslint-disable-line react-hooks/exhaustive-deps

  // a newly picked item gets its vendor once its buying history is in
  useEffect(() => {
    const b = buying.data
    if (b) setRows((rs) => rs.some((r) => r.auto) ? rs.map((r) => {
      const v = r.auto && b[item(r)?.id ?? '']
      return v ? { ...r, auto: undefined, vendor_id: r.vendor_id || v.vendor_id || '' } : r
    }) : rs)
  }, [buying.data]) // eslint-disable-line react-hooks/exhaustive-deps

  const pickItem = (i: number, name: string) => {
    const r = rows[i]
    const it = byName.get(name.trim().toUpperCase())
    if (!it || it.id === item(r)?.id) return setR(i, { item: name })
    const known = buying.data?.[it.id]
    setR(i, { item: name, category: '', sure: true, vendor_id: known ? known.vendor_id ?? '' : it.default_vendor_id ?? '', auto: !known || undefined })
  }

  const run = async (what: string, job: () => Promise<void>) => {
    setBusy(what)
    setError('')
    setNote('')
    try {
      await job()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }

  const read = () => {
    if (rows.some((r) => r.item || r.written) && !confirm('Replace the lines with what the AI reads?')) return
    run('read', async () => {
      const d = await api<OrderDraft>(`/ws/${ws}/demand-orders/read`, { method: 'POST',
        body: JSON.stringify(typed.trim() ? { text: typed } : { attachment: head.attachment }) })
      setHead((h) => ({ ...h, ...(d.number && { number: d.number }), ...(d.order_date && { order_date: d.order_date }),
        ...(d.project_id && { project_id: d.project_id }) }))
      setRows(d.lines.length ? d.lines.map((l) => ({ written: l.written ?? '', item: l.item_id ? byId.get(l.item_id)?.name ?? '' : '',
        category: l.category ?? '', qty: String(l.qty), vendor_id: l.vendor_id ?? '', sure: l.sure, remark: '' })) : [blankRow()])
      const unsure = d.lines.filter((l) => !l.sure).length
      setNote(`Read ${d.lines.length} lines${unsure ? `; ${unsure} in orange need a look` : ''}. Check them, then save.`)
    })
  }

  const save = (e: FormEvent) => {
    e.preventDefault()
    const used = rows.filter((r) => r.item.trim() || r.written.trim())
    const wrong = used.find((r) => r.item.trim() && !item(r))
    if (wrong) return setError(`"${wrong.item}" is not in your item list`)
    if (!used.length) return setError('Add at least one line')
    run('save', async () => {
      const d = await api<DemandOrderDetail>(id === 'new' ? `/ws/${ws}/demand-orders` : `/ws/${ws}/demand-orders/${id}`, {
        method: id === 'new' ? 'POST' : 'PUT',
        body: JSON.stringify({ ...head, company_id: head.company_id || company?.id,
          lines: used.map((r) => ({ written: r.written, item_id: item(r)?.id ?? null, category: catOf(r), qty: r.qty || 0,
            vendor_id: r.vendor_id || null,
            sure: r.sure, remark: r.remark })) }),
      })
      setId(d.id)
      fill(d)
      setEditing(false)
      setNote(d.unsent ? 'Saved. Now email the vendors below.' : 'Saved.')
      onSaved()
    })
  }

  const send = (picked?: VendorState[]) => {
    const to = picked ?? detail!.vendors.filter((v) => v.state !== 'sent')
    const list = to.map((v) => `${v.vendor} (${v.email ?? 'no email'})${v.lines ? (v.state === 'changed' ? ': corrected order' : '') : ': cancel'}`)
    if (!confirm(`Email the order to:\n${list.join('\n')}`)) return
    run('send', async () => {
      const d = await api<DemandOrderDetail>(`/ws/${ws}/demand-orders/${id}/send`, { method: 'POST',
        body: JSON.stringify({ vendor_ids: picked ? picked.map((v) => v.vendor_id) : null }) })
      fill(d)
      setNote(`Emailed ${d.sent?.join(', ')}.`)
      onSaved()
    })
  }

  const supplied = (r: Row) => detail?.lines.find((l) => l.item_id && l.item_id === item(r)?.id)?.supplied
  const noVendor = rows.filter((r) => item(r) && !r.vendor_id).length
  const toSend = detail?.vendors.filter((v) => v.state !== 'sent') ?? []

  return (
    <Modal title={`Demand Order${head.number ? ` ${head.number}` : ''}`} onClose={onClose}>
      <form className="dc-form" onSubmit={save}>
        {editing && <div className="ai-read">
          <span className="muted">Jail's order (photo / PDF)</span>
          <FileField label="Order photo or PDF" value={head.attachment ?? ''} set={(v) => setH('attachment', v ?? '')} />
          <button type="button" className="pill blue" disabled={!!busy || !(head.attachment || typed.trim())} onClick={read}>
            <Sparkles size={15} /> {busy === 'read' ? 'Reading… (up to a minute)' : 'Read with AI'}
          </button>
          <details>
            <summary className="muted">or type / paste the order</summary>
            <textarea rows={4} value={typed} aria-label="Order text" onChange={(e) => setTyped(e.target.value)}
              placeholder={'e.g.\nमारी बिस्कीट - 10 बॉक्स\nTOOR DAL 50 kg'} />
          </details>
        </div>}
        {!editing && head.attachment && <div className="ai-read">
          <span className="muted">Jail's order (photo / PDF)</span>
          <button type="button" className="link-btn"
            onClick={() => download(`/attachments/${head.attachment}`, head.attachment!).catch((e) => setError(e.message))}>View</button>
        </div>}

        <fieldset disabled={!editing}>
        <div className="dc-head">
          <label><span>Order no *</span><input required value={head.number ?? ''} onChange={(e) => setH('number', e.target.value)} /></label>
          <label><span>Order date *</span><input type="date" required value={head.order_date ?? ''} onChange={(e) => setH('order_date', e.target.value)} /></label>
          <label><span>Deliver by</span><input type="date" value={head.due_date ?? ''} title="Blank: a week after the order date"
            onChange={(e) => setH('due_date', e.target.value)} /></label>
          <label><span>Jail *</span>
            <select required value={head.project_id ?? ''} onChange={(e) => setH('project_id', e.target.value)}>
              <option value="" disabled>Choose</option>
              {jails.map((p) => <option key={p.id} value={p.id}>{p.code} · {p.name}</option>)}
            </select>
          </label>
          <label><span>Ordered by (us)</span>
            <select value={head.company_id || company?.id || ''} onChange={(e) => setH('company_id', e.target.value)}>
              {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label><span>Deliver to (gate / section)</span>
            <input list="order-places" value={head.delivery_place ?? ''} onChange={(e) => setH('delivery_place', e.target.value)} />
            <datalist id="order-places">{places.map((p) => <option key={p} value={p} />)}</datalist>
          </label>
          <label><span>Received on</span><input type="date" value={head.received_date ?? ''} onChange={(e) => setH('received_date', e.target.value)} /></label>
          <label><span>Received by</span>
            <select value={head.received_via ?? ''} onChange={(e) => setH('received_via', e.target.value)}>
              <option value="">—</option>
              {VIA.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        </div>

        <div className="scroll-x">
          <table className="table dc-lines">
            <thead>
              <tr><th>#</th><th className="item-col">As written</th><th className="item-col">Item</th>{cats.length > 1 && <th>Type</th>}<th>Qty</th><th>Unit</th>
                <th className="right">Rate</th><th className="right">Last buy</th><th className="right">Margin</th><th>Vendor</th>
                {detail && <th className="right">Supplied</th>}<th /></tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const it = item(r)
                const buy = it ? buying.data?.[it.id]?.purchase_rate : null
                const margin = it?.rate && buy != null ? (it.rate - buy) / it.rate * 100 : null
                return (
                  <tr key={i} className={r.sure ? '' : 'unsure'} title={r.sure ? undefined : 'The AI was not sure: check the item and quantity'}>
                    <td className="muted">{i + 1}</td>
                    <td className="item-col"><input value={r.written} aria-label={`As written row ${i + 1}`}
                      onChange={(e) => setR(i, { written: e.target.value })} /></td>
                    <td className="item-col"><input list="order-items" value={r.item} aria-label={`Item row ${i + 1}`}
                      onChange={(e) => pickItem(i, e.target.value)} />
                      {!it && r.written.trim() && <small className="tag red">pick an item</small>}</td>
                    {cats.length > 1 && (
                      <td>
                        <div className="chips flat" role="group" aria-label={`Type row ${i + 1}`}>
                          {cats.map(([v, l]) => (
                            <button type="button" key={v} className={`chip${catOf(r) === v ? ' on' : ''}`}
                              aria-pressed={catOf(r) === v} onClick={() => setR(i, { category: v })}>{l}</button>
                          ))}
                        </div>
                      </td>
                    )}
                    <td><input type="number" step="any" min={0} required={!!(r.item.trim() || r.written.trim())} value={r.qty}
                      aria-label={`Qty row ${i + 1}`} onChange={(e) => setR(i, { qty: e.target.value })} /></td>
                    <td className="muted">{it?.unit ?? ''}</td>
                    <td className="right nowrap">{it?.rate != null ? rupees(it.rate) : ''}</td>
                    <td className="right nowrap">{buy != null ? rupees(buy) : ''}</td>
                    <td className={`right nowrap ${margin != null && margin < 0 ? 'neg' : ''}`}>{margin != null ? `${margin.toFixed(1)}%` : ''}</td>
                    <td><select value={r.vendor_id} aria-label={`Vendor row ${i + 1}`} onChange={(e) => setR(i, { vendor_id: e.target.value, auto: undefined })}>
                      <option value="">—</option>
                      {vendors.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </select></td>
                    {detail && <td className="right">{qty(supplied(r))}</td>}
                    <td className="nowrap">{editing && <>
                      {!r.sure && <button type="button" className="icon-btn" title="Looks right" aria-label={`Accept row ${i + 1}`}
                        onClick={() => setR(i, { sure: true })}><Check size={15} /></button>}
                      <button type="button" className="icon-btn" aria-label={`Remove row ${i + 1}`}
                        onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((_, j) => j !== i) : [blankRow()]))}><Trash2 size={15} /></button>
                    </>}</td>
                  </tr>
                )
              })}
            </tbody>
            <tfoot>
              <tr><td colSpan={12}>{editing && <button type="button" className="btn" onClick={() => setRows((rs) => [...rs, blankRow()])}>
                <Plus size={14} /> Add row</button>}
                {noVendor > 0 && <span className="tag red">{noVendor} without a vendor</span>}
                {rows.some((r) => !r.sure) && <span className="tag orange">{rows.filter((r) => !r.sure).length} in orange to check</span>}</td></tr>
            </tfoot>
          </table>
          <datalist id="order-items">{items.data?.filter((i) => i.active && cats.some(([k]) => k === i.category)).map((i) => <option key={i.id} value={i.name} />)}</datalist>
        </div>
        <label className="dc-remark"><span>Remark</span>
          <textarea rows={2} value={head.remark ?? ''} onChange={(e) => setH('remark', e.target.value)} /></label>
        </fieldset>

        {detail && detail.vendors.length > 0 && (
          <div className="card vendor-sends">
            <div className="card-label">Vendors{dirty && <span className="tag orange">save first to email the changes</span>}</div>
            <table className="table">
              <thead><tr><th>Vendor</th><th>Email</th><th className="right">Items</th><th>Emailed</th><th /></tr></thead>
              <tbody>
                {detail.vendors.map((v) => (
                  <tr key={v.vendor_id}>
                    <td>{v.vendor}</td>
                    <td>{v.email ?? <span className="tag red">no email: add it under Parties</span>}</td>
                    <td className="right">{v.lines}</td>
                    <td>{v.state === 'not sent' ? <span className="tag orange">not yet</span>
                      : v.state === 'changed' ? <span className="tag orange">{v.lines ? 'changed since' : 'to cancel'} ({dmy(v.sent_at!.slice(0, 10))})</span>
                        : <span className="tag green">{v.sent_kind === 'correction' ? 'correction sent' : 'sent'} {dmy(v.sent_at!.slice(0, 10))}</span>}</td>
                    <td className="right nowrap">
                      {v.lines > 0 && <>
                        <button type="button" className="icon-btn" title="Print" aria-label={`Print ${v.vendor}'s order`}
                          onClick={() => setPdf({ path: pdfPath(ws, id, v.vendor_id), name: v.file_name })}><Printer size={15} /></button>
                        <button type="button" className="icon-btn" title="Download PDF" aria-label={`Download ${v.vendor}'s order`}
                          onClick={() => download(pdfPath(ws, id, v.vendor_id), `${v.file_name}.pdf`).catch((e) => setError(e.message))}><Download size={15} /></button>
                      </>}
                      <button type="button" className="icon-btn" title={v.state === 'sent' ? 'Email again' : 'Email'} aria-label={`Email ${v.vendor}`}
                        disabled={!!busy || dirty || !v.email} onClick={() => send([v])}><Mail size={15} /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="modal-foot">
              <button type="button" className="btn" disabled={!detail.vendor_count}
                onClick={() => setPdf({ path: pdfPath(ws, id), name: detail.file_name })}><Printer size={15} /> Print all</button>
              <button type="button" className="pill red" disabled={!!busy || dirty || !toSend.length} onClick={() => send()}>
                <Mail size={15} /> {busy === 'send' ? 'Sending…' : toSend.length ? `Email ${toSend.length} vendor${toSend.length > 1 ? 's' : ''}` : 'All emailed'}
              </button>
            </div>
          </div>
        )}

        {error && <p className="error" role="alert">{error}</p>}
        {note && <p className="ok-note" role="status">{note}</p>}
        <div className="modal-foot">
          {editing && detail
            ? <button type="button" className="btn" onClick={() => { fill(detail); setEditing(false); setError('') }}>Cancel</button>
            : <button type="button" className="btn" onClick={onClose}>Close</button>}
          {editing
            ? <button className="pill blue" disabled={!!busy || !dirty || (id !== 'new' && !detail)}>{busy === 'save' ? 'Saving…' : 'Save'}</button>
            : <button type="button" className="pill blue" disabled={!detail} onClick={() => setEditing(true)}><Pencil size={15} /> Edit</button>}
        </div>
      </form>
      {pdf && <PdfView {...pdf} onClose={() => setPdf(null)} />}
    </Modal>
  )
}
