import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { Notice } from './WorkspaceUI'

const PDFViewer = lazy(() => import('./PDFViewer'))

export default function LivePreview({ api, workspaceId, document, citation }) {
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const refreshed = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    api.preview(workspaceId, document.id, controller.signal).then((value) => {
      if (!controller.signal.aborted) {
        setPreview({ url: value.signed_url, expires: Date.now() + value.expires_in * 1000 })
        setError('')
      }
    }).catch((failure) => { if (!controller.signal.aborted) setError(failure.message) })
    return () => controller.abort()
  }, [api, workspaceId, document.id, attempt])

  function retry() {
    refreshed.current = false
    setError('')
    setPreview(null)
    setAttempt((count) => count + 1)
  }

  function recover() {
    if (refreshed.current) {
      setError('Could not open the signed preview. Retry to request a fresh link.')
      return
    }
    refreshed.current = true
    setPreview(null)
    setAttempt((count) => count + 1)
  }

  async function download(event) {
    if (preview.expires > Date.now() + 5000) return
    event.preventDefault()
    try {
      const value = await api.preview(workspaceId, document.id)
      setPreview({ url: value.signed_url, expires: Date.now() + value.expires_in * 1000 })
      const link = window.document.createElement('a')
      link.href = value.signed_url
      link.rel = 'noreferrer'
      link.download = document.name
      link.click()
    } catch (failure) { setError(failure.message) }
  }

  if (error) return <Notice tone="error">{error} <button className="button button-outline" onClick={retry}>Retry Preview</button></Notice>
  if (!preview) return <Notice>Loading signed preview…</Notice>
  return <div className={'ws-stack ws-preview' + (document.format === 'pdf' ? ' ws-preview-pdf' : '')}>
    <a className="ws-download" href={preview.url} download={document.name} rel="noreferrer" onClick={download}><Download size={17} /> Download original</a>
    {document.format === 'pdf' ? <Suspense fallback={<Notice>Loading PDF viewer…</Notice>}><PDFViewer file={preview.url} citation={citation} onPreviewError={recover} /></Suspense>
      : <Notice>Download the original spreadsheet. Spreadsheet analysis is currently unavailable.</Notice>}
  </div>
}
