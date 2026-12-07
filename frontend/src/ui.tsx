import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { useParams } from 'react-router-dom'
import { X } from 'lucide-react'
import { api, download } from './api'
import type { Item } from './types'

export const rupees = (n: number | null | undefined) =>
  n == null ? '—' : '₹ ' + n.toLocaleString('en-IN', { maximumFractionDigits: 3 })

/** 2026-04-01 -> 01/04/2026, the way dates are written in the business. */
export const dmy = (iso: string) => iso.split('-').reverse().join('/')

/** Today as YYYY-MM-DD in local time (toISOString would give the UTC date). */
export const today = () => new Date().toLocaleDateString('en-CA')

/** 2026-11 -> Nov 2026 */
export const monthName = (ym: string) =>
  new Date(`${ym}-01T00:00`).toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })

/** A quantity as typed in the business: up to 3 decimals, Indian grouping. */
export const qty = (n: number | null | undefined) => (n == null ? '' : n.toLocaleString('en-IN', { maximumFractionDigits: 3 }))

/** Loads a server list and lets the page reload it after a change; a null path waits. */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const reload = useCallback(
    async () => { if (path) await api<T>(path).then((d) => { setData(d); setError('') }).catch((e) => setError(e.message)) },
    [path],
  )
  useEffect(() => { reload() }, [reload])
  return { data, error, reload }
}

/** The items of the workspace in the address (Canteen: dry and wet; Gat 1: ration; Gat 2: vegetable). */
export const useWsItems = () => useApi<Item[]>(`/items?ws=${useParams().ws}`)

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

export type Field = {
  key: string
  label: string
  type?: 'text' | 'number' | 'date' | 'email' | 'password' | 'textarea' | 'select' | 'checkbox' | 'checks' | 'file'
  options?: [string, string][] // [value, label] for select and checks
  suggestions?: string[] // typed text with a dropdown of common values
  required?: boolean
  wide?: boolean
  step?: string
  placeholder?: string
  pattern?: string // checked by the browser before saving
  title?: string // what the pattern expects, shown when it fails
}

type Values = Record<string, unknown>

/** Add / edit dialog built from a list of fields. `onSave` gets the values and may throw. */
export function EditForm({ title, fields, initial, onSave, onClose }: {
  title: string
  fields: Field[]
  initial: Values
  onSave: (v: Values) => Promise<unknown>
  onClose: () => void
}) {
  const [values, setValues] = useState(initial)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k: string, v: unknown) => setValues((old) => ({ ...old, [k]: v }))

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await onSave(values)
      onClose()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="fields">
          {fields.map((f) => {
            const Wrap = f.type === 'checks' || f.type === 'file' ? 'div' : 'label' // a label can't hold several controls
            return (
              <Wrap key={f.key} className={[(f.wide || f.type === 'textarea') && 'wide', f.type === 'checkbox' && 'check'].filter(Boolean).join(' ')}>
                {f.type !== 'checkbox' && <span>{f.label}{f.required && ' *'}</span>}
                <Input f={f} value={values[f.key]} set={(v) => set(f.key, v)} />
                {f.type === 'checkbox' && <span>{f.label}</span>}
              </Wrap>
            )
          })}
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="pill blue" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  )
}

function Input({ f, value, set }: { f: Field; value: unknown; set: (v: unknown) => void }) {
  const text = value == null ? '' : String(value)
  switch (f.type) {
    case 'textarea':
      return <textarea rows={2} value={text} onChange={(e) => set(e.target.value)} />
    case 'select':
      return (
        <select value={text} onChange={(e) => set(e.target.value)}>
          {f.options!.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      )
    case 'checkbox':
      return <input type="checkbox" checked={!!value} onChange={(e) => set(e.target.checked)} />
    case 'file':
      return <FileField label={f.label} value={text} set={set} />
    case 'checks': {
      const on = (value as string[]) ?? []
      return (
        <span className="checks">
          {f.options!.map(([v, l]) => (
            <label key={v}>
              <input type="checkbox" checked={on.includes(v)}
                onChange={(e) => set(e.target.checked ? [...on, v] : on.filter((x) => x !== v))} />
              {l}
            </label>
          ))}
        </span>
      )
    }
    default:
      return (
        <>
          <input type={f.type ?? 'text'} step={f.step} value={text} required={f.required}
            placeholder={f.placeholder} list={f.suggestions && `${f.key}-list`} pattern={f.pattern} title={f.title}
            onChange={(e) => set(e.target.value)} />
          {f.suggestions && (
            <datalist id={`${f.key}-list`}>{f.suggestions.map((s) => <option key={s} value={s} />)}</datalist>
          )}
        </>
      )
  }
}

/** Two-pane Vyapar layout: a searchable list on the left, the chosen record on the right. */
export function Split({ list, detail }: { list: ReactNode; detail: ReactNode }) {
  return (
    <div className="split">
      <div className="card list-pane">{list}</div>
      <div className="detail">{detail}</div>
    </div>
  )
}

/** A bill's or an expense's photo or PDF: uploaded when picked; the value is the stored file's name. */
export function FileField({ label, value, set }: { label: string; value: string; set: (v: string | null) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pick = async (file?: File) => {
    if (!file) return
    setBusy(true)
    setError('')
    try {
      const body = new FormData()
      body.append('file', file)
      set((await api<{ name: string }>('/attachments', { method: 'POST', body })).name)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className="file-field">
      <input type="file" accept="image/*,.pdf" aria-label={label} disabled={busy} onChange={(e) => pick(e.target.files?.[0])} />
      {value && <button type="button" className="link-btn" onClick={() => download(`/attachments/${value}`, value)}>View</button>}
      {value && <button type="button" className="link-btn" onClick={() => set(null)}>Remove</button>}
      {busy && <span className="muted">Uploading…</span>}
      {error && <span className="error">{error}</span>}
    </span>
  )
}
