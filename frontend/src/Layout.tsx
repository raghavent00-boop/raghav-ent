import { useEffect, useState, type CSSProperties } from 'react'
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom'
import { ChevronDown, ChevronRight, LogOut, Menu, Plus, Printer, Search } from 'lucide-react'
import { api } from './api'
import { useAuth } from './auth'
import { NAV, WORKSPACES, type Company, type Ctx, type NavItem } from './nav'
import Outbox from './OutboxButton'

const COMPANY_KEY = 'company'

export default function Layout() {
  const { ws, page } = useParams()
  const { user, signOut } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [drawer, setDrawer] = useState(false)
  const [companies, setCompanies] = useState<Company[]>([])
  const [companyId, setCompanyId] = useState(localStorage.getItem(COMPANY_KEY))
  const [companyMenu, setCompanyMenu] = useState(false)

  useEffect(() => {
    api<Company[]>('/companies').then(setCompanies).catch(() => {})
  }, [])
  useEffect(() => setDrawer(false), [location.pathname])
  const [rateChanges, setRateChanges] = useState(0) // this workspace's items whose tender rate changed
  useEffect(() => {
    if (!ws || ws === 'overall') return
    const load = () => api<{ count: number }>(`/items-rate-changed?ws=${ws}`).then((r) => setRateChanges(r.count)).catch(() => {})
    load()
    addEventListener('item-rates', load) // sent by the Items page after a change
    return () => removeEventListener('item-rates', load)
  }, [ws])

  const workspace = WORKSPACES.find((w) => w.id === ws)
  if (!workspace) return <Navigate to="/canteen" replace />

  const overall = workspace.id === 'overall'
  const company = companies.find((c) => c.id === companyId) ?? companies[0] ?? null
  const pickCompany = (id: string) => {
    localStorage.setItem(COMPANY_KEY, id)
    setCompanyId(id)
    setCompanyMenu(false)
  }
  const ctx: Ctx = { workspace, company }
  const nav = overall ? NAV.slice(0, 1) : NAV

  return (
    <div className="app" style={{ '--ws': workspace.color } as CSSProperties}>
      <header className="ws-tabs">
        {WORKSPACES.map((w) => (
          <NavLink key={w.id} to={`/${w.id}`} className="ws-tab" style={{ '--tab': w.color } as CSSProperties}>
            <span>{w.label}</span>
            <small>{w.note}</small>
          </NavLink>
        ))}
        <span className="spacer" />
        <Outbox />
        <span className="who" title={user?.role}>{user?.name} · {user?.role}</span>
        <button className="icon-btn" title="Log out" onClick={signOut}><LogOut size={16} /></button>
      </header>

      <div className="frame">
        <aside className={`sidebar${drawer ? ' open' : ''}`}>
          <nav>
            {nav.map((item) => (
              <SideItem key={item.key} item={item} ws={workspace.id} page={page ?? ''}
                badge={item.key === 'items' ? rateChanges : 0} />
            ))}
          </nav>
          <div className="company">
            {companyMenu && (
              <div className="company-menu">
                {companies.map((c) => (
                  <button key={c.id} onClick={() => pickCompany(c.id)} className={c.id === company?.id ? 'on' : ''}>
                    {c.name}
                  </button>
                ))}
              </div>
            )}
            <button className="company-btn" onClick={() => setCompanyMenu(!companyMenu)}>
              <span className="dot">{company?.name[0] ?? '?'}</span>
              <span className="name">{company?.name.toUpperCase() ?? 'NO COMPANY'}</span>
              <ChevronRight size={16} />
            </button>
          </div>
        </aside>
        {drawer && <div className="scrim" onClick={() => setDrawer(false)} />}

        <main>
          <div className="topbar">
            <button className="icon-btn menu-btn" onClick={() => setDrawer(true)} title="Menu"><Menu size={18} /></button>
            <div className="search" title="Search is not built yet">
              <Search size={15} />
              <input placeholder="Search Transactions" disabled />
            </div>
            <span className="spacer" />
            {!overall && (
              <>
                <button className="pill red" aria-label="Add Sale" onClick={() => navigate(`/${workspace.id}/sale-invoices`)}>
                  <Plus size={15} /> <span>Add Sale</span>
                </button>
                <button className="pill blue" aria-label="Add Purchase" onClick={() => navigate(`/${workspace.id}/purchase-bills`)}>
                  <Plus size={15} /> <span>Add Purchase</span>
                </button>
              </>
            )}
            <button className="icon-btn" title="Print" onClick={() => window.print()}><Printer size={17} /></button>
          </div>
          <div className="content">
            <Outlet context={ctx} />
          </div>
        </main>
      </div>
    </div>
  )
}

function SideItem({ item, ws, page, badge }: { item: NavItem; ws: string; page: string; badge: number }) {
  const inside = item.children?.some((c) => c.key === page) ?? false
  const [open, setOpen] = useState(inside)
  const Icon = item.icon

  if (!item.children) {
    return (
      <NavLink end to={`/${ws}${item.key ? `/${item.key}` : ''}`} className="side-link">
        <Icon size={17} /> <span>{item.label}</span>
        {badge > 0 && <b className="side-count" title="Items whose tender rate changed">{badge}</b>}
      </NavLink>
    )
  }
  return (
    <div className={`side-group${open ? ' open' : ''}`}>
      <button className={`side-link${inside ? ' within' : ''}`} onClick={() => setOpen(!open)}>
        <Icon size={17} /> <span>{item.label}</span>
        <ChevronDown size={15} className="chev" />
      </button>
      {open &&
        item.children.map((c) => (
          <Link key={c.key} to={`/${ws}/${c.key}`} className={`side-sub${c.key === page ? ' active' : ''}`}>
            {c.label}
          </Link>
        ))}
    </div>
  )
}
