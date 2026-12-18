import { ArrowRight, Eye, EyeOff, Loader2 } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../context/useAuth'
import SiteHeader from './SiteHeader'

export default function AuthForm({ registration = false }) {
  const { authenticate } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const cardRef = useRef(null)
  const baseTitle = registration ? 'Create' : 'Log in'
  const suffixTitle = registration ? ' your account' : ' to Saransh'
  const [typedCount, setTypedCount] = useState(() => (
    typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
      ? suffixTitle.length
      : 0
  ))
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

  useLayoutEffect(() => {
    const card = cardRef.current
    if (!card || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return undefined
    const origin = location.state?.authOrigin
    let anim = null

    if (origin && typeof origin.left === 'number' && typeof origin.top === 'number') {
      const last = card.getBoundingClientRect()
      const dx = (origin.left + origin.width / 2) - (last.left + last.width / 2)
      const dy = (origin.top + origin.height / 2) - (last.top + last.height / 2)
      const sx = Math.max(0.24, Math.min(0.85, origin.width / Math.max(1, last.width)))
      const sy = Math.max(0.12, Math.min(0.85, origin.height / Math.max(1, last.height)))

      anim = card.animate(
        [
          {
            transform: `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0) scale(${sx.toFixed(3)}, ${sy.toFixed(3)})`,
            opacity: 0.45,
          },
          {
            offset: 0.45,
            transform: 'translate3d(0px, 0px, 0) scale(0.62, 0.28)',
            opacity: 0.96,
          },
          {
            transform: 'translate3d(0px, 0px, 0) scale(1, 1)',
            opacity: 1,
          },
        ],
        {
          duration: 380,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          fill: 'both',
        },
      )
    } else {
      card.classList.add('auth-card-enter')
    }

    return () => {
      anim?.cancel()
    }
  }, [location.state, registration])

  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return undefined
    let intervalId = 0
    const startTimer = setTimeout(() => {
      intervalId = setInterval(() => {
        setTypedCount((count) => {
          if (count >= suffixTitle.length) {
            clearInterval(intervalId)
            return count
          }
          return count + 1
        })
      }, 22)
    }, 220)
    return () => {
      clearTimeout(startTimer)
      if (intervalId) clearInterval(intervalId)
    }
  }, [suffixTitle.length])

  function handleSwitchClick(event, to) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    const rect = event.currentTarget.getBoundingClientRect()
    navigate(to, {
      state: {
        authOrigin: {
          left: rect.left,
          top: rect.top,
          width: rect.width,
          height: rect.height,
        },
      },
    })
  }

  return (
    <>
      <SiteHeader mode={registration ? 'register' : 'login'} />
      <main className="auth-main">
        <section ref={cardRef} className="auth-card" aria-labelledby="auth-title">
          <h1 id="auth-title">
            {confirmation ? 'Check your email' : (
              <>
                {baseTitle}
                <span>{suffixTitle.slice(0, typedCount)}</span>
                {typedCount < suffixTitle.length && <span className="auth-caret" aria-hidden="true" />}
              </>
            )}
          </h1>
          <div className="auth-card-inner">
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
              <p className="auth-switch">{registration ? 'Already have an account?' : 'New to Saransh?'} <Link to={registration ? '/login' : '/register'} onClick={(e) => handleSwitchClick(e, registration ? '/login' : '/register')}>{registration ? 'Log In' : 'Create an account'}</Link></p>
            </>
          )}
          </div>
        </section>
      </main>
    </>
  )
}
