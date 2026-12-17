const keyFor = (owner, workspaceId) => 'saransh.chat.' + owner + '.' + workspaceId

export function readChatHistory(owner, workspaceId) {
  try {
    const history = JSON.parse(localStorage.getItem(keyFor(owner, workspaceId)))
    return Array.isArray(history) ? history : []
  } catch {
    return []
  }
}

export function writeChatHistory(owner, workspaceId, history) {
  const key = keyFor(owner, workspaceId)
  if (history.length) localStorage.setItem(key, JSON.stringify(history))
  else localStorage.removeItem(key)
}
