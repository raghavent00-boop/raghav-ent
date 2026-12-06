import { useEffect, useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { api } from './api'
import { useAuth, type User } from './auth'

export default function Login() {
  const { user, signIn } = useAuth()
  const navigate = useNavigate()
  const [needsSetup, setNeedsSetup] = useState<boolean | null>(null)
  const [needsCode, setNeedsCode] = useState(false) // online, making the owner takes the setup code from Render
  const [form, setForm] = useState({ username: '', name: '', password: '', code: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api<{ needs_setup: boolean; needs_code: boolean }>('/auth/status')
      .then((s) => { setNeedsSetup(s.needs_setup); setNeedsCode(s.needs_code) })
      .catch((e) => setError(`Cannot reach the server: ${e.message}`))
  }, [])

  if (user) return <Navigate to="/canteen" replace />

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [k]: e.target.value })

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { code, ...owner } = form
      const body = needsSetup ? owner : { username: form.username, password: form.password }
      const r = await api<{ token: string; user: User }>(needsSetup ? '/auth/setup' : '/auth/login', {
        method: 'POST',
        body: JSON.stringify(body),
        headers: needsSetup ? { 'X-Setup-Code': code } : {},
      })
      signIn(r.token, r.user)
      navigate('/canteen', { replace: true })
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <form className="card login-card" onSubmit={submit}>
        <div className="login-brand">
          <span className="dot">R</span>
          <div>
            <b>Raghav &amp; Rama Enterprises</b>
            <div className="muted">Jail supply accounts</div>
          </div>
        </div>
        {needsSetup === null && !error && <p className="muted">Connecting…</p>}
        {needsSetup !== null && (
          <>
            <h2>{needsSetup ? 'Create the owner account' : 'Log in'}</h2>
            {needsSetup && (
              <p className="muted">First time here. This account can add the other users later.</p>
            )}
            <label>
              Username
              <input value={form.username} onChange={set('username')} autoFocus required autoComplete="username" />
            </label>
            {needsSetup && (
              <label>
                Your name
                <input value={form.name} onChange={set('name')} required />
              </label>
            )}
            <label>
              Password
              <input
                type="password"
                value={form.password}
                onChange={set('password')}
                required
                minLength={needsSetup ? 6 : undefined}
                autoComplete={needsSetup ? 'new-password' : 'current-password'}
              />
            </label>
            {needsSetup && needsCode && (
              <label>
                Setup code
                <input value={form.code} onChange={set('code')} required autoComplete="off" />
              </label>
            )}
            <button className="pill red wide" disabled={busy}>
              {needsSetup ? 'Create owner and continue' : 'Log in'}
            </button>
          </>
        )}
        {error && <p className="error" role="alert">{error}</p>}
      </form>
    </div>
  )
}
