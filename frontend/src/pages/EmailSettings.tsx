import { useState, type FormEvent } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import type { AiProvider, AppSettings } from '../types'
import { useApi } from '../ui'

/** The business Gmail that sends vendor orders, and the AI key (Groq or Vercel AI Gateway) that reads order photos. Secrets are never shown. */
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
  const saved = s?.ai_provider ?? 'groq'
  const provider = (form.ai_provider ?? saved) as AiProvider
  // another provider starts on its own default model; going back to the saved one undoes the switch
  const pick = (v: string) => setForm(({ ai_provider, groq_model, ...f }) =>
    v === saved ? f : { ...f, ai_provider: v, groq_model: '' })
  if (!s) return <div className="page"><div className="page-head"><h1>Email & AI</h1></div>{settings.error && <p className="error">{settings.error}</p>}</div>

  const secret = (k: 'gmail_app_password' | 'groq_api_key', label: string) => {
    const has = s[k] && (k !== 'groq_api_key' || provider === saved) // switching provider drops the saved key on Save
    return (
      <label><span>{label}</span>
        <span className="secret-field">
          <input type="password" autoComplete="new-password" value={form[k] ?? ''} disabled={!owner}
            placeholder={has ? 'Saved: type a new one to replace it' : 'Not set'} onChange={(e) => set(k, e.target.value)} />
          {has && <span className="tag green">set</span>}
          {has && owner && <button type="button" className="link-btn" disabled={busy}
            onClick={() => confirm(`Remove the saved ${label.toLowerCase()}?`) && save({ [k]: '' }, 'Removed.')}>Remove</button>}
        </span>
      </label>
    )
  }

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
        <div className="card-label">AI (reads order photos and bills)</div>
        <label><span>Provider</span>
          <select value={provider} disabled={!owner} onChange={(e) => pick(e.target.value)}>
            <option value="groq">Groq</option>
            <option value="vercel">Vercel AI Gateway</option>
          </select></label>
        {secret('groq_api_key', `${PROVIDERS[provider]} API key`)}
        {s.ai_key_from_env && !s.groq_api_key && provider === saved && <p className="muted">The server's key is used until one is saved here.</p>}
        <label><span>Model</span>
          <input value={form.groq_model ?? s.groq_model ?? ''} disabled={!owner} placeholder={s.default_models[provider]}
            onChange={(e) => set('groq_model', e.target.value)} /></label>
        <p className="muted">{KEY_HELP[provider]} Leave the model blank for {s.default_models[provider]}.</p>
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
const PROVIDERS: Record<AiProvider, string> = { groq: 'Groq', vercel: 'Vercel AI Gateway' }
const KEY_HELP: Record<AiProvider, string> = {
  groq: 'Get a key at console.groq.com → API Keys.',
  vercel: 'Get a key at vercel.com → AI Gateway → API Keys (the free credit needs a card added to the Vercel team).',
}
