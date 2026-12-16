import { ArrowRight, BarChart3, CirclePlay, CloudUpload, FileText, FolderOpen, Layers, MessageSquare, ShieldCheck, TriangleAlert } from 'lucide-react'
import { Link } from 'react-router-dom'
import SiteHeader from '../components/SiteHeader'

const capabilities = [
  [FileText, 'Process Documents', 'Native and scanned PDFs, images, and spreadsheets.'],
  [BarChart3, 'Extract Key Information', 'Find facts, tables, numbers, dates, and entities.'],
  [TriangleAlert, 'Find Contradictions', 'Compare statements across documents to spot potential conflicts.'],
  [MessageSquare, 'Ask Questions', 'Explore answers with references to the original documents.'],
  [Layers, 'Generate Summaries', 'Review structured summaries of large document collections.'],
]

function ProductPreview() {
  return (
    <figure className="product-preview" aria-label="Preview of the planned Saransh document workspace">
      <div className="preview-bar"><FileText aria-hidden="true" /> <strong>Saransh</strong><span>Workspace preview</span></div>
      <div className="preview-body">
        <div className="preview-sidebar">
          <span><FolderOpen size={15} aria-hidden="true" /> Recent Workspaces</span>
          <strong>Quick Start</strong>
          <span>Legal &amp; Contracts</span><span>Government &amp; Policies</span><span>Financial Reports</span><span>Academic Research</span><span>Study Materials</span>
        </div>
        <div className="preview-content">
          <p className="preview-title">Complex documents. Clear understanding.</p>
          <p>Analyze your documents and trace insights to their sources.</p>
          <div className="preview-upload">
            <CloudUpload aria-hidden="true" />
            <strong>Drag and drop your documents here</strong>
            <div className="format-list">{['PDF', 'PNG / JPG', 'XLSX', 'CSV'].map((format) => <span key={format}>{format}</span>)}</div>
          </div>
        </div>
      </div>
    </figure>
  )
}

export default function Landing() {
  return (
    <>
      <SiteHeader landing />
      <main className="landing-panel">
        <section className="hero">
          <div className="hero-copy">
            <h1>Turn complex documents into clear, verified insights.</h1>
            <p>Analyze large document collections, extract key facts, detect potential contradictions, and trace answers back to the original evidence.</p>
            <div className="hero-actions">
              <Link className="button button-primary" to="/register">Get Started <ArrowRight aria-hidden="true" /></Link>
              <a className="button button-outline" href="#how-it-works"><CirclePlay aria-hidden="true" /> See How It Works</a>
            </div>
            <ul className="hero-highlights">
              <li><ShieldCheck aria-hidden="true" /> Source-backed answers</li>
              <li><Layers aria-hidden="true" /> Potential contradictions</li>
              <li><FileText aria-hidden="true" /> Large document collections</li>
            </ul>
          </div>
          <ProductPreview />
        </section>
        <section className="capabilities section" id="features">
          <h2>Everything you need for document intelligence</h2>
          <p>From document processing to evidence-backed insights.</p>
          <div className="capability-grid">
            {capabilities.map(([Icon, title, description]) => (
              <article className="card" key={title}><Icon aria-hidden="true" /><h3>{title}</h3><p>{description}</p></article>
            ))}
          </div>
        </section>
        <section className="section section-detail" id="how-it-works">
          <h2>How Saransh works</h2>
          <ol className="detail-grid">
            <li><h3>Add your documents</h3><p>Organize PDF, PNG, JPG, JPEG, XLSX, and CSV files around a single project.</p></li>
            <li><h3>Explore the results</h3><p>Review key facts, tables, summaries, and potential contradictions.</p></li>
            <li><h3>Check the source</h3><p>Follow citations back to the original evidence when reviewing an insight.</p></li>
          </ol>
        </section>
        <section className="section section-detail" id="use-cases">
          <h2>Built for document-heavy work</h2>
          <p>Review contracts, compare policies, examine financial reports, and organize academic research or study material.</p>
          <Link className="button button-primary" to="/register">Get Started <ArrowRight aria-hidden="true" /></Link>
        </section>
      </main>
      <footer className="site-footer">Saransh · AI Document Intelligence</footer>
    </>
  )
}
