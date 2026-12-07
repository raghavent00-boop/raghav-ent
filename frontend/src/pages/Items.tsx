import { useState, type FormEvent } from 'react'
import { useParams } from 'react-router-dom'
import { FileSpreadsheet, Pencil, Plus, Trash2, Upload } from 'lucide-react'
import { api, download } from '../api'
import { useAuth } from '../auth'
import { CATEGORIES, type Item, type Party, type Rate } from '../types'
import { EditForm, Modal, Split, dmy, rupees, today, useApi, useWsItems, type Field } from '../ui'
import { WS_CATEGORIES } from './Challans'

const catLabel = Object.fromEntries(CATEGORIES)

/** 1 April of the current financial year: the rate sheet's usual start date. */
const fyStart = () => {
  const d = new Date()
  return `${d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1}-04-01`
}

const fields = (vendors: Party[], cats: [string, string][]): Field[] => [
  { key: 'name', label: 'Item name', required: true, wide: true },
  { key: 'category', label: 'Category', type: 'select', options: cats },
  { key: 'unit', label: 'Unit', required: true, suggestions: ['NOS', 'KG', 'LTR', 'PC', 'PKT', 'BOX', 'DOZ'] },
  { key: 'hsn', label: 'HSN code', placeholder: '4 to 8 digits', pattern: '[0-9]{4,8}', title: 'HSN is 4 to 8 digits' },
  { key: 'gst_rate', label: 'GST', type: 'select', options: ['0', '5', '12', '18', '28', '40'].map((g) => [g, `${g}%`]) },
  { key: 'rate', label: 'Rate (₹)', type: 'number', step: '0.001' },
  { key: 'mrp', label: 'MRP (₹)', type: 'number', step: '0.01' },
  { key: 'rate_from', label: 'Rate and MRP apply from', type: 'date', required: true },
  { key: 'weight', label: 'Weight / pack size' },
  {
    key: 'default_vendor_id', label: 'Default vendor (for demand orders)', type: 'select', wide: true,
    options: [['', '— none —'], ...vendors.map((v): [string, string] => [v.id, v.name])],
  },
  { key: 'active', label: 'Active (shown when making challans and bills)', type: 'checkbox', wide: true },
]

export default function Items() {
  const ws = useParams().ws!
  const cats = WS_CATEGORIES[ws]
  const owner = useAuth().user?.role === 'owner'
  const items = useWsItems()
  const parties = useApi<Party[]>('/parties')
  const vendors = (parties.data ?? []).filter((p) => p.type === 'vendor')
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('')
  const [changed, setChanged] = useState(false) // only items whose rate changed
  const [selId, setSelId] = useState<string | null>(null)
  const [editing, setEditing] = useState<Item | 'new' | null>(null)
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState('')
  const [saves, setSaves] = useState(0) // remounts the detail so its rate history reloads

  const list = (items.data ?? []).filter((i) => (!cat || i.category === cat) && (!changed || i.rate_changed_at)
    && i.name.includes(q.trim().toUpperCase()))
  const flagged = (items.data ?? []).filter((i) => i.rate_changed_at).length
  const sel = list.find((i) => i.id === selId) ?? list[0]
  const reload = async () => {
    await items.reload()
    dispatchEvent(new Event('item-rates')) // the sidebar's count of changed rates
  }

  const save = async (v: Record<string, unknown>) => {
    const saved = await api<Item>(editing === 'new' ? '/items' : `/items/${(editing as Item).id}`, {
      method: editing === 'new' ? 'POST' : 'PUT',
      body: JSON.stringify(v),
    })
    await reload()
    setSelId(saved.id)
    setSaves((n) => n + 1)
  }
  const remove = async (i: Item) => {
    if (!confirm(`Delete ${i.name} and its rate history?`)) return
    try {
      await api(`/items/${i.id}`, { method: 'DELETE' })
      await reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const markChecked = async (i: Item) => {
    try {
      await api(`/items/${i.id}/rate-checked`, { method: 'POST' })
      await reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Items <span className="muted">{items.data?.length ?? ''}</span></h1>
        <div className="actions">
          <button className="btn" onClick={() => setImporting(true)}><Upload size={15} /> Import rate sheet</button>
          <button className="btn" onClick={() => download(`/items-export?ws=${ws}`, 'Items.xlsx').catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Item</button>
        </div>
      </div>
      {(error || items.error) && <p className="error" role="alert">{error || items.error}</p>}

      <Split
        list={
          <>
            <input className="list-search" placeholder="Search items" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="chips">
              {[['', 'All'], ...cats].map(([v, l]) => (
                <button key={v} className={`chip${cat === v ? ' on' : ''}`} onClick={() => setCat(v)}>{l}</button>
              ))}
              <button className={`chip${changed ? ' on' : ''}`} onClick={() => setChanged(!changed)}>Rate changed ({flagged})</button>
            </div>
            <div className="list-head"><span>ITEM</span><span>RATE</span></div>
            <div className="list-rows">
              {list.map((i) => (
                <button key={i.id} className={`list-row${i.id === sel?.id ? ' on' : ''}${i.active ? '' : ' off'}`}
                  onClick={() => setSelId(i.id)}>
                  <span>{i.name}{i.rate_changed_at && <small className="tag red">Rate changed</small>}</span>
                  <span>{rupees(i.rate)}</span>
                </button>
              ))}
              {items.data && !list.length && <p className="muted pad">No items match.</p>}
            </div>
          </>
        }
        detail={sel ? <ItemDetail key={`${sel.id}-${saves}`} item={sel} onEdit={() => setEditing(sel)}
          onDelete={() => remove(sel)} onRatesChanged={reload} onChecked={owner ? () => markChecked(sel) : undefined} /> : (
          <div className="card empty"><h3>No items yet</h3><p className="muted">Import the NCCF rate sheet or add an item.</p></div>
        )}
      />

      {editing && (
        <EditForm
          title={editing === 'new' ? 'Add Item' : 'Edit Item'}
          fields={fields(vendors, cats)}
          initial={editing === 'new'
            ? { category: cats[0][0], unit: 'NOS', gst_rate: '0', rate_from: today(), active: true, default_vendor_id: '' }
            : { ...editing, gst_rate: String(editing.gst_rate), rate_from: today(), default_vendor_id: editing.default_vendor_id ?? '' }}
          onSave={save}
          onClose={() => setEditing(null)}
        />
      )}
      {importing && <ImportRateSheet onClose={() => setImporting(false)} onDone={reload} />}
    </div>
  )
}

function ItemDetail({ item, onEdit, onDelete, onRatesChanged, onChecked }: {
  item: Item; onEdit: () => void; onDelete: () => void; onRatesChanged: () => void
  onChecked?: () => void // only the owner marks a changed rate checked
}) {
  const rates = useApi<Rate[]>(`/items/${item.id}/rates`)
  const [add, setAdd] = useState({ effective_from: today(), rate: '', mrp: '' })
  const [error, setError] = useState('')

  const addRate = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      await api(`/items/${item.id}/rates`, {
        method: 'POST', body: JSON.stringify({ ...add, mrp: add.mrp || null }),
      })
      setAdd({ ...add, rate: '', mrp: '' })
      rates.reload()
      onRatesChanged()
    } catch (err) {
      setError((err as Error).message)
    }
  }
  const removeRate = async (r: Rate) => {
    if (!confirm(`Remove the rate ${rupees(r.rate)} from ${dmy(r.effective_from)}?`)) return
    await api(`/item-rates/${r.id}`, { method: 'DELETE' }).catch((e) => setError(e.message))
    rates.reload()
    onRatesChanged()
  }

  return (
    <>
      <div className="card">
        <div className="detail-head">
          <h2>{item.name}</h2>
          <div className="actions">
            <button className="icon-btn" title="Edit" aria-label="Edit item" onClick={onEdit}><Pencil size={16} /></button>
            <button className="icon-btn" title="Delete" aria-label="Delete item" onClick={onDelete}><Trash2 size={16} /></button>
          </div>
        </div>
        {item.rate_changed_at && (
          <p>
            <span className="tag red">Rate changed</span> {rupees(item.rate_was)} → {rupees(item.rate_new)} from {dmy(item.rate_changed_from!)}
            {onChecked && <> · <button className="link-btn" onClick={onChecked}>Mark checked</button></>}
          </p>
        )}
        <dl className="facts">
          <div><dt>Rate</dt><dd>{rupees(item.rate)}{item.rate_from && <small> from {dmy(item.rate_from)}</small>}</dd></div>
          <div><dt>MRP</dt><dd>{rupees(item.mrp)}</dd></div>
          <div><dt>GST</dt><dd>{item.gst_rate}%</dd></div>
          <div><dt>HSN</dt><dd>{item.hsn ?? '—'}</dd></div>
          <div><dt>Unit</dt><dd>{item.unit}</dd></div>
          <div><dt>Category</dt><dd>{catLabel[item.category]}</dd></div>
          <div><dt>Weight</dt><dd>{item.weight ?? '—'}</dd></div>
          <div><dt>Default vendor</dt><dd>{item.default_vendor ?? '—'}</dd></div>
          {!item.active && <div><dt>Status</dt><dd>Inactive</dd></div>}
        </dl>
      </div>

      <div className="card">
        <div className="card-label">Rate history</div>
        <p className="muted">Each rate applies from its date until the next one. Challans and invoices use the rate in force on their date.</p>
        <table className="table">
          <thead><tr><th>From</th><th>Rate</th><th>MRP</th><th /></tr></thead>
          <tbody>
            {rates.data?.map((r) => (
              <tr key={r.id}>
                <td>{dmy(r.effective_from)}</td><td>{rupees(r.rate)}</td><td>{rupees(r.mrp)}</td>
                <td className="right">
                  <button className="icon-btn" aria-label={`Remove rate from ${r.effective_from}`} onClick={() => removeRate(r)}>
                    <Trash2 size={15} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <form className="form-row" onSubmit={addRate}>
          <input type="date" required value={add.effective_from} aria-label="New rate applies from"
            onChange={(e) => setAdd({ ...add, effective_from: e.target.value })} />
          <input type="number" step="0.001" min="0" required placeholder="Rate ₹" value={add.rate} aria-label="New rate"
            onChange={(e) => setAdd({ ...add, rate: e.target.value })} />
          <input type="number" step="0.01" min="0" placeholder="MRP ₹ (optional)" value={add.mrp} aria-label="New MRP"
            onChange={(e) => setAdd({ ...add, mrp: e.target.value })} />
          <button className="pill blue">Add rate</button>
        </form>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    </>
  )
}

type ImportResult = { rows: number; added: number; updated: number; rates: number; skipped: string[] }

export function ImportRateSheet({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [day, setDay] = useState(fyStart())
  const [result, setResult] = useState<ImportResult | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const body = new FormData()
    body.append('file', file!)
    body.append('effective_from', day)
    setBusy(true)
    setError('')
    try {
      setResult(await api<ImportResult>('/items/import-rate-sheet', { method: 'POST', body }))
      dispatchEvent(new Event('item-rates')) // the sidebar's count of changed rates
      onDone()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Import NCCF rate sheet" onClose={onClose}>
      {result ? (
        <>
          <p>
            Read {result.rows} items: <b>{result.added}</b> new, <b>{result.updated}</b> with changed HSN, GST or unit,
            {' '}<b>{result.rates}</b> new rates from {dmy(day)}.
          </p>
          <p className="muted">New items got a first-guess category (meat, fish, dairy and vegetables as Canteen wet, the rest Canteen dry). Change any that are wrong.</p>
          {result.skipped.length > 0 && (
            <>
              <p className="error">Skipped {result.skipped.length} rows:</p>
              <ul className="muted">{result.skipped.map((s) => <li key={s}>{s}</li>)}</ul>
            </>
          )}
          <div className="modal-foot"><button className="pill blue" onClick={onClose}>Done</button></div>
        </>
      ) : (
        <form onSubmit={submit}>
          <p className="muted">
            Choose the monthly workbook or the rate sheet file. The app reads the tab named like "RATE SHEET 26-28".
            Existing items are matched by name; only changed rates are saved.
          </p>
          <div className="fields">
            <label className="wide"><span>Excel file (.xlsx) *</span>
              <input type="file" accept=".xlsx" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </label>
            <label><span>Rates apply from *</span>
              <input type="date" required value={day} onChange={(e) => setDay(e.target.value)} />
            </label>
          </div>
          {error && <p className="error" role="alert">{error}</p>}
          <div className="modal-foot">
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button className="pill blue" disabled={busy}>{busy ? 'Importing…' : 'Import'}</button>
          </div>
        </form>
      )}
    </Modal>
  )
}
