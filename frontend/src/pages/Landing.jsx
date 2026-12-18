import { ArrowRight, ArrowUpRight, BarChart3, CheckCircle2, CirclePlay, Cpu, Database, FileSpreadsheet, FileText, GitBranch, Layers, MessageSquare, ScanText, ShieldCheck, Sparkles, Tag, TriangleAlert, UserCheck } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import SiteHeader from '../components/SiteHeader'

const CURRENT_YEAR = new Date().getFullYear()

const capabilities = [
  [FileText, 'Process Documents', 'Native and scanned PDFs, images, and spreadsheets in one pipeline.'],
  [BarChart3, 'Extract Key Information', 'Capture facts, tables, numbers, dates, conditions, and entities.'],
  [TriangleAlert, 'Find Contradictions', 'Compare claims across documents to flag conflicts with context.'],
  [MessageSquare, 'Ask Questions', 'Get cited answers linked directly to exact pages and bounding boxes.'],
  [Layers, 'Generate Summaries', 'Synthesize large document collections without losing critical details.'],
]

const extractedFacts = [
  { label: 'Revenue · FY24', value: 'INR 1,250 Cr', source: 'Annual_Report.pdf · p.14', tone: 'fact' },
  { label: 'Notice Window', value: '15 Business Days', source: 'Addendum_Scan.pdf · p.2', tone: 'fact' },
  { label: 'Conflict Flagged', value: '1,250 vs 1,180 Cr', source: 'Cross-Doc Check', tone: 'conflict' },
]

const developers = [
  {
    name: 'Sudeep Kuralkar',
    role: 'Backend, Retrieval, AI Pipeline & Cloud CI/CD',
    linkedin: 'https://www.linkedin.com/in/sudeep-kuralkar-20906525b/',
    github: 'https://github.com/sudeep042006',
  },
  {
    name: 'Himanshu Sherje',
    role: 'Document Triage, OCR & Spreadsheet Extraction',
    linkedin: 'https://www.linkedin.com/in/himanshu-sherje/',
    github: 'https://github.com/sudeep042006/Saransh/graphs/contributors',
  },
]

function HeroBackgroundMesh() {
  return (
    <div className="hero-bg-mesh" aria-hidden="true">
      <svg className="mesh-svg" viewBox="0 0 1200 560" preserveAspectRatio="none">
        <path className="mesh-line" d="M70,110 C240,110 260,250 450,250" />
        <path className="mesh-line alt" d="M90,340 C260,340 290,250 450,250" />
        <path className="mesh-line" d="M120,470 C300,470 330,270 460,255" />
        <path className="mesh-line alt" d="M450,250 C630,250 670,140 870,140" />
        <path className="mesh-line" d="M450,250 C650,250 680,390 900,390" />
        <path className="mesh-line alt" d="M870,140 C990,140 1030,260 1130,260" />
        <path className="mesh-line" d="M900,390 C1010,390 1040,270 1130,260" />
      </svg>
      <div className="mesh-node node-pdf"><FileText size={13} /> PDF</div>
      <div className="mesh-node node-ocr"><ScanText size={13} /> OCR</div>
      <div className="mesh-node node-xlsx"><FileSpreadsheet size={13} /> XLSX / CSV</div>
      <div className="mesh-node node-hub"><Cpu size={13} /> Block Extractor</div>
      <div className="mesh-node node-db"><Database size={13} /> Hybrid Index</div>
      <div className="mesh-node node-out"><ShieldCheck size={13} /> Cited Facts</div>
    </div>
  )
}

function PaperExtractionStage({ stageRef }) {
  return (
    <figure ref={stageRef} className="product-preview extraction-stage" aria-label="Interactive preview of Saransh paper extraction">
      <div className="preview-bar">
        <ScanText aria-hidden="true" />
        <strong>Saransh</strong>
        <span className="stage-pill"><i className="stage-dot" aria-hidden="true" /> Live Extraction</span>
      </div>

      <div className="stage-canvas">
        <div className="paper-stack" aria-hidden="true">
          <div className="paper-sheet sheet-back-2">
            <div className="sheet-tag"><FileSpreadsheet size={12} /> Q4_Ledger.xlsx</div>
            <div className="sheet-lines"><span /><span /><span /></div>
          </div>
          <div className="paper-sheet sheet-back-1">
            <div className="sheet-tag"><ScanText size={12} /> Addendum_OCR.pdf</div>
            <div className="sheet-lines"><span /><span /><span /></div>
          </div>
          <div className="paper-sheet sheet-front">
            <div className="scan-beam" />
            <div className="sheet-head">
              <span className="sheet-tag"><FileText size={12} /> Annual_Report.pdf</span>
              <span className="sheet-page">Page 14 / 450</span>
            </div>
            <div className="sheet-body">
              <div className="sheet-line w-85" />
              <div className="sheet-highlight">
                <span>Consolidated revenue reached INR 1,250 Cr (+14% YoY)</span>
              </div>
              <div className="sheet-line w-70" />
              <div className="sheet-highlight alt">
                <span>Force majeure notice required within 15 business days</span>
              </div>
              <div className="sheet-line w-60" />
            </div>
          </div>
        </div>

        <div className="extracted-stream">
          {extractedFacts.map((fact, idx) => (
            <div className={'fact-chip ' + fact.tone} style={{ '--chip-delay': `${idx * 0.45}s` }} key={fact.label}>
              <div className="fact-chip-top">
                <span>{fact.label}</span>
                {fact.tone === 'conflict' ? <TriangleAlert size={13} aria-hidden="true" /> : <CheckCircle2 size={13} aria-hidden="true" />}
              </div>
              <strong>{fact.value}</strong>
              <small>{fact.source}</small>
            </div>
          ))}
        </div>
      </div>
    </figure>
  )
}

export default function Landing() {
  const navigate = useNavigate()
  const stageRef = useRef(null)
  const rafRef = useRef(0)
  const pendingRef = useRef(null)
  const darkSectionRef = useRef(null)
  const darkSpotRef = useRef(null)
  const darkRafRef = useRef(0)
  const darkPendingRef = useRef(null)
  const authTimerRef = useRef(0)
  const [leavingAuth, setLeavingAuth] = useState(false)

  useEffect(() => () => {
    if (authTimerRef.current) clearTimeout(authTimerRef.current)
  }, [])

  function handleAuthNavigate(to, authOrigin) {
    if (leavingAuth) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      navigate(to, { state: { authOrigin } })
      return
    }
    setLeavingAuth(true)
    authTimerRef.current = setTimeout(() => {
      navigate(to, { state: { authOrigin } })
    }, 120)
  }

  function onAuthLinkClick(event, to) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    const rect = event.currentTarget.getBoundingClientRect()
    handleAuthNavigate(to, {
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
    })
  }

  function handleDarkPointerMove(event) {
    const section = darkSectionRef.current
    if (!section) return
    const rect = section.getBoundingClientRect()
    darkPendingRef.current = {
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
    }
    if (darkRafRef.current) return
    darkRafRef.current = requestAnimationFrame(() => {
      darkRafRef.current = 0
      const orb = darkSpotRef.current
      const coords = darkPendingRef.current
      if (!orb || !coords) return
      orb.style.opacity = '1'
      orb.style.transform = `translate3d(${(coords.x - 240).toFixed(1)}px, ${(coords.y - 240).toFixed(1)}px, 0)`
    })
  }

  function handleDarkPointerLeave() {
    if (darkRafRef.current) {
      cancelAnimationFrame(darkRafRef.current)
      darkRafRef.current = 0
    }
    darkPendingRef.current = null
    if (darkSpotRef.current) {
      darkSpotRef.current.style.opacity = '0'
    }
  }

  function handleHeroPointerMove(event) {
    const stage = stageRef.current
    if (!stage) return
    const rect = event.currentTarget.getBoundingClientRect()
    const nx = ((event.clientX - rect.left) / Math.max(1, rect.width) - 0.5) * 2
    const ny = ((event.clientY - rect.top) / Math.max(1, rect.height) - 0.5) * 2
    pendingRef.current = { nx, ny }
    if (rafRef.current) return
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = 0
      const target = stageRef.current
      const coords = pendingRef.current
      if (!target || !coords) return
      target.style.setProperty('--tilt-x', `${(-coords.ny * 3.5).toFixed(2)}deg`)
      target.style.setProperty('--tilt-y', `${(coords.nx * 4.5).toFixed(2)}deg`)
      target.style.setProperty('--shift-x', `${(coords.nx * 6).toFixed(1)}px`)
      target.style.setProperty('--shift-y', `${(coords.ny * 5).toFixed(1)}px`)
    })
  }

  function handleHeroPointerLeave() {
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current)
      rafRef.current = 0
    }
    pendingRef.current = null
    const stage = stageRef.current
    if (!stage) return
    stage.style.setProperty('--tilt-x', '0deg')
    stage.style.setProperty('--tilt-y', '0deg')
    stage.style.setProperty('--shift-x', '0px')
    stage.style.setProperty('--shift-y', '0px')
  }

  return (
    <>
      <SiteHeader landing onAuthNavigate={handleAuthNavigate} />
      <main className={'landing-panel' + (leavingAuth ? ' is-leaving-auth' : '')}>
        <section className="hero" onPointerMove={handleHeroPointerMove} onPointerLeave={handleHeroPointerLeave}>
          <HeroBackgroundMesh />
          <div className="hero-copy">
            <span className="hero-eyebrow"><Sparkles size={14} aria-hidden="true" /> AI Document Intelligence</span>
            <h1>Turn complex documents into clear, verified insights.</h1>
            <p>Analyze massive PDF, scanned, and spreadsheet collections, extract verifiable facts, detect contradictions, and trace every claim to its source.</p>
            <div className="hero-actions">
              <Link className="button button-primary" to="/register" onClick={(e) => onAuthLinkClick(e, '/register')}>Get Started <ArrowRight aria-hidden="true" /></Link>
              <a className="button button-outline" href="#how-it-works"><CirclePlay aria-hidden="true" /> See How It Works</a>
            </div>
            <ul className="hero-highlights">
              <li><ShieldCheck aria-hidden="true" /> Source-backed answers</li>
              <li><TriangleAlert aria-hidden="true" /> Cross-document contradictions</li>
              <li><FileText aria-hidden="true" /> 1,000+ page scale</li>
            </ul>
          </div>
          <PaperExtractionStage stageRef={stageRef} />
        </section>

        <section className="capabilities section" id="features">
          <h2>Everything you need for document intelligence</h2>
          <p>From multi-format extraction to evidence-backed insights and contradiction review.</p>
          <div className="capability-grid">
            {capabilities.map(([Icon, title, description]) => (
              <article className="card capability-card" key={title}>
                <span className="capability-icon"><Icon aria-hidden="true" /></span>
                <h3>{title}</h3>
                <p>{description}</p>
              </article>
            ))}
          </div>
        </section>

        <section
          ref={darkSectionRef}
          className="dark-showcase section"
          id="architecture"
          onPointerMove={handleDarkPointerMove}
          onPointerLeave={handleDarkPointerLeave}
        >
          <div className="dark-cursor-glow" aria-hidden="true">
            <div ref={darkSpotRef} className="dark-cursor-orb" />
          </div>
          <div className="dark-showcase-grid">
            <div className="dark-copy">
              <span className="dark-eyebrow"><Cpu size={14} aria-hidden="true" /> Zero-Hallucination Engine</span>
              <h2>Built for 1,000+ pages without losing a single number.</h2>
              <p>Traditional RAG retrieves a few chunks and guesses. Saransh pairs deterministic multi-format parsing with a structured evidence ledger, hybrid pgvector + full-text search, and verifiable page-level citations.</p>
              <div className="hero-actions">
                <Link className="button button-primary" to="/register" onClick={(e) => onAuthLinkClick(e, '/register')}>Launch Workspace <ArrowRight aria-hidden="true" /></Link>
                <a className="button dark-outline-btn" href="https://github.com/sudeep042006/Saransh/releases" target="_blank" rel="noreferrer"><Tag size={16} aria-hidden="true" /> View Releases</a>
              </div>
            </div>
            <div className="dark-pipeline-cards" aria-label="Saransh extraction architecture">
              <div className="dark-node">
                <span className="dark-node-tag">01 · Ingestion</span>
                <strong>PyMuPDF + RapidOCR + OpenPyXL</strong>
                <p>Unified StructuredBlock contract with exact PDF bounding boxes &amp; sheet row ranges.</p>
              </div>
              <div className="dark-node">
                <span className="dark-node-tag">02 · Hybrid Retrieval</span>
                <strong>BGE-small-en-v1.5 + pgvector HNSW + GIN</strong>
                <p>Reciprocal Rank Fusion (RRF) combining semantic similarity with exact keyword matching.</p>
              </div>
              <div className="dark-node">
                <span className="dark-node-tag">03 · Verification</span>
                <strong>Evidence Ledger &amp; Contradictions</strong>
                <p>Every claim is programmatically grounded to document IDs, pages, and source excerpts.</p>
              </div>
            </div>
          </div>
        </section>

        <section className="section section-detail" id="how-it-works">
          <h2>How Saransh works</h2>
          <p>Designed for analysts, legal teams, auditors, and researchers.</p>
          <div className="detail-grid workflow-steps">
            <article className="workflow-card"><span className="step-num">01</span><h3>Add your documents</h3><p>Organize native PDFs, scanned files, XLSX workbooks, and CSVs in one workspace.</p></article>
            <article className="workflow-card"><span className="step-num">02</span><h3>Extract &amp; cross-check</h3><p>Run parallel extraction, hybrid vector + keyword indexing, and contradiction detection.</p></article>
            <article className="workflow-card"><span className="step-num">03</span><h3>Verify every claim</h3><p>Follow citations straight back to exact pages, bounding boxes, and spreadsheet rows.</p></article>
          </div>
        </section>

        <section className="section section-detail cta-band" id="use-cases">
          <h2>Built for document-heavy work</h2>
          <p>Review contracts, compare policies, examine financial reports, and organize academic research with verifiable citations.</p>
          <div className="hero-actions" style={{ justifyContent: 'center', marginTop: '22px' }}>
            <Link className="button button-primary" to="/register" onClick={(e) => onAuthLinkClick(e, '/register')}>Get Started <ArrowRight aria-hidden="true" /></Link>
            <Link className="button button-outline" to="/login" onClick={(e) => onAuthLinkClick(e, '/login')}>Log In</Link>
          </div>
        </section>
      </main>

      <footer className="site-footer-pro" id="developers">
        <div className="footer-grid">
          <div className="footer-brand-col">
            <div className="footer-brand-title"><FileText size={20} aria-hidden="true" /> <strong>Saransh</strong></div>
            <p>AI Document Intelligence system for 1,000+ page collections with verifiable citations and contradiction detection.</p>
            <div className="footer-badges">
              <span>MIT License</span>
              <span>v1.0.0</span>
            </div>
          </div>

          <div className="footer-col">
            <h3>Project</h3>
            <ul>
              <li><a href="#features">Features</a></li>
              <li><a href="#architecture">Pipeline Architecture</a></li>
              <li><a href="#how-it-works">How It Works</a></li>
              <li><Link to="/login">Log In &amp; Demo</Link></li>
            </ul>
          </div>

          <div className="footer-col">
            <h3>Resources &amp; Releases</h3>
            <ul>
              <li><a href="https://github.com/sudeep042006/Saransh" target="_blank" rel="noreferrer"><GitBranch size={14} aria-hidden="true" /> Source Repository <ArrowUpRight size={13} aria-hidden="true" /></a></li>
              <li><a href="https://github.com/sudeep042006/Saransh/releases" target="_blank" rel="noreferrer"><Tag size={14} aria-hidden="true" /> Releases <ArrowUpRight size={13} aria-hidden="true" /></a></li>
              <li><a href="https://github.com/sudeep042006/Saransh/blob/main/docs/CONTRACTS.md" target="_blank" rel="noreferrer"><GitBranch size={14} aria-hidden="true" /> Schema Contracts <ArrowUpRight size={13} aria-hidden="true" /></a></li>
              <li><a href="https://github.com/sudeep042006/Saransh/blob/main/LICENSE" target="_blank" rel="noreferrer"><ShieldCheck size={14} aria-hidden="true" /> License <ArrowUpRight size={13} aria-hidden="true" /></a></li>
            </ul>
          </div>

          <div className="footer-col">
            <h3>Developers</h3>
            <div className="dev-list">
              {developers.map((dev) => (
                <div className="dev-card" key={dev.name}>
                  <strong>{dev.name}</strong>
                  <small>{dev.role}</small>
                  <div className="dev-links">
                    <a href={dev.linkedin} target="_blank" rel="noreferrer" aria-label={dev.name + ' LinkedIn'}><UserCheck size={14} aria-hidden="true" /> LinkedIn <ArrowUpRight size={12} aria-hidden="true" /></a>
                    <a href={dev.github} target="_blank" rel="noreferrer" aria-label={dev.name + ' GitHub'}><GitBranch size={14} aria-hidden="true" /> GitHub <ArrowUpRight size={12} aria-hidden="true" /></a>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="footer-bottom">
          <span>© {CURRENT_YEAR} Saransh · Built by Sudeep Kuralkar &amp; Himanshu Sherje</span>
          <span>Licensed under MIT · Powered by FastAPI, React, Supabase &amp; Azure</span>
        </div>
      </footer>
    </>
  )
}
