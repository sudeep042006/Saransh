import { useState } from 'react'
import { Folder, LayoutGrid, List, Pencil, Plus, Search, Star, Trash2 } from 'lucide-react'
import { Link, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import { Notice, StatusBadge } from '../components/WorkspaceUI'
import { workspaceService } from '../services/workspaces'

const filters = [['all', 'All'], ['waiting', 'Awaiting analysis'], ['complete', 'Complete'], ['starred', 'Starred']]

export default function WorkspaceHistory() {
  const { owner, workspaces, refresh, save, preferences } = useOutletContext()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [grid, setGrid] = useState(preferences.historyView === 'grid')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const query = params.get('q') ?? ''
  const filter = params.get('filter') ?? 'all'

  function updateParams(key, value) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }

  async function mutate(action) {
    setError('')
    setBusy(true)
    try { await action() } catch (failure) { setError(failure.message || 'The workspace could not be updated.') }
    finally { setBusy(false) }
  }

  if (!workspaces) return <Notice>Loading workspaces…</Notice>

  const matchesFilter = (workspace, value) => value === 'all' || (value === 'starred' ? workspace.starred : workspaceService.progress(workspace).status === value)
  const visible = workspaces.filter((workspace) =>
    matchesFilter(workspace, filter) && [workspace.name, workspace.context, ...workspace.documents.map((doc) => doc.name)]
      .some((value) => value.toLowerCase().includes(query.trim().toLowerCase())))
    .sort((a, b) => b.updatedAt - a.updatedAt)

  return <section>
    <div className="ws-page-heading"><div><h1>My Workspaces</h1><p>Find and organize your document collections.</p></div><Link className="button button-primary" to="/dashboard/new"><Plus /> New Workspace</Link></div>
    <div className="ws-toolbar">
      <div className="ws-actions" aria-label="Filter workspaces">{filters.map(([value, label]) => <button className="ws-chip" key={value} aria-pressed={filter === value} onClick={() => updateParams('filter', value)}>{label} ({workspaces.filter((item) => matchesFilter(item, value)).length})</button>)}</div>
      <label className="ws-search-field"><Search size={17} aria-hidden="true" /><input aria-label="Filter by workspace or filename" placeholder="Search workspaces…" value={query} onChange={(event) => updateParams('q', event.target.value)} /></label>
      <div className="ws-actions"><button className="icon-action" aria-label="List view" aria-pressed={!grid} onClick={() => setGrid(false)}><List /></button><button className="icon-action" aria-label="Grid view" aria-pressed={grid} onClick={() => setGrid(true)}><LayoutGrid /></button></div>
    </div>
    {error && <Notice tone="error">{error}</Notice>}
    {editing && <form className="ws-card ws-actions" onSubmit={(event) => {
      event.preventDefault()
      if (!editing.name.trim()) return
      mutate(async () => { await save(editing.id, (item) => ({ ...item, name: editing.name.trim(), updatedAt: Date.now() })); setEditing(null) })
    }}><label className="ws-field">Workspace name<input autoFocus required maxLength={100} value={editing.name} onChange={(event) => setEditing({ ...editing, name: event.target.value })} /></label><button className="button button-primary" disabled={busy}>Save Name</button><button type="button" className="button button-outline" onClick={() => setEditing(null)}>Cancel</button></form>}
    {deleting && <div className="ws-card ws-stack"><p>Delete <strong>{deleting.name}</strong> and its files from this browser?</p><div className="ws-actions"><button className="button button-outline" onClick={() => setDeleting(null)}>Cancel</button><button className="button button-primary" disabled={busy} onClick={() => mutate(async () => { await workspaceService.remove(owner, deleting.id); setDeleting(null); await refresh() })}>Delete Workspace</button></div></div>}
    {visible.length ? <ul className={'ws-history ' + (grid ? 'grid-mode' : 'list-mode')}>
      {visible.map((item) => <li key={item.id}>
        <Link className="ws-history-title" to={'/dashboard/workspaces/' + item.id}><Folder aria-hidden="true" /><span><strong>{item.name}</strong><small>{item.context}{item.scenario ? ' · Demo data' : ''}</small></span></Link>
        <span className="ws-muted">{item.documents.length} {item.documents.length === 1 ? 'document' : 'documents'}</span><StatusBadge workspace={item} />
        <time dateTime={new Date(item.updatedAt).toISOString()}>{new Date(item.updatedAt).toLocaleDateString()}</time>
        <div className="ws-actions">
          <button className="icon-action" disabled={busy} aria-label={item.starred ? 'Unstar workspace' : 'Star workspace'} aria-pressed={item.starred} onClick={() => mutate(() => save(item.id, (current) => ({ ...current, starred: !current.starred })))}><Star /></button>
          <button className="icon-action" aria-label="Rename workspace" onClick={() => { setDeleting(null); setEditing({ id: item.id, name: item.name }) }}><Pencil /></button>
          <button className="icon-action" aria-label="Delete workspace" onClick={() => { setEditing(null); setDeleting(item) }}><Trash2 /></button>
        </div>
      </li>)}
    </ul> : <Notice>{workspaces.length ? 'No workspaces match your search or filter.' : 'Create a workspace to keep your documents together.'}</Notice>}
    <div className="ws-demo-card ws-card">
      <div><h2>Explore a demo workspace</h2><p>Open fictional files and sample results to try the analysis views.</p></div>
      <button className="button button-outline" disabled={busy} onClick={() => mutate(async () => {
        const existing = workspaces.find((item) => item.scenario)
        const item = existing ?? await workspaceService.demo(owner, 'complete')
        if (!existing) await refresh()
        navigate('/dashboard/workspaces/' + item.id)
      })}>Open Demo</button>
    </div>
  </section>
}
