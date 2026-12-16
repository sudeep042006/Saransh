import { ArrowRight, Eye, EyeOff } from 'lucide-react'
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

  async function handleSubmit(event) {
    event.preventDefault()
    if (submitting) return
    const fields = new FormData(event.currentTarget)
    const email = fields.get('email').trim()
    const password = fields.get('password')
    setError('')
    setSubmitting(true)

    try {
      const signedIn = await authenticate({ email, password }, registration)
      if (signedIn) navigate('/dashboard', { replace: true })
      else setConfirmation(true)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSubmitting(false)
    }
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
                <input id="email" name="email" type="email" autoComplete="email" placeholder="you@example.com" pattern="[^@\s]+@[^@\s]+\.[^@\s]+" required />
                <label htmlFor="password">Password</label>
                <div className="password-field">
                  <input id="password" name="password" type={visible ? 'text' : 'password'} autoComplete={registration ? 'new-password' : 'current-password'} minLength={6} aria-describedby={registration ? 'password-hint' : undefined} required />
                  <button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? 'Hide password' : 'Show password'}>{visible ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}</button>
                </div>
                {registration && <small id="password-hint">Use at least 6 characters.</small>}
                {error && <p className="feedback-error" role="alert">{error}</p>}
                <button className="button button-primary auth-submit" disabled={submitting} type="submit">
                  {submitting ? (registration ? 'Creating account…' : 'Logging in…') : (registration ? 'Create Account' : 'Log In')}
                  <ArrowRight aria-hidden="true" />
                </button>
              </form>
              <p className="auth-switch">{registration ? 'Already have an account?' : 'New to Saransh?'} <Link to={registration ? '/login' : '/register'}>{registration ? 'Log In' : 'Create an account'}</Link></p>
            </>
          )}
        </section>
      </main>
    </>
  )
}
