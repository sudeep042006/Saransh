import { useEffect, useState } from 'react'
import { Loader2, Star, Trash2 } from 'lucide-react'
import ErrorBoundary from './ErrorBoundary'
import { useAuth } from '../context/useAuth'
import { readChatHistory, writeChatHistory } from '../services/chatHistory'
import { Link, useOutletContext } from 'react-router-dom'
import { CitationLink, Notice, Spinner } from './WorkspaceUI'
import { sourceRecord, statusText } from '../services/liveWorkspaces'
import LiveProcessing from './LiveProcessing'
import WorkspaceTables from '../pages/WorkspaceTables'

export default function LiveViews({ view, children }) {
  const { workspace, live } = useOutletContext()
  if (!live) return children
  switch (view) {
    case 'overview': return <LiveSummary workspace={workspace} live={live} />
    case 'processing': return <LiveProcessing />
    case 'insights':
    case 'contradictions': return <Ledger key={view} kind={view} workspace={workspace} api={live.api} />
    case 'chat': return <LiveChat key={workspace.id} workspace={workspace} api={live.api} />
    case 'tables': return <LiveTables key={workspace.id} workspace={workspace} api={live.api} />
    default: return null
  }
}

function Sources({ workspaceId, sources }) {
  return <div className="ws-citations">{sources.map((source) => <CitationLink key={source.id} workspaceId={workspaceId} source={source} />)}</div>
}

function SummaryClaims({ summary, citations, workspaceId }) {
  const sections = [
    ['Key findings', summary.key_findings],
    ['Important facts', summary.important_facts],
    ['Contradictions', summary.contradictions],
  ]
  return sections.map(([title, claims]) => (claims ?? []).length > 0 && <section key={title}>
    <h4 className="font-bold">{title}</h4>
    <ul className="ws-findings">{(claims ?? []).map((claim, index) => {
      const sources = (claim.citation_ids ?? []).map((id) => citations.get(id)).filter(Boolean)
      return <li key={index}><p>{claim.claim}</p>
        <SummarySources workspaceId={workspaceId} citations={sources} />
      </li>
    })}</ul>
  </section>)
}

function SummarySources({ workspaceId, citations }) {
  if (!citations.length) return null
  return <div className="ws-citations">{citations.map((citation) => (
    <CitationLink key={citation.citation_id} workspaceId={workspaceId}
      source={sourceRecord(citation)} label={'[' + citation.citation_id + ']'} />
  ))}</div>
}

function SummaryLimitations({ limitations }) {
  if (!(limitations ?? []).length) return null
  return <section><h4 className="font-bold">Limitations</h4>
    <ul>{(limitations ?? []).map((text, index) => <li key={index}>{text}</li>)}</ul>
  </section>
}

function DocumentSummaryGroup({ group, workspace, citations }) {
  const documentIds = new Set(group.document_ids ?? [])
  const groupCitations = new Map([...citations].filter(([, citation]) => documentIds.has(citation.document_id)))
  const files = (group.filenames ?? []).length ? group.filenames
    : workspace.documents.filter((document) => documentIds.has(document.id)).map((document) => document.name)

  return <section className="ws-card ws-stack" aria-label={group.group_label}>
    <div className="ws-page-heading"><h3>{group.group_label}</h3>
      {group.domain && <span className="ws-status">{statusText(group.domain)}</span>}
    </div>
    <div><h4 className="font-bold">Associated documents</h4>
      {files.length ? <ul>{files.map((name, index) => <li key={index}>{name}</li>)}</ul> : <p>Document names were not returned.</p>}
    </div>
    <div><h4 className="font-bold">Document relationship</h4><p>{group.relationship_reason}</p></div>
    <Notice tone={group.complete_coverage && !group.insufficient_evidence ? 'info' : 'warning'}>
      {group.complete_coverage ? 'Complete group coverage reported' : 'Partial group coverage'}
      {group.insufficient_evidence && ' · Insufficient evidence'}
    </Notice>
    <div><h4 className="font-bold">Executive overview</h4><p>{group.executive_overview}</p></div>
    <SummaryClaims summary={group} citations={groupCitations} workspaceId={workspace.id} />
    {groupCitations.size > 0 && <section className="ws-stack"><h4 className="font-bold">Source citations</h4>
      <SummarySources workspaceId={workspace.id} citations={[...groupCitations.values()]} />
    </section>}
    <SummaryLimitations limitations={group.limitations} />
  </section>
}

function RelationshipSummary({ summary, workspace }) {
  const citations = new Map((summary.citations ?? []).map((citation) => [citation.citation_id, citation]))
  const grouped = summary.relationship_mode === 'independent_groups' || summary.relationship_mode === 'combined'
  const complete = Boolean(summary.complete_coverage) && (summary.failed_batches ?? 0) === 0

  return <>
    <Notice tone={complete && !summary.insufficient_evidence ? 'info' : 'warning'}>
      {complete ? 'Complete coverage reported' : 'Partial coverage'} · {summary.total_facts_used} evidence facts · {summary.failed_batches} failed batches
      {summary.insufficient_evidence && ' · Insufficient evidence'}
    </Notice>
    {!grouped ? <>
      <h3>Executive overview</h3><p>{summary.executive_overview}</p>
      <SummaryClaims summary={summary} citations={citations} workspaceId={workspace.id} />
    </> : <>
      {summary.relationship_mode === 'independent_groups' && <section className="ws-stack">
        <h3>Workspace overview</h3><p>{summary.executive_overview}</p>
      </section>}
      {(summary.document_groups ?? []).length
        ? summary.document_groups.map((group) => <DocumentSummaryGroup key={group.group_id} group={group} workspace={workspace} citations={citations} />)
        : <Notice tone="warning">No document group details were returned.</Notice>}
    </>}
    <SummaryLimitations limitations={summary.limitations} />
  </>
}

function LiveSummary({ workspace, live }) {
  const [nowMs, setNowMs] = useState(() => Date.now())
  const { summary, summaryBusy: busy, summaryStartedAt, summaryError: error, generateSummary } = live
  const ready = Boolean(workspace.progress?.completed) && !workspace.progress?.processing
  const elapsed = busy && summaryStartedAt ? Math.max(0, Math.floor((nowMs - summaryStartedAt) / 1000)) : 0

  useEffect(() => {
    if (!busy) return
    const id = setInterval(() => setNowMs(Date.now()), 500)
    return () => clearInterval(id)
  }, [busy])

  return <div className="ws-split">
    <section className="ws-card ws-stack">
      <div className="ws-page-heading">
        <h2>Analysis summary</h2>
        <button className="button button-primary" disabled={!ready || busy} onClick={generateSummary}>
          {busy ? <><Loader2 size={16} className="ws-spinner" aria-hidden="true" /> Generating…</> : summary ? 'Regenerate Summary' : 'Generate Summary'}
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {busy && (
        <div className="ws-generating-box" role="status" aria-live="polite">
          <Loader2 size={22} className="ws-spinner" style={{ color: '#0B57D0' }} aria-hidden="true" />
          <div>
            <strong>Generating evidence-grounded summary…</strong>
            <div className="ws-muted">Grouping related documents, synthesizing facts, and verifying citations ({elapsed}s elapsed)</div>
          </div>
        </div>
      )}
      {!busy && !summary && <Notice>{ready ? 'Generate a comprehensive summary from the evidence ledger.' : 'Finish processing a document to generate a summary.'}</Notice>}
      {summary && <ErrorBoundary title="Summary display failed"><RelationshipSummary summary={summary} workspace={workspace} /></ErrorBoundary>}
    </section>
    <section className="ws-card ws-stack"><h2>Workspace actions</h2><ul className="ws-action-list">{[['documents','Review source documents'],['insights','Explore evidence ledger'],['contradictions','Review contradictions'],['chat','Ask or search your documents'],['processing','View processing details']].map(([path,label]) => <li key={path}><Link to={path}>{label} →</Link></li>)}</ul></section>
  </div>
}

function Ledger({ kind, workspace, api }) {
  const [offset, setOffset] = useState(0)
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState(null)
  const contradictions = kind === 'contradictions'
  const id = workspace.id
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    const endpoint = contradictions ? api.contradictions : api.evidence
    endpoint(id, offset, {}, signal).then((page) => { if (!signal.aborted) setState({ offset, attempt, page }) })
      .catch((error) => { if (!signal.aborted) setState({ offset, attempt, error: error.message }) })
    return () => controller.abort()
  }, [offset, attempt, id, api, contradictions])

  const current = state?.offset === offset && state.attempt === attempt ? state : null
  return <section className="ws-card ws-stack">
    <h2>{contradictions ? 'Contradiction review' : 'Evidence ledger'}</h2>
    {!current && <Notice loading>Loading results…</Notice>}
    {current?.error && <Notice tone="error">{current.error} <button className="button button-outline" onClick={() => setAttempt(attempt + 1)}>Retry</button></Notice>}
    {current?.page && <>
      {!current.page.items.length && <Notice>{contradictions ? 'No contradictions were returned.' : 'No evidence facts were returned.'}</Notice>}
      {contradictions ? current.page.items.map((item) => <Contradiction key={item.id} item={item} api={api} workspaceId={id} />)
        : <ul className="ws-findings">{current.page.items.map((item) => <li key={item.id}><h3>{item.metric || item.entity || statusText(item.fact_type)}</h3><p>{item.statement}</p>{item.condition_text && <p>Condition: {item.condition_text}</p>}{item.exception_text && <p>Exception: {item.exception_text}</p>}<Sources workspaceId={id} sources={[sourceRecord(item)]} /></li>)}</ul>}
      {current.page.total > current.page.limit && <div className="ws-actions">
        <button className="button button-outline" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - current.page.limit))}>Previous Page</button>
        <span>{offset + 1}–{offset + current.page.items.length} of {current.page.total}</span>
        <button className="button button-outline" disabled={offset + current.page.limit >= current.page.total} onClick={() => setOffset(offset + current.page.limit)}>Next Page</button>
      </div>}
    </>}
  </section>
}

function Contradiction({ item, api, workspaceId }) {
  const [pair, setPair] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function showEvidence() {
    setBusy(true)
    setError('')
    try {
      const ids = [item.fact_a_id, item.fact_b_id]
      const results = new Map()
      let offset = 0
      while (results.size < ids.length) {
        const page = await api.evidence(workspaceId, offset, {})
        for (const fact of page.items) if (ids.includes(fact.id)) results.set(fact.id, fact)
        offset += page.items.length
        if (!page.items.length || offset >= page.total) break
      }
      setPair(ids.map((id) => results.get(id)))
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }

  return <article className="ws-card ws-stack ws-contradiction">
    <span className="ws-status severity-medium">{statusText(item.classification)}</span>
    <h3>{item.metric || item.entity || 'Detected discrepancy'}</h3><p>{item.discrepancy_summary}</p>{item.context_notes && <p>{item.context_notes}</p>}
    {pair ? <div className="ws-compare">{pair.map((fact, index) => <section key={index}><h3>Source {index === 0 ? 'A' : 'B'}</h3>{fact ? <><p><mark>{fact.supporting_excerpt}</mark></p><Sources workspaceId={workspaceId} sources={[sourceRecord(fact)]} /></> : <p>Source evidence unavailable.</p>}</section>)}</div>
      : <div><button className="button button-outline" disabled={busy} onClick={showEvidence}>{busy ? <><Spinner size={15} /> Loading Sources…</> : 'Compare Sources'}</button></div>}
    {error && <Notice tone="error">{error}</Notice>}
  </article>
}

function LiveTables({ workspace, api }) {
  const [offset, setOffset] = useState(0)
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState(null)
  const id = workspace.id

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    api.tables(id, offset, {}, signal)
      .then((page) => { if (!signal.aborted) setState({ offset, attempt, page }) })
      .catch((failure) => { if (!signal.aborted) setState({ offset, attempt, error: failure.message }) })
    return () => controller.abort()
  }, [api, id, offset, attempt])

  const current = state?.offset === offset && state?.attempt === attempt ? state : null
  if (!current) return <Notice loading>Loading extracted tables…</Notice>
  if (current.error) return <Notice tone="error">{current.error} <button className="button button-outline" onClick={() => setAttempt((v) => v + 1)}>Retry</button></Notice>

  const page = current.page
  const mappedTables = (page.items ?? []).map((item) => ({
    id: item.id,
    title: item.title,
    columns: item.columns ?? [],
    rows: item.rows ?? [],
    sources: [sourceRecord({
      id: item.id,
      document_id: item.document_id,
      filename: item.filename,
      page: item.page,
      bbox: item.bbox,
      sheet_name: item.sheet_name,
      row_range: item.row_range,
      content: item.raw_content,
    })],
  }))

  const pagination = page.total > page.limit ? (
    <div className="ws-actions">
      <button type="button" className="button button-outline" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - page.limit))}>Previous</button>
      <span className="ws-muted">{offset + 1}–{Math.min(offset + page.limit, page.total)} of {page.total}</span>
      <button type="button" className="button button-outline" disabled={offset + page.limit >= page.total} onClick={() => setOffset(offset + page.limit)}>Next</button>
    </div>
  ) : null

  return <WorkspaceTables liveTables={mappedTables} pagination={pagination} />
}

function LiveChat({ workspace, api }) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState([])
  const { user } = useAuth()
  const [results, setResults] = useState(() => readChatHistory(user.user_id, workspace.id))
  const [starredOnly, setStarredOnly] = useState(false)
  const [pendingDelete, setPendingDelete] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const documents = workspace.documents.filter((item) => item.status === 'completed')
  const ready = documents.length > 0 && !workspace.progress?.processing
  function saveHistory(next) {
    writeChatHistory(user.user_id, workspace.id, next)
    setResults(next)
  }

  function editHistory(next) {
    setError('')
    try { saveHistory(next); setPendingDelete(null) }
    catch { setError('Could not update chat history in this browser.') }
  }

  async function submit(event) {
    event.preventDefault()
    if (!ready || busy || !query.trim()) return
    const mode = event.nativeEvent.submitter?.value || 'ask'
    setError('')
    setBusy(mode)
    const ids = selected.length ? documents.filter((item) => selected.includes(item.id)).map((item) => item.id) : documents.map((item) => item.id)
    try {
      if (!ids.length) throw new Error('Select a processed document.')
      const response = await api[mode](workspace.id, query.trim(), ids)
      const next = [...results, { id: crypto.randomUUID(), mode, response, starred: false }]
      try { saveHistory(next) }
      catch { setResults(next); setError('This response could not be saved in browser history.') }
      setQuery('')
    } catch (failure) { setError(failure.message) }
    finally { setBusy('') }
  }

  return <div className="ws-split">
    <section className="ws-card ws-chat ws-stack">
      <div className="ws-page-heading"><h2>Ask or search your documents</h2>
        <button className="ws-chip" aria-pressed={starredOnly} onClick={() => setStarredOnly(!starredOnly)}><Star size={16} aria-hidden="true" /> Starred chats</button>
      </div>
      <p className="ws-muted">Chat history is saved in this browser for your account.</p>
      {starredOnly && !results.some((result) => result.starred) && <Notice>No starred chats yet.</Notice>}
      {!ready && <Notice>Finish processing a document to use search or Q&amp;A.</Notice>}
      {busy && <Notice loading>{busy === 'ask' ? 'Generating a cited answer…' : 'Searching documents…'}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      {results.filter((result) => !starredOnly || result.starred).map((result) => <div className="ws-answer" key={result.id} aria-live="polite">
        <div className="ws-page-heading"><p className="ws-question">{result.response.query}</p>
          <div className="ws-actions">
            <button type="button" className="icon-action" disabled={Boolean(busy)} aria-pressed={Boolean(result.starred)} aria-label={result.starred ? 'Unstar chat' : 'Star chat'} onClick={() => editHistory(results.map((item) => item.id === result.id ? { ...item, starred: !item.starred } : item))}><Star aria-hidden="true" /></button>
            <button type="button" className="icon-action" disabled={Boolean(busy)} aria-label="Delete chat" onClick={() => setPendingDelete(result.id)}><Trash2 aria-hidden="true" /></button>
          </div>
        </div>
        {pendingDelete === result.id && <Notice tone="warning">Delete this entry from browser history? <div className="ws-actions">
          <button className="button button-outline" onClick={() => setPendingDelete(null)}>Cancel</button>
          <button className="button button-primary" disabled={Boolean(busy)} onClick={() => editHistory(results.filter((item) => item.id !== result.id))}>Delete Entry</button>
        </div></Notice>}
        {(result.response.partial_retrieval || result.response.partial) && <Notice tone="warning">Partial retrieval. Some sources may be missing.</Notice>}
        {result.mode === 'ask' ? <>{result.response.insufficient_evidence && <Notice tone="warning">Insufficient evidence for a supported answer.</Notice>}<p>{result.response.answer}</p><Sources workspaceId={workspace.id} sources={result.response.citations.map(sourceRecord)} /></>
          : result.response.results.length ? <ul className="ws-findings">{result.response.results.map((item) => <li key={item.chunk_id}><p>{item.content}</p><Sources workspaceId={workspace.id} sources={[sourceRecord(item)]} /></li>)}</ul> : <Notice>No matching sources were returned.</Notice>}
      </div>)}
      <form className="ws-stack" onSubmit={submit}>
        <label className="ws-field">Question or search query<input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={2000} disabled={!ready || Boolean(busy)} /></label>
        <div className="ws-actions"><button className="button button-primary" value="ask" disabled={!ready || Boolean(busy) || !query.trim()}>{busy === 'ask' ? <><Spinner size={16} /> Asking…</> : 'Ask Question'}</button><button className="button button-outline" value="search" disabled={!ready || Boolean(busy) || !query.trim()}>{busy === 'search' ? <><Spinner size={16} /> Searching…</> : 'Search Sources'}</button></div>
      </form>
    </section>
    <fieldset className="ws-card ws-stack"><legend>Document filter</legend><p>Leave unchecked to include all completed documents.</p>{documents.map((item) => <label key={item.id}><input type="checkbox" checked={selected.includes(item.id)} disabled={Boolean(busy)} onChange={(event) => setSelected(event.target.checked ? [...selected, item.id] : selected.filter((id) => id !== item.id))} /> {item.name}</label>)}</fieldset>
  </div>
}
