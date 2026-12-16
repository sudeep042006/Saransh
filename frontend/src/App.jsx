import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './context/AuthContext'
import { useAuth } from './context/useAuth'
import Dashboard from './pages/Dashboard'
import Landing from './pages/Landing'
import Login from './pages/Login'
import Register from './pages/Register'

function SessionRoute({ children, protectedRoute = false }) {
  const { user, loading, error, retry, signOut } = useAuth()

  if (loading) return <main className="auth-main"><p role="status">Checking your session…</p></main>
  if (error) {
    return (
      <main className="auth-main">
        <section className="auth-card">
          <h1>Could not check your session</h1>
          <p role="alert">{error}</p>
          <div className="hero-actions">
            <button className="button button-primary" onClick={retry}>Retry</button>
            <button className="button button-outline" onClick={signOut}>Log Out</button>
          </div>
        </section>
      </main>
    )
  }

  if (protectedRoute && !user) return <Navigate to="/login" replace />
  if (!protectedRoute && user) return <Navigate to="/dashboard" replace />
  return children
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<SessionRoute><Login /></SessionRoute>} />
          <Route path="/register" element={<SessionRoute><Register /></SessionRoute>} />
          <Route path="/dashboard" element={<SessionRoute protectedRoute><Dashboard /></SessionRoute>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  )
}
