import { useEffect, useState, type FormEvent } from 'react'
import { useOutletContext } from 'react-router-dom'
import { FileSpreadsheet, Plus, Printer, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import type { Company, Ctx } from '../nav'
import type { Fund, Item, Party, PaymentIn as Payment, PickDC, Project, SaleInvoice, SaleInvoiceDetail } from '../types'
import { Modal, dmy, monthName, rupees, today, useApi } from '../ui'
import { DocPrint, ItemLines, blankLine, toRows, useLines, type LineRow } from './Docs'
import { useMonth } from './Money'

type Kind = 'invoice' | 'return'
const round2 = (n: number) => Math.round(n * 100) / 100
const sum = <T,>(rows: T[], f: (r: T) => number) => round2(rows.reduce((a, r) => a + f(r), 0))

export const SaleInvoices = () => <Sales kind="invoice" />
export const SaleReturns = () => <Sales kind="return" />

/** Sale invoices built from DCs (with Raghav's share and what is to be returned, as on the OVERALL
 *  sheet), or sale returns / credit notes against them. */
function Sales({ kind }: { kind: Kind }) {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const m = useMonth(`/ws/${ws}/sale-months?kind=${kind}`)
  const parties = useApi<Party[]>('/parties')
  const [billing, setBilling] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [printing, setPrinting] = useState<string | null>(null)
  const [error, setError] = useState('')
  const q = new URLSearchParams({ kind, ...(m.month && { month: m.month }), ...(billing && { billing_id: billing }) }).toString()
  const list = useApi<SaleInvoice[]>(m.ready ? `/ws/${ws}/sale-invoices?${q}` : null)
  const rows = list.data ?? []
  const reload = () => Promise.all([list.reload(), m.reload()])
  const inv = kind === 'invoice'
  const remove = async (s: SaleInvoice) => {
    if (!confirm(`Delete ${inv ? 'invoice' : 'credit note'} ${s.number}?`)) return
    await api(`/ws/${ws}/sale-invoices/${s.id}`, { method: 'DELETE' }).then(reload).catch((e) => setError(e.message))
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>{inv ? 'Sale Invoices' : 'Sale Return / Cr. Note'}</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/ws/${ws}/sale-invoices-export?${q}`,
            `${inv ? 'Sale invoices' : 'Sale returns'} ${m.month ? monthName(m.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> {inv ? 'Add Sale' : 'Add Credit Note'}</button>
        </div>
      </div>
      <div className="form-row filters">
        {m.select}
        <select aria-label="Billed to" value={billing} onChange={(e) => setBilling(e.target.value)}>
          <option value="">All billing parties</option>
          {parties.data?.filter((p) => p.type === 'billing').map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>
      {(error || list.error) && <p className="error" role="alert">{error || list.error}</p>}

      {inv ? (
        <div className="grid-4">
          <div className="card"><div className="card-label">Amount {m.month && `in ${monthName(m.month)}`} (GST extra)</div>
            <div className="tile-value">{rupees(sum(rows, (r) => r.taxable))}</div></div>
          <div className="card"><div className="card-label">Raghav invoice (after the billing party's share)</div>
            <div className="tile-value">{rupees(sum(rows, (r) => r.raghav))}</div></div>
          <div className="card"><div className="card-label">To be returned</div>
            <div className="tile-value neg">{rupees(sum(rows, (r) => r.to_return))}</div></div>
          <div className="card"><div className="card-label">Not yet received</div>
            <div className="tile-value neg">{rupees(sum(rows, (r) => r.balance ?? 0))}</div></div>
        </div>
      ) : (
        <div className="grid-4">
          <div className="card"><div className="card-label">Credit notes {m.month && `in ${monthName(m.month)}`}</div>
            <div className="tile-value">{rupees(sum(rows, (r) => r.total))}</div></div>
        </div>
      )}

      <div className="card scroll-x">
        <table className="table hover">
          <thead>
            {inv ? (
              <tr><th>Date</th><th>Invoice no</th><th>Billed to</th><th>Jail</th><th className="right">DCs</th>
                <th className="right">Amount</th><th className="right">GST</th><th className="right">Total</th>
                <th className="right">Raghav invoice</th><th className="right">To be returned</th><th className="right">Raghav net</th>
                <th className="right">Balance</th><th /></tr>
            ) : (
              <tr><th>Date</th><th>Credit note no</th><th>Billed to</th><th>Against invoice</th>
                <th className="right">Amount</th><th className="right">GST</th><th className="right">Total</th><th /></tr>
            )}
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id} onClick={() => setEditing(s.id)}>
                <td>{dmy(s.date)}</td><td>{s.number}</td><td>{s.billing}</td>
                {inv ? <><td>{s.jail}</td><td className="right">{s.dc_count}</td></> : <td>{s.against}</td>}
                <td className="right nowrap">{rupees(s.taxable)}</td><td className="right nowrap">{rupees(s.gst)}</td>
                <td className="right nowrap">{rupees(s.total)}</td>
                {inv && <>
                  <td className="right nowrap">{rupees(s.raghav)}</td><td className="right nowrap">{rupees(s.to_return)}</td>
                  <td className="right nowrap">{rupees(s.net)}</td>
                  <td className={`right nowrap${(s.balance ?? 0) > 0 ? ' neg' : ''}`}>{rupees(s.balance)}</td>
                </>}
                <td className="right nowrap" onClick={(e) => e.stopPropagation()}>
                  <button className="icon-btn" title="Print" aria-label={`Print ${s.number}`} onClick={() => setPrinting(s.id)}><Printer size={15} /></button>
                  <button className="icon-btn" title="Delete" aria-label={`Delete ${s.number}`} onClick={() => remove(s)}><Trash2 size={15} /></button>
                </td>
              </tr>
            ))}
            {list.data && !rows.length && <tr><td colSpan={13} className="muted">Nothing here yet.</td></tr>}
          </tbody>
          {inv && rows.length > 1 && (
            <tfoot>
              <tr><td colSpan={5} className="right"><b>Total</b></td>
                {(['taxable', 'gst', 'total', 'raghav', 'to_return', 'net', 'balance'] as const).map((k) => (
                  <td key={k} className="right nowrap"><b>{rupees(sum(rows, (r) => r[k] ?? 0))}</b></td>
                ))}<td /></tr>
            </tfoot>
          )}
        </table>
      </div>
      {editing && <SaleForm ws={ws} kind={kind} id={editing} onClose={() => setEditing(null)}
        onSaved={() => { setEditing(null); reload() }} />}
      {printing && <SalePrint ws={ws} id={printing} onClose={() => setPrinting(null)} />}
    </div>
  )
}

function SalePrint({ ws, id, onClose }: { ws: string; id: string; onClose: () => void }) {
  const d = useApi<SaleInvoiceDetail>(`/ws/${ws}/sale-invoices/${id}`).data
  if (!d) return null
  const inv = d.kind === 'invoice'
  return (
    <DocPrint title={inv ? 'Tax Invoice' : 'Credit Note'} from={d.company ?? ''} fileName={d.number.replace(/[\\/:*?"<>|]/g, '-')}
      to={{ label: 'Billed to', name: d.billing ?? '', address: d.billing_address, gstin: d.billing_gstin }}
      meta={[[inv ? 'Invoice no' : 'Credit note no', d.number], ['Date', dmy(d.date)],
        ...(d.jail ? [['Jail', d.jail] as [string, string]] : []), ...(d.against ? [['Against invoice', d.against] as [string, string]] : [])]}
      lines={d.lines}
      totals={[['Taxable', d.taxable], ['GST', d.gst], ...(d.round_off ? [['Round off', d.round_off] as [string, number]] : []), ['Total', d.total]]}
      note={inv && d.challans.length ? `DCs: ${d.challans.map((c) => c.number).join(', ')}` : undefined} onClose={onClose} />
  )
}

/** Vyapar-style sale form. An invoice ticks the month's DCs and fills its lines from their final quantities. */
function SaleForm({ ws, kind, id, onClose, onSaved }: {
  ws: string; kind: Kind; id: string; onClose: () => void; onSaved: () => void
}) {
  const { company } = useOutletContext<Ctx>()
  const items = useApi<Item[]>('/items')
  const parties = useApi<Party[]>('/parties')
  const companies = useApi<Company[]>('/companies')
  const jails = useApi<Project[]>('/projects')
  const dcMonths = useApi<string[]>(kind === 'invoice' ? `/ws/${ws}/challan-months` : null)
  const [head, setHead] = useState<Record<string, string>>({ date: today(), share_pct: '6', return_pct: '12' })
  const [rows, setRows] = useState<LineRow[]>([blankLine()])
  const [picked, setPicked] = useState<string[]>([])
  const [dcMonth, setDcMonth] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const inv = kind === 'invoice'
  const billingParties = parties.data?.filter((p) => p.type === 'billing') ?? []
  const billingId = head.billing_id || billingParties.find((p) => p.name === 'NCCF')?.id || ''
  const month = dcMonth ?? (id === 'new' ? dcMonths.data?.[0] : head.date?.slice(0, 7)) ?? ''
  const dcs = useApi<PickDC[]>(inv && month ? `/ws/${ws}/invoice-challans?month=${month}` : null)
  const invoices = useApi<SaleInvoice[]>(!inv && billingId ? `/ws/${ws}/sale-invoices?kind=invoice&billing_id=${billingId}` : null)
  const lines = useLines(rows, items.data)
  const setH = (k: string, v: string) => setHead((h) => ({ ...h, [k]: v }))

  useEffect(() => {
    if (id === 'new') return
    api<SaleInvoiceDetail>(`/ws/${ws}/sale-invoices/${id}`).then((d) => {
      setHead({ number: d.number, date: d.date, billing_id: d.billing_id, company_id: d.company_id, project_id: d.project_id ?? '',
        against_id: d.against_id ?? '', share_pct: String(d.share_pct), return_pct: String(d.return_pct),
        round_off: d.round_off ? String(d.round_off) : '', remark: d.remark ?? '' })
      setRows(toRows(d.lines))
      setPicked(d.challans.map((c) => c.id))
    }).catch((e) => setError(e.message))
  }, [ws, id])
  useEffect(() => { // suggest the billing party's next number
    if (id !== 'new' || !billingId) return
    api<{ number: string }>(`/ws/${ws}/sale-invoice-number?kind=${kind}&billing_id=${billingId}`)
      .then((r) => setHead((h) => (h.number ? h : { ...h, number: r.number }))).catch(() => {})
  }, [ws, id, kind, billingId])

  const fill = async () => {
    if (!picked.length) return setError('Tick the DCs to bill first')
    setError('')
    const got = await api<{ item_name: string; qty: number; rate: number; gst_rate: number }[]>(
      `/ws/${ws}/invoice-challans/lines?${picked.map((p) => `ids=${p}`).join('&')}`).catch((e) => setError(e.message))
    if (got) setRows(got.map((l) => ({ item: l.item_name, qty: String(l.qty), rate: String(l.rate), gst_rate: String(l.gst_rate) })))
  }
  const toggle = (dc: string) => setPicked((p) => (p.includes(dc) ? p.filter((x) => x !== dc) : [...p, dc]))
  const free = (dcs.data ?? []).filter((d) => !d.invoice_id || d.invoice_id === id)
  const pickedValue = round2((dcs.data ?? []).filter((d) => picked.includes(d.id)).reduce((a, d) => a + d.final_value, 0))

  const save = async (e: FormEvent) => {
    e.preventDefault()
    const p = lines.payload()
    if ('error' in p) return setError(p.error)
    setBusy(true)
    setError('')
    try {
      await api(id === 'new' ? `/ws/${ws}/sale-invoices` : `/ws/${ws}/sale-invoices/${id}`, {
        method: id === 'new' ? 'POST' : 'PUT',
        body: JSON.stringify({ ...head, kind, billing_id: billingId, company_id: head.company_id || company?.id,
          round_off: head.round_off || 0, share_pct: head.share_pct || 0, return_pct: head.return_pct || 0,
          challan_ids: inv ? picked : [], ...p }),
      })
      onSaved()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const share = round2(lines.taxable * Number(head.share_pct || 0) / 100)
  const toReturn = round2(lines.taxable * Number(head.return_pct || 0) / 100)

  return (
    <Modal title={`${inv ? 'Sale Invoice' : 'Credit Note'}${head.number && id !== 'new' ? ` ${head.number}` : ''}`} onClose={onClose}>
      <form className="dc-form" onSubmit={save}>
        <div className="dc-head">
          <label><span>Billed to *</span>
            <select required value={billingId} onChange={(e) => setH('billing_id', e.target.value)}>
              {billingParties.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label><span>{inv ? 'Invoice no *' : 'Credit note no *'}</span>
            <input required value={head.number ?? ''} placeholder="Nccf/26-27/01305" onChange={(e) => setH('number', e.target.value)} /></label>
          <label><span>Date *</span><input type="date" required value={head.date ?? ''} onChange={(e) => setH('date', e.target.value)} /></label>
          <label><span>From</span>
            <select value={head.company_id || company?.id || ''} onChange={(e) => setH('company_id', e.target.value)}>
              {companies.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label><span>Jail</span>
            <select value={head.project_id ?? ''} onChange={(e) => setH('project_id', e.target.value)}>
              <option value="">—</option>
              {jails.data?.filter((j) => j.workspaces.includes(ws)).map((j) => <option key={j.id} value={j.id}>{j.name}</option>)}
            </select>
          </label>
          {inv ? <>
            <label><span>Billing party's share %</span><input type="number" step="any" min={0} max={100} value={head.share_pct ?? ''}
              onChange={(e) => setH('share_pct', e.target.value)} /></label>
            <label><span>To be returned %</span><input type="number" step="any" min={0} max={100} value={head.return_pct ?? ''}
              onChange={(e) => setH('return_pct', e.target.value)} /></label>
          </> : (
            <label><span>Against invoice</span>
              <select value={head.against_id ?? ''} onChange={(e) => setH('against_id', e.target.value)}>
                <option value="">—</option>
                {invoices.data?.map((i) => <option key={i.id} value={i.id}>{i.number} · {dmy(i.date)} · {rupees(i.total)}</option>)}
              </select>
            </label>
          )}
        </div>

        {inv && (
          <div className="card">
            <div className="form-row">
              <b>DCs to bill</b>
              <select aria-label="DC month" value={month} onChange={(e) => setDcMonth(e.target.value)}>
                {dcMonths.data?.map((x) => <option key={x} value={x}>{monthName(x)}</option>)}
              </select>
              <button type="button" className="btn" onClick={() => setPicked((p) => [...new Set([...p, ...free.map((d) => d.id)])])}>Tick all</button>
              <button type="button" className="btn" onClick={() => setPicked([])}>Clear</button>
              <span className="muted">{picked.length} ticked · {rupees(pickedValue)} final value</span>
              <span className="spacer" />
              <button type="button" className="pill blue" onClick={fill}>Fill lines from ticked DCs</button>
            </div>
            <div className="dc-picks">
              {dcs.data?.map((d) => {
                const other = d.invoice_id && d.invoice_id !== id
                return (
                  <label key={d.id} className={other ? 'muted' : ''} title={other ? `On invoice ${d.invoice}` : ''}>
                    <input type="checkbox" disabled={!!other} checked={picked.includes(d.id)} onChange={() => toggle(d.id)} />
                    DC {d.number} · {dmy(d.date)} · {d.jail} {d.category} · {rupees(d.final_value)}
                    {other && <small className="tag">{d.invoice}</small>}
                  </label>
                )
              })}
              {dcs.data && !dcs.data.length && <span className="muted">No DCs in this month.</span>}
            </div>
          </div>
        )}

        <ItemLines rows={rows} setRows={setRows} items={items.data} lines={lines}
          roundOff={head.round_off} setRoundOff={(v) => setH('round_off', v)} />
        {inv && (
          <p className="muted">
            Amount {rupees(lines.taxable)} · Raghav invoice {rupees(round2(lines.taxable - share))} ·
            to be returned {rupees(toReturn)} · Raghav net {rupees(round2(lines.taxable - share - toReturn))}
          </p>
        )}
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

// ---- payment-in ----

/** Cheques from NCCF / M.P. Bhutada, each settling invoices less TDS and GST deducted. */
export function PaymentIn() {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const m = useMonth(`/ws/${ws}/payment-in-months`)
  const [editing, setEditing] = useState<string | null>(null)
  const [error, setError] = useState('')
  const q = m.month ? `?month=${m.month}` : ''
  const list = useApi<Payment[]>(m.ready ? `/ws/${ws}/payments-in${q}` : null)
  const rows = list.data ?? []
  const reload = () => Promise.all([list.reload(), m.reload()])
  const remove = async (p: Payment) => {
    if (!confirm(`Delete the payment of ${dmy(p.date)}${p.fund ? ` and its receipt in ${p.fund}` : ''}?`)) return
    await api(`/ws/${ws}/payments-in/${p.id}`, { method: 'DELETE' }).then(reload).catch((e) => setError(e.message))
  }
  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Payment-In</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/ws/${ws}/payments-in-export${q}`,
            `Payment-in ${m.month ? monthName(m.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Payment-In</button>
        </div>
      </div>
      <div className="form-row filters">{m.select}</div>
      {(error || list.error) && <p className="error" role="alert">{error || list.error}</p>}
      <div className="grid-4">
        <div className="card"><div className="card-label">Invoices settled</div><div className="tile-value">{rupees(sum(rows, (r) => r.amount))}</div></div>
        <div className="card"><div className="card-label">TDS</div><div className="tile-value neg">{rupees(sum(rows, (r) => r.tds))}</div></div>
        <div className="card"><div className="card-label">GST deducted</div><div className="tile-value neg">{rupees(sum(rows, (r) => r.gst))}</div></div>
        <div className="card"><div className="card-label">Cheques received</div><div className="tile-value pos">{rupees(sum(rows, (r) => r.cheque))}</div></div>
      </div>
      <div className="card scroll-x">
        <table className="table hover">
          <thead>
            <tr><th>Date</th><th>From</th><th>Cheque / UTR</th><th>Into</th><th>Invoices</th><th className="right">Amount</th>
              <th className="right">TDS</th><th className="right">GST</th><th className="right">Cheque amount</th><th /></tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.id} onClick={() => setEditing(p.id)}>
                <td>{dmy(p.date)}</td><td>{p.billing}</td><td>{[p.mode, p.ref_no].filter(Boolean).join(' ')}</td>
                <td>{p.fund ?? <span className="muted">on the payment sheet</span>}</td>
                <td>{p.lines.map((l) => l.invoice_no).join(', ')}</td>
                <td className="right nowrap">{rupees(p.amount)}</td><td className="right nowrap">{rupees(p.tds)}</td>
                <td className="right nowrap">{rupees(p.gst)}</td><td className="right nowrap"><b>{rupees(p.cheque)}</b></td>
                <td className="right" onClick={(e) => e.stopPropagation()}>
                  <button className="icon-btn" title="Delete" aria-label={`Delete payment of ${dmy(p.date)}`} onClick={() => remove(p)}><Trash2 size={15} /></button>
                </td>
              </tr>
            ))}
            {list.data && !rows.length && <tr><td colSpan={10} className="muted">No payments received here yet.</td></tr>}
          </tbody>
        </table>
      </div>
      {editing && <PaymentForm ws={ws} id={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />}
    </div>
  )
}

type PayRow = { invoice: string; amount: string; tds: string; gst: string }
const blankPay = (): PayRow => ({ invoice: '', amount: '', tds: '', gst: '' })

function PaymentForm({ ws, id, onClose, onSaved }: { ws: string; id: string; onClose: () => void; onSaved: () => void }) {
  const parties = useApi<Party[]>('/parties')
  const funds = useApi<Fund[]>('/funds')
  const [head, setHead] = useState<Record<string, string>>({ date: today(), mode: 'CHEQUE' })
  const [rows, setRows] = useState<PayRow[]>([blankPay()])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const billingParties = parties.data?.filter((p) => p.type === 'billing') ?? []
  const billingId = head.billing_id || billingParties.find((p) => p.name === 'NCCF')?.id || ''
  const invoices = useApi<SaleInvoice[]>(billingId ? `/ws/${ws}/sale-invoices?kind=invoice&billing_id=${billingId}` : null)
  const byNo = new Map((invoices.data ?? []).map((i) => [i.number.toLowerCase(), i]))
  const setH = (k: string, v: string) => setHead((h) => ({ ...h, [k]: v }))
  const setR = (i: number, k: keyof PayRow, v: string) => setRows((rs) => rs.map((r, j) => {
    if (j !== i) return r
    const next = { ...r, [k]: v }
    const found = k === 'invoice' && byNo.get(v.trim().toLowerCase())
    return found && !r.amount ? { ...next, amount: String(found.balance ?? found.total) } : next // fill what is still due
  }))
  const cheque = (r: PayRow) => round2(Number(r.amount) - Number(r.tds) - Number(r.gst))
  const used = rows.filter((r) => r.invoice.trim())

  useEffect(() => {
    if (id === 'new') return
    api<Payment>(`/ws/${ws}/payments-in/${id}`).then((p) => {
      setHead({ date: p.date, billing_id: p.billing_id, fund_id: p.fund_id ?? '', mode: p.mode ?? '', ref_no: p.ref_no ?? '', remark: p.remark ?? '' })
      setRows(p.lines.map((l) => ({ invoice: l.invoice_no, amount: String(l.amount), tds: String(l.tds), gst: String(l.gst) })))
    }).catch((e) => setError(e.message))
  }, [ws, id])

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (!used.length) return setError('Add the invoices this payment settles')
    setBusy(true)
    setError('')
    try {
      await api(id === 'new' ? `/ws/${ws}/payments-in` : `/ws/${ws}/payments-in/${id}`, {
        method: id === 'new' ? 'POST' : 'PUT',
        body: JSON.stringify({ ...head, billing_id: billingId, lines: used.map((r) => {
          const found = byNo.get(r.invoice.trim().toLowerCase())
          return { invoice_id: found?.id ?? null, invoice_no: r.invoice.trim(), amount: r.amount, tds: r.tds || 0, gst: r.gst || 0 }
        }) }),
      })
      onSaved()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Payment-In" onClose={onClose}>
      <form className="dc-form" onSubmit={save}>
        <div className="dc-head">
          <label><span>Received from *</span>
            <select required value={billingId} onChange={(e) => setH('billing_id', e.target.value)}>
              {billingParties.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label><span>Date *</span><input type="date" required value={head.date ?? ''} onChange={(e) => setH('date', e.target.value)} /></label>
          <label><span>Mode</span>
            <select value={head.mode ?? ''} onChange={(e) => setH('mode', e.target.value)}>
              {['CHEQUE', 'NEFT', 'RTGS', 'IMPS', 'UPI'].map((x) => <option key={x}>{x}</option>)}
            </select>
          </label>
          <label><span>Cheque / UTR no</span><input value={head.ref_no ?? ''} onChange={(e) => setH('ref_no', e.target.value)} /></label>
          <label><span>Deposited into</span>
            <select value={head.fund_id ?? ''} onChange={(e) => setH('fund_id', e.target.value)}>
              <option value="">Already on the payment sheet</option>
              {funds.data?.filter((f) => f.kind === 'bank').map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
          </label>
        </div>
        <div className="scroll-x">
          <table className="table dc-lines">
            <thead>
              <tr><th>#</th><th className="item-col">Invoice no</th><th>Amount</th><th>TDS</th><th>GST</th>
                <th className="right">Cheque amount</th><th /></tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="muted">{i + 1}</td>
                  <td className="item-col"><input list="pay-invoices" value={r.invoice} aria-label={`Invoice row ${i + 1}`}
                    onChange={(e) => setR(i, 'invoice', e.target.value)} />
                    {r.invoice.trim() && !byNo.get(r.invoice.trim().toLowerCase()) && <small className="tag">not in the app</small>}</td>
                  {(['amount', 'tds', 'gst'] as const).map((k) => (
                    <td key={k}><input type="number" step="any" min={0} required={k === 'amount' && !!r.invoice.trim()} value={r[k]}
                      aria-label={`${k.toUpperCase()} row ${i + 1}`} onChange={(e) => setR(i, k, e.target.value)} /></td>
                  ))}
                  <td className="right nowrap">{rupees(cheque(r))}</td>
                  <td><button type="button" className="icon-btn" aria-label={`Remove row ${i + 1}`}
                    onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((_, j) => j !== i) : [blankPay()]))}><Trash2 size={15} /></button></td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={2}><button type="button" className="btn" onClick={() => setRows((rs) => [...rs, blankPay()])}><Plus size={14} /> Add row</button></td>
                <td colSpan={3} className="right muted">Cheque total</td>
                <td className="right nowrap"><b>{rupees(sum(used, cheque))}</b></td><td />
              </tr>
            </tfoot>
          </table>
          <datalist id="pay-invoices">
            {invoices.data?.filter((i) => (i.balance ?? 0) > 0).map((i) => (
              <option key={i.id} value={i.number}>{`${dmy(i.date)} · due ${rupees(i.balance)}`}</option>
            ))}
          </datalist>
        </div>
        <p className="muted">Cheque amount = amount − TDS − GST. An invoice from before the app can be typed by its number.</p>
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

// ---- export to Vyapar ----

const VYAPAR_FILES: [string, string][] = [
  ['sales', 'Sale invoices'], ['sale-returns', 'Sale returns'], ['purchases', 'Purchase bills'], ['purchase-returns', 'Purchase returns'],
]

/** One Excel file per kind of bill and month, one row per item line. */
export function ExportVyapar() {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const [month, setMonth] = useState(today().slice(0, 7))
  const [error, setError] = useState('')
  return (
    <div className="page">
      <div className="page-head"><h1>Export to Vyapar</h1></div>
      <div className="card">
        <div className="form-row">
          <label>Month <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} /></label>
        </div>
        <p className="muted">
          {workspace.label}: each file has one row per item line: bill no, date (DD-MM-YYYY), party, GST ledger, item, qty, rate,
          amount, GSTIN, place of supply, CGST / SGST / IGST and total. Vyapar itself imports only items and parties,
          so enter these in Vyapar in the same order; the layout is the one Vyapar TaxOne uploads to Tally.
        </p>
        <div className="form-row">
          {VYAPAR_FILES.map(([what, label]) => (
            <button key={what} className="btn" onClick={() => download(`/ws/${ws}/vyapar-export?what=${what}${month ? `&month=${month}` : ''}`,
              `Vyapar ${label} ${month ? monthName(month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
              <FileSpreadsheet size={15} /> {label}
            </button>
          ))}
        </div>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    </div>
  )
}
