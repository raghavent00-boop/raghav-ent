import { useState } from 'react'
import { Download, Upload } from 'lucide-react'
import { download } from '../api'
import { useAuth } from '../auth'
import { today } from '../ui'
import { LoadWorkbook } from './Challans'
import { ImportRateSheet } from './Items'

/** Utilities → Backup: the whole business in one file, to keep somewhere other than this computer. */
export function Backup() {
  const owner = useAuth().user?.role === 'owner'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const save = () => {
    setBusy(true)
    setError('')
    download('/backup', `Backup ${today()}.zip`).catch((e) => setError(e.message)).finally(() => setBusy(false))
  }
  return (
    <div className="page">
      <div className="page-head"><h1>Backup</h1></div>
      <div className="card">
        <p>
          One file with everything: all three workspaces, Cash &amp; Bank, items, parties, users and the attached bill
          photos. Download one at least once a week and keep it somewhere other than this computer, such as Google
          Drive or a pen drive.
        </p>
        {owner
          ? <button className="btn" disabled={busy} onClick={save}><Download size={15} /> {busy ? 'Making the backup…' : 'Download backup'}</button>
          : <p className="muted">Only the owner can download a backup.</p>}
        {error && <p className="error" role="alert">{error}</p>}
        <p className="muted">To put a backup back, see "Restore a backup" in the README.</p>
      </div>
    </div>
  )
}

/** Utilities → Import from Excel: the rate sheet and the old monthly workbooks, in one place. */
export function ImportExcel() {
  const [open, setOpen] = useState<'' | 'rates' | 'workbook'>('')
  const close = () => setOpen('')
  return (
    <div className="page">
      <div className="page-head"><h1>Import from Excel</h1></div>
      <div className="card">
        <div className="card-label">1. Rate sheet</div>
        <p className="muted">The RATE SHEET 26-28 tab of a monthly workbook: adds or updates the items with HSN, GST and rates.</p>
        <button className="btn" onClick={() => setOpen('rates')}><Upload size={15} /> Import rate sheet</button>
      </div>
      <div className="card">
        <div className="card-label">2. Monthly workbook</div>
        <p className="muted">
          A month's workbook (SEP-2026.xlsx and so on): DRY CANTEEN, WET CANTEEN, RATION and GAT NO.2 become delivery
          challans with their CC in Canteen, Gat 1 and Gat 2; PAYMENTSHEET and DAILY EXPENSE become Cash &amp; Bank
          entries. A file that was loaded once is refused the second time.
        </p>
        <button className="btn" onClick={() => setOpen('workbook')}><Upload size={15} /> Load monthly workbook</button>
      </div>
      {open === 'rates' && <ImportRateSheet onClose={close} onDone={() => {}} />}
      {open === 'workbook' && <LoadWorkbook onClose={close} onDone={() => {}} />}
    </div>
  )
}
