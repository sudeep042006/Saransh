import { request } from './api'
import { formatOf } from './workspaces'

export function liveWorkspaceApi(token, onUnauthorized) {
  async function send(path, { method = 'GET', body, signal } = {}) {
    const multipart = body instanceof FormData
    try {
      return await request(path, {
        method, signal,
        headers: { Authorization: 'Bearer ' + token, ...(body && !multipart && { 'Content-Type': 'application/json' }) },
        body: multipart ? body : body === undefined ? undefined : JSON.stringify(body),
      })
    } catch (error) {
      if (error.status === 401) onUnauthorized()
      throw error
    }
  }

  const path = (id, endpoint = '') => '/workspaces/' + encodeURIComponent(id) + endpoint
  const page = (id, endpoint, offset, filters, signal) => send(
    path(id, endpoint) + '?' + new URLSearchParams({ offset, ...filters }), { signal },
  )

  return {
    list: (signal) => send('/workspaces', { signal }),
    workspace: (id, signal) => send(path(id), { signal }),
    create: (name, description) => send('/workspaces', { method: 'POST', body: { name, description } }),
    remove: (id) => send(path(id), { method: 'DELETE' }),
    documents: (id, signal) => send(path(id, '/documents'), { signal }),
    upload(id, files) {
      const body = new FormData()
      files.forEach((file) => body.append('files', file))
      return send(path(id, '/documents'), { method: 'POST', body })
    },
    process: (id, ids) => send(path(id, '/documents/process'), { method: 'POST', body: { document_ids: ids } }),
    progress: (id, signal) => send(path(id, '/progress'), { signal }),
    preview: (id, documentId, signal) => send(path(id, '/documents/' + encodeURIComponent(documentId) + '/preview'), { signal }),
    summary: (id, signal) => send(path(id, '/summary'), { method: 'POST', signal }),
    evidence: (id, offset, filters, signal) => page(id, '/evidence', offset, filters, signal),
    contradictions: (id, offset, filters, signal) => page(id, '/contradictions', offset, filters, signal),
    tables: (id, offset, filters, signal) => page(id, '/tables', offset, filters, signal),
    blocks: (id, offset, filters, signal) => page(id, '/blocks', offset, filters, signal),
    search: (id, query, documentIds, signal) => send(path(id, '/search'), { method: 'POST', body: { query, document_ids: documentIds }, signal }),
    ask: (id, query, documentIds, signal) => send(path(id, '/qa'), { method: 'POST', body: { query, document_ids: documentIds }, signal }),
  }
}

export function workspaceRecord(item) {
  return { id: item.id, name: item.name, context: item.description || 'General', updatedAt: Date.parse(item.updated_at), openedAt: Date.parse(item.updated_at) }
}

export function liveDocument(item) {
  return { id: item.id, name: item.filename, size: item.file_size_bytes, format: formatOf(item.filename), status: item.processing_status }
}

export function sourceRecord(item) {
  return {
    id: item.citation_id ?? item.id ?? item.chunk_id, documentId: item.document_id,
    filename: item.filename, page: item.page, bbox: item.bbox, sheet: item.sheet_name,
    rows: item.row_range, excerpt: item.supporting_excerpt ?? item.content,
  }
}

export function liveStatus(progress) {
  if (!progress) return null
  if (progress.processing) return 'processing'
  if (progress.pending) return progress.completed ? 'partial' : 'waiting'
  if (!progress.total_documents) return 'local'
  if (progress.failed) return progress.completed ? 'partial' : 'failed'
  if (progress.completed === progress.total_documents) {
    return progress.documents.some((item) => item.failed_regions_count > 0) ? 'partial' : 'complete'
  }
  return null
}

export const statusText = (value) => value?.replaceAll('_', ' ')
