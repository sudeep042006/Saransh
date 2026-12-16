import { ArrowRight, FileText, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useLocation, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import DocumentUploader from '../components/DocumentUploader'
import { Notice } from '../components/WorkspaceUI'
import { fileSize, workspaceContexts, workspaceService } from '../services/workspaces'

const fileKey = (file) => JSON.stringify([file.name, file.size, file.lastModified])

export default function CreateWorkspace() {
  const location = useLocation()
  return <WorkspaceDraft key={location.key} initialFiles={location.state?.files ?? []} />
}

function WorkspaceDraft({ initialFiles }) {
  const { owner, refresh, preferences } = useOutletContext()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const initialContext = params.get('context')
  const [files, setFiles] = useState(() => [...new Map(initialFiles.map((file) => [fileKey(file), file])).values()])
  const [name, setName] = useState('')
  const [context, setContext] = useState(workspaceContexts.includes(initialContext) ? initialContext : preferences.defaultContext)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  function add(filesToAdd) {
    setFiles((current) => [...new Map([...current, ...filesToAdd].map((file) => [fileKey(file), file])).values()])
  }

  async function submit(event) {
    event.preventDefault()
    if (!name.trim() || saving) return
    setSaving(true)
    setError('')
    try {
      const workspace = await workspaceService.create(owner, name.trim(), context, files)
      await refresh()
      navigate('/dashboard/workspaces/' + workspace.id + (files.length ? '/processing' : ''))
    } catch (failure) {
      setError(failure.message || 'Workspace could not be saved.')
      setSaving(false)
    }
  }

  return <section className="ws-narrow">
    <Link className="ws-crumb" to="/dashboard/workspaces">My Workspaces</Link>
    <h1>Create a workspace</h1>
    <p>Group documents around a project. Files added here are saved in this browser.</p>
    <form className="ws-card ws-stack" onSubmit={submit}>
      <label className="ws-field">Workspace name<input required maxLength={100} value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Q2 planning documents" /></label>
      <label className="ws-field">Workspace context<select value={context} onChange={(event) => setContext(event.target.value)}>{workspaceContexts.map((option) => <option key={option}>{option}</option>)}</select></label>
      <DocumentUploader compact onFiles={add} />
      {files.length > 0 && <ul className="ws-file-list">{files.map((file, index) => <li key={index}><FileText size={18} aria-hidden="true" /><span>{file.name}<small>{fileSize(file.size)}</small></span><button type="button" className="icon-action" aria-label={'Remove ' + file.name} onClick={() => setFiles((current) => current.filter((_, item) => item !== index))}><X size={18} /></button></li>)}</ul>}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="ws-actions"><Link className="button button-outline" to="/dashboard">Cancel</Link><button className="button button-primary" disabled={saving || !name.trim()}>{saving ? 'Saving…' : 'Create Workspace'} <ArrowRight size={18} /></button></div>
    </form>
  </section>
}
