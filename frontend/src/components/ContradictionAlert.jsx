import { useState } from 'react'
import { TriangleAlert } from 'lucide-react'
import { useOutletContext } from 'react-router-dom'
import { CitationLink, Notice } from './WorkspaceUI'

export default function ContradictionAlert() {
  const { workspace, results, save } = useOutletContext()
  const [severity, setSeverity] = useState('All')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const items = results?.contradictions ?? []
  const visible = items.filter((item) => severity === 'All' || item.severity === severity)

  async function review(id) {
    setSaving(true)
    setError('')
    try {
      await save(workspace.id, (current) => {
        const reviewed = current.reviewed ?? []
        return { ...current, reviewed: reviewed.includes(id) ? reviewed.filter((item) => item !== id) : [...reviewed, id] }
      })
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }

  return <div className="ws-split">
    <section className="ws-stack">
      <div className="ws-page-heading"><div><h2 className="ws-icon-title"><TriangleAlert /> Potential contradictions</h2><p>Compare supporting evidence before making a decision.</p></div>
        <label className="ws-field">Severity<select value={severity} onChange={(event) => setSeverity(event.target.value)}>{['All', 'High', 'Medium', 'Low'].map((value) => <option key={value}>{value}</option>)}</select></label>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {!visible.length && <Notice>{results ? 'No contradictions match this filter.' : 'Potential contradictions will appear when analysis results are available.'}</Notice>}
      {visible.map((item) => <details key={item.id} className="ws-card ws-contradiction" >
        <summary><span><strong>{item.title}</strong><small>{item.text}</small></span><span className={'ws-status severity-' + item.severity.toLowerCase()}>{item.severity}</span></summary>
        <div className="ws-compare">{item.sources.map((source, index) => <section key={source.id}><h3>Source {index === 0 ? 'A' : 'B'}</h3><p><mark>{source.excerpt}</mark></p><CitationLink workspaceId={workspace.id} source={source} /></section>)}</div>
        <button className="button button-outline" type="button" disabled={saving} onClick={() => review(item.id)}>{workspace.reviewed?.includes(item.id) ? 'Undo Review' : 'Mark as Reviewed'}</button>
      </details>)}
    </section>
    <aside className="ws-card ws-stack"><h2>Review summary</h2>
      {results ? <dl className="ws-details"><div><dt>Potential contradictions</dt><dd>{items.length}</dd></div><div><dt>Reviewed</dt><dd>{items.filter((item) => workspace.reviewed?.includes(item.id)).length}</dd></div>{['High', 'Medium', 'Low'].map((level) => <div key={level}><dt>{level} severity</dt><dd>{items.filter((item) => item.severity === level).length}</dd></div>)}</dl> : <p>Counts become available with analysis results.</p>}
    </aside>
  </div>
}
