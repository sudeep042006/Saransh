import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './context/AuthContext'
import { useAuth } from './context/useAuth'
import Dashboard from './pages/Dashboard'
import Landing from './pages/Landing'
import Login from './pages/Login'
import Register from './pages/Register'
import ContradictionAlert from './components/ContradictionAlert'
import EvidencePanel from './components/EvidencePanel'
import ProcessingTracker from './components/ProcessingTracker'
import SummaryPanel, { Insights } from './components/SummaryPanel'
import WorkspaceShell from './components/WorkspaceShell'
import CreateWorkspace from './pages/CreateWorkspace'
import Workspace from './pages/Workspace'
import WorkspaceChat from './pages/WorkspaceChat'
import Settings from './pages/Settings'
import WorkspaceHistory from './pages/WorkspaceHistory'
import WorkspaceTables from './pages/WorkspaceTables'
import './workspaces.css'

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
          <Route path="/dashboard" element={<SessionRoute protectedRoute><WorkspaceShell /></SessionRoute>}>
            <Route index element={<Dashboard />} />
            <Route path="settings" element={<Settings />} />
            <Route path="new" element={<CreateWorkspace />} />
            <Route path="workspaces" element={<WorkspaceHistory />} />
            <Route path="workspaces/:id" element={<Workspace />}>
              <Route index element={<SummaryPanel />} />
              <Route path="documents" element={<EvidencePanel />} />
              <Route path="insights" element={<Insights />} />
              <Route path="contradictions" element={<ContradictionAlert />} />
              <Route path="tables" element={<WorkspaceTables />} />
              <Route path="chat" element={<WorkspaceChat />} />
              <Route path="processing" element={<ProcessingTracker />} />
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  )
}
