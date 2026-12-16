import { Activity, CircleCheck, Clock, TriangleAlert } from 'lucide-react'
import { Link, useOutletContext } from 'react-router-dom'
import { Notice, StatusBadge } from './WorkspaceUI'
import { workspaceService } from '../services/workspaces'

const scenarios = [['processing', 'Processing'], ['partial', 'Partial'], ['failed', 'Failed'], ['complete', 'Complete']]

export default function ProcessingTracker() {
  const { workspace, results, save } = useOutletContext()
  const progress = workspaceService.progress(workspace)

  return <div className="ws-split">
    <section className="ws-card ws-stack">
      <div className="ws-page-heading"><h2>Processing Workspace</h2><StatusBadge workspace={workspace} /></div>
      {progress.total ? <div className="ws-progress">
        <label htmlFor="workspace-progress">Documents processed <strong>{progress.done} of {progress.total}</strong></label>
        <progress id="workspace-progress" value={progress.done} max={progress.total} />
      </div> : <Notice>{workspace.documents.length ? 'Your documents are saved locally. Analysis will be available when the processing service is connected.' : 'Add documents to prepare this workspace for analysis.'}</Notice>}
      {progress.error && <Notice tone="error">{progress.error}</Notice>}
      <ol className="ws-stage-list">{progress.stages.map((stage) => {
        const Icon = ['Complete', 'Ready', 'Saved locally'].includes(stage.state) ? CircleCheck : stage.state === 'Failed' || stage.state === 'Partial' ? TriangleAlert : stage.state === 'In progress' ? Activity : Clock
        return <li key={stage.name}><Icon aria-hidden="true" /><strong>{stage.name}</strong><span>{stage.state}</span></li>
      })}</ol>
      {results && <Link className="ws-crumb" to="..">Open {workspace.scenario === 'partial' ? 'partial ' : ''}results →</Link>}
    </section>
    <aside className="ws-card ws-stack">
      <h2>Workspace details</h2><dl className="ws-details"><div><dt>Source documents</dt><dd>{workspace.documents.length}</dd></div><div><dt>Context</dt><dd>{workspace.context}</dd></div><div><dt>Storage</dt><dd>In this browser</dd></div></dl>
      {workspace.scenario && <ScenarioPicker workspace={workspace} save={save} />}
    </aside>
  </div>
}

function ScenarioPicker({ workspace, save }) {
  return <form className="ws-stack" onSubmit={async (event) => {
    event.preventDefault()
    const form = event.currentTarget
    const scenario = new FormData(form).get('scenario')
    const submit = form.querySelector('button')
    const feedback = form.querySelector('output')
    submit.disabled = true
    feedback.value = ''
    try { await save(workspace.id, (current) => ({ ...current, scenario })) }
    catch (error) { feedback.value = error.message }
    finally { submit.disabled = false }
  }}>
    <label className="ws-field">Demo snapshot<select name="scenario" key={workspace.scenario} defaultValue={workspace.scenario}>{scenarios.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    <button className="button button-outline">Apply Snapshot</button>
    <output aria-live="polite" />
  </form>
}
