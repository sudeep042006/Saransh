import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom'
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
  return <LiveWorkspace key={id} id={id} api={shell.api} owner={shell.owner} refreshWorkspaces={shell.refresh} />
}

function readCachedSummary(storageKey) {
  try {
    const raw = sessionStorage.getItem(storageKey)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || !parsed.summary || typeof parsed.summary !== 'object' || typeof parsed.fingerprint !== 'string') {
      sessionStorage.removeItem(storageKey)
      return null
    }
    return parsed
  } catch {
    try { sessionStorage.removeItem(storageKey) } catch { /* Ignore. */ }
    return null
  }
}

function LiveWorkspace({ id, api, owner, refreshWorkspaces }) {
  const summaryKey = 'saransh_summary:' + (owner || 'anon') + ':' + id
  const [data, setData] = useState(null)
  const [progress, setProgress] = useState(null)
  const [error, setError] = useState('')
  const [progressError, setProgressError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [progressAttempt, setProgressAttempt] = useState(0)
  const [summaryEntry, setSummaryEntry] = useState(() => readCachedSummary(summaryKey))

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

  const states = new Map(progress?.documents.map((item) => [item.document_id, item.processing_status]))
  const documents = (data?.documents ?? []).map((doc) => ({ ...doc, status: states.get(doc.id) ?? doc.status }))
  const docFingerprint = documents.map((doc) => doc.id + ':' + (doc.status ?? '')).sort().join('|')
  const staleSummary = Boolean(data && summaryEntry && (progress?.processing || summaryEntry.fingerprint !== docFingerprint))

  useEffect(() => {
    if (staleSummary) {
      try { sessionStorage.removeItem(summaryKey) } catch { /* Ignore. */ }
    }
  }, [staleSummary, summaryKey])

  function setSummary(value) {
    if (!value) {
      setSummaryEntry(null)
      try { sessionStorage.removeItem(summaryKey) } catch { /* Ignore. */ }
      return
    }
    const entry = { fingerprint: docFingerprint, summary: value }
    setSummaryEntry(entry)
    try {
      sessionStorage.setItem(summaryKey, JSON.stringify(entry))
    } catch {
      /* Ignore storage quota errors. */
    }
  }

  const refreshProgress = () => setProgressAttempt((value) => value + 1)
  const reload = () => { setAttempt((value) => value + 1); refreshProgress() }
  if (error) return <Notice tone="error">{error} <button className="button button-outline" onClick={reload}>Retry</button></Notice>
  if (!data) return <Notice>Loading workspace…</Notice>

  const workspace = { ...data, documents, progress }
  const activeSummary = staleSummary ? null : (summaryEntry?.summary ?? null)
  return <WorkspaceFrame workspace={workspace} live={{ api, reload, refreshProgress, progressError, summary: activeSummary, setSummary, summaryKey, refreshWorkspaces }} />
}

function WorkspaceFrame({ workspace, live, save }) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const scrollRef = useRef(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  useLayoutEffect(() => { scrollRef.current?.scrollTo(0, 0) }, [pathname])
  const results = workspace.scenario ? workspaceService.results(workspace) : null
  const base = '/dashboard/workspaces/' + workspace.id

  async function handleDeleteWorkspace() {
    if (!live?.api || deleting) return
    if (!window.confirm(`Permanently delete workspace "${workspace.name}" and all its documents?`)) return
    setDeleting(true)
    setDeleteError('')
    try {
      await live.api.remove(workspace.id)
      try { if (live.summaryKey) sessionStorage.removeItem(live.summaryKey) } catch { /* Ignore. */ }
      await live.refreshWorkspaces?.()
      navigate('/dashboard/workspaces')
    } catch (failure) {
      setDeleteError(failure.message || 'Could not delete workspace.')
      setDeleting(false)
    }
  }

  return <article className="ws-detail">
    <header className="ws-detail-header">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
        <Link className="ws-crumb" to="/dashboard/workspaces">My Workspaces</Link>
        {!workspace.scenario && live?.api && (
          <button
            type="button"
            className="button button-outline"
            disabled={deleting}
            onClick={handleDeleteWorkspace}
            style={{ color: '#b3261e', borderColor: '#f2b8b5' }}
          >
            <Trash2 size={16} aria-hidden="true" /> {deleting ? 'Deleting…' : 'Delete Workspace'}
          </button>
        )}
      </div>
      {deleteError && <Notice tone="error">{deleteError}</Notice>}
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
