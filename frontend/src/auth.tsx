import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { api, getToken, setToken } from './api'
import { jobs } from './outbox'

export type User = {
  id: string
  username: string
  name: string
  role: 'owner' | 'accounts' | 'staff'
  active: boolean
}

type Auth = {
  user: User | null
  signIn: (token: string, user: User) => void
  signOut: () => void
}

const AuthCtx = createContext<Auth | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(!getToken())

  useEffect(() => {
    if (!getToken()) return
    api<User>('/auth/me')
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setReady(true))
  }, [])

  const signIn = (token: string, u: User) => {
    setToken(token)
    setUser(u)
  }
  const signOut = () => {
    const waiting = jobs().length
    if (waiting && !confirm(`${waiting} saved ${waiting === 1 ? 'entry has' : 'entries have'} not reached the server yet. `
      + 'They stay on this device and are sent after the next log in. Log out?')) return
    globalThis.caches?.delete('api') // the data kept for offline use; the next user starts clean
    api('/auth/logout', { method: 'POST' }).catch(() => {})
    setToken(null)
    setUser(null)
  }

  if (!ready) return null
  return <AuthCtx.Provider value={{ user, signIn, signOut }}>{children}</AuthCtx.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthCtx)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}

export function RequireAuth({ children }: { children: ReactNode }) {
  return useAuth().user ? children : <Navigate to="/login" replace />
}
