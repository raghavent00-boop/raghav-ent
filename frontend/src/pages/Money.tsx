import { useState, type ReactNode } from 'react'
import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import { FileSpreadsheet, Paperclip, Pencil, Plus, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import { save as send } from '../outbox'
import { WORKSPACES, type Company, type Ctx } from '../nav'
import type { Entry, EntryKind, Fund, Ledger, Party, Pending, Project, PurchaseBill } from '../types'
import { EditForm, dmy, monthName, rupees, today, useApi, type Field } from '../ui'

export const EXPENSE_TYPES: [string, string][] = [
  ['transport', 'Transport'], ['hamali', 'Hamali'], ['porter', 'Porter'], ['diesel', 'Diesel / petrol'],
  ['courier', 'Courier'], ['stationery', 'Stationery'], ['petty', 'Petty'], ['other', 'Other'],
]
const DELIVERY: [string, string][] = [['', '—'], ['bus', 'Bus'], ['tempo', 'Tempo'], ['parcel', 'Parcel'], ['self', 'Self']]
const MODES = ['NEFT', 'RTGS', 'IMPS', 'UPI', 'CASH', 'CHEQUE']
const KIND_NAME: Record<EntryKind, string> = { payment: 'Payment', expense: 'Expense', receipt: 'Deposit', transfer: 'Transfer' }
const WS_OPTIONS: [string, string][] = [['', 'None / all'],
  ...WORKSPACES.filter((w) => w.id !== 'overall').map((w): [string, string] => [w.id, w.label])]
const typeName = (t: string | null) => EXPENSE_TYPES.find(([v]) => v === t)?.[1] ?? ''
const wsName = (id: string | null) => WORKSPACES.find((w) => w.id === id)?.label ?? ''
const query = (o: Record<string, string | false | undefined>) =>
  new URLSearchParams(Object.entries(o).filter((kv): kv is [string, string] => !!kv[1])).toString()

/** Month picker over the months a list has; starts on the newest. */
export function useMonth(path: string) {
  const months = useApi<string[]>(path)
  const [month, setMonth] = useState<string | null>(null)
  const m = month ?? months.data?.[0] ?? ''
  const select = (
    <select aria-label="Month" value={m} onChange={(e) => setMonth(e.target.value)}>
      <option value="">All months</option>
      {months.data?.map((x) => <option key={x} value={x}>{monthName(x)}</option>)}
    </select>
  )
  return { ready: months.data != null, month: m, select, reload: months.reload }
}

type Editing = { kind: EntryKind; entry?: Entry; preset?: Partial<Entry> }

/** Add or edit one entry; the fields follow its kind (and an expense's type, for transport). */
function EntryForm({ editing, people = [], onClose, onSaved }: {
  editing: Editing; people?: string[]; onClose: () => void; onSaved: () => void
}) {
  const { workspace, company } = useOutletContext<Ctx>()
  const { kind, entry, preset } = editing
  const funds = useApi<Fund[]>('/funds')
  const parties = useApi<Party[]>('/parties')
  const projects = useApi<Project[]>('/projects')
  const bills = useApi<PurchaseBill[]>(kind === 'payment' ? `/ws/${workspace.id}/purchase-bills` : null)
  if (!funds.data || !parties.data || !projects.data || (kind === 'payment' && !bills.data)) return null

  const transport = (entry ?? preset)?.expense_type === 'transport'
  const fundOpts = funds.data.filter((f) => f.active || f.id === entry?.fund_id || f.id === entry?.to_fund_id)
    .map((f): [string, string] => [f.id, f.name])
  const bank = funds.data.find((f) => f.kind === 'bank' && f.company_id === company?.id) ?? funds.data[0]
  const petty = funds.data.find((f) => f.kind === 'cash')
  const vendors = parties.data.filter((p) => p.type === 'vendor')
  const jails: [string, string][] = [['', '—'], ...projects.data.map((p): [string, string] => [p.id, p.name])]
  const billOpts: [string, string][] = [['', '—'], ...(bills.data ?? [])
    .filter((b) => b.balance > 0 || b.id === entry?.bill_id)
    .map((b): [string, string] => [b.id, `${b.vendor} · bill ${b.bill_no} · ${dmy(b.date)} · due ${rupees(b.balance)}`])]
  const f = (key: string, label: string, extra: Partial<Field> = {}): Field => ({ key, label, ...extra })
  const date = f('date', 'Date', { type: 'date', required: true })
  const amount = f('amount', transport ? 'Cost ₹' : 'Amount ₹', { type: 'number', step: '0.01', required: true })
  const mode = f('mode', 'Mode', { suggestions: MODES })
  const ws = f('workspace', 'Workspace', { type: 'select', options: WS_OPTIONS })
  const remark = f('remark', 'Remark', { type: 'textarea' })
  const attach = f('attachment', 'Bill / photo', { type: 'file', wide: true })
  const fields: Record<EntryKind, Field[]> = {
    payment: [
      date, f('fund_id', 'Paid from', { type: 'select', options: fundOpts }),
      f('party_id', 'Vendor', { type: 'select', options: [['', '— not a vendor —'], ...vendors.map((p): [string, string] => [p.id, p.name])] }),
      f('name', 'Paid to (if not a vendor)'), amount, mode, f('ref_no', 'UTR / cheque no'),
      f('bill_id', 'Against bill', { type: 'select', options: billOpts, wide: true }),
      f('against', 'Against / for', { placeholder: 'BANANA, all bills clear till 25/09' }), f('bill_no', 'Bill no (as written)'),
      ws, remark, attach,
    ],
    expense: [
      date, f('expense_type', 'Type', { type: 'select', options: EXPENSE_TYPES }), amount,
      f('fund_id', 'Paid from', { type: 'select', options: fundOpts }),
      f('name', transport ? 'Assigned to' : 'Paid to'), f('against', transport ? 'Particulars' : 'For / description'),
      ...(transport ? [f('delivery_type', 'Delivery by', { type: 'select', options: DELIVERY }), f('items', 'Items'),
        f('qty', 'Qty', { placeholder: '12 bags' }), f('time', 'Time', { placeholder: '10:30' })] : []),
      f('ordered_by', 'Who ordered', { suggestions: ['Kunal sir', ...people] }),
      f('given_by', 'Who gave the money', { suggestions: ['Vinay', ...people] }),
      mode, f('ref_no', 'Ref no'), f('project_id', 'Jail', { type: 'select', options: jails }),
      f('challan_no', 'DC no', { type: 'number' }), ws, remark, attach,
    ],
    receipt: [
      date, f('fund_id', 'Into', { type: 'select', options: fundOpts }), f('name', 'Received from', { required: true }),
      amount, mode, f('ref_no', 'UTR / ref no'), f('against', 'For'), ws, remark,
    ],
    transfer: [
      date, f('fund_id', 'From', { type: 'select', options: fundOpts }), f('to_fund_id', 'To', { type: 'select', options: fundOpts }),
      amount, f('name', 'Through (person)'), mode, f('ref_no', 'UTR / ref no'), remark,
    ],
  }
  const from = preset?.fund_id ?? (kind === 'expense' ? petty?.id ?? bank.id : bank.id)
  const initial = entry ?? {
    date: today(), kind, fund_id: from,
    to_fund_id: kind === 'transfer' ? [petty?.id, bank.id, ...fundOpts.map(([id]) => id)].find((id) => id && id !== from) : null,
    expense_type: kind === 'expense' ? 'other' : null,
    workspace: kind === 'payment' || kind === 'expense' ? workspace.id : '',
    ...preset,
  }
  const save = async (v: Record<string, unknown>) => {
    // the bill list shows this workspace's bills
    const body = { ...v, kind, ...(v.bill_id && !v.workspace ? { workspace: workspace.id } : {}) }
    const who = String(v.name ?? '') || vendors.find((p) => p.id === v.party_id)?.name || ''
    await send(entry ? `/entries/${entry.id}` : '/entries', entry ? 'PUT' : 'POST', body,
      `${title} ${rupees(Number(v.amount))} · ${dmy(String(v.date))}${who ? ` · ${who}` : ''}`, entry?.version)
    onSaved()
  }
  const title = transport ? 'Transport' : KIND_NAME[kind]
  return <EditForm title={`${entry ? 'Edit' : 'Add'} ${title}`} fields={fields[kind]} initial={initial} onSave={save} onClose={onClose} />
}

type Col = [string, (e: Entry) => ReactNode, string?] // header, cell, class

function EntryTable({ rows, cols, onEdit, onChanged, empty, head, foot }: {
  rows: Entry[]; cols: Col[]; onEdit: (e: Entry) => void; onChanged: () => void; empty: string
  head?: ReactNode; foot?: ReactNode
}) {
  const [error, setError] = useState('')
  const remove = async (e: Entry) => {
    if (!confirm(`Delete this ${KIND_NAME[e.kind].toLowerCase()} of ${rupees(e.amount)} on ${dmy(e.date)}${e.name ? ` (${e.name})` : ''}?`)) return
    await api(`/entries/${e.id}`, { method: 'DELETE' }).then(onChanged).catch((x) => setError(x.message))
  }
  return (
    <div className="card scroll-x">
      {error && <p className="error" role="alert">{error}</p>}
      <table className="table hover">
        <thead><tr>{cols.map(([h, , c]) => <th key={h} className={c}>{h}</th>)}<th /></tr></thead>
        <tbody>
          {head}
          {rows.map((e) => (
            <tr key={e.id} onClick={() => onEdit(e)}>
              {cols.map(([h, cell, c]) => <td key={h} className={c}>{cell(e)}</td>)}
              <td className="right nowrap" onClick={(x) => x.stopPropagation()}>
                {e.attachment && (
                  <button className="icon-btn" title="Attached bill" aria-label={`Attached file of ${dmy(e.date)}`}
                    onClick={() => download(`/attachments/${e.attachment}`, e.attachment!)}><Paperclip size={15} /></button>
                )}
                <button className="icon-btn" title="Delete" aria-label={`Delete entry of ${dmy(e.date)}`} onClick={() => remove(e)}>
                  <Trash2 size={15} />
                </button>
              </td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={cols.length + 1} className="muted">{empty}</td></tr>}
        </tbody>
        {foot}
      </table>
    </div>
  )
}

const C: Record<string, Col> = {
  date: ['Date', (e) => dmy(e.date), 'nowrap'],
  to: ['Paid to', (e) => e.party ?? e.name],
  fund: ['Fund', (e) => e.fund],
  amount: ['Amount', (e) => rupees(e.amount), 'right nowrap'],
  mode: ['Mode', (e) => e.mode],
  ref: ['UTR / ref', (e) => e.ref_no],
  against: ['Against', (e) => e.against],
  bill: ['Bill', (e) => e.bill_no && `${e.bill_no}${e.bill_date ? ` · ${dmy(e.bill_date)}` : ''}`],
  ws: ['Workspace', (e) => wsName(e.workspace)],
}
const sum = (rows: Entry[]) => rows.reduce((a, e) => a + e.amount, 0)
const fileMonth = (m: string) => (m ? monthName(m) : 'all')

/** Vendor payments, and what each vendor is still owed. */
export function PaymentOut() {
  const m = useMonth('/entry-months')
  const [tab, setTab] = useState<'payments' | 'pending'>('payments')
  const [editing, setEditing] = useState<Editing | null>(null)
  const [error, setError] = useState('')
  const q = query({ kind: 'payment', month: m.month })
  const list = useApi<Ledger>(m.ready ? `/entries?${q}` : null)
  const pending = useApi<Pending>(tab === 'pending' ? '/pending-payments' : null)
  const rows = list.data?.entries ?? []
  const reload = () => Promise.all([list.reload(), m.reload(), tab === 'pending' && pending.reload()])

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Payment-Out</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/entries-export?${q}`, `Payments ${fileMonth(m.month)}.xlsx`)
            .catch((e) => setError(e.message))}><FileSpreadsheet size={15} /> Excel</button>
          <button className="pill red" onClick={() => setEditing({ kind: 'payment' })}><Plus size={15} /> Add Payment-Out</button>
        </div>
      </div>
      <div className="form-row filters">
        <div className="chips flat">
          <button className={`chip${tab === 'payments' ? ' on' : ''}`} onClick={() => setTab('payments')}>Payments</button>
          <button className={`chip${tab === 'pending' ? ' on' : ''}`} onClick={() => setTab('pending')}>Pending by vendor</button>
        </div>
        {tab === 'payments' && m.select}
      </div>
      {(error || list.error || pending.error) && <p className="error" role="alert">{error || list.error || pending.error}</p>}

      {tab === 'payments' ? (
        <>
          <div className="grid-4">
            <div className="card"><div className="card-label">Paid {m.month ? `in ${monthName(m.month)}` : ''}</div>
              <div className="tile-value neg">{rupees(sum(rows))}</div></div>
            <div className="card"><div className="card-label">To vendors</div>
              <div className="tile-value">{rupees(sum(rows.filter((e) => e.party_id)))}</div></div>
            <div className="card"><div className="card-label">Against a bill</div>
              <div className="tile-value">{rupees(sum(rows.filter((e) => e.bill_id)))}</div></div>
            <div className="card"><div className="card-label">Payments</div><div className="tile-value">{rows.length}</div></div>
          </div>
          <EntryTable rows={rows} onEdit={(e) => setEditing({ kind: 'payment', entry: e })} onChanged={reload}
            empty="No payments here yet." cols={[C.date, C.to, C.fund, C.amount, C.mode, C.ref, C.against, C.bill, C.ws]} />
        </>
      ) : (
        <div className="card scroll-x">
          <div className="card-label">Opening balance + purchase bills − returns (all workspaces) − payments</div>
          <table className="table">
            <thead><tr><th>Vendor</th><th className="right">Opening</th><th className="right">Bills</th>
              <th className="right">Returns</th><th className="right">Paid</th><th className="right">Pending</th></tr></thead>
            <tbody>
              {pending.data?.vendors.map((v) => (
                <tr key={v.party_id}>
                  <td>{v.name}</td><td className="right">{rupees(v.opening)}</td><td className="right">{rupees(v.billed)}</td>
                  <td className="right">{rupees(v.returned)}</td><td className="right">{rupees(v.paid)}</td><td className={`right${v.pending > 0 ? ' neg' : ''}`}>{rupees(v.pending)}</td>
                </tr>
              ))}
              {pending.data && !pending.data.vendors.length && (
                <tr><td colSpan={6} className="muted">Nothing pending. Enter purchase bills, or vendors' opening balances under Parties.</td></tr>
              )}
            </tbody>
            {pending.data && (
              <tfoot><tr><td colSpan={5} className="right"><b>Total pending</b></td><td className="right"><b>{rupees(pending.data.total)}</b></td></tr></tfoot>
            )}
          </table>
        </div>
      )}
      {editing && <EntryForm editing={editing} onClose={() => setEditing(null)} onSaved={reload} />}
    </div>
  )
}

const totals = (rows: Entry[], key: (e: Entry) => string | null) =>
  Object.entries(rows.reduce<Record<string, number>>((a, e) => {
    const k = key(e) || '—'
    a[k] = (a[k] ?? 0) + e.amount
    return a
  }, {})).sort((a, b) => b[1] - a[1])

function Totals({ title, rows }: { title: string; rows: [string, number][] }) {
  return (
    <div className="card">
      <div className="card-label">{title}</div>
      <table className="table totals"><tbody>
        {rows.map(([k, v]) => <tr key={k}><td>{k}</td><td className="right nowrap">{rupees(Math.round(v * 100) / 100)}</td></tr>)}
        {!rows.length && <tr><td className="muted">None</td></tr>}
      </tbody></table>
    </div>
  )
}

/** Company expenses (the DAILY EXPENSE sheet and more); with `transport`, only deliveries' transport. */
export function Expenses({ transport = false }: { transport?: boolean }) {
  const m = useMonth('/entry-months')
  const funds = useApi<Fund[]>('/funds')
  const [fund, setFund] = useState('')
  const [editing, setEditing] = useState<Editing | null>(null)
  const [error, setError] = useState('')
  const q = query({ kind: 'expense', expense_type: transport && 'transport', month: m.month, fund_id: fund })
  const list = useApi<Ledger>(m.ready ? `/entries?${q}` : null)
  const rows = list.data?.entries ?? []
  const reload = () => Promise.all([list.reload(), m.reload()])
  const people = [...new Set(rows.flatMap((e) => [e.ordered_by, e.given_by]).filter((p): p is string => !!p))]
  const add = () => setEditing({ kind: 'expense', preset: transport ? { expense_type: 'transport' } : undefined })
  const name = transport ? 'Transport' : 'Expenses'

  const cols: Col[] = transport
    ? [C.date, ['Particulars', (e) => e.against], ['Items', (e) => e.items], ['Qty', (e) => e.qty],
      ['Delivery', (e) => e.delivery_type, 'cap'], ['Assigned to', (e) => e.name], ['Time', (e) => e.time],
      ['Cost', (e) => rupees(e.amount), 'right nowrap'], C.fund, ['Jail / DC', (e) => [e.jail, e.challan_no && `DC ${e.challan_no}`].filter(Boolean).join(' · ')]]
    : [C.date, ['Type', (e) => typeName(e.expense_type)], ['Paid to', (e) => e.name], ['For', (e) => e.against], C.amount, C.fund,
      ['Ordered by', (e) => e.ordered_by], ['Given by', (e) => e.given_by],
      ['Jail / DC', (e) => [e.jail, e.challan_no && `DC ${e.challan_no}`].filter(Boolean).join(' · ')], C.ws]

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>{name}</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/entries-export?${q}`, `${name} ${fileMonth(m.month)}.xlsx`)
            .catch((e) => setError(e.message))}><FileSpreadsheet size={15} /> Excel</button>
          <button className="pill red" onClick={add}><Plus size={15} /> Add {transport ? 'Transport' : 'Expense'}</button>
        </div>
      </div>
      <div className="form-row filters">
        {m.select}
        <select aria-label="Fund" value={fund} onChange={(e) => setFund(e.target.value)}>
          <option value="">All funds</option>
          {funds.data?.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
      </div>
      {(error || list.error) && <p className="error" role="alert">{error || list.error}</p>}

      <div className="grid-4">
        <div className="card"><div className="card-label">{transport ? 'Transport cost' : 'Spent'} {m.month && `in ${monthName(m.month)}`}</div>
          <div className="tile-value neg">{rupees(Math.round(sum(rows) * 100) / 100)}</div></div>
        {transport ? (
          <>
            <Totals title="By who took it" rows={totals(rows, (e) => e.name)} />
            <Totals title="By delivery" rows={totals(rows, (e) => e.delivery_type)} />
          </>
        ) : (
          <>
            <Totals title="By type" rows={totals(rows, (e) => typeName(e.expense_type))} />
            <Totals title="By who gave the money" rows={totals(rows, (e) => e.given_by)} />
          </>
        )}
        <Totals title="By fund" rows={totals(rows, (e) => e.fund)} />
      </div>
      <EntryTable rows={rows} cols={cols} onEdit={(e) => setEditing({ kind: 'expense', entry: e })} onChanged={reload}
        empty={transport ? 'No transport entered yet.' : 'No expenses here yet.'} />
      {editing && <EntryForm editing={editing} people={people} onClose={() => setEditing(null)} onSaved={reload} />}
    </div>
  )
}

export const Transport = () => <Expenses transport />

/** One fund's ledger with its running balance, laid out like the old PAYMENTSHEET. */
export function PaymentSheet() {
  const [params] = useSearchParams()
  const funds = useApi<Fund[]>('/funds')
  const m = useMonth('/entry-months')
  const [fundId, setFund] = useState<string | null>(params.get('fund'))
  const [editing, setEditing] = useState<Editing | null>(null)
  const [error, setError] = useState('')
  const fid = fundId ?? funds.data?.[0]?.id ?? ''
  const fund = funds.data?.find((f) => f.id === fid)
  const q = query({ fund_id: fid, month: m.month })
  const ledger = useApi<Ledger>(fid && m.ready ? `/entries?${q}` : null)
  const l = ledger.data
  const reload = () => Promise.all([ledger.reload(), m.reload(), funds.reload()])
  const add = (kind: EntryKind) => setEditing({ kind, preset: { fund_id: fid } })

  const cols: Col[] = [
    C.date, ['Kind', (e) => KIND_NAME[e.kind]],
    ['Particulars', (e) => e.kind === 'transfer'
      ? `${e.signed! > 0 ? `From ${e.fund}` : `To ${e.to_fund}`}${e.name ? ` · ${e.name}` : ''}`
      : e.party ?? e.name],
    ['Against', (e) => [e.against, e.kind === 'expense' && typeName(e.expense_type)].filter(Boolean).join(' · ')],
    C.mode, C.ref,
    ['In', (e) => (e.signed! > 0 ? rupees(e.signed) : ''), 'right nowrap pos'],
    ['Out', (e) => (e.signed! < 0 ? rupees(-e.signed!) : ''), 'right nowrap neg'],
    ['Balance', (e) => rupees(e.balance), 'right nowrap'], C.ws,
  ]
  const ins = l?.entries.reduce((a, e) => a + Math.max(e.signed!, 0), 0) ?? 0
  const outs = l?.entries.reduce((a, e) => a + Math.max(-e.signed!, 0), 0) ?? 0

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Payment Sheet</h1>
        <div className="actions">
          <button className="btn" disabled={!fund} onClick={() => download(`/entries-export?${q}`,
            `${fund?.name} ${fileMonth(m.month)}.xlsx`).catch((e) => setError(e.message))}><FileSpreadsheet size={15} /> Excel</button>
          <button className="btn" onClick={() => add('receipt')}><Plus size={15} /> Deposit</button>
          <button className="btn" onClick={() => add('transfer')}><Plus size={15} /> Transfer</button>
          <button className="btn" onClick={() => add('expense')}><Plus size={15} /> Expense</button>
          <button className="pill red" onClick={() => add('payment')}><Plus size={15} /> Payment-Out</button>
        </div>
      </div>
      <div className="form-row filters">
        <div className="chips flat">
          {funds.data?.map((f) => (
            <button key={f.id} className={`chip${f.id === fid ? ' on' : ''}`} onClick={() => setFund(f.id)}>{f.name}</button>
          ))}
        </div>
        {m.select}
      </div>
      {(error || ledger.error) && <p className="error" role="alert">{error || ledger.error}</p>}

      <div className="grid-4">
        <div className="card"><div className="card-label">Opening {m.month && `on 1 ${monthName(m.month)}`}</div>
          <div className="tile-value">{rupees(l?.opening ?? 0)}</div></div>
        <div className="card"><div className="card-label">Money in</div><div className="tile-value pos">{rupees(Math.round(ins * 100) / 100)}</div></div>
        <div className="card"><div className="card-label">Money out</div><div className="tile-value neg">{rupees(Math.round(outs * 100) / 100)}</div></div>
        <div className="card"><div className="card-label">Closing balance</div><div className="tile-value">{rupees(l?.closing ?? 0)}</div></div>
      </div>
      <EntryTable rows={l?.entries ?? []} cols={cols} onEdit={(e) => setEditing({ kind: e.kind, entry: e })} onChanged={reload}
        empty="Nothing in this fund here yet."
        head={l && <tr className="off"><td colSpan={8}><b>Opening balance</b></td><td className="right"><b>{rupees(l.opening)}</b></td><td colSpan={2} /></tr>}
        foot={l && <tfoot><tr><td colSpan={8} className="right"><b>Closing balance</b></td><td className="right"><b>{rupees(l.closing)}</b></td><td colSpan={2} /></tr></tfoot>} />
      {editing && <EntryForm editing={editing} onClose={() => setEditing(null)} onSaved={reload} />}
    </div>
  )
}

/** Where the money is: each fund's balance; add deposits and transfers; edit a fund's opening balance. */
export function Funds() {
  const funds = useApi<Fund[]>('/funds')
  const companies = useApi<Company[]>('/companies')
  const [editing, setEditing] = useState<Fund | 'new' | null>(null)
  const [entry, setEntry] = useState<Editing | null>(null)
  const [error, setError] = useState('')
  const total = funds.data?.reduce((a, f) => a + f.balance, 0) ?? 0

  const fields: Field[] = [
    { key: 'name', label: 'Name', required: true },
    { key: 'kind', label: 'Kind', type: 'select', options: [['bank', 'Bank'], ['cash', 'Cash']] },
    { key: 'company_id', label: 'Company', type: 'select', options: [['', '—'], ...(companies.data ?? []).map((c): [string, string] => [c.id, c.name])] },
    { key: 'opening_balance', label: 'Opening balance ₹', type: 'number', step: '0.01' },
    { key: 'opening_date', label: 'As on', type: 'date' },
    { key: 'active', label: 'In use', type: 'checkbox' },
  ]
  const save = async (v: Record<string, unknown>) => {
    await api(editing === 'new' ? '/funds' : `/funds/${(editing as Fund).id}`,
      { method: editing === 'new' ? 'POST' : 'PUT', body: JSON.stringify(v) })
    await funds.reload()
  }
  const remove = async (f: Fund) => {
    if (!confirm(`Delete the fund ${f.name}?`)) return
    await api(`/funds/${f.id}`, { method: 'DELETE' }).then(funds.reload).catch((e) => setError(e.message))
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Funds</h1>
        <div className="actions">
          <button className="btn" onClick={() => setEntry({ kind: 'receipt' })}><Plus size={15} /> Deposit</button>
          <button className="btn" onClick={() => setEntry({ kind: 'transfer' })}><Plus size={15} /> Transfer</button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Fund</button>
        </div>
      </div>
      {(error || funds.error) && <p className="error" role="alert">{error || funds.error}</p>}
      <div className="grid-4">
        {funds.data?.map((f) => (
          <div key={f.id} className={`card${f.active ? '' : ' off'}`}>
            <div className="card-label">{f.name}{!f.active && <small className="tag">not in use</small>}</div>
            <div className={`tile-value${f.balance < 0 ? ' neg' : ''}`}>{rupees(f.balance)}</div>
            <p className="muted">
              {f.kind === 'cash' ? 'Cash' : `Bank · ${f.company ?? ''}`} · opening {rupees(f.opening_balance)}
              {f.opening_date && ` on ${dmy(f.opening_date)}`}
            </p>
            <div className="actions">
              <Link className="btn small" to={`../payment-sheet?fund=${f.id}`}>Ledger</Link>
              <button className="btn small" onClick={() => setEditing(f)}><Pencil size={13} /> Edit</button>
              <button className="icon-btn" aria-label={`Delete fund ${f.name}`} onClick={() => remove(f)}><Trash2 size={15} /></button>
            </div>
          </div>
        ))}
        <div className="card"><div className="card-label">All funds</div><div className="tile-value">{rupees(Math.round(total * 100) / 100)}</div>
          <p className="muted">A transfer between funds moves money; it is not an expense.</p></div>
      </div>
      {editing && (
        <EditForm title={editing === 'new' ? 'Add Fund' : `Edit ${editing.name}`} fields={fields}
          initial={editing === 'new' ? { kind: 'bank', company_id: '', opening_balance: 0, active: true } : editing}
          onSave={save} onClose={() => setEditing(null)} />
      )}
      {entry && <EntryForm editing={entry} onClose={() => setEntry(null)} onSaved={funds.reload} />}
    </div>
  )
}
