import { workspaceContexts } from './workspaces'

const storageKey = (owner) => 'saransh.preferences.' + owner

export function readPreferences(owner) {
  let saved
  try {
    saved = JSON.parse(localStorage.getItem(storageKey(owner)))
  } catch {
    // The default layout also works when browser storage is unavailable.
  }
  return {
    density: saved?.density === 'compact' ? 'compact' : 'comfortable',
    historyView: saved?.historyView === 'grid' ? 'grid' : 'list',
    defaultContext: workspaceContexts.includes(saved?.defaultContext) ? saved.defaultContext : 'General',
    starredWorkspaces: Array.isArray(saved?.starredWorkspaces) ? saved.starredWorkspaces.filter((id) => typeof id === 'string') : [],
    sidebarCollapsed: saved?.sidebarCollapsed === true,
  }
}

export function writePreferences(owner, preferences) {
  localStorage.setItem(storageKey(owner), JSON.stringify(preferences))
}
