import { StrictMode, type ComponentType } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes, useParams } from 'react-router-dom'
import { AuthProvider, RequireAuth } from './auth'
import Layout from './Layout'
import Login from './Login'
import CC from './pages/CC'
import Challans from './pages/Challans'
import Dashboard from './pages/Dashboard'
import DemandOrders from './pages/DemandOrders'
import EmailSettings from './pages/EmailSettings'
import Items from './pages/Items'
import { Expenses, Funds, PaymentOut, PaymentSheet, Transport } from './pages/Money'
import Parties from './pages/Parties'
import Placeholder from './pages/Placeholder'
import Projects from './pages/Projects'
import PurchaseBills from './pages/PurchaseBills'
import { PurchaseOrders, PurchaseReturns } from './pages/PurchaseDocs'
import { ExportVyapar, PaymentIn, SaleInvoices, SaleReturns } from './pages/Sales'
import Users from './pages/Users'
import Checklist from './pages/Checklist'
import Reports from './pages/Reports'
import { Backup, ImportExcel } from './pages/Utilities'
import { PAGES } from './nav'
import './styles.css'

// Phase 7: the built website keeps itself and the data last seen on this device (public/sw.js)
if (import.meta.env.PROD && 'serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js')

// Screens that are built; every other page shows "built in Phase N".
const BUILT: Record<string, ComponentType> = {
  items: Items, parties: Parties, projects: Projects, users: Users, challans: Challans, cc: CC,
  'purchase-bills': PurchaseBills, 'payment-out': PaymentOut, expenses: Expenses, transport: Transport,
  funds: Funds, 'payment-sheet': PaymentSheet, 'sale-invoices': SaleInvoices, 'sale-returns': SaleReturns,
  'payment-in': PaymentIn, 'purchase-orders': PurchaseOrders, 'purchase-returns': PurchaseReturns, 'export-vyapar': ExportVyapar,
  'demand-orders': DemandOrders, 'email-ai': EmailSettings, checklist: Checklist, reports: Reports,
  'import-excel': ImportExcel, backup: Backup,
}

function PageRoute() {
  const { ws, page } = useParams()
  const known = PAGES.find((p) => p.key === page)
  // Overall is read-only: it only has the dashboard.
  if (!known || ws === 'overall') return <Navigate to={`/${ws}`} replace />
  const Screen = BUILT[known.key]
  return Screen ? <Screen /> : <Placeholder page={known} />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/:ws" element={<RequireAuth><Layout /></RequireAuth>}>
            <Route index element={<Dashboard />} />
            <Route path=":page" element={<PageRoute />} />
          </Route>
          <Route path="*" element={<Navigate to="/canteen" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)
