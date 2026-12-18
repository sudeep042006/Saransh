import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import ErrorBoundary from './ErrorBoundary'
import Spreadsheet from './Spreadsheet'
import { Notice } from './WorkspaceUI'

const PDFViewer = lazy(() => import('./PDFViewer'))

export default function LivePreview({ api, workspaceId, document, citation }) {
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const refreshed = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    async function load() {
      let signed = await api.preview(workspaceId, document.id, signal)
      let file
      if (document.format !== 'pdf') {
        let response = await fetch(signed.signed_url, { signal, referrerPolicy: 'no-referrer' })
        if ([401, 403, 410].includes(response.status)) {
          signed = await api.preview(workspaceId, document.id, signal)
          response = await fetch(signed.signed_url, { signal, referrerPolicy: 'no-referrer' })
        }
        if (!response.ok) throw new Error('Could not load the signed spreadsheet preview.')
        file = await response.blob()
      }
      return { signed, file }
    }
    load().then(({ signed: value, file }) => {
      if (!controller.signal.aborted) {
        setPreview({ url: value.signed_url, expires: Date.now() + value.expires_in * 1000, file })
        setError('')
      }
    }).catch((failure) => { if (!controller.signal.aborted) setError(failure.message) })
    return () => controller.abort()
  }, [api, workspaceId, document.id, document.format, attempt])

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
      setPreview((current) => ({ ...current, url: value.signed_url, expires: Date.now() + value.expires_in * 1000 }))
      const link = window.document.createElement('a')
      link.href = value.signed_url
      link.rel = 'noreferrer'
      link.download = document.name
      link.click()
    } catch (failure) { setError(failure.message) }
  }

  if (error) return <Notice tone="error">{error} <button className="button button-outline" onClick={retry}>Retry Preview</button></Notice>
  if (!preview) return <Notice loading>Loading signed preview…</Notice>
  return <div className={'ws-stack ws-preview' + (document.format === 'pdf' ? ' ws-preview-pdf' : '')}>
    <a className="ws-download" href={preview.url} download={document.name} rel="noreferrer" onClick={download}><Download size={17} /> Download original</a>
    <ErrorBoundary title="Preview failed" onReset={retry}>
      {document.format === 'pdf' ? <Suspense fallback={<Notice loading>Loading PDF viewer…</Notice>}><PDFViewer file={preview.url} citation={citation} onPreviewError={recover} /></Suspense>
        : <Spreadsheet document={{ ...document, file: preview.file }} citation={citation} />}
    </ErrorBoundary>
  </div>
}
