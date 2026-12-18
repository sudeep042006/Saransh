import { useRef, useState } from 'react'
import { CloudUpload, FileSpreadsheet, FileText } from 'lucide-react'
import { acceptedFormats, formatOf } from '../services/workspaces'
import { Notice } from './WorkspaceUI'

export default function DocumentUploader({ onFiles, compact = false }) {
  const input = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')

  function select(files, origin = null) {
    const valid = []
    const rejected = []
    for (const file of files) {
      if (acceptedFormats.includes(formatOf(file.name)) && file.size > 0) valid.push(file)
      else rejected.push(file.name)
    }
    setError(rejected.length ? 'Unsupported or empty files: ' + rejected.join(', ') : '')
    if (valid.length) onFiles(valid, origin)
  }

  return <div>
    <input ref={input} type="file" multiple hidden accept={acceptedFormats.map((format) => '.' + format).join(',')}
      onChange={(event) => {
        const x = Number(event.currentTarget.dataset.originX || 0)
        const y = Number(event.currentTarget.dataset.originY || 0)
        select(event.target.files, x || y ? { x, y } : null)
        event.target.value = ''
      }} />
    <button type="button" className={'ws-dropzone' + (compact ? ' compact' : '') + (dragging ? ' dragging' : '')}
      onClick={(event) => {
        const rect = event.currentTarget.getBoundingClientRect()
        input.current.dataset.originX = String(Math.round(rect.left + rect.width / 2))
        input.current.dataset.originY = String(Math.round(rect.top + rect.height / 2))
        input.current.click()
      }}
      onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
      onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false) }}
      onDrop={(event) => {
        event.preventDefault()
        setDragging(false)
        select(event.dataTransfer.files, { x: event.clientX, y: event.clientY })
      }}>
      <CloudUpload className="ws-upload-icon" aria-hidden="true" />
      <strong>{compact ? 'Add documents' : 'Drag and drop your documents here'}</strong>
      <span className={compact ? '' : 'ws-dropzone-cta'}>Browse files from your device</span>
      {!compact && <span className="ws-formats"><span><FileText /> PDF</span><span><FileSpreadsheet /> XLSX</span><span><FileSpreadsheet /> CSV</span></span>}
    </button>
    {error && <Notice tone="error">{error}</Notice>}
  </div>
}
