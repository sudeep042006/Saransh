import { useEffect, useState } from 'react'
import { Notice } from './WorkspaceUI'
import { previewCsv, previewWorkbook, workbookSheets } from '../services/spreadsheetPreview'

export default function Spreadsheet({ document, citation }) {
  const [sheets, setSheets] = useState(null)
  const [sheet, setSheet] = useState(citation?.sheet)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const csv = document.format === 'csv'
  const [offset, setOffset] = useState(null)
  const citedRows = citation?.rows && (csv || citation.sheet === sheet) ? citation.rows : null
  const start = offset ?? (citedRows ? Math.max(1, citedRows[0] - 2) : 1)

  useEffect(() => {
    if (csv) return
    let active = true
    workbookSheets(document.file).then((names) => {
      if (!active) return
      if (!names.length) throw new Error('No sheets were found.')
      setSheets(names)
      setSheet((current) => names.includes(current) ? current : names[0])
    }).catch(() => { if (active) setError('The workbook could not be read. Download the original to inspect it.') })
    return () => { active = false }
  }, [csv, document.file])

  useEffect(() => {
    if (!csv && (!sheets || !sheet)) return
    let active = true
    const request = csv ? previewCsv(document.file, start) : previewWorkbook(document.file, sheet, start)
    request.then((data) => { if (active) setPreview({ sheet, start, data }) })
      .catch(() => { if (active) setError('The sheet could not be read. Download the original to inspect it.') })
    return () => { active = false }
  }, [csv, document.file, sheet, sheets, start])

  const data = preview?.sheet === sheet && preview?.start === start ? preview.data : null
  return <div className="ws-stack">
    {sheets && <label className="ws-field">Sheet<select value={sheet} onChange={(event) => { setError(''); setOffset(null); setSheet(event.target.value) }}>{sheets.map((item) => <option key={item}>{item}</option>)}</select></label>}
    {citation?.sheet && !csv && sheets && !sheets.includes(citation.sheet) && <Notice tone="warning">The cited sheet is missing from this workbook.</Notice>}
    {error ? <Notice tone="error">{error}</Notice> : !data ? <Notice loading>Loading spreadsheet…</Notice> : data.rows.length ? <>
      <div className="ws-table-scroll" tabIndex={0} role="region" aria-label="Spreadsheet preview"><table className="ws-table"><tbody>{data.rows.map((row, index) => {
        const [number, end] = data.rowRanges?.[index] ?? [start + index, start + index]
        const highlighted = citedRows && end >= citedRows[0] && number <= citedRows[1]
        return <tr key={number} className={highlighted ? 'ws-row-highlight' : undefined}><th scope="row">{number === end ? number : number + '–' + end}</th>{row.map((value, column) => <td key={column}>{value == null ? '' : String(value)}</td>)}</tr>
      })}</tbody></table></div>
      <div className="ws-actions">
        <button className="button button-outline" disabled={csv ? data.previousStart === null : start === 1} onClick={() => setOffset(csv ? data.previousStart : Math.max(1, start - 100))}>Previous rows</button>
        <span className="ws-muted">Rows {data.rowRanges?.[0]?.[0] ?? start}–{data.rowRanges?.at(-1)?.[1] ?? start + data.rows.length - 1}</span>
        <button className="button button-outline" disabled={!data.limited} onClick={() => setOffset(csv ? data.nextStart : start + data.rows.length)}>Next rows</button>
      </div>
    </> : <Notice>No rows are available in this preview.</Notice>}
  </div>
}
