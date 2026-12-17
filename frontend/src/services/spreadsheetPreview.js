const rowLimit = 100
const delimiters = [',', '\t', ';', '|']

function decodeCsv(bytes) {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) {
    return new TextDecoder('utf-16le', { fatal: true }).decode(bytes)
  }
  if (bytes[0] === 0xfe && bytes[1] === 0xff) {
    return new TextDecoder('utf-16be', { fatal: true }).decode(bytes)
  }
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    // Python's cp1252 decoder rejects these bytes and then tries Latin-1.
    if (!bytes.some((byte) => [0x81, 0x8d, 0x8f, 0x90, 0x9d].includes(byte))) {
      return new TextDecoder('windows-1252').decode(bytes)
    }
    const chunks = []
    for (let i = 0; i < bytes.length; i += 8192) {
      chunks.push(String.fromCharCode(...bytes.subarray(i, i + 8192)))
    }
    return chunks.join('')
  }
}

function detectDelimiter(text) {
  // Use the same physical-line sample and delimiter preference as the backend.
  // eslint-disable-next-line no-control-regex -- Match Python's physical line separators.
  const lines = text.slice(0, 8192).split(/\r\n|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]/)
    .filter((line) => line.trim()).slice(0, 20)
  const sample = lines.join('\n')
  const quotedFields = [
    /(?<delimiter>[^\w\n"']) ?(?<quote>["']).*?\k<quote>\k<delimiter>/gs,
    /(?:^|\n)(?<quote>["']).*?\k<quote>(?<delimiter>[^\w\n"']) ?/gs,
    /(?<delimiter>[^\w\n"']) ?(?<quote>["']).*?\k<quote>(?:$|\n)/gs,
    /(?:^|\n)(?<quote>["']).*?\k<quote>(?:$|\n)/gs,
  ]
  for (const pattern of quotedFields) {
    const counts = new Map()
    let matched = false
    for (const { groups } of sample.matchAll(pattern)) {
      matched = true
      const delimiter = groups.delimiter
      if (delimiters.includes(delimiter)) counts.set(delimiter, (counts.get(delimiter) ?? 0) + 1)
    }
    if (counts.size) return [...counts].reduce((best, entry) => entry[1] > best[1] ? entry : best)[0]
    if (matched) break
  }

  // Sniffer's fallback compares the most common count for each delimiter
  // against inconsistent lines, using the first ten lines when conclusive.
  for (const length of new Set([Math.min(10, lines.length), lines.length])) {
    const scores = delimiters.map((delimiter) => {
      const frequencies = new Map()
      for (const line of lines.slice(0, length)) {
        const count = line.split(delimiter).length - 1
        frequencies.set(count, (frequencies.get(count) ?? 0) + 1)
      }
      if (!frequencies.size) return 0
      const [mode, matches] = [...frequencies].reduce((best, entry) => entry[1] > best[1] ? entry : best)
      return mode ? (2 * matches - length) / length : 0
    })
    const threshold = Math.floor(Math.max(...scores) * 100 + 1e-8) / 100
    const candidates = threshold >= 0.91 ? delimiters.filter((_, index) => scores[index] >= threshold) : []
    if (candidates.length) return candidates[0]
  }
  return ','
}

function* csvRecords(text, delimiter) {
  let row = []
  let cell = ''
  let state = 'start'
  let line = 1
  let startLine = line

  for (let i = 0; i < text.length; i += 1) {
    const character = text[i]
    if (character === '\r' || character === '\n') {
      const newline = character === '\r' && text[i + 1] === '\n' ? '\r\n' : character
      if (newline.length === 2) i += 1
      if (state === 'quoted') cell += newline
      else {
        yield { cells: [...row, cell], startLine, endLine: line }
        row = []
        cell = ''
        state = 'start'
        startLine = line + 1
      }
      line += 1
    } else if (state === 'quoted') {
      if (character === '"') state = 'closed'
      else cell += character
    } else if (character === delimiter) {
      row.push(cell)
      cell = ''
      state = 'start'
    } else if (state === 'closed') {
      if (character !== '"') throw new Error('Malformed CSV: unexpected text after a closing quote.')
      cell += '"'
      state = 'quoted'
    } else if (state === 'start' && character === '"') {
      state = 'quoted'
    } else {
      cell += character
      state = 'unquoted'
    }
  }

  if (state === 'quoted') throw new Error('Malformed CSV: unclosed quoted field.')
  if (row.length || state !== 'start') yield { cells: [...row, cell], startLine, endLine: line }
}

export async function previewCsv(file, start = 1) {
  const text = decodeCsv(new Uint8Array(await file.arrayBuffer()))
  if (text.includes('\0')) throw new Error('Malformed CSV: contains NUL characters.')

  const rows = []
  const rowRanges = []
  const preceding = []
  let previousCount = 0
  let nextStart = null

  for (const { cells, startLine, endLine } of csvRecords(text, detectDelimiter(text))) {
    if (!cells.some((cell) => cell.trim())) continue
    if (endLine < start) {
      preceding[previousCount % rowLimit] = startLine
      previousCount += 1
    } else if (rows.length === rowLimit) {
      nextStart = startLine
      break
    } else {
      rows.push(cells)
      rowRanges.push([startLine, endLine])
    }
  }

  return {
    rows,
    rowRanges,
    previousStart: preceding[previousCount >= rowLimit ? previousCount % rowLimit : 0] ?? null,
    nextStart,
    limited: nextStart !== null,
  }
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
