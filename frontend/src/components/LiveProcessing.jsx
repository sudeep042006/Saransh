import { useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { Notice, StatusBadge } from './WorkspaceUI'
import { statusText } from '../services/liveWorkspaces'

export default function LiveProcessing() {
  const { workspace, live } = useOutletContext()
  const { progress } = workspace
  const [busy, setBusy] = useState(false)
  const [queued, setQueued] = useState([])
  const [error, setError] = useState('')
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
      {!progress && !live.progressError && <Notice>Loading processing status…</Notice>}
      {progress && <><div className="ws-progress"><label htmlFor="live-progress">Overall progress <strong>{progress.overall_progress_percent}%</strong></label><progress id="live-progress" value={progress.overall_progress_percent} max={100} /></div>
        <p>{progress.completed} completed · {progress.processing} processing · {progress.pending} pending · {progress.failed} failed</p>
        {awaitingStart && <Notice>The backend accepted the job. Waiting for processing to start.</Notice>}
        <ul className="ws-findings">{progress.documents.map((item) => <li key={item.document_id}>
          <h3>{item.filename}</h3><p>{statusText(item.processing_status)}{item.current_stage && item.current_stage !== item.processing_status ? ' · ' + statusText(item.current_stage) : ''} · {item.progress_percent}%</p>
          {formats.get(item.document_id) === 'pdf' ? <p>{item.processed_pages}{item.page_count == null ? ' pages processed' : ' / ' + item.page_count + ' pages processed'}</p>
            : <p className="ws-muted">{formats.get(item.document_id)?.toUpperCase()} · Spreadsheet</p>}
          {item.failed_regions_count > 0 && <p>{item.failed_regions_count} failed regions</p>}
          {item.error_message && <Notice tone="error">{item.error_message}</Notice>}
        </li>)}</ul></>}
      {eligible.length > 0 && <button className="button button-primary" disabled={busy || awaitingStart || Boolean(progress?.processing)} onClick={start}>{busy ? 'Submitting…' : eligible.some((item) => item.processing_status === 'failed') ? 'Process or Retry Documents' : 'Start Processing'}</button>}
      {progress?.completed > 0 && <Link className="ws-crumb" to="..">Open workspace summary →</Link>}
    </section>
    <aside className="ws-card ws-stack"><h2>Workspace details</h2><p>{workspace.documents.length} documents</p><Link className="ws-crumb" to="../documents">Manage documents →</Link></aside>
  </div>
}
