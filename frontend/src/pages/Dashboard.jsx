import { useNavigate } from 'react-router-dom'
import DocumentUploader from '../components/DocumentUploader'

export default function Dashboard() {
  const navigate = useNavigate()
  return (
    <section className="workspace-home">
      <h1>Complex documents. Clear understanding.</h1>
      <p>Analyze large document collections, uncover critical facts, and verify every insight against its source.</p>
      <DocumentUploader onFiles={(files) => navigate('/dashboard/new', { state: { files } })} />
    </section>
  )
}
