import { useEffect, useState, type FormEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { api } from '../api'
import { save as send } from '../outbox'
import type { Company } from '../nav'
import type { ChallanDetail, ChallanLine, Party, Project } from '../types'
import { Modal, dmy, qty, rupees, today, useApi, useWsItems } from '../ui'
import { WS_CATEGORIES } from './Challans'

type Row = Partial<Record<keyof ChallanLine, string | number | null>> & { item: string }
const blankRow = (): Row => ({ item: '', delivered: '', accepted: '', final: '' })
const n = (v: unknown) => (v === '' || v == null ? null : Number(v))

/** Add or edit a delivery challan, laid out like Vyapar's sale form: header on top, item rows below. */
export default function ChallanForm({ ws, id, companyId, onClose, onSaved }: {
  ws: string
  id: string // 'new' or a challan id
  companyId: string | null
  onClose: () => void
  onSaved: (c: ChallanDetail, print: boolean) => void
}) {
  const items = useWsItems()
  const projects = useApi<Project[]>('/projects')
  const parties = useApi<Party[]>('/parties')
  const companies = useApi<Company[]>('/companies')
  const places = useApi<string[]>(`/ws/${ws}/challan-delivery-to`)
  const cats = WS_CATEGORIES[ws]
  const [head, setHead] = useState<Record<string, string>>({ date: today() })
  const [rows, setRows] = useState<Row[]>([blankRow()])
  const [loaded, setLoaded] = useState<ChallanDetail | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (id === 'new') return
    api<ChallanDetail>(`/ws/${ws}/challans/${id}`).then((c) => {
      setLoaded(c)
      setHead(Object.fromEntries(['number', 'date', 'order_no', 'order_date', 'project_id', 'company_id',
        'billing_id', 'delivery_to', 'remark'].map((k) => [k, String(c[k as keyof ChallanDetail] ?? '')])))
      setRows(c.lines.map((l) => ({ ...l, item: l.item_name })))
    }).catch((e) => setError(e.message))
  }, [ws, id])

  const jails = (projects.data ?? []).filter((p) => p.workspaces.includes(ws))
  const billing = (parties.data ?? []).filter((p) => p.type === 'billing')
  const byName = new Map((items.data ?? []).map((i) => [i.name, i]))
  const choices = (items.data ?? []).filter((i) => i.active && cats.some(([c]) => c === i.category))
  const setH = (k: string, v: string) => setHead((h) => ({ ...h, [k]: v }))
  const setR = (i: number, k: string, v: string) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)))
  const itemOf = (r: Row) => byName.get(r.item.trim().toUpperCase())
  // each line is dry or wet (Canteen): picked by hand, else the item's own type
  const catOf = (r: Row) => (r.category as string) || cats.find(([c]) => c === itemOf(r)?.category)?.[0] || cats[0][0]
  const showSupplier = rows.some((r) => ['wet', 'vegetable'].includes(catOf(r)))
  const showDemand = cats[0][0] === 'vegetable'
  const rateOf = (r: Row) => n(r.rate) ?? itemOf(r)?.rate ?? 0
  const gstOf = (r: Row) => n(r.gst_rate) ?? itemOf(r)?.gst_rate ?? 0
  const finalOf = (r: Row) => n(r.final) ?? n(r.accepted) ?? n(r.delivered) ?? 0
  const workedCC = (r: Row) => (n(r.delivered) ?? 0) - (n(r.accepted) ?? n(r.delivered) ?? 0)
  const ccOf = (r: Row) => n(r.cc_qty) ?? workedCC(r)
  const amount = (r: Row) => finalOf(r) * rateOf(r) * (1 + gstOf(r) / 100)
  const totals = {
    delivered: rows.reduce((a, r) => a + (n(r.delivered) ?? 0) * rateOf(r), 0),
    amount: rows.reduce((a, r) => a + amount(r), 0),
    cc: rows.reduce((a, r) => a + ccOf(r) * rateOf(r), 0),
  }

  const save = async (e: FormEvent) => {
    e.preventDefault()
    const print = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('data-print') === 'yes'

    setError('')
    const used = rows.filter((r) => r.item.trim())
    const missing = used.find((r) => !itemOf(r))
    if (missing) return setError(`"${missing.item}" is not in your item list. Pick from the list or add it under Items.`)
    if (!used.length) return setError('Add at least one item')
    setBusy(true)
    try {
      const body = { ...head, company_id: head.company_id || companyId,
        lines: used.map((r) => ({ ...r, item_id: itemOf(r)!.id, category: catOf(r) })) }
      const jail = jails.find((p) => p.id === head.project_id)?.code ?? ''
      const kinds = [...new Set(used.map(catOf))].join(' + ')
      const label = `DC ${head.number || '(number given when sent)'} · ${dmy(head.date)} · ${jail} ${kinds} · ${used.length} line${used.length === 1 ? '' : 's'}`
      const saved = await send<ChallanDetail>(id === 'new' ? `/ws/${ws}/challans` : `/ws/${ws}/challans/${id}`,
        id === 'new' ? 'POST' : 'PUT', body, label, loaded?.version)
      if (saved) onSaved(saved, print)
      else onClose() // it waits on this device, or both versions show (the button at the top)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const cell = (i: number, k: keyof ChallanLine, extra: { placeholder?: string; type?: string; required?: boolean } = {}) => (
    <input value={rows[i][k] ?? ''} aria-label={`${k} row ${i + 1}`} type={extra.type ?? 'number'} step="any" min={extra.type ? undefined : 0}
      placeholder={extra.placeholder} required={extra.required} onChange={(e) => setR(i, k, e.target.value)} />
  )

  return (
    <Modal title={id === 'new' ? 'Delivery Challan' : `Delivery Challan ${loaded?.number ?? ''}`} onClose={onClose}>
      <form className="dc-form" onSubmit={save}>
        <div className="dc-head">
          <label><span>Jail *</span>
            <select required value={head.project_id ?? ''} onChange={(e) => setH('project_id', e.target.value)}>
              <option value="" disabled>Choose</option>
              {jails.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label><span>DC no</span>
            <input type="number" min={1} value={head.number ?? ''} placeholder="Next number" onChange={(e) => setH('number', e.target.value)} />
          </label>
          <label><span>Date *</span><input type="date" required value={head.date ?? ''} onChange={(e) => setH('date', e.target.value)} /></label>
          <label><span>Order no</span><input value={head.order_no ?? ''} onChange={(e) => setH('order_no', e.target.value)} /></label>
          <label><span>Order date</span><input type="date" value={head.order_date ?? ''} onChange={(e) => setH('order_date', e.target.value)} /></label>
          <label><span>Company</span>
            <select value={head.company_id || companyId || ''} onChange={(e) => setH('company_id', e.target.value)}>
              {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label><span>Delivery To</span>
            <input list="dc-places" value={head.delivery_to ?? ''} onChange={(e) => setH('delivery_to', e.target.value)} />
            <datalist id="dc-places">{places.data?.map((p) => <option key={p} value={p} />)}</datalist>
          </label>
          <label><span>Full challan in the name of</span>
            <select value={head.billing_id || billing.find((p) => p.name === 'NCCF')?.id || ''} onChange={(e) => setH('billing_id', e.target.value)}>
              {billing.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
        </div>

        <div className="scroll-x">
          <table className="table dc-lines">
            <thead>
              <tr>
                <th>#</th><th className="item-col">Item</th>{cats.length > 1 && <th>Type</th>}<th>Delivered</th><th>Accepted</th><th>Final</th><th>Unit</th>
                <th>Rate</th><th>GST %</th><th className="right">Amount</th><th className="right">CC</th><th>Purchase rate</th>
                {showSupplier && <><th>Supplier</th><th>Supplier inv</th></>}
                {showDemand && <><th>Demanded item</th><th>Demanded qty</th></>}
                <th>Remark</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const item = itemOf(r)
                const cc = ccOf(r)
                return (
                  <tr key={i}>
                    <td className="muted">{i + 1}</td>
                    <td className="item-col">
                      <input list="dc-items" value={r.item} aria-label={`Item row ${i + 1}`} placeholder="Item name"
                        onChange={(e) => setR(i, 'item', e.target.value)} />
                    </td>
                    {cats.length > 1 && (
                      <td>
                        <div className="chips flat" role="group" aria-label={`Type row ${i + 1}`}>
                          {cats.map(([v, l]) => (
                            <button type="button" key={v} className={`chip${catOf(r) === v ? ' on' : ''}`}
                              aria-pressed={catOf(r) === v} onClick={() => setR(i, 'category', v)}>{l}</button>
                          ))}
                        </div>
                      </td>
                    )}
                    <td>{cell(i, 'delivered', { required: !!r.item.trim() })}</td>
                    <td>{cell(i, 'accepted', { placeholder: String(r.delivered ?? '') || 'all' })}</td>
                    <td>{cell(i, 'final', { placeholder: String(r.accepted || r.delivered || '') })}</td>
                    <td className="muted">{item?.unit ?? ''}</td>
                    <td>{cell(i, 'rate', { placeholder: item?.rate != null ? String(item.rate) : '' })}</td>
                    <td className="narrow">{cell(i, 'gst_rate', { placeholder: item ? String(item.gst_rate) : '' })}</td>
                    <td className="right nowrap">{rupees(Math.round(amount(r) * 100) / 100)}</td>
                    <td className={`narrow${cc ? ' neg' : ''}`} title="Blank: delivered − accepted">
                      {cell(i, 'cc_qty', { placeholder: workedCC(r) ? qty(workedCC(r)) : '' })}
                    </td>
                    <td>{cell(i, 'purchase_rate')}</td>
                    {showSupplier && <><td>{cell(i, 'supplier', { type: 'text' })}</td><td>{cell(i, 'supplier_invoice', { type: 'text' })}</td></>}
                    {showDemand && <><td>{cell(i, 'demanded_item', { type: 'text' })}</td><td>{cell(i, 'demanded_qty')}</td></>}
                    <td>{cell(i, 'remark', { type: 'text' })}</td>
                    <td>
                      <button type="button" className="icon-btn" aria-label={`Remove row ${i + 1}`}
                        onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((_, j) => j !== i) : [blankRow()]))}>
                        <Trash2 size={15} />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={cats.length > 1 ? 3 : 2}>
                  <button type="button" className="btn" onClick={() => setRows((rs) => [...rs, blankRow()])}><Plus size={14} /> Add row</button>
                </td>
                <td colSpan={6} className="right muted">Delivered {rupees(Math.round(totals.delivered))} · Total with GST</td>
                <td className="right nowrap"><b>{rupees(Math.round(totals.amount * 100) / 100)}</b></td>
                <td className="right neg nowrap">{totals.cc ? rupees(Math.round(totals.cc * 100) / 100) : ''}</td>
                <td colSpan={10} />
              </tr>
            </tfoot>
          </table>
          <datalist id="dc-items">{choices.map((i) => <option key={i.id} value={i.name} />)}</datalist>
        </div>

        <label className="dc-remark"><span>Remark</span>
          <textarea rows={2} value={head.remark ?? ''} onChange={(e) => setH('remark', e.target.value)} />
        </label>
        {loaded && (
          <p className="muted">
            Prints as 1 {loaded.billing ?? 'NCCF'} challan + {loaded.challan_count.final - 1} {loaded.company} challans
            (final qty) or + {loaded.challan_count.delivered - 1} (delivered qty), each at most ₹99,997 with GST.
          </p>
        )}
        {error && <p className="error" role="alert">{error}</p>}
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn" data-print="yes" disabled={busy}>Save &amp; Print</button>
          <button className="pill blue" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  )
}
