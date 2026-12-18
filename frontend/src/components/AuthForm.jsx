import { ArrowRight, Eye, EyeOff, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/useAuth'
import SiteHeader from './SiteHeader'

export default function AuthForm({ registration = false }) {
  const { authenticate } = useAuth()
  const navigate = useNavigate()
  const [visible, setVisible] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [confirmation, setConfirmation] = useState(false)
  const [emailInput, setEmailInput] = useState('')
  const [passwordInput, setPasswordInput] = useState('')

  async function signIn(email, password) {
    if (submitting) return
    setError('')
    setSubmitting(true)

    try {
      const signedIn = await authenticate({ email: email.trim(), password }, registration)
      if (signedIn) navigate('/dashboard', { replace: true })
      else setConfirmation(true)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSubmitting(false)
    }
  }

  async function handleSubmit(event) {
    event.preventDefault()
    await signIn(emailInput, passwordInput)
  }

  async function handleDemoLogin() {
    setEmailInput('demo@gmail.com')
    setPasswordInput('demo@123')
    await signIn('demo@gmail.com', 'demo@123')
  }

  return (
    <>
      <SiteHeader />
      <main className="auth-main">
        <section className="auth-card" aria-labelledby="auth-title">
          <h1 id="auth-title">{confirmation ? 'Check your email' : registration ? 'Create your account' : 'Log in to Saransh'}</h1>
          {confirmation ? (
            <>
              <p role="status">Follow the confirmation link in your email, then return to Saransh to log in.</p>
              <Link className="button button-primary auth-submit" to="/login">Continue to Log In <ArrowRight aria-hidden="true" /></Link>
            </>
          ) : (
            <>
              <p>{registration ? 'Use your email address to get started with Saransh.' : 'Enter your email and password to open your dashboard.'}</p>
              <form onSubmit={handleSubmit} aria-busy={submitting}>
                <label htmlFor="email">Email address</label>
                <input id="email" name="email" type="email" autoComplete="email" placeholder="you@example.com" pattern="[^@\s]+@[^@\s]+\.[^@\s]+" value={emailInput} onChange={(e) => setEmailInput(e.target.value)} required />
                <label htmlFor="password">Password</label>
                <div className="password-field">
                  <input id="password" name="password" type={visible ? 'text' : 'password'} autoComplete={registration ? 'new-password' : 'current-password'} minLength={6} aria-describedby={registration ? 'password-hint' : undefined} value={passwordInput} onChange={(e) => setPasswordInput(e.target.value)} required />
                  <button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? 'Hide password' : 'Show password'}>{visible ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}</button>
                </div>
                {registration && <small id="password-hint">Use at least 6 characters.</small>}
                {error && <p className="feedback-error" role="alert">{error}</p>}
                <button className="button button-primary auth-submit" disabled={submitting} type="submit">
                  {submitting ? <><Loader2 size={16} className="ws-spinner" aria-hidden="true" /> {registration ? 'Creating account…' : 'Logging in…'}</> : <>{registration ? 'Create Account' : 'Log In'} <ArrowRight aria-hidden="true" /></>}
                </button>
              </form>
              {!registration && (
                <div className="ws-notice" style={{ marginTop: '14px', display: 'grid', gap: '8px' }}>
                  <strong>Judges Demo Mode</strong>
                  <div style={{ fontSize: '13px' }}>Email: <code>demo@gmail.com</code> · Password: <code>demo@123</code></div>
                  <button type="button" className="button button-outline" disabled={submitting} onClick={handleDemoLogin}>
                    {submitting ? <><Loader2 size={15} className="ws-spinner" aria-hidden="true" /> Logging in…</> : 'Log In with Judges Demo'}
                  </button>
                </div>
              )}
              <p className="auth-switch">{registration ? 'Already have an account?' : 'New to Saransh?'} <Link to={registration ? '/login' : '/register'}>{registration ? 'Log In' : 'Create an account'}</Link></p>
            </>
          )}
        </section>
      </main>
    </>
  )
}
