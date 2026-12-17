import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { BookOpen, ChartNoAxesColumn, Clock, Folder, GraduationCap, House, Landmark, Menu, PanelLeftClose, PanelLeftOpen, Plus, Scale, Search, Settings, X } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/useAuth'
import { workspaceContexts, workspaceService } from '../services/workspaces'
import { readPreferences, writePreferences } from '../services/preferences'
import { liveWorkspaceApi, workspaceRecord } from '../services/liveWorkspaces'
import { Brand } from './SiteHeader'

const contextIcons = [Scale, Landmark, ChartNoAxesColumn, BookOpen, GraduationCap]

export default function WorkspaceShell() {
  const { user, signOut } = useAuth()
  const owner = user.user_id
  const api = useMemo(() => liveWorkspaceApi(user.access_token, signOut), [user.access_token, signOut])
  const [demo, setDemo] = useState(null)
  const navigate = useNavigate()
  const location = useLocation()
  const [workspaces, setWorkspaces] = useState(null)
  const [error, setError] = useState('')
  const [menuLocation, setMenuLocation] = useState(null)
  const [preferences, setPreferences] = useState(() => readPreferences(owner))
  const mainRef = useRef(null)
  useLayoutEffect(() => { mainRef.current?.scrollTo(0, 0) }, [location.pathname])
  const menuOpen = menuLocation === location.key
  const [search, setSearch] = useState('')
  const searchInput = useRef(null)
  const generation = useRef(0)

  const refresh = useCallback(async () => {
    const request = ++generation.current
    try {
      const items = (await api.list()).map(workspaceRecord)
      if (generation.current === request) {
        setWorkspaces(items)
        setError('')
      }
    } catch (failure) {
      if (generation.current === request) setError(failure.message || 'Workspaces could not be loaded.')
    }
  }, [api])

  useEffect(() => {
    let active = true
    queueMicrotask(() => { if (active) refresh() })
    const onKey = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        searchInput.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      active = false
      generation.current += 1
      window.removeEventListener('keydown', onKey)
    }
  }, [refresh])

  const save = useCallback(async (id, transform) => {
    setDemo((item) => item?.id === id ? transform(item) : item)
  }, [])

  function openDemo() {
    const item = demo ?? workspaceService.demo()
    setDemo(item)
    navigate('/dashboard/workspaces/' + item.id)
  }

  const recent = [...(workspaces ?? []), ...(demo ? [demo] : [])].sort((a, b) => b.openedAt - a.openedAt).slice(0, 5)
  function updatePreferences(changes) {
    const next = { ...preferences, ...changes }
    writePreferences(owner, next)
    setPreferences(next)
  }

  const options = { owner, workspaces, refresh, save, preferences, updatePreferences, api, demo, openDemo }

  function runSearch(event) {
    event.preventDefault()
    const query = search.trim()
    navigate('/dashboard/workspaces' + (query ? '?' + new URLSearchParams({ q: query }) : ''))
  }

  return (
    <div className={'workspace-app' + (preferences.sidebarCollapsed ? ' sidebar-collapsed' : '') + (preferences.density === 'compact' ? ' compact-workspace' : '')}>
      <header className="site-header workspace-header">
        <button type="button" className="icon-action mobile-nav-toggle" aria-label={menuOpen ? 'Hide workspace navigation' : 'Show workspace navigation'} aria-expanded={menuOpen} aria-controls="workspace-sidebar" onClick={() => setMenuLocation(menuOpen ? null : location.key)}>{menuOpen ? <X /> : <Menu />}</button>
        <button type="button" className="icon-action desktop-nav-toggle" aria-label={preferences.sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-expanded={!preferences.sidebarCollapsed} aria-controls="workspace-sidebar" onClick={() => {
          const next = { ...preferences, sidebarCollapsed: !preferences.sidebarCollapsed }
          setPreferences(next)
          try { writePreferences(owner, next) } catch { /* The sidebar still works for this session. */ }
        }}>{preferences.sidebarCollapsed ? <PanelLeftOpen /> : <PanelLeftClose />}</button>
        <Brand to="/dashboard" />
        <span className="brand-description">AI Document Intelligence</span>
        <form className="workspace-search" role="search" onSubmit={runSearch}>
          <Search size={18} aria-hidden="true" />
          <input ref={searchInput} value={search} onChange={(event) => setSearch(event.target.value)} aria-label="Search workspaces" placeholder="Search workspaces" />
          <kbd>Ctrl K</kbd>
        </form>
        <div className="header-actions">
          <Link className="button button-primary" to="/dashboard/new"><Plus aria-hidden="true" /> New Workspace</Link>
          <details className="account-menu">
            <summary aria-label="Account menu" title={user.email}>{(user.email || 'S')[0].toUpperCase()}</summary>
            <div><span className="account-email">{user.email}</span><button type="button" className="button button-outline" onClick={signOut}>Log Out</button></div>
          </details>
        </div>
      </header>
      <div className="workspace-frame">
        {menuOpen && <button type="button" className="ws-drawer-backdrop" aria-label="Close navigation drawer" onClick={() => setMenuLocation(null)} />}
        <aside id="workspace-sidebar" className={'workspace-sidebar' + (menuOpen ? ' is-open' : '')}>
          <nav aria-label="Workspace navigation">
            <NavLink to="/dashboard" end><House /> Home</NavLink>
            <NavLink to="/dashboard/workspaces"><Folder /> My Workspaces</NavLink>

          </nav>
          <section className="ws-recent"><h2><Clock /> Recent Workspaces</h2>
            <div className="ws-recent-items" tabIndex={0} role="region" aria-label="Recent workspaces list">
            {recent.length ? recent.map((item) => <NavLink key={item.id} to={'/dashboard/workspaces/' + item.id}><Folder /><span>{item.name}{item.scenario && <small>Demo</small>}</span></NavLink>) : <p>{workspaces ? 'Your recently opened workspaces will appear here.' : 'Loading workspaces…'}</p>}
            </div>
          </section>
          <section><h2>Quick Start</h2>
            {workspaceContexts.slice(1).map((context, index) => {
              const Icon = contextIcons[index]
              return <Link key={context} to={'/dashboard/new?' + new URLSearchParams({ context })}><Icon /> {context}</Link>
            })}
          </section>
          <nav className="ws-settings-nav" aria-label="Preferences"><NavLink to="/dashboard/settings"><Settings /> Settings</NavLink></nav>
        </aside>
        <main ref={mainRef} className="workspace-main">
          {error ? <div className="ws-notice error" role="alert"><p>{error}</p><button type="button" className="button button-outline" onClick={refresh}>Retry</button></div>
            : <Outlet context={options} />}
        </main>
      </div>
    </div>
  )
}
