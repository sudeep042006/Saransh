import { demoAnswer, demoDocuments, demoQuestions, demoResults } from './mockWorkspace'

export const workspaceContexts = ['General', 'Legal & Contracts', 'Government & Policies', 'Financial Reports', 'Academic Research', 'Study Materials']
export const acceptedFormats = ['pdf', 'png', 'jpg', 'jpeg', 'xlsx', 'csv']
export const formatOf = (name) => name.split('.').pop().toLowerCase()
const stageNames = ['Documents ready', 'Native text and table extraction', 'Scanned pages and OCR', 'Fact extraction', 'Search indexing']
let database

function openDatabase() {
  if (!database) {
    database = new Promise((resolve, reject) => {
      const request = indexedDB.open('saransh-workspaces', 1)
      request.onupgradeneeded = () => {
        const store = request.result.createObjectStore('workspaces', { keyPath: ['owner', 'id'] })
        store.createIndex('owner', 'owner')
      }
      request.onsuccess = () => {
        const connection = request.result
        connection.onversionchange = () => { connection.close(); database = undefined }
        resolve(connection)
      }
      request.onerror = () => reject(request.error)
      request.onblocked = () => reject(new Error('Close other Saransh tabs and try again.'))
    }).catch((error) => { database = undefined; throw error })
  }
  return database
}

async function transaction(mode, run) {
  const connection = await openDatabase()
  return new Promise((resolve, reject) => {
    const transfer = connection.transaction('workspaces', mode)
    let result
    transfer.oncomplete = () => resolve(result)
    transfer.onabort = () => reject(transfer.error ?? new Error('Could not save the workspace on this device.'))
    run(transfer.objectStore('workspaces'), (value) => { result = value }, (error) => {
      reject(error)
      transfer.abort()
    })
  })
}

function saveWorkspace(workspace) {
  return transaction('readwrite', (store, done) => {
    store.add(workspace)
    done(workspace)
  })
}

export function documentRecords(files) {
  return files.map((file) => ({ id: crypto.randomUUID(), name: file.name, size: file.size, format: formatOf(file.name), file }))
}

export const canShowResults = (workspace) => ['complete', 'partial'].includes(workspace.scenario)

function progress(workspace) {
  const scenarios = {
    processing: [1, ['Ready', 'Complete', 'In progress', 'Queued', 'Queued']],
    partial: [1, ['Ready', 'Complete', 'Partial', 'Complete', 'Complete']],
    complete: [2, ['Ready', 'Complete', 'Complete', 'Complete', 'Complete']],
    failed: [0, ['Ready', 'Failed', 'Queued', 'Queued', 'Queued']],
  }
  const snapshot = scenarios[workspace.scenario]
  return {
    status: workspace.scenario ?? (workspace.documents.length ? 'waiting' : 'local'),
    ...(snapshot && { done: snapshot[0], total: workspace.documents.length }),
    stages: stageNames.map((name, index) => ({
      name,
      state: snapshot ? snapshot[1][index] : index === 0 && workspace.documents.length ? 'Saved locally' : 'Waiting',
    })),
    ...(workspace.scenario === 'failed' && { error: 'Sample failure: the extraction service could not read the source.' }),
  }
}

/** @type {import('./workspaceTypes').WorkspaceService} */
export const workspaceService = {
  list(owner) {
    return transaction('readonly', (store, done) => {
      const request = store.index('owner').getAll(owner)
      request.onsuccess = () => done(request.result)
    })
  },
  create(owner, name, context, files) {
    const now = Date.now()
    return saveWorkspace({ owner, id: crypto.randomUUID(), name, context, documents: documentRecords(files), updatedAt: now, openedAt: now, starred: false })
  },
  demo(owner, scenario) {
    const now = Date.now()
    return saveWorkspace({ owner, id: crypto.randomUUID(), name: 'Northstar Q2 planning', context: 'Financial Reports', documents: demoDocuments(), updatedAt: now, openedAt: now, starred: false, scenario })
  },
  update(owner, id, transform) {
    return transaction('readwrite', (store, done, fail) => {
      const request = store.get([owner, id])
      request.onsuccess = () => {
        try {
          if (!request.result) throw new Error('Workspace could not be found.')
          const workspace = transform(request.result)
          store.put(workspace)
          done(workspace)
        } catch (error) {
          fail(error)
        }
      }
    })
  },
  remove(owner, id) {
    return transaction('readwrite', (store) => store.delete([owner, id]))
  },
  progress,
  results: (workspace) => canShowResults(workspace) ? demoResults : null,
  suggestions: (workspace) => canShowResults(workspace) ? demoQuestions : [],
  async ask(workspace, question) {
    return canShowResults(workspace) ? demoAnswer(question) : null
  },
}

export const statusLabels = { local: 'Draft', waiting: 'Awaiting analysis', processing: 'Processing', partial: 'Partial', complete: 'Complete', failed: 'Failed' }

export function fileSize(size) {
  if (size < 1024) return size + ' B'
  if (size < 1024 ** 2) return (size / 1024).toFixed(1) + ' KB'
  return (size / 1024 ** 2).toFixed(1) + ' MB'
}
