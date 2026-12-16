import { Brand } from '../components/SiteHeader'
import { useAuth } from '../context/useAuth'

export default function Dashboard() {
  const { user, signOut } = useAuth()

  return (
    <>
      <header className="site-header">
        <Brand to="/dashboard" />
        <span className="brand-description">AI Document Intelligence</span>
        <div className="header-actions">
          <span className="account-email">{user.email}</span>
          <button className="button button-outline" onClick={signOut}>Log Out</button>
        </div>
      </header>
      <main className="dashboard-panel"><h1>Complex documents. Clear understanding.</h1></main>
    </>
  )
}
