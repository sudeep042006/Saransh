import { useEffect, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { Notice, Spinner, StatusBadge } from './WorkspaceUI'
import { statusText } from '../services/liveWorkspaces'

export default function LiveProcessing() {
  const { workspace, live } = useOutletContext()
  const { progress } = workspace
  const [busy, setBusy] = useState(false)
  const [queued, setQueued] = useState([])
  const [error, setError] = useState('')
  const [analysisElapsed, setAnalysisElapsed] = useState({})

  const activeAnalysisIds = (progress?.documents ?? [])
    .filter((item) => item.analysis_total_batches > 0)
    .map((item) => item.document_id)
    .join(',')

  useEffect(() => {
    if (!activeAnalysisIds) return
    const ids = activeAnalysisIds.split(',')
    const id = setInterval(() => {
      setAnalysisElapsed((prev) => {
        const next = {}
        for (const docId of ids) next[docId] = (prev[docId] ?? 0) + 1
        return next
      })
    }, 1000)
    return () => clearInterval(id)
  }, [activeAnalysisIds])

  function formatEta(item) {
    const done = item.analysis_completed_batches ?? 0
    const total = item.analysis_total_batches ?? 0
    const elapsedSec = analysisElapsed[item.document_id] ?? 0
    if (elapsedSec < 2 || done < 2 || total <= done) return ''
    const secLeft = Math.round((elapsedSec / done) * (total - done))
    const mins = Math.floor(secLeft / 60)
    const secs = secLeft % 60
    return mins > 0 ? `~${mins}m ${secs}s remaining` : `~${secs}s remaining`
  }
  const formats = new Map(workspace.documents.map((document) => [document.id, document.format]))
  const eligible = progress?.documents.filter((item) => ['pending', 'failed'].includes(item.processing_status)) ?? []
  const awaitingStart = queued.some((id) => progress?.documents.some((item) => item.document_id === id && item.processing_status === 'pending'))
  async function start() {
    setError('')
    setBusy(true)
    try {
      const result = await live.api.process(workspace.id, eligible.map((item) => item.document_id))
      setQueued(result.queued_document_ids)
    } catch (failure) { setError(failure.message) }
    finally { live.refreshProgress(); setBusy(false) }
  }

  return <div className="ws-split">
    <section className="ws-card ws-stack">
      <div className="ws-page-heading"><h2>Processing Workspace</h2><StatusBadge workspace={workspace} /></div>
      {live.progressError && <Notice tone="error">{live.progressError} <button className="button button-outline" onClick={live.refreshProgress}>Retry Status Check</button></Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      {!progress && !live.progressError && <Notice loading>Loading processing status…</Notice>}
      {progress && <><div className="ws-progress"><label htmlFor="live-progress">Overall progress <strong>{progress.overall_progress_percent}%</strong></label><progress id="live-progress" value={progress.overall_progress_percent} max={100} /></div>
        <p>{progress.completed} completed · {progress.processing} processing · {progress.pending} pending · {progress.failed} failed</p>
        {awaitingStart && <Notice loading>The backend accepted the job. Waiting for processing to start…</Notice>}
        <ul className="ws-findings">{progress.documents.map((item) => {
          const isActive = !['pending', 'completed', 'failed'].includes(item.processing_status)
          const isPdf = formats.get(item.document_id) === 'pdf'
          const pagePct = isPdf && item.page_count > 0
            ? Math.min(100, Math.round((item.processed_pages / item.page_count) * 100))
            : null
          return <li key={item.document_id}>
            <h3 style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              {isActive && <Spinner size={15} />}
              <span>{item.filename}</span>
            </h3>
            <p>{statusText(item.processing_status)}{item.current_stage && item.current_stage !== item.processing_status ? ' · ' + statusText(item.current_stage) : ''} · {item.progress_percent}%</p>
            {isPdf ? <p>
              {item.page_count == null
                ? `${item.processed_pages} pages processed`
                : `${item.processed_pages} out of ${item.page_count} pages (${pagePct}%)`}
            </p>
              : <p className="ws-muted">{formats.get(item.document_id)?.toUpperCase()} · Spreadsheet</p>}
            {item.analysis_total_batches > 0 && (
              <p className="ws-muted">
                {item.analysis_completed_batches === 0
                  ? `Preparing ${item.analysis_total_batches} fact-extraction batches…`
                  : `Extracting facts: batch ${item.analysis_completed_batches} out of ${item.analysis_total_batches} (${item.facts_extracted ?? 0} facts found)${formatEta(item) ? ' · ' + formatEta(item) : ''}`}
              </p>
            )}
            {item.failed_regions_count > 0 && <p>{item.failed_regions_count} failed regions</p>}
            {item.error_message && item.processing_status === 'failed' && <Notice tone="error">{item.error_message}</Notice>}
          </li>
        })}</ul></>}
      {(eligible.length > 0 || busy || awaitingStart || Boolean(progress?.processing)) && (
        <button className="button button-primary" disabled={busy || awaitingStart || Boolean(progress?.processing)} onClick={start}>
          {busy ? <><Spinner size={16} /> Submitting…</>
            : (awaitingStart || Boolean(progress?.processing)) ? <><Spinner size={16} /> Processing…</>
              : eligible.some((item) => item.processing_status === 'failed') ? 'Process or Retry Documents' : 'Start Processing'}
        </button>
      )}
      {progress?.completed > 0 && <Link className="ws-crumb" to="..">Open workspace summary →</Link>}
    </section>
    <aside className="ws-card ws-stack"><h2>Workspace details</h2><p>{workspace.documents.length} documents</p><Link className="ws-crumb" to="../documents">Manage documents →</Link></aside>
  </div>
}
