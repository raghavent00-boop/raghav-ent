import { FileText } from 'lucide-react'
import type { Page } from '../nav'

/** Vyapar-style empty screen for modules that later phases fill in. */
export default function Placeholder({ page }: { page: Page }) {
  return (
    <div className="page">
      <div className="page-head">
        <h1>{page.label}</h1>
      </div>
      <div className="card empty">
        <div className="empty-art"><FileText size={40} /></div>
        <h3>No transactions to show</h3>
        <p className="muted">This screen is built in Phase {page.phase}.</p>
      </div>
    </div>
  )
}
