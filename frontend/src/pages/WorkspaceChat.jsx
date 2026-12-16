import { useState } from 'react'
import { ArrowUp, MessageSquare, Sparkles } from 'lucide-react'
import { useOutletContext } from 'react-router-dom'
import { CitationLink, DataTable, Notice } from '../components/WorkspaceUI'

import { workspaceService } from '../services/workspaces'

export default function WorkspaceChat() {
  const { workspace, results, save } = useOutletContext()
  const [question, setQuestion] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const ready = Boolean(results)
  const suggestions = workspaceService.suggestions(workspace)

  async function submit(event) {
    event.preventDefault()
    const text = question.trim()
    if (!ready || !text || sending) return
    setSending(true)
    setError('')
    try {
      const answer = await workspaceService.ask(workspace, text)
      await save(workspace.id, (current) => ({ ...current, messages: [...(current.messages ?? []), { id: crypto.randomUUID(), question: text, answer }] }))
      setQuestion('')
    } catch (failure) { setError(failure.message) }
    finally { setSending(false) }
  }

  return <div className="ws-split">
    <section className="ws-card ws-chat ws-stack">
      <h2 className="ws-icon-title"><MessageSquare /> Ask your documents</h2>
      {!ready ? <Notice>Q&amp;A will be available when the analysis service is connected and results are ready.</Notice>
        : <div className="ws-chat-history" role="log" aria-label="Conversation">
          {!workspace.messages?.length && <Notice>Choose a suggested question to see a sample answer with source citations.</Notice>}
          {workspace.messages?.map((message) => <div className="ws-chat-turn" key={message.id}>
            <p className="ws-question">{message.question}</p>
            <div className="ws-answer"><h3 className="ws-icon-title"><Sparkles /> Demo answer</h3>
              {message.answer ? <><p>{message.answer.text}</p>{message.answer.table && <DataTable columns={message.answer.table.columns} rows={message.answer.table.rows} />}
                <div className="ws-citations">{message.answer.sources.map((source) => <CitationLink workspaceId={workspace.id} key={source.id} source={source} />)}</div></>
                : <p>This demo has no sample answer for that question. Try a suggested question.</p>}
            </div>
          </div>)}
        </div>}
      {error && <Notice tone="error">{error}</Notice>}
      <form className="ws-chat-input" onSubmit={submit}>
        <input value={question} onChange={(event) => setQuestion(event.target.value)} aria-label="Question about your documents" placeholder="Ask a question about your documents…" maxLength={600} disabled={!ready || sending} />
        <button className="icon-action" disabled={!ready || sending || !question.trim()} aria-label="Send question"><ArrowUp /></button>
      </form>
    </section>
    <aside className="ws-card ws-stack"><h2>Suggested questions</h2>
      {ready ? suggestions.map((item) => <button className="ws-file-link" key={item} disabled={sending} onClick={() => setQuestion(item)}><MessageSquare size={17} /><span>{item}</span></button>)
        : <p>Suggested questions become available when documents have analysis results.</p>}
    </aside>
  </div>
}
