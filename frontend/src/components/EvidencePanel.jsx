import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Download, FileText } from 'lucide-react'
import { useLocation, useOutletContext, useSearchParams } from 'react-router-dom'
import ErrorBoundary from './ErrorBoundary'
import LivePreview from './LivePreview'
import DocumentUploader from './DocumentUploader'
import { Notice } from './WorkspaceUI'
import { fileSize } from '../services/workspaces'
import Spreadsheet from './Spreadsheet'

const PDFViewer = lazy(() => import('./PDFViewer'))

function LocalPreview({ document, citation }) {
  const download = useRef(null)
  const image = useRef(null)
  useEffect(() => {
    const url = URL.createObjectURL(document.file)
    download.current.href = url
    if (image.current) image.current.src = url
    return () => URL.revokeObjectURL(url)
  }, [document.file])
  const { format, name, file } = document

  return <div className={'ws-stack ws-preview' + (format === 'pdf' ? ' ws-preview-pdf' : '')}>
    <a className="ws-download" ref={download} download={name}><Download size={17} /> Download original</a>
    {format === 'pdf' ? <Suspense fallback={<Notice loading>Loading PDF viewer…</Notice>}><PDFViewer file={file} citation={citation} /></Suspense>
      : ['jpg', 'jpeg', 'png'].includes(format) ? <img ref={image} className="ws-image-preview" alt={'Preview of ' + name} />
        : <Spreadsheet document={document} citation={citation} />}
  </div>
}

export default function EvidencePanel() {
  const { workspace, results, live } = useOutletContext()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const selected = params.get('document')
  const sources = results ? [...results.findings, ...results.contradictions, ...results.tables].flatMap((item) => item.sources) : []
  const routedSource = location.state?.source
  const citation = live ? (routedSource?.documentId === selected ? routedSource : null) : sources.find((item) => item.id === params.get('citation') && item.documentId === selected)
  const document = selected ? workspace.documents.find((item) => item.id === selected) : workspace.documents[0]

  async function add(files) {
    setSaving(true)
    setError('')
    try {
      const result = await live.api.upload(workspace.id, files)
      live.reload()
      if (result.failed.length) setError(result.failed.map((item) => item.filename + ': ' + item.error).join(' · '))
    } catch (failure) { setError(failure.message) }
    finally { setSaving(false) }
  }

  return <section className="ws-stack ws-doc-screen">
    <div className="ws-page-heading"><div><h2>Sources &amp; Verification</h2><p>Read the original files and inspect cited evidence.</p></div></div>
    <div className="ws-doc-grid">
      <div className="ws-card ws-stack ws-document-sidebar"><h3>Documents ({workspace.documents.length})</h3>
        <div className="ws-document-list" tabIndex={0} role="region" aria-label="Workspace documents">{workspace.documents.map((item) => <button className="ws-file-link" aria-pressed={item.id === document?.id} key={item.id} onClick={() => setParams({ document: item.id })}>
          <FileText aria-hidden="true" /><span>{item.name}<small>{(item.format || 'file').toUpperCase()} · {fileSize(item.size)}</small></span>
        </button>)}</div>
        {!workspace.scenario && (saving ? <Notice loading>Saving documents…</Notice> : <DocumentUploader compact onFiles={add} />)}
        {error && <Notice tone="error">{error}</Notice>}
      </div>
      <div className="ws-card ws-reader"><ErrorBoundary title="Document preview failed">{document ? live ? <LivePreview key={document.id + ':' + location.key} api={live.api} workspaceId={workspace.id} document={document} citation={citation} /> : <LocalPreview key={document.id + ':' + (citation?.id ?? '')} document={document} citation={citation} /> : <Notice>{selected ? 'This source is unavailable.' : 'Add a document to open a preview.'}</Notice>}</ErrorBoundary></div>
      <aside className="ws-card ws-stack ws-source-details" tabIndex={0} aria-label="Source details"><h3>Source details</h3>
        {document ? <><strong>{document.name}</strong><p>{fileSize(document.size)} · {(document.format || 'file').toUpperCase()}</p></> : <p>Select a document to see its details.</p>}
        {citation && <><p>{citation.page ? 'Page ' + citation.page : [citation.sheet, citation.rows && 'Rows ' + citation.rows.join('–')].filter(Boolean).join(' · ')}</p><h3>Cited excerpt</h3><p><mark>{citation.excerpt}</mark></p></>}
        {params.has('citation') && !citation && <Notice tone="warning">The requested evidence location is unavailable.</Notice>}
      </aside>
    </div>
  </section>
}
