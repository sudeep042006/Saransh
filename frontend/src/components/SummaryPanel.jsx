import { ArrowRight, FileText, ListChecks, MessageSquare, Sparkles, Table2, TriangleAlert } from 'lucide-react'
import { Link, useOutletContext } from 'react-router-dom'
import { CitationLink, Notice } from './WorkspaceUI'
import { statusLabels, workspaceService } from '../services/workspaces'

const actions = [['documents', FileText, 'Review source documents'], ['insights', ListChecks, 'Explore key findings'], ['contradictions', TriangleAlert, 'Review contradictions'], ['tables', Table2, 'Explore tables'], ['chat', MessageSquare, 'Ask a question']]

export function Findings({ workspace, findings }) {
  return <ul className="ws-findings">{findings.map((finding) => <li key={finding.id}><h3>{finding.title}</h3><p>{finding.text}</p><div className="ws-citations">{finding.sources.map((source) => <CitationLink key={source.id} workspaceId={workspace.id} source={source} />)}</div></li>)}</ul>
}

export function Insights() {
  const { workspace, results } = useOutletContext()
  return <section className="ws-card ws-stack"><h2>Key findings &amp; supporting evidence</h2>
    {results?.findings.length ? <Findings workspace={workspace} findings={results.findings} /> : <Notice>Findings and source citations will appear when analysis results are available.</Notice>}
  </section>
}

export default function SummaryPanel() {
  const { workspace, results } = useOutletContext()
  const { status } = workspaceService.progress(workspace)
  return <div className="ws-split">
    <section className="ws-card ws-stack">
      <h2 className="ws-icon-title"><Sparkles /> {workspace.scenario ? 'Sample analysis summary' : 'Analysis summary'}</h2>
      {results ? <><h3>Executive overview</h3><p>{results.overview}</p><h3>Key findings</h3><Findings workspace={workspace} findings={results.findings} /></>
        : <Notice>Analysis results are unavailable. You can review the source documents and processing status.</Notice>}
    </section>
    <div className="ws-stack">
      <section className="ws-card ws-stack"><h2>Workspace actions</h2><ul className="ws-action-list">{actions.map(([to, Icon, label]) => <li key={to}><Link to={to}><Icon aria-hidden="true" />{label}<ArrowRight aria-hidden="true" /></Link></li>)}</ul></section>
      <section className="ws-card ws-stack"><h2>Activity</h2><dl className="ws-details"><div><dt>Documents</dt><dd>{workspace.documents.length}</dd></div><div><dt>Status</dt><dd>{statusLabels[status]}</dd></div><div><dt>Last updated</dt><dd>{new Date(workspace.updatedAt).toLocaleDateString()}</dd></div></dl><Link className="ws-crumb" to="processing">View processing details →</Link></section>
    </div>
  </div>
}
