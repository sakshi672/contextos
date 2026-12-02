import { useCallback, useEffect, useState } from 'react'
import { Copy, ExternalLink, History, Pencil, Play, Square, Trash2 } from 'lucide-react'
import { api } from '../api'
import { CheckpointForm, REASONS, type WorkSession } from '../components/CheckpointForm'
import { errorText, formatDateTime } from '../lib/memory'
import type { Organization } from '../Organization'
import { navigate } from '../router'

type Summary = { id: string; project_id: string | null; project_name: string | null; objective: string; started_at: string; ended_at: string | null; checkpoint_reason: string; next_step_count: number; open_question_count: number }
type Source = { type: 'session' | 'memory'; id: string; title: string }
type Line = { text: string; source: Source; why?: string; kind?: string }
type ResumeData = {
  session: WorkSession; working_on: { text: string; project: string | null; started_at: string; ended_at: string | null; checkpoint_reason: string }
  why: Line[]; summary: Line[]; completed: Line[]; problems: Line[]; decisions: Line[]; unresolved: Line[]; next_steps: Line[]; new_since: Line[]
  resources: { kind: string; value: string; title: string; openable: boolean; role?: string; source: Source }[]
  earlier_sessions: { id: string; objective: string; started_at: string }[]; note: string
}
const KIND_TEXT: Record<string, string> = { url: 'Link', ai_conversation: 'AI conversation', file: 'File', folder: 'Folder', document: 'Document', workspace: 'Workspace', memory: 'Memory' }

function Cite({ source, onOpen }: { source: Source; onOpen: (id: string) => void }) {
  return <button className="link-button cite" onClick={() => source.type === 'session' ? navigate('sessions', source.id) : onOpen(source.id)}>{source.type === 'session' ? 'checkpoint' : source.title}</button>
}

function LineList({ title, items, onOpen, empty }: { title: string; items: Line[]; onOpen: (id: string) => void; empty?: string }) {
  if (!items.length && !empty) return null
  return <section className="resume-block"><h3>{title}</h3>{items.length ? <ul>{items.map((item, index) => <li key={index}><span>{item.text}</span>{item.why && <small> · {item.why}</small>} <Cite source={item.source} onOpen={onOpen} /></li>)}</ul> : <p className="field-help">{empty}</p>}</section>
}

export function ResumeView({ projectId, organization, onOpen, notify, onCheckpoint }: { projectId: string | null; organization: Organization; onOpen: (id: string) => void; notify: (text: string) => void; onCheckpoint: (project?: string) => void }) {
  const [data, setData] = useState<ResumeData | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    setData(null); setError('')
    api<ResumeData>(`/sessions/resume${projectId ? `?project_id=${projectId}` : ''}`).then(value => { if (live) setData(value) }).catch(cause => { if (live) setError(errorText(cause, 'Nothing to resume yet.')) })
    return () => { live = false }
  }, [projectId])
  return <div className="explore-stack resume-view">
    <div className="explore-toolbar"><select aria-label="Project to resume" value={projectId ?? ''} onChange={event => navigate('resume', event.target.value || null)}><option value="">Latest session (any project)</option>{organization.projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select><button className="secondary-button" onClick={() => onCheckpoint(projectId ?? undefined)}>Save a checkpoint</button></div>
    {error && <p className="explore-empty">{error}</p>}
    {data && <section className="explore-create resume-card" aria-label="Where you left off">
      <div className="section-kicker">RESUME {data.working_on.project ? `· ${data.working_on.project.toUpperCase()}` : ''}</div>
      <h3>{data.working_on.text}</h3>
      <p className="field-help">Started {formatDateTime(data.working_on.started_at)}{data.working_on.ended_at ? `, stopped ${formatDateTime(data.working_on.ended_at)}` : ' (still open)'} · {REASONS[data.working_on.checkpoint_reason] ?? data.working_on.checkpoint_reason}. {data.note}</p>
      <div className="resume-grid">
        <LineList title="Why you were doing it" items={data.why} onOpen={onOpen} />
        <LineList title="What you finished" items={data.completed} onOpen={onOpen} empty="Nothing recorded as done." />
        <LineList title="The problem you were solving" items={data.problems} onOpen={onOpen} />
        <LineList title="Decisions" items={data.decisions} onOpen={onOpen} empty="No new confirmed decisions since the previous session." />
        <LineList title="Still unresolved" items={data.unresolved} onOpen={onOpen} empty="No open questions recorded." />
        <LineList title="Next steps" items={data.next_steps} onOpen={onOpen} empty="No next steps recorded." />
        <LineList title="Notes" items={data.summary} onOpen={onOpen} />
        <LineList title="Added to the project since you stopped" items={data.new_since} onOpen={onOpen} />
      </div>
      {data.resources.length > 0 && <section className="resume-block"><h3>Resources</h3><p className="field-help">Links open in a new tab only when you click them. Files, folders, and workspaces are shown as you saved them.</p><ul className="resource-list">{data.resources.map((item, index) => <li key={index}><span className="status-pill">{KIND_TEXT[item.kind] ?? item.kind}</span>
        {item.openable ? <a href={item.value} target="_blank" rel="noopener noreferrer">{item.title} <ExternalLink size={13} /></a> : item.kind === 'memory' ? <button className="link-button" onClick={() => onOpen(item.value)}>{item.title}</button> : <code>{item.value}</code>}
        {!item.openable && item.kind !== 'memory' && <button className="icon-button" aria-label={`Copy ${item.value}`} onClick={() => { void navigator.clipboard.writeText(item.value); notify('Copied') }}><Copy size={14} /></button>}</li>)}</ul></section>}
      <div className="typed-actions"><button className="primary-button" onClick={() => navigate('packets', data.session.project_id ? `project:${data.session.project_id}` : null)}>Compile context to continue</button><button className="secondary-button" onClick={() => navigate('sessions', data.session.id)}>Open checkpoint</button></div>
      {data.earlier_sessions.length > 0 && <section className="resume-block"><h3>Earlier sessions</h3><ul>{data.earlier_sessions.map(item => <li key={item.id}><button className="link-button" onClick={() => navigate('sessions', item.id)}>{item.objective}</button> <small>{formatDateTime(item.started_at)}</small></li>)}</ul></section>}
    </section>}
  </div>
}

export function SessionsView({ param, organization, notify, onCheckpoint }: { param: string | null; organization: Organization; notify: (text: string) => void; onCheckpoint: (project?: string) => void }) {
  const [project, setProject] = useState('')
  const [status, setStatus] = useState('all')
  const [items, setItems] = useState<Summary[]>([])
  const [selected, setSelected] = useState<WorkSession | null>(null)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    const params = new URLSearchParams({ status })
    if (project) params.set('project_id', project)
    api<{ items: Summary[] }>(`/sessions?${params}`).then(value => setItems(value.items)).catch(cause => setError(errorText(cause, 'Could not load sessions.')))
  }, [project, status])
  useEffect(load, [load])
  useEffect(() => {
    if (!param) { setSelected(null); return }
    api<WorkSession>(`/sessions/${param}`).then(setSelected).catch(cause => setError(errorText(cause, 'Session not found.')))
  }, [param])
  async function act(path: string, method: string, message: string) {
    try { const value = await api<WorkSession | { deleted: boolean }>(path, { method }); notify(message); if ('objective' in value) setSelected(value); else { setSelected(null); navigate('sessions') } load() }
    catch (cause) { setError(errorText(cause, 'That action failed.')) }
  }
  return <div className="explore-stack sessions-view">
    <div className="explore-toolbar">
      <select aria-label="Session project" value={project} onChange={event => setProject(event.target.value)}><option value="">All projects</option>{organization.projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
      <select aria-label="Session status" value={status} onChange={event => setStatus(event.target.value)}><option value="all">Open and ended</option><option value="open">Still open</option><option value="ended">Ended</option></select>
      <button className="primary-button" onClick={() => onCheckpoint(project || undefined)}>Save a checkpoint</button>
      <button className="secondary-button" onClick={() => navigate('resume', project || null)}><Play size={15} /> Resume</button>
    </div>
    {error && <div className="inline-error" role="alert">{error}</div>}
    {selected && <section className="explore-create" aria-label="Work session">
      <div className="typed-form-head"><div><div className="section-kicker">WORK SESSION{selected.project_name ? ` · ${selected.project_name.toUpperCase()}` : ''}</div><h3>{selected.objective}</h3></div><span className={`status-pill ${selected.ended_at ? 'superseded' : 'confirmed'}`}>{selected.ended_at ? 'Ended' : 'Open'}</span></div>
      <p className="field-help">Started {formatDateTime(selected.started_at)}{selected.ended_at ? ` · ended ${formatDateTime(selected.ended_at)}` : ''} · {REASONS[selected.checkpoint_reason]}</p>
      {selected.purpose && <p><strong>Why:</strong> {selected.purpose}</p>}
      <dl className="typed-facts">
        {([['Done', selected.completed], ['Next steps', selected.next_steps], ['Open questions', selected.open_questions], ['Problems', selected.unresolved_problems]] as [string, string[]][]).filter(([, values]) => values.length).map(([label, values]) => <div key={label} className="contents"><dt>{label}</dt><dd><ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul></dd></div>)}
        {selected.resources.length > 0 && <><dt>Resources</dt><dd><ul>{selected.resources.map(item => <li key={item.id}>{item.kind === 'url' || item.kind === 'ai_conversation' ? <a href={item.value} target="_blank" rel="noopener noreferrer">{item.title || item.value}</a> : <code>{item.value}</code>}</li>)}</ul></dd></>}
      </dl>
      {selected.summary && <p className="typed-muted">{selected.summary}</p>}
      <div className="typed-actions">
        <button className="secondary-button" onClick={() => setEditing(true)}><Pencil size={15} /> Edit</button>
        {!selected.ended_at && <button className="secondary-button" onClick={() => void act(`/sessions/${selected.id}/end`, 'POST', 'Session ended')}><Square size={15} /> End session</button>}
        <button className="secondary-button" onClick={() => navigate('resume', selected.project_id)}><History size={15} /> Resume this project</button>
        <button className="delete-button" onClick={() => { if (window.confirm('Delete this work session?')) void act(`/sessions/${selected.id}`, 'DELETE', 'Session deleted') }}><Trash2 size={15} /> Delete</button>
      </div>
    </section>}
    {editing && selected && <CheckpointForm organization={organization} editing={selected} onClose={() => setEditing(false)} onSaved={value => { setEditing(false); setSelected(value); notify('Checkpoint updated'); load() }} />}
    <section className="explore-create"><div className="section-kicker">HISTORY</div><h3>Work sessions</h3>
      {items.length ? <ul className="packet-list">{items.map(item => <li key={item.id}><button className={`packet-list-item ${item.id === selected?.id ? 'active' : ''}`} onClick={() => navigate('sessions', item.id)}><History size={16} /><span><strong>{item.objective}</strong><small>{item.project_name ?? 'No project'} · {formatDateTime(item.started_at)} · {REASONS[item.checkpoint_reason]} · {item.next_step_count} next steps · {item.open_question_count} open questions</small></span><span className={`status-pill ${item.ended_at ? 'superseded' : 'confirmed'}`}>{item.ended_at ? 'ended' : 'open'}</span></button></li>)}</ul>
        : <p className="explore-empty">No work sessions yet. Save a checkpoint before a meeting, a break, or the end of the day.</p>}
    </section>
  </div>
}
