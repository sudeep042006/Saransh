import { FileText } from 'lucide-react'
import { Link } from 'react-router-dom'

export function Brand({ to = '/' }) {
  return <Link className="brand" to={to}><FileText aria-hidden="true" /><span>Saransh</span></Link>
}

export default function SiteHeader({ landing = false }) {
  return (
    <header className={landing ? "site-header landing-header" : "site-header"}>
      <Brand />
      <span className="brand-description">AI Document Intelligence</span>
      {landing && (
        <nav className="site-nav" aria-label="Landing page">
          <a href="#features">Features</a>
          <a href="#how-it-works">How It Works</a>
          <a href="#use-cases">Use Cases</a>
        </nav>
      )}
      <div className="header-actions">
        <Link className="button button-outline" to="/login">Log In</Link>
        <Link className="button button-primary" to="/register">Get Started</Link>
      </div>
    </header>
  )
}
