import { useState, type FormEvent } from 'react'
import { FileSpreadsheet, Pencil, Plus, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import type { Item, ItemName, Party } from '../types'
import { EditForm, Split, rupees, useApi, type Field } from '../ui'

const TYPES: [Party['type'], string][] = [['vendor', 'Vendor (you buy from them)'], ['billing', 'Billing party (you invoice them)']]

const FIELDS: Field[] = [
  { key: 'name', label: 'Party name', required: true, wide: true },
  { key: 'type', label: 'Type', type: 'select', options: TYPES, wide: true },
  { key: 'phone', label: 'Phone' },
  { key: 'email', label: 'Email (demand orders are sent here)', type: 'email' },
  { key: 'gstin', label: 'GSTIN', placeholder: '15 characters', pattern: '[0-9A-Za-z]{15}', title: 'GSTIN is 15 letters and digits' },
  { key: 'state', label: 'State', suggestions: ['Maharashtra'] },
  { key: 'opening_balance', label: 'Opening balance ₹ (minus if you owe them)', type: 'number', step: '0.01' },
  { key: 'credit_days', label: 'Credit days', type: 'number' },
  { key: 'address', label: 'Address', type: 'textarea' },
  { key: 'bank_details', label: 'Bank details', type: 'textarea' },
  { key: 'active', label: 'Active', type: 'checkbox', wide: true },
]

export default function Parties() {
  const parties = useApi<Party[]>('/parties')
  const [q, setQ] = useState('')
  const [type, setType] = useState('')
  const [selId, setSelId] = useState<string | null>(null)
  const [editing, setEditing] = useState<Party | 'new' | null>(null)
  const [error, setError] = useState('')

  const list = (parties.data ?? []).filter(
    (p) => (!type || p.type === type) && p.name.toLowerCase().includes(q.trim().toLowerCase()),
  )
  const sel = list.find((p) => p.id === selId) ?? list[0]

  const save = async (v: Record<string, unknown>) => {
    const saved = await api<Party>(editing === 'new' ? '/parties' : `/parties/${(editing as Party).id}`, {
      method: editing === 'new' ? 'POST' : 'PUT',
      body: JSON.stringify(v),
    })
    await parties.reload()
    setSelId(saved.id)
  }
  const remove = async (p: Party) => {
    if (!confirm(`Delete ${p.name}?`)) return
    try {
      await api(`/parties/${p.id}`, { method: 'DELETE' })
      await parties.reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Parties</h1>
        <div className="actions">
          <button className="btn" onClick={() => download('/parties-export', 'Parties.xlsx').catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Party</button>
        </div>
      </div>
      {(error || parties.error) && <p className="error" role="alert">{error || parties.error}</p>}

      <Split
        list={
          <>
            <input className="list-search" placeholder="Search parties" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="chips">
              {[['', 'All'], ['vendor', 'Vendors'], ['billing', 'Billing parties']].map(([v, l]) => (
                <button key={v} className={`chip${type === v ? ' on' : ''}`} onClick={() => setType(v)}>{l}</button>
              ))}
            </div>
            {/* shortcut: the amount is the opening balance until bills and payments arrive in Phases 3-4 */}
            <div className="list-head"><span>PARTY</span><span>AMOUNT</span></div>
            <div className="list-rows">
              {list.map((p) => (
                <button key={p.id} className={`list-row${p.id === sel?.id ? ' on' : ''}${p.active ? '' : ' off'}`}
                  onClick={() => setSelId(p.id)}>
                  <span>{p.name}{p.type === 'billing' && <small className="tag">Billing</small>}</span>
                  <span className={p.opening_balance < 0 ? 'neg' : p.opening_balance > 0 ? 'pos' : ''}>
                    {rupees(Math.abs(p.opening_balance))}
                  </span>
                </button>
              ))}
              {parties.data && !list.length && <p className="muted pad">No parties match.</p>}
            </div>
          </>
        }
        detail={sel && <PartyDetail key={sel.id} party={sel} onEdit={() => setEditing(sel)} onDelete={() => remove(sel)} />}
      />

      {editing && (
        <EditForm
          title={editing === 'new' ? 'Add Party' : 'Edit Party'}
          fields={FIELDS}
          initial={editing === 'new' ? { type: 'vendor', opening_balance: 0, active: true, state: 'Maharashtra' } : editing}
          onSave={save}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

function PartyDetail({ party: p, onEdit, onDelete }: { party: Party; onEdit: () => void; onDelete: () => void }) {
  return (
    <>
      <div className="card">
        <div className="detail-head">
          <h2>{p.name} <small className="tag">{p.type === 'vendor' ? 'Vendor' : 'Billing party'}</small></h2>
          <div className="actions">
            <button className="icon-btn" title="Edit" aria-label="Edit party" onClick={onEdit}><Pencil size={16} /></button>
            <button className="icon-btn" title="Delete" aria-label="Delete party" onClick={onDelete}><Trash2 size={16} /></button>
          </div>
        </div>
        <dl className="facts">
          <div><dt>Phone</dt><dd>{p.phone ?? '—'}</dd></div>
          <div><dt>Email</dt><dd>{p.email ?? '—'}</dd></div>
          <div><dt>GSTIN</dt><dd>{p.gstin ?? '—'}</dd></div>
          <div><dt>State</dt><dd>{p.state ?? '—'}</dd></div>
          <div><dt>Opening balance</dt><dd>{rupees(Math.abs(p.opening_balance))} {p.opening_balance < 0 ? '(you pay)' : p.opening_balance > 0 ? '(you receive)' : ''}</dd></div>
          <div><dt>Credit days</dt><dd>{p.credit_days ?? '—'}</dd></div>
          <div className="wide"><dt>Address</dt><dd>{p.address ?? '—'}</dd></div>
          <div className="wide"><dt>Bank details</dt><dd>{p.bank_details ?? '—'}</dd></div>
          {!p.active && <div><dt>Status</dt><dd>Inactive</dd></div>}
        </dl>
      </div>
      {p.type === 'vendor' ? <VendorItemNames vendorId={p.id} /> : (
        <div className="card empty">
          <h3>No transactions to show</h3>
          <p className="muted">This party's invoices and payments are under Sale → Sale Invoices and Payment-In.</p>
        </div>
      )}
    </>
  )
}

/** The vendor's own names for your items, so their purchase bills map to your item list. */
function VendorItemNames({ vendorId }: { vendorId: string }) {
  const names = useApi<ItemName[]>(`/parties/${vendorId}/item-names`)
  const items = useApi<Item[]>('/items')
  const [theirs, setTheirs] = useState('')
  const [ours, setOurs] = useState('')
  const [error, setError] = useState('')

  const add = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    const item = items.data?.find((i) => i.name === ours.trim().toUpperCase())
    if (!item) return setError('Pick one of your items from the list')
    try {
      await api(`/parties/${vendorId}/item-names`, {
        method: 'POST', body: JSON.stringify({ vendor_name: theirs, item_id: item.id }),
      })
      setTheirs('')
      setOurs('')
      names.reload()
    } catch (err) {
      setError((err as Error).message)
    }
  }
  const remove = async (m: ItemName) => {
    await api(`/item-names/${m.id}`, { method: 'DELETE' }).catch((e) => setError(e.message))
    names.reload()
  }

  return (
    <div className="card">
      <div className="card-label">Item names on this vendor's bills</div>
      <p className="muted">Set once; purchase bills (Phase 3) then use your item names automatically.</p>
      <table className="table">
        <thead><tr><th>Their name</th><th>Your item</th><th /></tr></thead>
        <tbody>
          {names.data?.map((m) => (
            <tr key={m.id}>
              <td>{m.vendor_name}</td><td>{m.item_name}</td>
              <td className="right">
                <button className="icon-btn" aria-label={`Remove ${m.vendor_name}`} onClick={() => remove(m)}><Trash2 size={15} /></button>
              </td>
            </tr>
          ))}
          {names.data?.length === 0 && <tr><td colSpan={3} className="muted">None yet.</td></tr>}
        </tbody>
      </table>
      <form className="form-row" onSubmit={add}>
        <input required placeholder="Their item name, e.g. Chikki 40g" value={theirs} aria-label="Their item name"
          onChange={(e) => setTheirs(e.target.value)} />
        <input required placeholder="Your item" list="all-items" value={ours} aria-label="Your item"
          onChange={(e) => setOurs(e.target.value)} />
        <datalist id="all-items">{items.data?.map((i) => <option key={i.id} value={i.name} />)}</datalist>
        <button className="pill blue">Add</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  )
}
