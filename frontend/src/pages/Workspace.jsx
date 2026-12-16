import { useEffect } from 'react'
import { Link, NavLink, Outlet, useOutletContext, useParams } from 'react-router-dom'
import { Notice, StatusBadge } from '../components/WorkspaceUI'
import { workspaceService } from '../services/workspaces'

const tabs = [['', 'Overview'], ['documents', 'Documents'], ['insights', 'Insights'], ['contradictions', 'Contradictions'], ['tables', 'Tables'], ['chat', 'Chat'], ['processing', 'Processing']]

export default function Workspace() {
  const { id } = useParams()
  const { workspaces, save } = useOutletContext()
  const workspace = workspaces?.find((item) => item.id === id)
  const exists = Boolean(workspace)

  useEffect(() => {
    if (exists) save(id, (current) => ({ ...current, openedAt: Date.now() })).catch(() => {})
  }, [exists, id, save])

  if (!workspaces) return <Notice>Loading workspace…</Notice>
  if (!workspace) return <Notice>Workspace could not be found. <Link className="ws-crumb" to="/dashboard/workspaces">Return to My Workspaces</Link></Notice>

  const results = workspaceService.results(workspace)
  const base = '/dashboard/workspaces/' + workspace.id

  return <article className="ws-detail">
    <Link className="ws-crumb" to="/dashboard/workspaces">My Workspaces</Link>
    <h1>{workspace.name}</h1>
    <div className="ws-meta"><span>{workspace.context}</span><span>{workspace.documents.length} {workspace.documents.length === 1 ? 'document' : 'documents'}</span><StatusBadge workspace={workspace} /></div>
    {workspace.scenario && <Notice>Demo workspace · Fictional documents, progress snapshots, and example results.</Notice>}
    {workspace.scenario === 'partial' && <Notice tone="warning">Partial sample results. Part of one source could not be extracted in this snapshot. Available evidence is shown below.</Notice>}
    <nav className="ws-tabs" aria-label="Workspace sections">{tabs.map(([path, title]) => <NavLink key={path} end to={path ? base + '/' + path : base}>{title}{path === 'contradictions' && results?.contradictions.length ? ' (' + results.contradictions.length + ')' : ''}</NavLink>)}</nav>
    <Outlet context={{ workspace, results, save }} />
  </article>
}
