import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useOutletContext, useParams } from 'react-router-dom'
import { Notice, StatusBadge } from '../components/WorkspaceUI'
import { workspaceService } from '../services/workspaces'
import { liveDocument, workspaceRecord } from '../services/liveWorkspaces'

const tabs = [['', 'Overview'], ['documents', 'Documents'], ['insights', 'Insights'], ['contradictions', 'Contradictions'], ['tables', 'Tables'], ['chat', 'Chat'], ['processing', 'Processing']]

export default function Workspace() {
  const { id } = useParams()
  const shell = useOutletContext()
  if (id === 'northstar-demo') {
    return shell.demo ? <WorkspaceFrame workspace={shell.demo} save={shell.save} />
      : <Notice><Link className="ws-crumb" to="/dashboard/workspaces">Open the demo from My Workspaces.</Link></Notice>
  }
  return <LiveWorkspace key={id} id={id} api={shell.api} />
}

function LiveWorkspace({ id, api }) {
  const [data, setData] = useState(null)
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState('')
  const [progressError, setProgressError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [progressAttempt, setProgressAttempt] = useState(0)
  const [summary, setSummary] = useState(null)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([api.workspace(id, controller.signal), api.documents(id, controller.signal)])
      .then(([workspace, documents]) => {
        if (!controller.signal.aborted) {
          setData({ ...workspaceRecord(workspace), documents: documents.map(liveDocument) })
          setError('')
        }
      })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message) })
    return () => controller.abort()
  }, [api, id, attempt])

  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function poll() {
      try {
        const snapshot = await api.progress(id, controller.signal)
        if (controller.signal.aborted) return
        setProgress(snapshot)
        setProgressError('')
        timer = setTimeout(poll, snapshot.processing || snapshot.pending ? 2500 : 10000)
      } catch (failure) {
        if (controller.signal.aborted) return
        setProgressError(failure.message)
        if (failure.status !== 404 && failure.status !== 401) timer = setTimeout(poll, 10000)
      }
    }
    poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [api, id, progressAttempt])

  const refreshProgress = () => setProgressAttempt((value) => value + 1)
  const reload = () => { setAttempt((value) => value + 1); refreshProgress() }
  if (error) return <Notice tone="error">{error} <button className="button button-outline" onClick={reload}>Retry</button></Notice>
  if (!data) return <Notice>Loading workspace…</Notice>

  const states = new Map(progress?.documents.map((item) => [item.document_id, item.processing_status]))
  const workspace = { ...data, documents: data.documents.map((doc) => ({ ...doc, status: states.get(doc.id) ?? doc.status })), progress }
  return <WorkspaceFrame workspace={workspace} live={{ api, reload, refreshProgress, progressError, summary, setSummary }} />
}

function WorkspaceFrame({ workspace, live, save }) {
  const { pathname } = useLocation()
  const scrollRef = useRef(null)
  useLayoutEffect(() => { scrollRef.current?.scrollTo(0, 0) }, [pathname])
  const results = workspace.scenario ? workspaceService.results(workspace) : null
  const base = '/dashboard/workspaces/' + workspace.id
  return <article className="ws-detail">
    <header className="ws-detail-header">
      <Link className="ws-crumb" to="/dashboard/workspaces">My Workspaces</Link>
      <h1 title={workspace.name}>{workspace.name}</h1>
      <div className="ws-meta"><span>{workspace.context}</span><span>{workspace.documents.length} {workspace.documents.length === 1 ? 'document' : 'documents'}</span><StatusBadge workspace={workspace} /></div>
      {workspace.scenario && <Notice>Demo workspace · Fictional documents, progress snapshots, and example results.</Notice>}
      {workspace.scenario === 'partial' && <Notice tone="warning">Partial sample results. Part of one source could not be extracted.</Notice>}
      <nav className="ws-tabs" aria-label="Workspace sections">{tabs.map(([path, title]) => <NavLink key={path} end to={path ? base + '/' + path : base}>{title}{path === 'contradictions' && results?.contradictions.length ? ' (' + results.contradictions.length + ')' : ''}</NavLink>)}</nav>
    </header>
    <div ref={scrollRef} className={'ws-detail-content' + (pathname === base + '/documents' ? ' documents-content' : '')} tabIndex={0} role="region" aria-label="Workspace content">
      <Outlet context={{ workspace, results, save, live }} />
    </div>
  </article>
}
