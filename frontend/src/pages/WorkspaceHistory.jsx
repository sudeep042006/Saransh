import { useState } from 'react'
import { Folder, LayoutGrid, List, Plus, Search, Star, Trash2 } from 'lucide-react'
import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import { Notice, Spinner, StatusBadge } from '../components/WorkspaceUI'

export default function WorkspaceHistory() {
  const { workspaces, preferences, updatePreferences, openDemo, demo, api, refresh } = useOutletContext()
  const [params, setParams] = useSearchParams()
  const [grid, setGrid] = useState(preferences.historyView === 'grid')
  const [error, setError] = useState('')
  const [deletingId, setDeletingId] = useState('')
  const starred = preferences.starredWorkspaces
  const starredOnly = params.get('filter') === 'starred'
  function updateFilter(key, value) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }
  function toggleStar(id) {
    setError('')
    try { updatePreferences({ starredWorkspaces: starred.includes(id) ? starred.filter((item) => item !== id) : [...starred, id] }) }
    catch { setError('Could not save workspace stars in this browser.') }
  }
  async function deleteItem(item) {
    if (!window.confirm(`Permanently delete workspace "${item.name}" and all its documents?`)) return
    setError('')
    setDeletingId(item.id)
    try {
      await api.remove(item.id)
      await refresh()
    } catch (failure) {
      setError(failure.message || 'Could not delete workspace.')
    } finally {
      setDeletingId('')
    }
  }
  const query = params.get('q') ?? ''
  if (!workspaces) return <Notice loading>Loading workspaces…</Notice>

  const visible = [...workspaces, ...(demo ? [demo] : [])]
    .filter((workspace) => [workspace.name, workspace.context].some((value) => value.toLowerCase().includes(query.trim().toLowerCase())))
    .filter((workspace) => !starredOnly || starred.includes(workspace.id))
    .sort((a, b) => b.updatedAt - a.updatedAt)

  return <section className="ws-enter">
    <div className="ws-page-heading"><div><div className="ws-history-head-row"><h1>My Workspaces</h1><span className="ws-count-pill">{visible.length}</span></div><p>Find your document collections.</p></div><Link className="button button-primary" to="/dashboard/new"><Plus /> New Workspace</Link></div>
    {error && <Notice tone="error">{error}</Notice>}
    <div className="ws-toolbar">
      <button className="ws-chip" aria-pressed={starredOnly} onClick={() => updateFilter('filter', starredOnly ? '' : 'starred')}><Star size={16} aria-hidden="true" /> Starred workspaces</button>
      <label className="ws-search-field"><Search size={17} aria-hidden="true" /><input aria-label="Filter by workspace name" placeholder="Search workspaces…" value={query} onChange={(event) => updateFilter('q', event.target.value)} /></label>
      <div className="ws-actions"><button className="icon-action" aria-label="List view" aria-pressed={!grid} onClick={() => setGrid(false)}><List /></button><button className="icon-action" aria-label="Grid view" aria-pressed={grid} onClick={() => setGrid(true)}><LayoutGrid /></button></div>
    </div>
    {visible.length ? <ul className={'ws-history ' + (grid ? 'grid-mode' : 'list-mode')}>
      {visible.map((item) => <li key={item.id}>
        <Link className="ws-history-title" to={'/dashboard/workspaces/' + item.id}><Folder aria-hidden="true" /><span><strong>{item.name}</strong><small>{item.context}{item.scenario ? ' · Demo data' : ''}</small></span></Link>
        <span className="ws-muted">{item.scenario ? item.documents.length + ' documents' : ''}</span><StatusBadge workspace={item} />
        <time dateTime={new Date(item.updatedAt).toISOString()}>{new Date(item.updatedAt).toLocaleDateString()}</time>
        {!item.scenario && <button type="button" className="icon-action" aria-pressed={starred.includes(item.id)} aria-label={starred.includes(item.id) ? 'Unstar workspace' : 'Star workspace'} onClick={() => toggleStar(item.id)}><Star aria-hidden="true" /></button>}
        {!item.scenario && <button type="button" className="icon-action" disabled={deletingId === item.id} aria-label="Delete workspace" title="Delete workspace" onClick={() => deleteItem(item)} style={{ color: '#b3261e' }}>{deletingId === item.id ? <Spinner size={16} /> : <Trash2 aria-hidden="true" />}</button>}
      </li>)}
    </ul> : <Notice>{workspaces.length ? 'No workspaces match your search.' : 'Create a workspace to keep your documents together.'}</Notice>}
    <div className="ws-demo-card ws-card"><div><h2>Explore a demo workspace</h2><p>Open fictional files and sample results.</p></div><button className="button button-outline" onClick={openDemo}>Open Demo</button></div>
  </section>
}
