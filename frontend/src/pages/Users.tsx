import { useEffect, useState, type FormEvent } from 'react'
import { Pencil } from 'lucide-react'
import { api } from '../api'
import { useAuth, type User } from '../auth'
import { EditForm, type Field } from '../ui'

const ROLES = ['owner', 'accounts', 'staff'] as const
const BLANK = { username: '', name: '', password: '', role: 'staff' as User['role'] }
const EDIT_FIELDS: Field[] = [
  { key: 'name', label: 'Name', required: true },
  { key: 'role', label: 'Role', type: 'select', options: ROLES.map((r) => [r, r]) },
  { key: 'password', label: 'New password (leave empty to keep)', type: 'password', pattern: '.{6,}', title: '6 or more characters' },
  { key: 'active', label: 'Can log in', type: 'checkbox' },
]

export default function Users() {
  const { user } = useAuth()
  const [users, setUsers] = useState<User[]>([])
  const [form, setForm] = useState(BLANK)
  const [editing, setEditing] = useState<User | null>(null)
  const [error, setError] = useState('')
  const owner = user?.role === 'owner'

  useEffect(() => {
    if (owner) api<User[]>('/users').then(setUsers).catch((e) => setError(e.message))
  }, [owner])

  if (!owner) {
    return (
      <div className="page">
        <div className="page-head"><h1>Users</h1></div>
        <div className="card empty"><p className="muted">Only the owner can manage users.</p></div>
      </div>
    )
  }

  const add = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    try {
      const u = await api<User>('/users', { method: 'POST', body: JSON.stringify(form) })
      setUsers([...users, u])
      setForm(BLANK)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <div className="page">
      <div className="page-head"><h1>Users</h1></div>
      <div className="card">
        <table className="table">
          <thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Status</th><th /></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td>{u.name}</td><td>{u.username}</td>
                <td className="cap">{u.role}</td><td>{u.active ? 'Active' : 'Disabled'}</td>
                <td className="right"><button className="btn small" onClick={() => setEditing(u)}><Pencil size={13} /> Edit</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editing && (
        <EditForm title={`Edit ${editing.username}`} fields={EDIT_FIELDS}
          initial={{ name: editing.name, role: editing.role, active: editing.active, password: '' }}
          onClose={() => setEditing(null)}
          onSave={async (v) => {
            const u = await api<User>(`/users/${editing.id}`, { method: 'PUT', body: JSON.stringify({ ...v, password: v.password || null }) })
            setUsers(users.map((x) => (x.id === u.id ? u : x)))
          }} />
      )}
      <form className="card form-row" onSubmit={add}>
        <div className="card-label">Add a user</div>
        <input placeholder="Username" value={form.username} required
          onChange={(e) => setForm({ ...form, username: e.target.value })} />
        <input placeholder="Name" value={form.name} required
          onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input placeholder="Password (6+ characters)" type="password" value={form.password} required minLength={6}
          autoComplete="new-password" onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as User['role'] })}>
          {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <button className="pill blue">Add user</button>
        {error && <p className="error" role="alert">{error}</p>}
      </form>
    </div>
  )
}
