import { ArrowRight, BookOpen, ChartNoAxesColumn, Clock, Folder, GraduationCap, Landmark, Plus, Scale, Sparkles } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useOutletContext } from 'react-router-dom'
import DocumentUploader from '../components/DocumentUploader'
import { workspaceContexts } from '../services/workspaces'

const templateDetails = {
  'Legal & Contracts': { icon: Scale, hint: 'Clause comparison, obligations & contradiction checks' },
  'Government & Policies': { icon: Landmark, hint: 'Policy clauses, compliance rules & official citations' },
  'Financial Reports': { icon: ChartNoAxesColumn, hint: 'Balance sheets, metrics, YoY variance & tables' },
  'Academic Research': { icon: BookOpen, hint: 'Multi-paper synthesis, claims & methodology' },
  'Study Materials': { icon: GraduationCap, hint: 'Structured notes, key concepts & cited Q&A' },
}

function formatShortDate(timestamp) {
  if (!timestamp || Number.isNaN(timestamp)) return 'Recently'
  return new Date(timestamp).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export default function Dashboard() {
  const navigate = useNavigate()
  const shell = useOutletContext()
  const [dropping, setDropping] = useState(false)
  const navTimerRef = useRef(0)

  useEffect(() => () => {
    if (navTimerRef.current) clearTimeout(navTimerRef.current)
  }, [])

  const workspaces = shell?.workspaces
  const demo = shell?.demo
  const allWorkspaces = useMemo(
    () => [...(workspaces ?? []), ...(demo ? [demo] : [])],
    [workspaces, demo],
  )
  const recentWorkspaces = useMemo(
    () => [...allWorkspaces].sort((a, b) => (b.openedAt || 0) - (a.openedAt || 0)).slice(0, 3),
    [allWorkspaces],
  )
  const distinctContexts = useMemo(
    () => new Set(allWorkspaces.map((w) => w.context).filter(Boolean)).size,
    [allWorkspaces],
  )

  function handleFiles(files, origin) {
    if (dropping) return
    setDropping(true)
    navTimerRef.current = setTimeout(() => {
      navigate('/dashboard/new', { state: { files, dropOrigin: origin } })
    }, 150)
  }

  return (
    <section className={'workspace-home ws-enter' + (dropping ? ' is-dropping' : '')}>
      <div className="ws-home-hero">
        <h1>Complex documents. Clear understanding.</h1>
        <p>Analyze large document collections, uncover critical facts, and verify every insight against its source.</p>

        <div className="ws-home-stats" aria-label="Workspace overview">
          <div className="ws-stat-pill">
            <Folder size={15} aria-hidden="true" />
            <span><strong>{shell?.workspaces ? allWorkspaces.length : '—'}</strong> Workspaces</span>
          </div>
          <div className="ws-stat-pill">
            <Sparkles size={15} aria-hidden="true" />
            <span><strong>{shell?.workspaces ? distinctContexts : '—'}</strong> Active Domains</span>
          </div>
          <div className="ws-stat-pill">
            <Clock size={15} aria-hidden="true" />
            <span><strong>PDF · XLSX · CSV</strong> Supported</span>
          </div>
        </div>
      </div>

      <DocumentUploader onFiles={handleFiles} />

      <div className="ws-home-section">
        <div className="ws-home-section-head">
          <h2>Continue where you left off</h2>
          <Link className="ws-crumb" to="/dashboard/workspaces">View all <ArrowRight size={14} aria-hidden="true" /></Link>
        </div>
        {recentWorkspaces.length > 0 ? (
          <div className="ws-recent-cards">
            {recentWorkspaces.map((item) => (
              <Link key={item.id} to={'/dashboard/workspaces/' + item.id} className="ws-card ws-recent-card">
                <div className="ws-recent-card-top">
                  <span className="ws-recent-badge">{item.context}</span>
                  <span className="ws-recent-date">{formatShortDate(item.updatedAt)}</span>
                </div>
                <strong>{item.name}</strong>
                <span className="ws-recent-go">Open workspace <ArrowRight size={13} aria-hidden="true" /></span>
              </Link>
            ))}
          </div>
        ) : (
          <div className="ws-card ws-recent-empty">
            <span>{shell?.workspaces ? 'No workspaces yet. Drop files above or start from a template below.' : 'Loading recent workspaces…'}</span>
            <Link className="button button-outline" to="/dashboard/new"><Plus size={16} aria-hidden="true" /> New Workspace</Link>
          </div>
        )}
      </div>

      <div className="ws-home-section">
        <div className="ws-home-section-head">
          <h2>Quick start templates</h2>
        </div>
        <div className="ws-template-grid">
          {workspaceContexts.slice(1).map((ctx) => {
            const meta = templateDetails[ctx] ?? { icon: Folder, hint: 'Structured extraction and cited Q&A' }
            const Icon = meta.icon
            return (
              <Link key={ctx} to={'/dashboard/new?' + new URLSearchParams({ context: ctx })} className="ws-card ws-template-card">
                <span className="ws-template-icon"><Icon size={18} aria-hidden="true" /></span>
                <div>
                  <strong>{ctx}</strong>
                  <small>{meta.hint}</small>
                </div>
              </Link>
            )
          })}
        </div>
      </div>
    </section>
  )
}
