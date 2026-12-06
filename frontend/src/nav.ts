import {
  BarChart3, Building2, Bus, ClipboardList, House, Landmark, ListChecks, Package,
  ReceiptText, Settings, ShoppingCart, Truck, Users, Wrench, type LucideIcon,
} from 'lucide-react'

export type Workspace = { id: string; label: string; note: string; color: string }
export type Company = { id: string; name: string }
export type Ctx = { workspace: Workspace; company: Company | null }

/** The three workspaces (separate databases) plus the read-only Overall view. */
export const WORKSPACES: Workspace[] = [
  { id: 'canteen', label: 'Canteen', note: 'Dry and wet canteen', color: '#E43F5A' },
  { id: 'gat1', label: 'Gat 1', note: 'Ration', color: '#1F7AE0' },
  { id: 'gat2', label: 'Gat 2', note: 'Vegetables', color: '#179A5B' },
  { id: 'overall', label: 'Overall', note: 'All three, read only', color: '#6B7280' },
]

/** A screen: `phase` says which build phase fills it in; no phase = built now. */
export type Page = { key: string; label: string; phase?: number }
export type NavItem = Page & { icon: LucideIcon; children?: Page[] }

export const NAV: NavItem[] = [
  { key: '', label: 'Home', icon: House },
  { key: 'parties', label: 'Parties', icon: Users },
  { key: 'projects', label: 'Projects (Jails)', icon: Building2 },
  { key: 'items', label: 'Items', icon: Package },
  { key: 'demand-orders', label: 'Demand Orders', icon: ClipboardList },
  {
    key: 'dc', label: 'Delivery Challans', icon: Truck, children: [
      { key: 'challans', label: 'Delivery Challans' },
      { key: 'cc', label: 'CC (Cash Credit)' },
    ],
  },
  {
    key: 'purchase', label: 'Purchase & Expense', icon: ShoppingCart, children: [
      { key: 'purchase-bills', label: 'Purchase Bills' },
      { key: 'payment-out', label: 'Payment-Out' },
      { key: 'expenses', label: 'Expenses' },
      { key: 'purchase-orders', label: 'Purchase Order' },
      { key: 'purchase-returns', label: 'Purchase Return / Dr. Note' },
    ],
  },
  {
    key: 'sale', label: 'Sale', icon: ReceiptText, children: [
      { key: 'sale-invoices', label: 'Sale Invoices' },
      { key: 'payment-in', label: 'Payment-In' },
      { key: 'sale-returns', label: 'Sale Return / Cr. Note' },
    ],
  },
  {
    key: 'cash-bank', label: 'Cash & Bank', icon: Landmark, children: [
      { key: 'funds', label: 'Funds' },
      { key: 'payment-sheet', label: 'Payment Sheet' },
    ],
  },
  { key: 'transport', label: 'Transport', icon: Bus },
  { key: 'checklist', label: 'Daily Checklist', icon: ListChecks },
  { key: 'reports', label: 'Reports', icon: BarChart3 },
  {
    key: 'utilities', label: 'Utilities', icon: Wrench, children: [
      { key: 'import-excel', label: 'Import from Excel' },
      { key: 'export-vyapar', label: 'Export to Vyapar' },
      { key: 'backup', label: 'Backup' },
    ],
  },
  {
    key: 'settings', label: 'Settings', icon: Settings, children: [
      { key: 'users', label: 'Users' },
      { key: 'email-ai', label: 'Email & AI' },
    ],
  },
]

export const PAGES: Page[] = NAV.flatMap((n) => n.children ?? [n])
