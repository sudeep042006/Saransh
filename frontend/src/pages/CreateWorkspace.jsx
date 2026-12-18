import { ArrowRight, FileText, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useLocation, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import DocumentUploader from '../components/DocumentUploader'
import { Notice, Spinner } from '../components/WorkspaceUI'
import { fileSize, workspaceContexts } from '../services/workspaces'

const fileKey = (file) => JSON.stringify([file.name, file.size, file.lastModified])

export default function CreateWorkspace() {
  const location = useLocation()
  return <WorkspaceDraft key={location.key} initialFiles={location.state?.files ?? []} dropOrigin={location.state?.dropOrigin ?? null} />
}

function WorkspaceDraft({ initialFiles, dropOrigin }) {
  const { api, refresh, preferences } = useOutletContext()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const initialContext = params.get('context')
  const [files, setFiles] = useState(() => [...new Map(initialFiles.map((file) => [fileKey(file), file])).values()])
  const [name, setName] = useState('')
  const [context, setContext] = useState(workspaceContexts.includes(initialContext) ? initialContext : preferences.defaultContext)
  const [createdId, setCreatedId] = useState(null)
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
      const id = createdId ?? (await api.create(name.trim(), context)).id
      setCreatedId(id)
      if (files.length) {
        const upload = await api.upload(id, files)
        if (upload.failed.length) {
          const remaining = [...upload.failed]
          setFiles(files.filter((file) => {
            const index = remaining.findIndex((failure) => failure.filename === file.name)
            if (index < 0) return false
            remaining.splice(index, 1)
            return true
          }))
          throw new Error(upload.failed.map((item) => item.filename + ': ' + item.error).join(' · '))
        }
      }
      await refresh()
      navigate('/dashboard/workspaces/' + id + (files.length ? '/processing' : ''))
    } catch (failure) {
      setError(failure.message || 'Workspace could not be saved.')
      setSaving(false)
    }
  }

  const dropOffsetStyle = dropOrigin ? {
    '--drop-dx': `${Math.max(-44, Math.min(44, Math.round((dropOrigin.x - window.innerWidth / 2) * 0.08)))}px`,
    '--drop-dy': `${Math.max(-32, Math.min(32, Math.round((dropOrigin.y - window.innerHeight / 2) * 0.08)))}px`,
  } : undefined

  return <section className={'ws-narrow ws-enter' + (dropOrigin ? ' ws-from-drop' : '')} style={dropOffsetStyle}>
    <Link className="ws-crumb" to="/dashboard/workspaces">My Workspaces</Link>
    <h1>Create a workspace</h1>
    <p>Group documents around a project. Files are uploaded to your Saransh workspace.</p>
    <form className="ws-card ws-stack" onSubmit={submit}>
      <label className="ws-field">Workspace name<input disabled={Boolean(createdId)} required maxLength={100} value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Q2 planning documents" /></label>
      <label className="ws-field">Workspace context<select disabled={Boolean(createdId)} value={context} onChange={(event) => setContext(event.target.value)}>{workspaceContexts.map((option) => <option key={option}>{option}</option>)}</select></label>
      <DocumentUploader compact onFiles={add} />
      {files.length > 0 && <ul className="ws-file-list">{files.map((file, index) => <li key={fileKey(file)} style={{ '--idx': Math.min(index, 8) }}><FileText size={18} aria-hidden="true" /><span>{file.name}<small>{fileSize(file.size)}</small></span><button type="button" className="icon-action" aria-label={'Remove ' + file.name} onClick={() => setFiles((current) => current.filter((_, item) => item !== index))}><X size={18} /></button></li>)}</ul>}
      {error && <Notice tone="error">{error}</Notice>}
      {createdId && <Link className="ws-crumb" to={'/dashboard/workspaces/' + createdId + '/documents'}>Open saved workspace</Link>}
      <div className="ws-actions"><Link className="button button-outline" to="/dashboard">Cancel</Link><button className="button button-primary" disabled={saving || !name.trim()}>{saving ? <><Spinner size={16} /> {createdId ? 'Uploading…' : 'Saving…'}</> : <>{createdId ? 'Retry Upload' : 'Create Workspace'} <ArrowRight size={18} /></>}</button></div>
    </form>
  </section>
}
