import { useEffect, type Dispatch, type SetStateAction } from 'react'
import { createPortal } from 'react-dom'
import { Plus, Printer, Trash2, X } from 'lucide-react'
import type { DocLineOut, Item } from '../types'
import { qty, rupees } from '../ui'

/** One editable line of a sale invoice, credit note, purchase order or debit note. */
export type LineRow = { item: string; qty: string; rate: string; gst_rate: string }
export const blankLine = (): LineRow => ({ item: '', qty: '', rate: '', gst_rate: '' })
export const toRows = (lines: DocLineOut[]): LineRow[] =>
  lines.map((l) => ({ item: l.item_name, qty: String(l.qty), rate: String(l.rate), gst_rate: String(l.gst_rate) }))
const round2 = (n: number) => Math.round(n * 100) / 100

/** Rows worked out against the item list: the picked item, its rate and GST (the item's when left blank). */
export function useLines(rows: LineRow[], items: Item[] | null) {
  const byName = new Map((items ?? []).map((i) => [i.name, i]))
  const item = (r: LineRow) => byName.get(r.item.trim().toUpperCase())
  const rate = (r: LineRow) => (r.rate === '' ? item(r)?.rate ?? 0 : Number(r.rate))
  const gstRate = (r: LineRow) => (r.gst_rate === '' ? item(r)?.gst_rate ?? 0 : Number(r.gst_rate))
  const value = (r: LineRow) => {
    const taxable = round2(Number(r.qty) * rate(r))
    return { taxable, gst: round2(taxable * gstRate(r) / 100) }
  }
  const used = rows.filter((r) => r.item.trim())
  const taxable = round2(used.reduce((a, r) => a + value(r).taxable, 0))
  const gst = round2(used.reduce((a, r) => a + value(r).gst, 0))
  /** The lines to send, or an error to show. */
  const payload = (): { lines: object[] } | { error: string } => {
    const wrong = used.find((r) => !item(r))
    if (wrong) return { error: `"${wrong.item}" is not in your item list` }
    if (!used.length) return { error: 'Add at least one line' }
    return { lines: used.map((r) => ({ item_id: item(r)!.id, qty: r.qty || 0, rate: rate(r), gst_rate: r.gst_rate })) }
  }
  return { item, rate, value, taxable, gst, payload }
}

export function ItemLines({ rows, setRows, items, lines, roundOff, setRoundOff }: {
  rows: LineRow[]; setRows: Dispatch<SetStateAction<LineRow[]>>; items: Item[] | null
  lines: ReturnType<typeof useLines>; roundOff?: string; setRoundOff?: (v: string) => void
}) {
  const setR = (i: number, k: keyof LineRow, v: string) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)))
  const total = round2(lines.taxable + lines.gst + Number(roundOff || 0))
  return (
    <div className="scroll-x">
      <table className="table dc-lines">
        <thead>
          <tr><th>#</th><th className="item-col">Item</th><th>Qty</th><th>Unit</th><th>Rate</th><th>GST %</th>
            <th className="right">Taxable</th><th className="right">Amount</th><th /></tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const it = lines.item(r)
            const v = lines.value(r)
            return (
              <tr key={i}>
                <td className="muted">{i + 1}</td>
                <td className="item-col"><input list="doc-items" value={r.item} aria-label={`Item row ${i + 1}`}
                  onChange={(e) => setR(i, 'item', e.target.value)} /></td>
                <td><input type="number" step="any" min={0} required={!!r.item.trim()} value={r.qty} aria-label={`Qty row ${i + 1}`}
                  onChange={(e) => setR(i, 'qty', e.target.value)} /></td>
                <td className="muted">{it?.unit ?? ''}</td>
                <td><input type="number" step="any" min={0} value={r.rate} placeholder={it?.rate != null ? String(it.rate) : ''}
                  aria-label={`Rate row ${i + 1}`} onChange={(e) => setR(i, 'rate', e.target.value)} /></td>
                <td className="narrow"><input type="number" step="any" min={0} max={100} value={r.gst_rate}
                  placeholder={it ? String(it.gst_rate) : '0'} aria-label={`GST row ${i + 1}`} onChange={(e) => setR(i, 'gst_rate', e.target.value)} /></td>
                <td className="right nowrap">{rupees(v.taxable)}</td>
                <td className="right nowrap">{rupees(round2(v.taxable + v.gst))}</td>
                <td><button type="button" className="icon-btn" aria-label={`Remove row ${i + 1}`}
                  onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((_, j) => j !== i) : [blankLine()]))}><Trash2 size={15} /></button></td>
              </tr>
            )
          })}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={2}><button type="button" className="btn" onClick={() => setRows((rs) => [...rs, blankLine()])}><Plus size={14} /> Add row</button></td>
            <td colSpan={4} className="right muted">{setRoundOff ? 'Round off' : 'Total'}</td>
            <td className="right nowrap">{rupees(lines.taxable)}</td>
            <td className="right nowrap">
              {setRoundOff && <input type="number" step="0.01" value={roundOff ?? ''} aria-label="Round off"
                onChange={(e) => setRoundOff(e.target.value)} />}
              <b> {rupees(total)}</b>
            </td><td />
          </tr>
        </tfoot>
      </table>
      <datalist id="doc-items">{items?.filter((i) => i.active).map((i) => <option key={i.id} value={i.name} />)}</datalist>
    </div>
  )
}

/** A printable invoice, credit note, purchase order or debit note; prints or saves as PDF under `fileName`. */
export function DocPrint({ title, from, to, meta, lines, totals, note, fileName, onClose }: {
  title: string; from: string; to: { label: string; name: string; address?: string | null; gstin?: string | null }
  meta: [string, string][]; lines: DocLineOut[]; totals: [string, number][]; note?: string; fileName: string
  onClose: () => void
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  }, [onClose])
  const print = () => {
    const old = document.title
    document.title = fileName // the browser offers it as the PDF's file name
    window.print()
    document.title = old
  }
  return createPortal(
    <div className="print-view" role="dialog" aria-label={`Print ${title}`}>
      <div className="print-bar no-print">
        <b>{title}</b><span className="muted">{fileName}</span>
        <span className="spacer" />
        <button className="pill blue" onClick={print}><Printer size={15} /> Print / PDF</button>
        <button className="icon-btn" aria-label="Close" onClick={onClose}><X size={18} /></button>
      </div>
      <section className="doc">
        <div className="sheet">
          <header className="sheet-head">
            <h2>{from}</h2>
            <span className="sheet-title">{title.toUpperCase()}</span>
          </header>
          <div className="sheet-meta">{meta.map(([k, v]) => <span key={k}><b>{k}:</b> {v}</span>)}</div>
          <p className="sheet-to">
            {to.label}: <b>{to.name}</b>{to.gstin && ` · GSTIN ${to.gstin}`}
            {to.address && <><br /><span className="pre">{to.address}</span></>}
          </p>
          <table className="sheet-table">
            <thead>
              <tr><th>#</th><th>ITEM</th><th>HSN</th><th>QTY</th><th>RATE</th><th>TAXABLE</th><th>GST</th><th>AMOUNT</th></tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={l.id}>
                  <td className="center">{i + 1}</td><td>{l.item_name}</td><td>{l.hsn}</td><td className="right">{qty(l.qty)} {l.unit}</td>
                  <td className="right">{qty(l.rate)}</td><td className="right">{qty(l.taxable)}</td>
                  <td className="right">{qty(l.gst)} <small>({l.gst_rate}%)</small></td><td className="right">{qty(l.total)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              {totals.map(([k, v]) => (
                <tr key={k}><td colSpan={7} className="right"><b>{k}</b></td><td className="right"><b>{rupees(v)}</b></td></tr>
              ))}
            </tfoot>
          </table>
          {note && <p className="sheet-note">{note}</p>}
          <div className="sheet-foot">
            <div><p>Receiver's signature</p></div>
            <div><p>For {from}</p><p>Authorised signatory</p></div>
          </div>
        </div>
      </section>
    </div>,
    document.body,
  )
}
