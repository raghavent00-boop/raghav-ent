import { useState } from 'react'
import { Check, FileSpreadsheet, X } from 'lucide-react'
import { api, download } from '../api'
import type { Checklist as Data } from '../types'
import { dmy, monthName, today, useApi } from '../ui'

/** The 12 daily tasks (the DAILY LOG CHECK sheet), ticked per day; shared by every workspace. */
export default function Checklist() {
  const [day, setDay] = useState(today())
  const month = day.slice(0, 7)
  const data = useApi<Data>(`/checklist?month=${month}`)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const tasks = data.data?.tasks ?? []
  const ticks = data.data?.ticks ?? {}
  const [y, m] = month.split('-').map(Number)
  const days = Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`)
  const now = today()
  const done = (d: string, task: number) => !!ticks[d]?.includes(task)
  const missed = (d: string, task: number) => d < now && !done(d, task)  // today is not over yet

  const toggle = async (d: string, task: number) => {
    setBusy(true)
    setError('')
    await api('/checklist', { method: 'PUT', body: JSON.stringify({ day: d, task, done: !done(d, task) }) })
      .then(data.reload).catch((e) => setError(e.message))
    setBusy(false)
  }
  const shift = (months: number) => setDay(new Date(y, m - 1 + months, 1).toLocaleDateString('en-CA'))

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Daily Checklist</h1>
        <div className="actions">
          <button className="btn" onClick={() => download(`/checklist-export?month=${month}`, `Daily checklist ${monthName(month)}.xlsx`)
            .catch((e) => setError(e.message))}><FileSpreadsheet size={15} /> Excel</button>
        </div>
      </div>
      {(error || data.error) && <p className="error" role="alert">{error || data.error}</p>}

      <div className="card checklist-day">
        <div className="card-row">
          <div className="card-label">Tasks for {dmy(day)} · {tasks.filter((_, i) => done(day, i + 1)).length} of {tasks.length} done</div>
          <input type="date" aria-label="Day" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />
        </div>
        {tasks.map((t, i) => (
          <label key={t} className="check-row">
            <input type="checkbox" checked={done(day, i + 1)} disabled={busy} onChange={() => toggle(day, i + 1)} />
            <span>{i + 1}. {t}</span>
          </label>
        ))}
      </div>

      <div className="card scroll-x">
        <div className="card-row">
          <div className="card-label">{monthName(month)}: <Check size={13} className="pos" /> done · <X size={13} className="neg" /> missed · click a day to tick or untick it</div>
          <div className="actions">
            <button className="btn" onClick={() => shift(-1)}>‹ Previous</button>
            <button className="btn" onClick={() => shift(1)}>Next ›</button>
          </div>
        </div>
        <table className="table check-grid">
          <thead>
            <tr>
              <th>Task</th>
              {days.map((d) => <th key={d} className={`center${d === day ? ' today' : ''}`}>{Number(d.slice(8))}</th>)}
              <th className="right">Missed</th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((t, i) => (
              <tr key={t}>
                <td className="task" title={t}>{i + 1}. {t}</td>
                {days.map((d) => (
                  <td key={d} className={`center${d === day ? ' today' : ''}`}>
                    <button className="cell" disabled={busy} onClick={() => toggle(d, i + 1)}
                      aria-label={`${t}, ${dmy(d)}: ${done(d, i + 1) ? 'done' : missed(d, i + 1) ? 'missed' : 'not yet'}`}>
                      {done(d, i + 1) ? <Check size={14} className="pos" /> : missed(d, i + 1) ? <X size={12} className="neg" /> : null}
                    </button>
                  </td>
                ))}
                <td className="right">{days.filter((d) => missed(d, i + 1)).length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
