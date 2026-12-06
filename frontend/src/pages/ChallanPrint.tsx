import { useEffect, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import { FileSpreadsheet, Printer, X } from 'lucide-react'
import { api, download } from '../api'
import type { Challan, ChallanDoc } from '../types'
import { dmy, qty, rupees } from '../ui'

type Docs = { challan: Challan & { jail: string | null; jail_address: string | null }; documents: ChallanDoc[] }

/** The challans one DC prints as: the billing party's full one (laid out like NCCF's printed form)
 *  and the company's, each at most ₹99,997 with GST. Each prints or saves as PDF under its export name. */
export default function ChallanPrint({ ws, id, onClose }: { ws: string; id: string; onClose: () => void }) {
  const [basis, setBasis] = useState<'final' | 'delivered'>('final')
  const [data, setData] = useState<Docs | null>(null)
  const [only, setOnly] = useState<number | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api<Docs>(`/ws/${ws}/challans/${id}/documents?basis=${basis}`).then(setData).catch((e) => setError(e.message))
  }, [ws, id, basis])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [onClose])

  const print = (i: number | null) => {
    flushSync(() => setOnly(i))
    const title = document.title
    // the browser offers the page title as the PDF's file name
    document.title = i == null ? `DC${data!.challan.number}_all` : data!.documents[i].file_name
    window.print()
    document.title = title
    setOnly(null)
  }

  return createPortal(
    <div className="print-view" role="dialog" aria-label="Print challans">
      <div className="print-bar no-print">
        <b>DC {data?.challan.number}</b>
        <div className="chips flat">
          {(['final', 'delivered'] as const).map((b) => (
            <button key={b} className={`chip${basis === b ? ' on' : ''}`} onClick={() => setBasis(b)}>
              {b === 'final' ? 'Final qty' : 'Delivered qty'}
            </button>
          ))}
        </div>
        <span className="spacer" />
        <button className="pill blue" onClick={() => print(null)} disabled={!data}><Printer size={15} /> Print all</button>
        <button className="icon-btn" aria-label="Close" onClick={onClose}><X size={18} /></button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {data?.documents.map((d, i) => (
        <section key={d.number} className={`doc${only != null && only !== i ? ' no-print' : ''}`}>
          <div className="doc-actions no-print">
            <span className="muted">{d.file_name}</span>
            <button className="btn" onClick={() => print(i)}><Printer size={14} /> Print / PDF</button>
            <button className="btn" onClick={() => download(`/ws/${ws}/challans/${id}/excel?basis=${basis}&doc=${i}`,
              `${d.file_name}.xlsx`).catch((e) => setError(e.message))}><FileSpreadsheet size={14} /> Excel</button>
          </div>
          {d.kind === 'billing' ? <BillingDoc d={d} c={data.challan} /> : <CompanyDoc d={d} c={data.challan} />}
        </section>
      ))}
    </div>,
    document.body,
  )
}

function BillingDoc({ d, c }: { d: ChallanDoc; c: Docs['challan'] }) {
  return (
    <div className="sheet">
      <header className="sheet-head center">
        <h2>{d.vendor}</h2>
        {d.vendor_address && <p className="pre">{d.vendor_address}</p>}
      </header>
      <div className="sheet-meta">
        <span><b>DATE :</b> {dmy(c.date)}</span>
        <span><b>DELIVERY CHALLAN NUMBER :-</b> <big>{c.number}</big></span>
      </div>
      <p className="sheet-to">Delivered to: {c.jail}{c.order_no && ` · Order no ${c.order_no}`}{c.order_date && ` dated ${dmy(c.order_date)}`}</p>
      <table className="sheet-table">
        <thead><tr><th>SR NO</th><th>ITEM NAME</th><th>QTY</th><th>REMARK</th></tr></thead>
        <tbody>
          {d.lines.map((l, i) => (
            <tr key={i}><td className="center">{i + 1}</td><td>{l.item}</td><td className="right">{qty(l.qty)} {l.unit}</td><td>{l.remark}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="sheet-note">
        NOTE: WE ACKNOWLEDGE RECEIPT OF THE MATERIALS IN THE EXACT QUANTITY AND GOOD QUALITY AS PER THE ORDER.
        KINDLY HAND OVER THE DELIVERY CHALLAN TO OUR REPRESENTATIVE AFTER VERIFYING AND ACCOUNTING FOR ALL THE
        MATERIALS RECEIVED.
      </p>
      <div className="sheet-foot">
        <div><p>SIGN &amp; NAME OF DELIVERER.</p><p>SIGN &amp; NAME OF RECEIVER.</p></div>
        <div><p>VEHICLE NO :</p><p>DRIVER NAME :</p><p>TIME IN :</p><p>TIME OUT :</p></div>
      </div>
    </div>
  )
}

function CompanyDoc({ d, c }: { d: ChallanDoc; c: Docs['challan'] }) {
  return (
    <div className="sheet">
      <header className="sheet-head">
        <h2>{d.vendor}</h2>
        <span className="sheet-title">DELIVERY CHALLAN</span>
      </header>
      <div className="sheet-meta">
        <span><b>Challan no:</b> {d.number}</span>
        <span><b>Date:</b> {dmy(c.date)}</span>
      </div>
      <p className="sheet-to">For: {c.jail}{c.order_no && ` · Order no ${c.order_no}`}</p>
      <table className="sheet-table">
        <thead>
          <tr><th>#</th><th>ITEM</th><th>HSN</th><th>QTY</th><th>RATE</th><th>TAXABLE</th><th>GST</th><th>AMOUNT</th></tr>
        </thead>
        <tbody>
          {d.lines.map((l, i) => (
            <tr key={i}>
              <td className="center">{i + 1}</td><td>{l.item}</td><td>{l.hsn}</td><td className="right">{qty(l.qty)} {l.unit}</td>
              <td className="right">{qty(l.rate)}</td><td className="right">{qty(l.taxable)}</td>
              <td className="right">{qty(l.gst)} <small>({l.gst_rate}%)</small></td><td className="right">{qty(l.total)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr><td /><td><b>TOTAL</b></td><td /><td /><td /><td className="right">{qty(d.taxable)}</td><td className="right">{qty(d.gst)}</td>
            <td className="right"><b>{rupees(d.total)}</b></td></tr>
        </tfoot>
      </table>
      <div className="sheet-foot">
        <div><p>Receiver's signature</p></div>
        <div><p>For {d.vendor}</p><p>Authorised signatory</p></div>
      </div>
    </div>
  )
}
