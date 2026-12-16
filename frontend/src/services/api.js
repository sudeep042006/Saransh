const apiBase = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/+$/, '')

async function request(path, options) {
  if (!apiBase) throw new Error('Set VITE_API_BASE_URL to connect to the Saransh API.')

  let response
  try {
    response = await fetch(`${apiBase}${path}`, options)
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error('Could not reach Saransh. Check your connection and try again.')
  }

  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error(response.status < 500 && typeof data?.detail === 'string'
      ? data.detail
      : 'Saransh could not complete the request. Please try again.')
    error.status = response.status
    throw error
  }
  return data
}

function submit(path, credentials) {
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(credentials),
  })
}

export const login = (credentials) => submit('/auth/login', credentials)
export const register = (credentials) => submit('/auth/register', credentials)
export const getCurrentUser = (token, signal) => request('/auth/me', {
  headers: { Authorization: `Bearer ${token}` },
  signal,
})
