import { demoAnswer, demoDocuments, demoQuestions, demoResults } from './mockWorkspace'

export const workspaceContexts = ['General', 'Legal & Contracts', 'Government & Policies', 'Financial Reports', 'Academic Research', 'Study Materials']
export const acceptedFormats = ['pdf', 'xlsx', 'csv']
export const formatOf = (name) => name.split('.').pop().toLowerCase()
const stageNames = ['Documents ready', 'Native text and table extraction', 'Scanned pages and OCR', 'Fact extraction', 'Search indexing']

const demoProgress = {
  processing: [1, ['Ready', 'Complete', 'In progress', 'Queued', 'Queued']],
  partial: [1, ['Ready', 'Complete', 'Partial', 'Complete', 'Complete']],
  complete: [2, ['Ready', 'Complete', 'Complete', 'Complete', 'Complete']],
  failed: [0, ['Ready', 'Failed', 'Queued', 'Queued', 'Queued']],
}

const canShowResults = (workspace) => ['complete', 'partial'].includes(workspace.scenario)

// The explicitly labeled fixture lives in memory and never shares the live API.
export const workspaceService = {
  demo() {
    const now = Date.now()
    return { id: 'northstar-demo', name: 'Northstar Q2 planning', context: 'Financial Reports', documents: demoDocuments(), updatedAt: now, openedAt: now, scenario: 'complete' }
  },
  progress(workspace) {
    const snapshot = demoProgress[workspace.scenario]
    return {
      status: workspace.scenario, done: snapshot[0], total: workspace.documents.length,
      stages: stageNames.map((name, index) => ({ name, state: snapshot[1][index] })),
      ...(workspace.scenario === 'failed' && { error: 'Sample failure: the extraction service could not read the source.' }),
    }
  },
  results: (workspace) => canShowResults(workspace) ? demoResults : null,
  suggestions: (workspace) => canShowResults(workspace) ? demoQuestions : [],
  async ask(workspace, question) {
    return canShowResults(workspace) ? demoAnswer(question) : null
  },
}

export const statusLabels = { local: 'Draft', waiting: 'Awaiting analysis', processing: 'Processing', partial: 'Partial', complete: 'Complete', failed: 'Failed' }

export function fileSize(size) {
  if (size == null) return 'Size unavailable'
  if (size < 1024) return size + ' B'
  if (size < 1024 ** 2) return (size / 1024).toFixed(1) + ' KB'
  return (size / 1024 ** 2).toFixed(1) + ' MB'
}
