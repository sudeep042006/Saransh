import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Minus, Plus } from 'lucide-react'
import { Document, Page, pdfjs } from 'react-pdf'
import 'react-pdf/dist/Page/TextLayer.css'
import { Notice } from './WorkspaceUI'

pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).href

export default function PDFViewer({ file, citation, onPreviewError }) {
  const [page, setPage] = useState(citation?.page ?? 1)
  const [total, setTotal] = useState(null)
  const [viewport, setViewport] = useState(null)
  const [zoom, setZoom] = useState(1)
  const [width, setWidth] = useState(550)
  const reader = useRef(null)

  useEffect(() => {
    const el = reader.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => {
      if (entry?.contentRect?.width) setWidth(entry.contentRect.width)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const highlight = page === citation?.page && viewport?.page === page && Array.isArray(citation?.bbox) && citation.bbox.length === 4 && viewport?.width > 0 && viewport?.height > 0 && citation.bbox
  const pageWidth = Math.floor(Math.max(160, Math.min(width - 24, 820)) * zoom)
  const bounds = highlight && {
    left: (100 * highlight[0] / viewport.width) + '%',
    top: (100 * highlight[1] / viewport.height) + '%',
    width: (100 * (highlight[2] - highlight[0]) / viewport.width) + '%',
    height: (100 * (highlight[3] - highlight[1]) / viewport.height) + '%',
  }

  return <>
    <div className="ws-reader-tools">
      <button className="icon-action" aria-label="Previous page" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft /></button>
      <label>Page <input type="number" aria-label="Page number" min={1} max={total ?? 1} disabled={!total} value={page}
        onChange={(event) => { const number = event.target.valueAsNumber; if (number >= 1 && number <= total) setPage(number) }} /></label>
      <span>of {total ?? '–'}</span>
      <button className="icon-action" aria-label="Next page" disabled={!total || page >= total} onClick={() => setPage(page + 1)}><ChevronRight /></button>
      <button className="icon-action" aria-label="Zoom out" disabled={zoom <= .75} onClick={() => setZoom(zoom - .25)}><Minus /></button>
      <span>{Math.round(zoom * 100)}%</span>
      <button className="icon-action" aria-label="Zoom in" disabled={zoom >= 2} onClick={() => setZoom(zoom + .25)}><Plus /></button>
    </div>
    <div ref={reader} className="ws-reader-body" tabIndex={0} role="region" aria-label="PDF page preview">
      <Document file={file} loading={<Notice>Loading PDF…</Notice>} error={<Notice tone="error">This PDF could not be opened. Download the original to inspect it.</Notice>}
        onLoadError={onPreviewError} onSourceError={onPreviewError}
        onLoadSuccess={({ numPages }) => { setTotal(numPages); setPage((current) => Math.min(current, numPages)) }}>
        <Page pageNumber={page} width={pageWidth} renderAnnotationLayer={false}
          onLoadError={onPreviewError} onRenderError={onPreviewError}
          onLoadSuccess={(loadedPage) => {
            const dimensions = loadedPage.getViewport({ scale: 1 })
            setViewport({ page: loadedPage.pageNumber, width: dimensions.width, height: dimensions.height })
          }}>
          {bounds && <span className="ws-bbox" aria-label="Cited evidence" style={bounds} />}
        </Page>
      </Document>
    </div>
  </>
}
