import { useEffect, useState } from 'react'
import { getCurrentUser, login, register } from '../services/api'

import { AuthContext } from './useAuth'
const sessionKey = 'saransh.accessToken'

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => sessionStorage.getItem(sessionKey))
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(Boolean(token))
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  function signOut() {
    sessionStorage.removeItem(sessionKey)
    try {
      for (let i = sessionStorage.length - 1; i >= 0; i -= 1) {
        const k = sessionStorage.key(i)
        if (k && k.startsWith('saransh_summary:')) sessionStorage.removeItem(k)
      }
    } catch {
      /* Ignore storage access errors. */
    }
    setToken(null)
    setUser(null)
    setError('')
    setLoading(false)
  }

  useEffect(() => {
    if (!token) return

    const controller = new AbortController()
    getCurrentUser(token, controller.signal)
      .then((profile) => {
        if (!controller.signal.aborted) setUser(profile)
      })
      .catch((failure) => {
        if (controller.signal.aborted) return
        if (failure.status === 401 || failure.status === 403) {
          signOut()
          return
        }
        setError(failure.message)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })

    return () => controller.abort()
  }, [token, attempt])

  function retry() {
    setError('')
    setLoading(true)
    setAttempt((previous) => previous + 1)
  }

  async function authenticate(credentials, creatingAccount) {
    const result = await (creatingAccount ? register(credentials) : login(credentials))
    if (creatingAccount && result?.email_confirmation_required) return false
    if (!result?.access_token) throw new Error('Saransh did not return a session. Please try signing in again.')

    sessionStorage.setItem(sessionKey, result.access_token)
    setError('')
    setLoading(true)
    setToken(result.access_token)
    return true
  }

  return (
    <AuthContext.Provider value={{ user, loading, error, authenticate, retry, signOut }}>
      {children}
    </AuthContext.Provider>
  )
}
