import { ArrowLeft, ArrowUpRight, FileText, GitBranch } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'

export function Brand({ to = '/' }) {
  return <Link className="brand" to={to}><FileText aria-hidden="true" /><span>Saransh</span></Link>
}

export default function SiteHeader({ landing = false, mode = landing ? 'landing' : 'default', onAuthNavigate }) {
  const navigate = useNavigate()
  const isLanding = mode === 'landing'

  function handleAuthClick(event, to) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    const rect = event.currentTarget.getBoundingClientRect()
    const authOrigin = {
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
    }
    if (onAuthNavigate) {
      onAuthNavigate(to, authOrigin)
    } else {
      navigate(to, { state: { authOrigin } })
    }
  }

  return (
    <header className="site-header landing-header">
      <Brand />
      <span className="brand-description">AI Document Intelligence</span>
      {isLanding && (
        <nav className="site-nav" aria-label="Landing page">
          <a href="#features">Features</a>
          <a href="#architecture">Pipeline</a>
          <a href="#how-it-works">How It Works</a>
          <a href="#developers">Developers</a>
        </nav>
      )}
      <div className="header-actions">
        {!isLanding && (
          <Link className="nav-repo-link" to="/">
            <ArrowLeft size={14} aria-hidden="true" />
            <span>Home</span>
          </Link>
        )}
        <a
          className="nav-repo-link"
          href="https://github.com/sudeep042006/Saransh"
          target="_blank"
          rel="noreferrer"
          aria-label="Saransh GitHub Repository"
        >
          <GitBranch size={15} aria-hidden="true" />
          <span>GitHub</span>
          <ArrowUpRight size={14} aria-hidden="true" />
        </a>
        {mode !== 'login' && (
          <Link className="button button-outline" to="/login" onClick={(e) => handleAuthClick(e, '/login')}>
            Log In
          </Link>
        )}
        {mode !== 'register' && (
          <Link className="button button-primary" to="/register" onClick={(e) => handleAuthClick(e, '/register')}>
            Get Started
          </Link>
        )}
      </div>
    </header>
  )
}
