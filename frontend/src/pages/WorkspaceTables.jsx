import { useState } from 'react'
import { Download, Search, Table2 } from 'lucide-react'
import { useOutletContext } from 'react-router-dom'
import { CitationLink, DataTable, Notice } from '../components/WorkspaceUI'

function downloadTable(table) {
  const cell = (value) => {
    const text = String(value ?? '')
    const safe = /^[\s]*[=+\-@]/.test(text) && !/^-?\d+(\.\d+)?$/.test(text) ? "'" + text : text
    return '"' + safe.replaceAll('"', '""') + '"'
  }
  const csv = [table.columns, ...table.rows].map((row) => row.map(cell).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
  const link = document.createElement('a')
  link.href = url
  link.download = table.title + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default function WorkspaceTables({ liveTables = null, pagination = null }) {
  const { workspace, results } = useOutletContext()
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState('')
  const tables = liveTables ?? results?.tables ?? []
  const visible = tables.filter((table) => table.title.toLowerCase().includes(query.trim().toLowerCase()))
  const table = visible.find((item) => item.id === selected) ?? visible[0]
  return <section className="ws-stack ws-tables-screen">
    <div className="ws-page-heading"><div><h2>Tables &amp; Structured Data</h2><p>Browse extracted values with links to their source files.</p></div>{pagination}</div>
    <div className="ws-table-layout">
      <aside className="ws-card ws-stack ws-table-sidebar"><h3>Tables ({tables.length})</h3>
        <label className="ws-search-field"><Search size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} aria-label="Search tables" placeholder="Search tables…" /></label>
        <div className="ws-table-list" role="list">
          {visible.map((item) => <button className="ws-file-link" aria-pressed={table?.id === item.id} key={item.id} onClick={() => setSelected(item.id)}><Table2 /><span>{item.title}</span></button>)}
        </div>
      </aside>
      <section className="ws-card ws-stack ws-table-preview">
        {table ? <>
          <div className="ws-page-heading"><h3>{table.title}</h3><button className="button button-outline" onClick={() => downloadTable(table)}><Download size={17} /> Download CSV</button></div>
          <DataTable columns={table.columns} rows={table.rows} />
          <h3>Source references</h3><div className="ws-citations">{table.sources.map((source) => <CitationLink key={source.id} workspaceId={workspace.id} source={source} />)}</div>
        </> : <Notice>{tables.length ? 'No tables match this search.' : 'Extracted tables will appear when analysis results are available.'}</Notice>}
      </section>
    </div>
  </section>
}
