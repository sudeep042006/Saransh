import { useEffect, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { CitationLink, Notice } from './WorkspaceUI'
import { sourceRecord, statusText } from '../services/liveWorkspaces'
import LiveProcessing from './LiveProcessing'

export default function LiveViews({ view, children }) {
  const { workspace, live } = useOutletContext()
  if (!live) return children
  switch (view) {
    case 'overview': return <LiveSummary workspace={workspace} live={live} />
    case 'processing': return <LiveProcessing />
    case 'insights':
    case 'contradictions': return <Ledger key={view} kind={view} workspace={workspace} api={live.api} />
    case 'chat': return <LiveChat workspace={workspace} api={live.api} />
    case 'tables': return <Notice>The API does not expose extracted tables. Open Documents to preview workbook sheets and CSV rows from the original files.</Notice>
    default: return null
  }
}

function Sources({ workspaceId, sources }) {
  return <div className="ws-citations">{sources.map((source) => <CitationLink key={source.id} workspaceId={workspaceId} source={source} />)}</div>
}

function LiveSummary({ workspace, live }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { summary } = live
  const ready = Boolean(workspace.progress?.completed) && !workspace.progress?.processing
  async function generate() {
    setError('')
    setBusy(true)
    try { live.setSummary(await live.api.summary(workspace.id)) }
    catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }

  return <div className="ws-split">
    <section className="ws-card ws-stack">
      <div className="ws-page-heading"><h2>Analysis summary</h2><button className="button button-primary" disabled={!ready || busy} onClick={generate}>{busy ? 'Generating…' : summary ? 'Regenerate Summary' : 'Generate Summary'}</button></div>
      {error && <Notice tone="error">{error}</Notice>}
      {!summary && <Notice>{ready ? 'Generate a comprehensive summary from the evidence ledger.' : 'Finish processing a document to generate a summary.'}</Notice>}
      {summary && <>
        <Notice tone={summary.complete_coverage && !summary.insufficient_evidence ? 'info' : 'warning'}>{summary.complete_coverage ? 'Complete coverage reported' : 'Partial coverage'} · {summary.total_facts_used} evidence facts · {summary.failed_batches} failed batches{summary.insufficient_evidence ? ' · Insufficient evidence' : ''}</Notice>
        <h3>Executive overview</h3><p>{summary.executive_overview}</p>
        {[['Key findings', summary.key_findings], ['Important facts', summary.important_facts], ['Contradictions', summary.contradictions]].map(([title, claims]) => claims.length > 0 && <section key={title}><h3>{title}</h3><ul className="ws-findings">{claims.map((claim, index) => <li key={index}><p>{claim.claim}</p><Sources workspaceId={workspace.id} sources={summary.citations.filter((source) => claim.citation_ids.includes(source.citation_id)).map(sourceRecord)} /></li>)}</ul></section>)}
        {summary.limitations.length > 0 && <><h3>Limitations</h3><ul>{summary.limitations.map((text, index) => <li key={index}>{text}</li>)}</ul></>}
      </>}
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
    {!current && <Notice>Loading results…</Notice>}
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
      : <div><button className="button button-outline" disabled={busy} onClick={showEvidence}>{busy ? 'Loading Sources…' : 'Compare Sources'}</button></div>}
    {error && <Notice tone="error">{error}</Notice>}
  </article>
}

function LiveChat({ workspace, api }) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState([])
  const [results, setResults] = useState([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const documents = workspace.documents.filter((item) => item.status === 'completed')
  const ready = documents.length > 0 && !workspace.progress?.processing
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
      setResults((current) => [...current, { id: crypto.randomUUID(), mode, response }])
      setQuery('')
    } catch (failure) { setError(failure.message) }
    finally { setBusy('') }
  }

  return <div className="ws-split">
    <section className="ws-card ws-chat ws-stack">
      <h2>Ask or search your documents</h2>
      {!ready && <Notice>Finish processing a document to use search or Q&amp;A.</Notice>}
      {busy && <Notice>{busy === 'ask' ? 'Generating a cited answer…' : 'Searching documents…'}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      {results.map((result) => <div className="ws-answer" key={result.id} aria-live="polite">
        <p className="ws-question">{result.response.query}</p>
        {(result.response.partial_retrieval || result.response.partial) && <Notice tone="warning">Partial retrieval. Some sources may be missing.</Notice>}
        {result.mode === 'ask' ? <>{result.response.insufficient_evidence && <Notice tone="warning">Insufficient evidence for a supported answer.</Notice>}<p>{result.response.answer}</p><Sources workspaceId={workspace.id} sources={result.response.citations.map(sourceRecord)} /></>
          : result.response.results.length ? <ul className="ws-findings">{result.response.results.map((item) => <li key={item.chunk_id}><p>{item.content}</p><Sources workspaceId={workspace.id} sources={[sourceRecord(item)]} /></li>)}</ul> : <Notice>No matching sources were returned.</Notice>}
      </div>)}
      <form className="ws-stack" onSubmit={submit}>
        <label className="ws-field">Question or search query<input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={2000} disabled={!ready || Boolean(busy)} /></label>
        <div className="ws-actions"><button className="button button-primary" value="ask" disabled={!ready || Boolean(busy) || !query.trim()}>Ask Question</button><button className="button button-outline" value="search" disabled={!ready || Boolean(busy) || !query.trim()}>Search Sources</button></div>
      </form>
    </section>
    <fieldset className="ws-card ws-stack"><legend>Document filter</legend><p>Leave unchecked to include all completed documents.</p>{documents.map((item) => <label key={item.id}><input type="checkbox" checked={selected.includes(item.id)} disabled={Boolean(busy)} onChange={(event) => setSelected(event.target.checked ? [...selected, item.id] : selected.filter((id) => id !== item.id))} /> {item.name}</label>)}</fieldset>
  </div>
}
