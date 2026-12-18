import { ArrowUpRight, FileText, Loader2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { liveStatus } from '../services/liveWorkspaces'
import { statusLabels, workspaceService } from '../services/workspaces'

export function Spinner({ size = 16 }) {
  return <Loader2 size={size} className="ws-spinner" aria-hidden="true" />
}

export function Notice({ children, tone = 'info', loading = false }) {
  return <div className={'ws-notice ' + tone + (loading ? ' loading' : '')} role={tone === 'error' ? 'alert' : 'status'}>
    {loading && <Spinner size={16} />}
    <span>{children}</span>
  </div>
}

export function StatusBadge({ workspace }) {
  const status = workspace.scenario ? workspaceService.progress(workspace).status : liveStatus(workspace.progress)
  if (!status) return null
  return <span className={'ws-status ' + status}>
    {status === 'processing' && <Spinner size={13} />}
    {statusLabels[status]}
  </span>
}

export function CitationLink({ workspaceId, source, label }) {
  const params = new URLSearchParams({ document: source.documentId, citation: source.id })
  const location = source.page ? 'Page ' + source.page
    : source.rows ? [source.sheet, 'Rows ' + source.rows.join('–')].filter(Boolean).join(' · ') : source.sheet
  return <Link className="ws-citation" state={{ source }} to={'/dashboard/workspaces/' + workspaceId + '/documents?' + params}>
    <FileText size={16} aria-hidden="true" /><span>{label && label + ' '}{source.filename}{location && <small>{location}</small>}</span><ArrowUpRight size={15} aria-hidden="true" />
  </Link>
}

export function DataTable({ columns, rows }) {
  return <div className="ws-table-scroll" tabIndex={0} role="region" aria-label="Data table">
    <table className="ws-table"><thead><tr>{columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead>
      <tbody>{rows.map((row, index) => <tr key={index}>{columns.map((_, column) => <td key={column}>{row[column]}</td>)}</tr>)}</tbody></table>
  </div>
}
