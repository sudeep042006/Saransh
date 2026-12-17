import { useState } from 'react'
import { Folder, LayoutGrid, List, Plus, Search } from 'lucide-react'
import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import { Notice, StatusBadge } from '../components/WorkspaceUI'

export default function WorkspaceHistory() {
  const { workspaces, preferences, openDemo, demo } = useOutletContext()
  const [params, setParams] = useSearchParams()
  const [grid, setGrid] = useState(preferences.historyView === 'grid')
  const query = params.get('q') ?? ''
  if (!workspaces) return <Notice>Loading workspaces…</Notice>

  const visible = [...workspaces, ...(demo ? [demo] : [])]
    .filter((workspace) => [workspace.name, workspace.context].some((value) => value.toLowerCase().includes(query.trim().toLowerCase())))
    .sort((a, b) => b.updatedAt - a.updatedAt)

  return <section>
    <div className="ws-page-heading"><div><h1>My Workspaces</h1><p>Find your document collections.</p></div><Link className="button button-primary" to="/dashboard/new"><Plus /> New Workspace</Link></div>
    <div className="ws-toolbar">
      <label className="ws-search-field"><Search size={17} aria-hidden="true" /><input aria-label="Filter by workspace name" placeholder="Search workspaces…" value={query} onChange={(event) => setParams(event.target.value ? { q: event.target.value } : {}, { replace: true })} /></label>
      <div className="ws-actions"><button className="icon-action" aria-label="List view" aria-pressed={!grid} onClick={() => setGrid(false)}><List /></button><button className="icon-action" aria-label="Grid view" aria-pressed={grid} onClick={() => setGrid(true)}><LayoutGrid /></button></div>
    </div>
    {visible.length ? <ul className={'ws-history ' + (grid ? 'grid-mode' : 'list-mode')}>
      {visible.map((item) => <li key={item.id}>
        <Link className="ws-history-title" to={'/dashboard/workspaces/' + item.id}><Folder aria-hidden="true" /><span><strong>{item.name}</strong><small>{item.context}{item.scenario ? ' · Demo data' : ''}</small></span></Link>
        <span className="ws-muted">{item.scenario ? item.documents.length + ' documents' : ''}</span><StatusBadge workspace={item} />
        <time dateTime={new Date(item.updatedAt).toISOString()}>{new Date(item.updatedAt).toLocaleDateString()}</time>
      </li>)}
    </ul> : <Notice>{workspaces.length ? 'No workspaces match your search.' : 'Create a workspace to keep your documents together.'}</Notice>}
    <div className="ws-demo-card ws-card"><div><h2>Explore a demo workspace</h2><p>Open fictional files and sample results.</p></div><button className="button button-outline" onClick={openDemo}>Open Demo</button></div>
  </section>
}
