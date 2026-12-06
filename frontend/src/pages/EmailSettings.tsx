import { useState, type FormEvent } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import type { AppSettings } from '../types'
import { useApi } from '../ui'

/** The business Gmail that sends vendor orders, and the Groq key that reads order photos. Secrets are never shown. */
export default function EmailSettings() {
  const { user } = useAuth()
  const owner = user?.role === 'owner'
  const settings = useApi<AppSettings>('/settings')
  const s = settings.data
  const [form, setForm] = useState<Record<string, string>>({}) // only what was changed is sent
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }))

  const save = async (body: Record<string, string>, done: string) => {
    setBusy(true)
    setError('')
    setNote('')
    try {
      await api('/settings', { method: 'PUT', body: JSON.stringify(body) })
      await settings.reload()
      setForm({})
      setNote(done)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    // a secret box left empty keeps the saved one
    const body = Object.fromEntries(Object.entries(form).filter(([k, v]) => v !== '' || !SECRETS.includes(k)))
    if (Object.keys(body).length) save(body, 'Saved.')
  }
  const test = async () => {
    setBusy(true)
    setError('')
    setNote('')
    try {
      const r = await api<{ to: string }>('/settings/test-email', { method: 'POST' })
      setNote(`Test email sent to ${r.to}. Check its inbox.`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  if (!s) return <div className="page"><div className="page-head"><h1>Email & AI</h1></div>{settings.error && <p className="error">{settings.error}</p>}</div>

  const secret = (k: 'gmail_app_password' | 'groq_api_key', label: string) => (
    <label><span>{label}</span>
      <span className="secret-field">
        <input type="password" autoComplete="new-password" value={form[k] ?? ''} disabled={!owner}
          placeholder={s[k] ? 'Saved: type a new one to replace it' : 'Not set'} onChange={(e) => set(k, e.target.value)} />
        {s[k] && <span className="tag green">set</span>}
        {s[k] && owner && <button type="button" className="link-btn" disabled={busy}
          onClick={() => confirm(`Remove the saved ${label.toLowerCase()}?`) && save({ [k]: '' }, 'Removed.')}>Remove</button>}
      </span>
    </label>
  )

  return (
    <div className="page">
      <div className="page-head"><h1>Email & AI</h1></div>
      {!owner && <p className="muted">Only the owner can change these.</p>}
      <form className="card settings-form" onSubmit={submit}>
        <div className="card-label">Gmail that sends vendor orders</div>
        <label><span>Gmail address</span>
          <input type="email" value={form.gmail_user ?? s.gmail_user ?? ''} disabled={!owner} placeholder="orders@gmail.com"
            onChange={(e) => set('gmail_user', e.target.value)} /></label>
        {secret('gmail_app_password', 'App password')}
        <p className="muted">
          Gmail needs an app password, not the account password: in the Google account turn on 2-Step Verification,
          then Security → App passwords, and paste the 16 letters here.
        </p>
        <div className="card-label">Groq (reads order photos and bills)</div>
        {secret('groq_api_key', 'Groq API key')}
        {s.groq_key_from_env && !s.groq_api_key && <p className="muted">The server's GROQ_API_KEY is used until a key is saved here.</p>}
        <label><span>Model</span>
          <input value={form.groq_model ?? s.groq_model ?? ''} disabled={!owner} placeholder={s.default_model}
            onChange={(e) => set('groq_model', e.target.value)} /></label>
        <p className="muted">Get a key at console.groq.com → API Keys. Leave the model blank for {s.default_model}.</p>
        {error && <p className="error" role="alert">{error}</p>}
        {note && <p className="ok-note" role="status">{note}</p>}
        {owner && (
          <div className="modal-foot">
            <button type="button" className="btn" disabled={busy || !s.gmail_user || !s.gmail_app_password} onClick={test}>Send test email</button>
            <button className="pill blue" disabled={busy || !Object.keys(form).length}>{busy ? 'Saving…' : 'Save'}</button>
          </div>
        )}
      </form>
    </div>
  )
}

const SECRETS = ['gmail_app_password', 'groq_api_key']
