import { useEffect, useState } from 'react'
import { CloudOff, Download, UploadCloud } from 'lucide-react'
import { discard, OPEN, retry, sync, useOutbox, type Job } from './outbox'
import { WORKSPACES } from './nav'
import { Modal, dmy, useApi } from './ui'

type Named = { id: string; name: string; code?: string }
type Rec = Record<string, unknown>
const LINE_KEYS = ['delivered', 'accepted', 'final', 'qty', 'rate', 'gst_rate', 'purchase_rate', 'cc_qty', 'supplier', 'remark']
const HIDDEN = new Set(['id', 'lines', 'version', 'kind', 'position', 'challan_id', 'bill_id', 'source'])
const LABELS: Record<string, string> = { project_id: 'jail', billing_id: 'billed to', party_id: 'vendor', to_fund_id: 'to fund' }

/** Header button: offline, saves waiting to be sent, and the ones that need you. Also "Install app". */
export default function Outbox() {
  const { jobs, online } = useOutbox()
  const [open, setOpen] = useState(false)
  const [install, setInstall] = useState<(Event & { prompt: () => void }) | null>(null)
  useEffect(() => {
    const show = () => setOpen(true)
    const offer = (e: Event) => { e.preventDefault(); setInstall(e as Event & { prompt: () => void }) }
    addEventListener(OPEN, show)
    addEventListener('beforeinstallprompt', offer)
    return () => { removeEventListener(OPEN, show); removeEventListener('beforeinstallprompt', offer) }
  }, [])
  const stuck = jobs.filter((j) => j.status !== 'waiting').length
  const waiting = jobs.length - stuck

  return (
    <>
      {install && (
        <button className="net-pill" onClick={() => { install.prompt(); setInstall(null) }} title="Install this app on this device">
          <Download size={14} /> Install app
        </button>
      )}
      {(!online || jobs.length > 0) && (
        <button className={`net-pill${stuck ? ' bad' : !online ? ' off' : ''}`} onClick={() => setOpen(true)}>
          {online ? <UploadCloud size={14} /> : <CloudOff size={14} />}
          {!online && 'Offline'}{!online && jobs.length > 0 && ' · '}
          {waiting > 0 && `${waiting} to send`}{waiting > 0 && stuck > 0 && ' · '}{stuck > 0 && `${stuck} need you`}
        </button>
      )}
      {open && <OutboxList jobs={jobs} online={online} onClose={() => setOpen(false)} />}
    </>
  )
}

function OutboxList({ jobs, online, onClose }: { jobs: Job[]; online: boolean; onClose: () => void }) {
  const [comparing, setComparing] = useState<string | null>(null)
  const job = jobs.find((j) => j.id === comparing)
  if (job?.current) return <Compare job={job} onClose={() => setComparing(null)} />
  const where = (j: Job) => WORKSPACES.find((w) => j.path.startsWith(`/ws/${w.id}/`))?.label ?? 'Cash & Bank'

  return (
    <Modal title="Saved on this device" onClose={onClose}>
      <p className="muted">
        {online ? 'These go to the server in the order they were saved.' : 'You are offline. These go to the server, in order, once the internet is back.'}
        {' '}A new DC with no number gets the next number when it arrives.
      </p>
      {!jobs.length && <p>Nothing waiting: everything has reached the server.</p>}
      <table className="table compact">
        <tbody>
          {jobs.map((j) => (
            <tr key={j.id}>
              <td>
                <div>{j.label}</div>
                <div className="muted small">{where(j)} · {j.method === 'POST' ? 'new' : 'changed'} · saved {new Date(j.at).toLocaleString('en-IN')}</div>
                {j.status === 'failed' && <div className="error">Not accepted: {j.error}</div>}
                {j.status === 'conflict' && <div className="error">Someone changed this on the server after you opened it.</div>}
              </td>
              <td className="right nowrap">
                {j.status === 'waiting' && <span className="tag">waiting</span>}
                {j.status === 'conflict' && <button className="btn small" onClick={() => setComparing(j.id)}>Compare</button>}
                {j.status === 'failed' && <button className="btn small" onClick={() => retry(j)}>Try again</button>}
                {j.status !== 'waiting' && (
                  <button className="btn small" onClick={() => confirm(`Throw away "${j.label}"? It will not reach the server.`) && discard(j.id)}>
                    Discard
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="modal-foot">
        {online && jobs.some((j) => j.status === 'waiting') && <button className="btn" onClick={() => sync()}>Send now</button>}
        <button className="pill blue" onClick={onClose}>Close</button>
      </div>
    </Modal>
  )
}

const norm = (v: unknown) => (v == null || v === '' ? '' : typeof v === 'number' || (typeof v === 'string' && v.trim() !== '' && !isNaN(Number(v))) ? String(Number(v)) : String(v))

/** Both versions side by side: what the server has now, and what you saved. */
function Compare({ job, onClose }: { job: Job; onClose: () => void }) {
  const lists = [useApi<Named[]>('/items'), useApi<Named[]>('/projects'), useApi<Named[]>('/parties'),
    useApi<Named[]>('/funds'), useApi<Named[]>('/companies')]
  const names = new Map(lists.flatMap((l) => l.data ?? []).map((x) => [x.id, x.code ?? x.name]))
  const mine = job.body
  const theirs = job.current!
  const show = (k: string, v: unknown) => (norm(v) === '' ? '—' : k.endsWith('_id') ? names.get(String(v)) ?? String(v)
    : /^\d{4}-\d{2}-\d{2}$/.test(String(v)) ? dmy(String(v)) : norm(v))
  const keys = Object.keys(mine).filter((k) => !HIDDEN.has(k) && k in theirs && (norm(mine[k]) !== '' || norm(theirs[k]) !== ''))
  const line = (l?: Rec) => l && [names.get(String(l.item_id)) ?? l.item ?? l.vendor_item,
    ...LINE_KEYS.filter((k) => norm(l[k]) !== '').map((k) => `${k.replace('_', ' ')} ${norm(l[k])}`)].join(' · ')
  const mineLines = (mine.lines as Rec[] | undefined) ?? []
  const theirLines = (theirs.lines as Rec[] | undefined) ?? []
  const lineRows = Array.from({ length: Math.max(mineLines.length, theirLines.length) }, (_, i) => [line(theirLines[i]), line(mineLines[i])])
  const label = (k: string) => LABELS[k] ?? k.replace(/_id$/, '').replaceAll('_', ' ')

  return (
    <Modal title={`Two versions: ${job.label}`} onClose={onClose}>
      <p className="muted">Someone changed this on the server after you opened it. Keep one; the other is dropped.</p>
      <div className="scroll-x">
        <table className="table compact compare">
          <thead><tr><th /><th>On the server now</th><th>Yours</th></tr></thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k} className={norm(mine[k]) !== norm(theirs[k]) ? 'diff' : ''}>
                <th className="cap">{label(k)}</th><td>{show(k, theirs[k])}</td><td>{show(k, mine[k])}</td>
              </tr>
            ))}
            {lineRows.map(([t, m], i) => (
              <tr key={`l${i}`} className={t !== m ? 'diff' : ''}>
                <th>Line {i + 1}</th><td>{t ?? '—'}</td><td>{m ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="modal-foot">
        <button className="btn" onClick={() => { discard(job.id); onClose() }}>Keep the server's</button>
        <button className="pill blue" onClick={() => { retry(job, true); onClose() }}>Keep mine</button>
      </div>
    </Modal>
  )
}
