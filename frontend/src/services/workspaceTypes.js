/** @typedef {'local' | 'waiting' | 'processing' | 'partial' | 'complete' | 'failed'} WorkspaceStatus */
/** @typedef {{id: string, name: string, size: number, file: Blob, format: string}} WorkspaceDocument */
/** @typedef {{id: string, documentId: string, filename: string, excerpt: string, page?: number, bbox?: [number, number, number, number], sheet?: string, rows?: [number, number]}} Citation */
/** @typedef {{id: string, title: string, text: string, sources: Citation[]}} Finding */
/** @typedef {{id: string, title: string, text: string, severity: 'High' | 'Medium' | 'Low', sources: [Citation, Citation]}} Contradiction */
/** @typedef {{id: string, title: string, columns: string[], rows: string[][], sources: Citation[]}} ResultTable */
/** @typedef {{text: string, sources: Citation[], table?: ResultTable}} Answer */
/** @typedef {{overview: string, findings: Finding[], contradictions: Contradiction[], tables: ResultTable[]}} Results */
/** @typedef {{id: string, owner: string, name: string, context: string, documents: WorkspaceDocument[], updatedAt: number, openedAt: number, starred: boolean, scenario?: 'processing' | 'partial' | 'complete' | 'failed', reviewed?: string[], messages?: {id: string, question: string, answer: Answer | null}[]}} Workspace */
/** @typedef {{status: WorkspaceStatus, done?: number, total?: number, stages: {name: string, state: string}[], error?: string}} Progress */
/** @typedef {{list: (owner: string) => Promise<Workspace[]>, create: (owner: string, name: string, context: string, files: File[]) => Promise<Workspace>, demo: (owner: string, scenario: NonNullable<Workspace['scenario']>) => Promise<Workspace>, update: (owner: string, id: string, transform: (workspace: Workspace) => Workspace) => Promise<Workspace>, remove: (owner: string, id: string) => Promise<void>, progress: (workspace: Workspace) => Progress, results: (workspace: Workspace) => Results | null, suggestions: (workspace: Workspace) => string[], ask: (workspace: Workspace, question: string) => Promise<Answer | null>}} WorkspaceService */
export {}
