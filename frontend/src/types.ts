// Shapes the server returns for the shared masters (Phase 1).

export type Item = {
  id: string
  name: string
  hsn: string | null
  gst_rate: number
  unit: string
  category: 'dry' | 'wet' | 'ration' | 'vegetable'
  weight: string | null
  default_vendor_id: string | null
  default_vendor: string | null
  active: boolean
  rate: number | null // the rate in force today
  mrp: number | null
  rate_from: string | null
  rate_changed_at: string | null // set: the tender rate changed and the owner has not checked it yet
  rate_was: number | null
  rate_new: number | null // the changed rate, from rate_changed_from
  rate_changed_from: string | null
}

export type Rate = { id: string; effective_from: string; rate: number; mrp: number | null }

export type Party = {
  id: string
  name: string
  type: 'vendor' | 'billing'
  gstin: string | null
  phone: string | null
  email: string | null
  address: string | null
  state: string | null
  opening_balance: number
  credit_days: number | null
  bank_details: string | null
  active: boolean
}

export type ItemName = { id: string; vendor_name: string; item_id: string; item_name: string }

export type Project = {
  id: string
  name: string
  code: string
  workspaces: string[]
  address: string | null
  sections: string | null
  contact_person: string | null
  phone: string | null
  active: boolean
}

export const CATEGORIES: [Item['category'], string][] = [
  ['dry', 'Canteen dry'], ['wet', 'Canteen wet'], ['ration', 'Ration'], ['vegetable', 'Vegetable'],
]

// ---- Phase 2: delivery challans and CC (per workspace) ----

export type ChallanLine = {
  id: string
  item_id: string
  category: Item['category'] // one Canteen DC can carry dry and wet lines
  item_name: string
  unit: string
  hsn: string | null
  delivered: number
  accepted: number
  final: number | null // null: accepted counts
  final_qty: number
  cc: number
  cc_qty: number | null // set when CC was changed by hand
  rate: number
  gst_rate: number
  purchase_rate: number | null
  supplier: string | null
  supplier_invoice: string | null
  demanded_item: string | null
  demanded_qty: number | null
  adjusted: number | null
  remark: string | null
}

export type Challan = {
  id: string
  number: number
  date: string
  order_date: string | null
  order_no: string | null
  project_id: string
  category: Item['category'] | 'mixed' // from its lines
  company_id: string
  billing_id: string
  delivery_to: string | null // where in the jail it went; printed on the challans
  remark: string | null
  jail: string | null
  company: string | null
  line_count: number
  delivered_value: number
  accepted_value: number
  final_value: number
  cc_value: number
}

export type ChallanDetail = Challan & {
  billing: string | null
  challan_count: { delivered: number; final: number }
  lines: ChallanLine[]
  version: string // Phase 7: sent back with an edit, so a change made meanwhile by someone else is caught
}

export type DocLine = {
  item: string; hsn: string | null; unit: string; qty: number; rate: number; gst_rate: number
  taxable: number; gst: number; total: number; remark: string | null
}

/** One printed challan: the billing party's full one, or one of the company's (each ≤ ₹99,997). */
export type ChallanDoc = {
  kind: 'billing' | 'company'
  number: string
  vendor: string
  vendor_address: string | null
  file_name: string
  lines: DocLine[]
  taxable: number
  gst: number
  total: number
}

export type CCLine = {
  id: string; challan_id: string; number: number; date: string; jail: string | null; category: string; item: string
  delivered: number; accepted: number; cc: number; overridden: boolean; rate: number; cc_value: number
  purchase_rate: number | null; margin: number | null
}

export type Settlement = { id: string; date: string; project_id: string; amount: number; remark: string | null; jail: string | null }

export type CCReport = { lines: CCLine[]; settlements: Settlement[]; total: number; settled: number; outstanding: number }

export type Fund = {
  id: string; name: string; kind: 'bank' | 'cash'; company_id: string | null; company: string | null
  opening_balance: number; opening_date: string | null; active: boolean; balance: number
}

export type EntryKind = 'payment' | 'expense' | 'receipt' | 'transfer'

/** One movement of money in or out of a fund. `signed` and `balance` come with a fund's ledger. */
export type Entry = {
  id: string; date: string; kind: EntryKind; fund_id: string; fund: string | null; to_fund_id: string | null
  to_fund: string | null; amount: number; party_id: string | null; party: string | null; name: string | null
  mode: string | null; ref_no: string | null; against: string | null; bill_no: string | null; bill_date: string | null
  workspace: string | null; bill_id: string | null; project_id: string | null; jail: string | null
  challan_no: number | null; expense_type: string | null; ordered_by: string | null; given_by: string | null
  delivery_type: string | null; items: string | null; qty: string | null; time: string | null
  remark: string | null; attachment: string | null; source: string | null; signed?: number; balance?: number
  version: string
}

export type Ledger = { entries: Entry[]; opening: number | null; closing: number | null }

export type Pending = {
  vendors: { party_id: string; name: string; opening: number; billed: number; returned: number; paid: number; pending: number }[]
  total: number
}

export type PurchaseBill = {
  id: string; party_id: string; vendor: string | null; bill_no: string; date: string; company_id: string
  company: string | null; project_id: string | null; jail: string | null; round_off: number; remark: string | null; attachment: string | null
  line_count: number; unmatched: number; total: number; paid: number; returned: number; balance: number
}

export type PurchaseLine = {
  id: string; vendor_item: string; item_id: string | null; item_name: string | null; unit: string | null
  qty: number; rate: number; gst_rate: number; taxable: number; gst: number; total: number
}

export type PurchaseBillDetail = PurchaseBill & { lines: PurchaseLine[]; version: string }

// Phase 4: sales, payment-in, purchase orders and returns

/** A line of an invoice, credit note, purchase order or debit note, with its values. */
export type DocLineOut = {
  id: string; item_id: string; item_name: string; unit: string; hsn: string | null
  qty: number; rate: number; gst_rate: number; taxable: number; gst: number; total: number
}

export type SaleInvoice = {
  id: string; kind: 'invoice' | 'return'; number: string; date: string; billing_id: string; billing: string | null
  company_id: string; company: string | null; project_id: string | null; jail: string | null
  against_id: string | null; against: string | null; share_pct: number; return_pct: number; round_off: number
  remark: string | null; line_count: number; dc_count: number
  taxable: number; gst: number; total: number; raghav: number; to_return: number; net: number
  received?: number; credited?: number; balance?: number
}

export type SaleInvoiceDetail = SaleInvoice & {
  lines: DocLineOut[]; challans: { id: string; number: number; date: string }[]
  billing_address: string | null; billing_gstin: string | null
}

/** A DC to pick for an invoice. */
export type PickDC = {
  id: string; number: number; date: string; jail: string | null; category: string; order_no: string | null
  final_value: number; invoice_id: string | null; invoice: string | null
}

export type PaymentIn = {
  id: string; date: string; billing_id: string; billing: string | null; fund_id: string | null; fund: string | null
  mode: string | null; ref_no: string | null; remark: string | null
  amount: number; tds: number; gst: number; cheque: number
  lines: { id: string; invoice_id: string | null; invoice_no: string; amount: number; tds: number; gst: number; cheque: number }[]
}

export type PurchaseDoc = {
  id: string; kind: 'order' | 'return'; number: string; date: string; party_id: string; vendor: string | null
  company_id: string; company: string | null; bill_id: string | null; bill_no: string | null; supply_to: string | null
  remark: string | null; line_count: number; total: number
}

export type PurchaseDocDetail = PurchaseDoc & { lines: DocLineOut[]; vendor_address: string | null; vendor_gstin: string | null }

// ---- Phase 5: demand orders, vendor emails, settings ----

export type AppSettings = {
  gmail_user: string | null
  gmail_app_password: boolean // secrets only say whether they are set
  ai_provider: AiProvider | null // null: Groq
  groq_api_key: boolean // the picked provider's key and model
  groq_model: string | null
  ai_key_from_env: boolean
  default_models: Record<AiProvider, string>
}

export type AiProvider = 'groq' | 'vercel'

export type OrderStatus = 'pending' | 'partial' | 'completed'

export type DemandOrder = {
  id: string
  number: string
  order_date: string
  due_date: string | null
  received_date: string | null
  received_via: string | null
  project_id: string
  category: string
  company_id: string
  delivery_place: string | null
  remark: string | null
  attachment: string | null
  jail: string | null
  company: string | null
  line_count: number
  unsure: number
  unmatched: number
  no_vendor: number
  status: OrderStatus
  vendor_count: number
  unsent: number
  file_name: string // the all-vendors PDF
}

export type DemandLineOut = {
  id: string
  written: string | null
  item_id: string | null
  category: string | null // dry or wet in Canteen; older lines took their order's
  qty: number
  vendor_id: string | null
  sure: boolean
  remark: string | null
  item_name: string | null
  unit: string | null
  rate: number | null
  purchase_rate: number | null
  margin: number | null
  vendor: string | null
  supplied: number
}

export type VendorState = {
  vendor_id: string
  vendor: string | null
  email: string | null
  file_name: string
  lines: number
  state: 'not sent' | 'sent' | 'changed'
  sent_at: string | null
  sent_kind: 'order' | 'correction' | 'cancel' | null
  sent_to: string | null
}

export type DemandOrderDetail = DemandOrder & {
  jail_name: string | null
  lines: DemandLineOut[]
  vendors: VendorState[]
  emails: { id: string; vendor: string | null; to: string; kind: string; lines: string[][]; sent_at: string }[]
  sent?: string[]
}

export type OrderDraft = {
  number: string | null
  order_date: string | null
  project_id: string | null
  category: string // the lines' type, or mixed
  attachment: string | null
  lines: { written: string | null; item_id: string | null; category: string | null; qty: number; unit: string | null; vendor_id: string | null
    sure: boolean }[]
}

export type BillDraft = {
  party_id: string | null
  vendor: string | null
  gstin: string | null
  company_id: string | null
  bill_no: string | null
  date: string | null
  round_off: number
  attachment: string | null
  lines: { vendor_item: string; item_id: string | null; qty: number; rate: number; gst_rate: number | null; sure: boolean }[]
}

// ---- Phase 6: dashboards, reports, the daily checklist ----
export type DashSplit = { jail: string | null; category: string; sales: number; margin: number | null }
export type WsSummary = {
  sales: number; bought: number; costed: number; cost: number; margin: number | null; cc: number; dc_count: number
  bills: number; cc_pending: number; not_invoiced: number; receivable: number
  by_day: { date: string; sales: number }[]; split: DashSplit[]
}
export type DashboardData = WsSummary & {
  month: string; months: string[]; payable: number; workspaces?: Record<string, WsSummary>
  trend: { month: string; sales: number; bought: number }[]  // the 6 months to `month`, oldest first
}
export type ReportDef = { key: string; group: string; title: string; filters: string[] }
export type Cell = string | number | null
export type ReportOut = {
  title: string; start: string; end: string; heads: string[]; rows: Cell[][]; total: Cell[] | null; note: string | null
}
export type Checklist = { tasks: string[]; ticks: Record<string, number[]> }
