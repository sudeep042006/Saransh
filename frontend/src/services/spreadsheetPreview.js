const rowLimit = 100

export async function previewCsv(file, start = 1) {
  const limit = 1024 * 1024
  const content = (await file.slice(0, limit).text()).replace(/^\uFEFF/, '')
  const rows = []
  let row = []
  let cell = ''
  let quoted = false
  let number = 0
  let more = file.size > limit

  function collect() {
    row.push(cell)
    number += 1
    if (number >= start) rows.push(row)
    row = []
    cell = ''
  }

  for (let i = 0; i < content.length; i += 1) {
    const character = content[i]
    if (character === '"') {
      if (quoted && content[i + 1] === '"') { cell += '"'; i += 1 }
      else if (quoted || !cell) quoted = !quoted
      else cell += character
    } else if (!quoted && character === ',') {
      row.push(cell)
      cell = ''
    } else if (!quoted && (character === '\n' || character === '\r')) {
      collect()
      if (character === '\r' && content[i + 1] === '\n') i += 1
      if (rows.length === rowLimit && i + 1 < content.length) { more = true; break }
    } else cell += character
  }
  if (!more && (row.length || cell)) collect()
  return { rows, limited: more }
}

export async function workbookSheets(file) {
  if (file.size > 15 * 1024 ** 2) throw new Error('This workbook is too large to preview here.')
  const { readSheetNames } = await import('read-excel-file')
  return readSheetNames(file)
}

export async function previewWorkbook(file, sheet, start = 1) {
  const { default: readSpreadsheet } = await import('read-excel-file')
  const rows = await readSpreadsheet(file, { sheet, trim: false })
  return {
    rows: rows.slice(start - 1, start - 1 + rowLimit).map((row) => row.map((value) => value instanceof Date ? value.toISOString().slice(0, 10) : value)),
    limited: rows.length > start - 1 + rowLimit,
  }
}
