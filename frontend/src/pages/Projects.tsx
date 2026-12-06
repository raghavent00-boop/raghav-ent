import { useState, type CSSProperties } from 'react'
import { FileSpreadsheet, Pencil, Plus, Trash2 } from 'lucide-react'
import { api, download } from '../api'
import { WORKSPACES } from '../nav'
import type { Project } from '../types'
import { EditForm, Split, useApi, type Field } from '../ui'

const SPACES = WORKSPACES.filter((w) => w.id !== 'overall')

const FIELDS: Field[] = [
  { key: 'name', label: 'Jail name', required: true, wide: true },
  { key: 'code', label: 'Short code', required: true, placeholder: 'e.g. YCJ', pattern: '[A-Za-z0-9\\-]{1,10}', title: 'Up to 10 letters or digits' },
  { key: 'phone', label: 'Phone' },
  { key: 'workspaces', label: 'Orders in', type: 'checks', wide: true, options: SPACES.map((w) => [w.id, `${w.label} (${w.note})`]) },
  { key: 'contact_person', label: 'Contact person', wide: true },
  { key: 'address', label: 'Address', type: 'textarea' },
  { key: 'sections', label: 'Gates or sections', type: 'textarea' },
  { key: 'active', label: 'Active', type: 'checkbox', wide: true },
]

export default function Projects() {
  const projects = useApi<Project[]>('/projects')
  const [selId, setSelId] = useState<string | null>(null)
  const [editing, setEditing] = useState<Project | 'new' | null>(null)
  const [error, setError] = useState('')
  const list = projects.data ?? []
  const sel = list.find((p) => p.id === selId) ?? list[0]

  const save = async (v: Record<string, unknown>) => {
    const saved = await api<Project>(editing === 'new' ? '/projects' : `/projects/${(editing as Project).id}`, {
      method: editing === 'new' ? 'POST' : 'PUT',
      body: JSON.stringify(v),
    })
    await projects.reload()
    setSelId(saved.id)
  }
  const remove = async (p: Project) => {
    if (!confirm(`Delete ${p.name}?`)) return
    try {
      await api(`/projects/${p.id}`, { method: 'DELETE' })
      await projects.reload()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="page wide-page">
      <div className="page-head">
        <h1>Projects (Jails)</h1>
        <div className="actions">
          <button className="btn" onClick={() => download('/projects-export', 'Projects.xlsx').catch((e) => setError(e.message))}>
            <FileSpreadsheet size={15} /> Excel
          </button>
          <button className="pill red" onClick={() => setEditing('new')}><Plus size={15} /> Add Jail</button>
        </div>
      </div>
      {(error || projects.error) && <p className="error" role="alert">{error || projects.error}</p>}

      <Split
        list={
          <>
            <div className="list-head"><span>JAIL</span><span>CODE</span></div>
            <div className="list-rows">
              {list.map((p) => (
                <button key={p.id} className={`list-row${p.id === sel?.id ? ' on' : ''}${p.active ? '' : ' off'}`}
                  onClick={() => setSelId(p.id)}>
                  <span>{p.name}</span><span>{p.code}</span>
                </button>
              ))}
            </div>
          </>
        }
        detail={sel && (
          <>
            <div className="card">
              <div className="detail-head">
                <h2>{sel.name} <small className="tag">{sel.code}</small></h2>
                <div className="actions">
                  <button className="icon-btn" title="Edit" aria-label="Edit jail" onClick={() => setEditing(sel)}><Pencil size={16} /></button>
                  <button className="icon-btn" title="Delete" aria-label="Delete jail" onClick={() => remove(sel)}><Trash2 size={16} /></button>
                </div>
              </div>
              <div className="ws-chips">
                {SPACES.filter((w) => sel.workspaces.includes(w.id)).map((w) => (
                  <span key={w.id} className="ws-chip" style={{ '--tab': w.color } as CSSProperties}>{w.label}</span>
                ))}
              </div>
              <dl className="facts">
                <div><dt>Contact person</dt><dd>{sel.contact_person ?? '—'}</dd></div>
                <div><dt>Phone</dt><dd>{sel.phone ?? '—'}</dd></div>
                <div className="wide"><dt>Address</dt><dd>{sel.address ?? '—'}</dd></div>
                <div className="wide"><dt>Gates or sections</dt><dd>{sel.sections ?? '—'}</dd></div>
                {!sel.active && <div><dt>Status</dt><dd>Inactive</dd></div>}
              </dl>
            </div>
            <div className="card empty">
              <h3>No transactions to show</h3>
              <p className="muted">Demand orders, challans, CC and invoices for this jail appear here as they are built (Phases 2–5).</p>
            </div>
          </>
        )}
      />

      {editing && (
        <EditForm
          title={editing === 'new' ? 'Add Jail' : 'Edit Jail'}
          fields={FIELDS}
          initial={editing === 'new' ? { workspaces: ['canteen', 'gat1', 'gat2'], active: true } : editing}
          onSave={save}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}
