import { useEffect, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import { Columns3, FileSpreadsheet, Printer, X } from 'lucide-react'
import { api, download } from '../api'
import type { Challan, ChallanDoc } from '../types'
import { dmy, qty, rupees } from '../ui'

type Docs = { challan: Challan & { jail: string | null; jail_address: string | null }; documents: ChallanDoc[] }
type Kind = ChallanDoc['kind']

/** Columns that can be left off each kind of challan; item name and quantity always print. */
const OPTIONAL: Record<Kind, [string, string][]> = {
  billing: [['sr', 'Sr no'], ['remark', 'Remark']],
  company: [['sr', '#'], ['hsn', 'HSN'], ['rate', 'Rate'], ['taxable', 'Taxable'], ['gst', 'GST'], ['amount', 'Amount']],
}
const COLS_KEY = 'dc-columns'
export type Columns = Record<Kind, string[]>

/** The columns picked on this device (all of them until changed); the server's PDFs follow them too. */
export const savedColumns = (): Columns => ({
  billing: OPTIONAL.billing.map(([k]) => k), company: OPTIONAL.company.map(([k]) => k),
  ...JSON.parse(localStorage.getItem(COLS_KEY) ?? '{}'),
})

/** The challans one DC prints as: the billing party's full one (laid out like NCCF's printed form)
 *  and the company's, each at most ₹99,997 with GST. Each prints or saves as PDF under its export name. */
export default function ChallanPrint({ ws, id, onClose }: { ws: string; id: string; onClose: () => void }) {
  const [basis, setBasis] = useState<'final' | 'delivered'>('final')
  const [data, setData] = useState<Docs | null>(null)
  const [only, setOnly] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [cols, setCols] = useState(savedColumns)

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
  const toggle = (kind: Kind, key: string) => {
    const next = { ...cols, [kind]: cols[kind].includes(key) ? cols[kind].filter((k) => k !== key) : [...cols[kind], key] }
    localStorage.setItem(COLS_KEY, JSON.stringify(next))
    setCols(next)
  }
  const nameOf = (kind: Kind) => data?.documents.find((d) => d.kind === kind)?.vendor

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
        <details className="col-picker">
          <summary className="btn"><Columns3 size={15} /> Columns</summary>
          <div className="col-menu">
            {(['billing', 'company'] as const).map((kind) => (
              <fieldset key={kind}>
                <legend>{kind === 'billing' ? `${nameOf(kind) ?? 'NCCF'} challan` : `${nameOf(kind) ?? 'Company'} challans`}</legend>
                <label><input type="checkbox" checked disabled /> Item name and quantity</label>
                {OPTIONAL[kind].map(([k, l]) => (
                  <label key={k}><input type="checkbox" checked={cols[kind].includes(k)} onChange={() => toggle(kind, k)} /> {l}</label>
                ))}
              </fieldset>
            ))}
          </div>
        </details>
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
          {d.kind === 'billing' ? <BillingDoc d={d} c={data.challan} cols={cols.billing} />
            : <CompanyDoc d={d} c={data.challan} cols={cols.company} />}
        </section>
      ))}
    </div>,
    document.body,
  )
}

type DocProps = { d: ChallanDoc; c: Docs['challan']; cols: string[] }

function BillingDoc({ d, c, cols }: DocProps) {
  const on = (k: string) => cols.includes(k)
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
      {c.delivery_to && <p className="sheet-to">Delivery to: {c.delivery_to}</p>}
      <table className="sheet-table">
        <thead><tr>{on('sr') && <th>SR NO</th>}<th>ITEM NAME</th><th>QTY</th>{on('remark') && <th>REMARK</th>}</tr></thead>
        <tbody>
          {d.lines.map((l, i) => (
            <tr key={i}>
              {on('sr') && <td className="center">{i + 1}</td>}<td>{l.item}</td><td className="right">{qty(l.qty)} {l.unit}</td>
              {on('remark') && <td>{l.remark}</td>}
            </tr>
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

function CompanyDoc({ d, c, cols }: DocProps) {
  const on = (k: string) => cols.includes(k)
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
      {c.delivery_to && <p className="sheet-to">Delivery to: {c.delivery_to}</p>}
      <table className="sheet-table">
        <thead>
          <tr>
            {on('sr') && <th>#</th>}<th>ITEM</th>{on('hsn') && <th>HSN</th>}<th>QTY</th>{on('rate') && <th>RATE</th>}
            {on('taxable') && <th>TAXABLE</th>}{on('gst') && <th>GST</th>}{on('amount') && <th>AMOUNT</th>}
          </tr>
        </thead>
        <tbody>
          {d.lines.map((l, i) => (
            <tr key={i}>
              {on('sr') && <td className="center">{i + 1}</td>}<td>{l.item}</td>{on('hsn') && <td>{l.hsn}</td>}
              <td className="right">{qty(l.qty)} {l.unit}</td>{on('rate') && <td className="right">{qty(l.rate)}</td>}
              {on('taxable') && <td className="right">{qty(l.taxable)}</td>}
              {on('gst') && <td className="right">{qty(l.gst)} <small>({l.gst_rate}%)</small></td>}
              {on('amount') && <td className="right">{qty(l.total)}</td>}
            </tr>
          ))}
        </tbody>
        {(on('taxable') || on('gst') || on('amount')) && (
          <tfoot>
            <tr>
              {on('sr') && <td />}<td><b>TOTAL</b></td>{on('hsn') && <td />}<td />{on('rate') && <td />}
              {on('taxable') && <td className="right">{qty(d.taxable)}</td>}{on('gst') && <td className="right">{qty(d.gst)}</td>}
              {on('amount') && <td className="right"><b>{rupees(d.total)}</b></td>}
            </tr>
          </tfoot>
        )}
      </table>
      <div className="sheet-foot">
        <div><p>Receiver's signature</p></div>
        <div><p>For {d.vendor}</p><p>Authorised signatory</p></div>
      </div>
    </div>
  )
}
