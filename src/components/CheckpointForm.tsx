import { useState } from 'react'
import { ArrowRight, X } from 'lucide-react'
import { api } from '../api'
import { errorText } from '../lib/memory'
import type { Organization } from '../Organization'

export type ResourceKind = 'url' | 'file' | 'folder' | 'document' | 'ai_conversation' | 'workspace'
export type WorkSession = {
  id: string; title: string; project_id: string | null; project_name: string | null; objective: string; purpose: string
  started_at: string; ended_at: string | null; checkpoint_reason: string; summary: string; completed: string[]
  open_questions: string[]; unresolved_problems: string[]; next_steps: string[]
  resources: { id: string; kind: ResourceKind; value: string; title: string }[]
  memory_links: { memory_id: string; role: string; title: string }[]
}
export const REASONS: Record<string, string> = { meeting: 'Before a meeting', task_switch: 'Switching tasks', end_of_day: 'End of the day', break: 'Taking a break', project_switch: 'Switching projects', other: 'Other' }
const PREFIXES: Record<string, ResourceKind> = { 'file:': 'file', 'folder:': 'folder', 'doc:': 'document', 'document:': 'document', 'ai:': 'ai_conversation', 'workspace:': 'workspace' }

/** One resource per line: web links as-is, or "file: …", "folder: …", "doc: …", "workspace: …", "ai: https://…". */
export function parseResources(text: string) {
  return text.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
    const prefix = Object.keys(PREFIXES).find(key => line.toLowerCase().startsWith(key))
    if (prefix) return { kind: PREFIXES[prefix], value: line.slice(prefix.length).trim(), title: '' }
    return { kind: (/^https?:\/\//i.test(line) ? 'url' : 'file') as ResourceKind, value: line, title: '' }
  }).filter(resource => resource.value)
}

const lines = (value: string) => value.split('\n').map(line => line.trim()).filter(Boolean)
const unparse = (session: WorkSession) => session.resources.map(item => item.kind === 'url' ? item.value
  : `${Object.entries(PREFIXES).find(([, kind]) => kind === item.kind)?.[0] ?? 'file:'} ${item.value}`).join('\n')

export function CheckpointForm({ organization, initialProject, editing, onClose, onSaved }: {
  organization: Organization; initialProject?: string; editing?: WorkSession | null; onClose: () => void; onSaved: (session: WorkSession) => void
}) {
  const [objective, setObjective] = useState(editing?.objective ?? '')
  const [purpose, setPurpose] = useState(editing?.purpose ?? '')
  const [project, setProject] = useState(editing?.project_id ?? initialProject ?? '')
  const [reason, setReason] = useState(editing?.checkpoint_reason ?? 'task_switch')
  const [completed, setCompleted] = useState(editing?.completed.join('\n') ?? '')
  const [questions, setQuestions] = useState(editing?.open_questions.join('\n') ?? '')
  const [problems, setProblems] = useState(editing?.unresolved_problems.join('\n') ?? '')
  const [next, setNext] = useState(editing?.next_steps.join('\n') ?? '')
  const [resources, setResources] = useState(editing ? unparse(editing) : '')
  const [summary, setSummary] = useState(editing?.summary ?? '')
  const [end, setEnd] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save() {
    setBusy(true); setError('')
    const body = { objective, purpose, checkpoint_reason: reason, summary, completed: lines(completed), open_questions: lines(questions),
      unresolved_problems: lines(problems), next_steps: lines(next), resources: parseResources(resources) }
    try {
      const saved = editing ? await api<WorkSession>(`/sessions/${editing.id}`, { method: 'PATCH', body: JSON.stringify(body) })
        : await api<WorkSession>('/sessions', { method: 'POST', body: JSON.stringify({ ...body, project_id: project || null, end_session: end }) })
      onSaved(saved)
    } catch (cause) { setError(errorText(cause, 'Could not save the checkpoint.')) }
    finally { setBusy(false) }
  }
  return <div className="overlay modal-overlay" onMouseDown={event => { if (event.target === event.currentTarget) onClose() }}>
    <section className="editor-modal checkpoint-modal" role="dialog" aria-modal="true" aria-label={editing ? 'Edit checkpoint' : 'Save a checkpoint'}>
      <div className="modal-header"><div><div className="modal-kicker">WORK SESSION</div><h2>{editing ? 'Edit checkpoint' : 'Save a checkpoint'}</h2></div><button className="icon-button" aria-label="Close" onClick={onClose}><X size={20} /></button></div>
      <p className="pairing-help">Write down where you are so you can pick it up later. Only what you type here is saved; nothing is collected from your apps or files.</p>
      <form className="explore-form" onSubmit={event => { event.preventDefault(); void save() }}>
        <label>What were you working on?<input required autoFocus maxLength={2000} value={objective} onChange={event => setObjective(event.target.value)} placeholder="Fix duplicate invoice retries" /></label>
        <div className="explore-two">
          {!editing && <label>Project<select value={project} onChange={event => setProject(event.target.value)}><option value="">No project</option>{organization.projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
          <label>Why are you stopping?<select value={reason} onChange={event => setReason(event.target.value)}>{Object.entries(REASONS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
        </div>
        <label>Why were you working on it? (optional)<input maxLength={4000} value={purpose} onChange={event => setPurpose(event.target.value)} /></label>
        <div className="explore-two">
          <label>Done so far <small>one per line</small><textarea value={completed} onChange={event => setCompleted(event.target.value)} /></label>
          <label>Next steps <small>one per line</small><textarea value={next} onChange={event => setNext(event.target.value)} /></label>
          <label>Open questions <small>one per line</small><textarea value={questions} onChange={event => setQuestions(event.target.value)} /></label>
          <label>Unresolved problems <small>one per line</small><textarea value={problems} onChange={event => setProblems(event.target.value)} /></label>
        </div>
        <label>Resources <small>one per line: links, or “file: …”, “folder: …”, “doc: …”, “workspace: …”, “ai: https://…”</small><textarea value={resources} onChange={event => setResources(event.target.value)} placeholder={'https://github.com/org/repo/pull/7\nfolder: C:\\work\\billing'} /></label>
        <label>Notes (optional)<textarea maxLength={20000} value={summary} onChange={event => setSummary(event.target.value)} /></label>
        {!editing && <label className="ai-checkbox"><input type="checkbox" checked={end} onChange={event => setEnd(event.target.checked)} /> I’m stopping now (mark the session as ended)</label>}
        {error && <div className="form-error" role="alert">{error}</div>}
        <div className="modal-footer"><button type="button" className="secondary-button" onClick={onClose}>Cancel</button><button className="primary-button" type="submit" disabled={busy || !objective.trim()}>{busy ? 'Saving…' : 'Save checkpoint'} <ArrowRight size={16} /></button></div>
      </form>
    </section>
  </div>
}
