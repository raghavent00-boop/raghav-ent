import { useState, type FormEvent } from 'react'
import { useOutletContext } from 'react-router-dom'
import { FileSpreadsheet, Plus, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import type { Ctx } from '../nav'
import type { CCLine, CCReport, Settlement } from '../types'
import { EditForm, dmy, monthName, qty, rupees, today, useApi, type Field } from '../ui'
import { useFilters } from './Challans'

/** CC = delivered − accepted on each challan line, settled by hand. */
export default function CC() {
  const { workspace } = useOutletContext<Ctx>()
  const ws = workspace.id
  const f = useFilters(ws)
  const report = useApi<CCReport>(f.ready ? `/ws/${ws}/cc?${f.query}` : null)
  const [editing, setEditing] = useState<Settlement | 'new' | null>(null)
  const [error, setError] = useState('')
  const r = report.data

  const fields: Field[] = [
    { key: 'date', label: 'Date', type: 'date', required: true },
    { key: 'project_id', label: 'Jail', type: 'select', options: f.jails.map((p) => [p.id, p.name]) },
    { key: 'amount', label: 'Amount settled ₹', type: 'number', step: '0.01', required: true },
    { key: 'remark', label: 'Remark (cheque no, how settled)', type: 'textarea' },
  ]
  const save = async (v: Record<string, unknown>) => {
    await api(editing === 'new' ? `/ws/${ws}/cc-settlements` : `/ws/${ws}/cc-settlements/${(editing as Settlement).id}`,
      { method: editing === 'new' ? 'POST' : 'PUT', body: JSON.stringify(v) })
    await report.reload()
  }
  const remove = async (s: Settlement) => {
    if (!confirm(`Delete the settlement of ${rupees(s.amount)} on ${dmy(s.date)}?`)) return
    await api(`/ws/${ws}/cc-settlements/${s.id}`, { method: 'DELETE' }).catch((e) => setError(e.message))
    report.reload()
  }
  const monthEnd = () => {
    if (!f.month) return today()
    const [y, m] = f.month.split('-').map(Number)
    return new Date(y, m, 0).toLocaleDateString('en-CA')
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>CC (Cash Credit)</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/ws/${ws}/cc-export?${f.query}`,
            `CC ${f.month ? monthName(f.month) : 'all'}.xlsx`).catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Settlement</button>
        </div>
      </div>
      <div className="form-row filters">{f.bar}</div>
      {(error || report.error) && <p className="error" role="alert">{error || report.error}</p>}

      <div className="grid-4">
        <div className="card"><div className="card-label">CC {f.month ? `in ${monthName(f.month)}` : 'all months'}</div>
          <div className="tile-value neg">{rupees(r?.total ?? 0)}</div></div>
        <div className="card"><div className="card-label">Settled {f.month ? `in ${monthName(f.month)}` : ''}</div>
          <div className="tile-value pos">{rupees(r?.settled ?? 0)}</div></div>
        <div className="card"><div className="card-label">Outstanding, all months</div>
          <div className="tile-value">{rupees(r?.outstanding ?? 0)}</div></div>
        <div className="card"><div className="card-label">Lines with CC</div><div className="tile-value">{r?.lines.filter((x) => x.cc).length ?? 0}</div></div>
      </div>

      <div className="card scroll-x">
        <div className="card-label">CC lines · click a CC quantity to change it (0 = not CC, blank = delivered − accepted)</div>
        <table className="table">
          <thead>
            <tr>
              <th>Date</th><th>DC no</th><th>Jail</th><th>Type</th><th>Item</th><th className="right">Delivered</th>
              <th className="right">Accepted</th><th className="right">CC qty</th><th className="right">Rate</th>
              <th className="right">CC value</th><th className="right">Purchase rate</th><th className="right">Margin %</th>
            </tr>
          </thead>
          <tbody>
            {r?.lines.map((x) => (
              <tr key={x.id} className={x.cc ? '' : 'off'}>
                <td>{dmy(x.date)}</td><td>{x.number}</td><td>{x.jail}</td><td className="cap">{x.category}</td><td>{x.item}</td>
                <td className="right">{qty(x.delivered)}</td><td className="right">{qty(x.accepted)}</td>
                <td className="right"><CCCell ws={ws} line={x} onSaved={report.reload} /></td>
                <td className="right">{qty(x.rate)}</td><td className="right">{rupees(x.cc_value)}</td>
                <td className="right">{qty(x.purchase_rate)}</td><td className="right">{x.margin ?? ''}</td>
              </tr>
            ))}
            {r && !r.lines.length && <tr><td colSpan={12} className="muted">No CC here.</td></tr>}
          </tbody>
          {r && r.lines.length > 0 && (
            <tfoot><tr><td colSpan={9} className="right"><b>Total</b></td><td className="right"><b>{rupees(r.total)}</b></td><td colSpan={2} /></tr></tfoot>
          )}
        </table>
      </div>

      <div className="card">
        <div className="card-label">Settlements {f.month && `in ${monthName(f.month)}`}</div>
        <table className="table hover">
          <thead><tr><th>Date</th><th>Jail</th><th className="right">Amount</th><th>Remark</th><th /></tr></thead>
          <tbody>
            {r?.settlements.map((s) => (
              <tr key={s.id} onClick={() => setEditing(s)}>
                <td>{dmy(s.date)}</td><td>{s.jail}</td><td className="right">{rupees(s.amount)}</td><td>{s.remark}</td>
                <td className="right" onClick={(e) => e.stopPropagation()}>
                  <button className="icon-btn" aria-label={`Delete settlement of ${dmy(s.date)}`} onClick={() => remove(s)}><Trash2 size={15} /></button>
                </td>
              </tr>
            ))}
            {r && !r.settlements.length && <tr><td colSpan={5} className="muted">None.</td></tr>}
          </tbody>
        </table>
      </div>

      {editing && (
        <EditForm title={editing === 'new' ? 'Add CC Settlement' : 'Edit CC Settlement'} fields={fields}
          initial={editing === 'new' ? { date: monthEnd(), project_id: f.jail || f.jails[0]?.id } : editing}
          onSave={save} onClose={() => setEditing(null)} />
      )}
    </div>
  )
}

function CCCell({ ws, line, onSaved }: { ws: string; line: CCLine; onSaved: () => void }) {
  const [value, setValue] = useState<string | null>(null) // null: not editing
  const [error, setError] = useState('')
  const put = async (cc_qty: string | null) => {
    try {
      await api(`/ws/${ws}/challan-lines/${line.id}/cc`, { method: 'PUT', body: JSON.stringify({ cc_qty: cc_qty || null }) })
      setValue(null)
      onSaved()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  if (value == null)
    return (
      <button className="link-btn" title="Change CC quantity" onClick={() => setValue(String(line.cc))}>
        {qty(line.cc)}{line.overridden && <small className="tag">changed</small>}
      </button>
    )
  return (
    <form className="cc-edit" onSubmit={(e: FormEvent) => { e.preventDefault(); put(value) }}>
      <input autoFocus type="number" step="any" value={value} aria-label={`CC quantity for ${line.item}`}
        onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === 'Escape' && setValue(null)} />
      <button className="btn small">Save</button>
      {line.overridden && <button type="button" className="btn small" onClick={() => put(null)}>Reset</button>}
      {error && <span className="error">{error}</span>}
    </form>
  )
}
