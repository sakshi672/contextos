import { useEffect, useState } from 'react'
import { Check, History, Pencil, Plus, Trash2, X } from 'lucide-react'
import { api } from '../api'
import { MemoryPicker } from '../components/MemoryPicker'
import { errorText, formatDate, fromLocalInput, toLocalInput, type StoredMemory } from '../lib/memory'
import type { Organization } from '../Organization'
import { AuthorityBadge, ProposalLabel, Section, lines, useTypedList, type DecisionDetails, type TypedRow } from './typed'

type Decision = TypedRow<DecisionDetails>
type Status = DecisionDetails['status']
const STATUSES: Status[] = ['proposed', 'confirmed', 'rejected', 'superseded', 'unresolved']
type Form = {
  title: string; statement: string; reasoning: string; alternatives: string; rejected: string; assumptions: string
  constraints: string; status: Status; decided_at: string; review_at: string; expected: string; actual: string; project: string; note: string
}
const blank: Form = { title: '', statement: '', reasoning: '', alternatives: '', rejected: '', assumptions: '', constraints: '',
  status: 'confirmed', decided_at: '', review_at: '', expected: '', actual: '', project: '', note: '' }

function formFor(item: Decision): Form {
  const d = item.details
  return { title: item.title, statement: d.statement, reasoning: d.reasoning, alternatives: d.alternatives.join('\n'),
    rejected: d.rejected_alternatives.join('\n'), assumptions: d.assumptions.join('\n'), constraints: d.constraints.join('\n'),
    status: d.status, decided_at: toLocalInput(d.decided_at), review_at: toLocalInput(d.review_at), expected: d.expected_outcome,
    actual: d.actual_outcome, project: '', note: item.user_note }
}

function DecisionForm({ editing, organization, onDone, onCancel }: { editing: Decision | null; organization: Organization; onDone: (message: string) => void; onCancel: () => void }) {
  const [form, setForm] = useState<Form>(editing ? formFor(editing) : blank)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<Form>) => setForm(value => ({ ...value, ...patch }))
  async function submit() {
    setBusy(true); setError('')
    const body = { title: form.title.trim() || undefined, statement: form.statement, reasoning: form.reasoning,
      alternatives: lines(form.alternatives), rejected_alternatives: lines(form.rejected), assumptions: lines(form.assumptions),
      constraints: lines(form.constraints), decided_at: fromLocalInput(form.decided_at), review_at: fromLocalInput(form.review_at),
      expected_outcome: form.expected, actual_outcome: form.actual, user_note: form.note }
    try {
      if (editing) {
        const status = ['rejected', 'unresolved'].includes(form.status) && form.status !== editing.details.status ? { status: form.status } : {}
        await api(`/decisions/${editing.id}`, { method: 'PATCH', body: JSON.stringify({ ...body, ...status }) })
        onDone('Decision updated')
      } else {
        await api('/decisions', { method: 'POST', body: JSON.stringify({ ...body, status: form.status,
          project_ids: form.project ? [form.project] : [] }) })
        onDone('Decision saved')
      }
    } catch (cause) { setError(errorText(cause, 'Could not save the decision.')) }
    finally { setBusy(false) }
  }
  const editableStatuses: Status[] = editing ? (editing.details.status === 'superseded' ? [] : [editing.details.status, 'rejected', 'unresolved'].filter((value, index, all) => all.indexOf(value) === index) as Status[]) : ['confirmed', 'proposed', 'unresolved', 'rejected']
  return <form className="explore-create typed-form" onSubmit={event => { event.preventDefault(); void submit() }} aria-label={editing ? 'Edit decision' : 'New decision'}>
    <div className="typed-form-head"><h3>{editing ? 'Edit decision' : 'Record a decision'}</h3><button type="button" className="icon-button" aria-label="Close form" onClick={onCancel}><X size={18} /></button></div>
    <div className="explore-form">
      <label>Decision<textarea required autoFocus maxLength={4000} value={form.statement} onChange={event => set({ statement: event.target.value })} placeholder="What did you decide?" /></label>
      <label>Short title (optional)<input maxLength={240} value={form.title} onChange={event => set({ title: event.target.value })} /></label>
      <label>Reasoning<textarea maxLength={20000} value={form.reasoning} onChange={event => set({ reasoning: event.target.value })} /></label>
      <div className="explore-two">
        <label>Alternatives considered <small>one per line</small><textarea value={form.alternatives} onChange={event => set({ alternatives: event.target.value })} /></label>
        <label>Rejected alternatives <small>one per line</small><textarea value={form.rejected} onChange={event => set({ rejected: event.target.value })} /></label>
        <label>Assumptions <small>one per line</small><textarea value={form.assumptions} onChange={event => set({ assumptions: event.target.value })} /></label>
        <label>Constraints <small>one per line</small><textarea value={form.constraints} onChange={event => set({ constraints: event.target.value })} /></label>
        <label>Decided on<input type="datetime-local" value={form.decided_at} onChange={event => set({ decided_at: event.target.value })} /></label>
        <label>Review on<input type="datetime-local" value={form.review_at} onChange={event => set({ review_at: event.target.value })} /></label>
        <label>Expected outcome<textarea maxLength={4000} value={form.expected} onChange={event => set({ expected: event.target.value })} /></label>
        <label>Actual outcome<textarea maxLength={4000} value={form.actual} onChange={event => set({ actual: event.target.value })} /></label>
      </div>
      {editableStatuses.length > 0 && <label>Status<select value={form.status} onChange={event => set({ status: event.target.value as Status })}>{editableStatuses.map(value => <option key={value} value={value}>{value}</option>)}</select></label>}
      {editing && editing.details.status === 'proposed' && <p className="field-help">Use Confirm on the decision card to make a proposal authoritative.</p>}
      {!editing && <label>Project (optional)<select value={form.project} onChange={event => set({ project: event.target.value })}><option value="">No project</option>{organization.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>}
      <label>Note (optional)<textarea maxLength={20000} value={form.note} onChange={event => set({ note: event.target.value })} /></label>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <div className="explore-two"><button className="primary-button" type="submit" disabled={busy || !form.statement.trim()}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Save decision'}</button><button type="button" className="secondary-button" onClick={onCancel}>Cancel</button></div>
    </div>
  </form>
}

type ChainItem = { id: string; title: string; currency: string; captured_at: string }

/** Older decisions this one replaced, then newer ones that replaced it. */
function History_({ item, onOpen }: { item: Decision; onOpen: (id: string) => void }) {
  const [chain, setChain] = useState<ChainItem[] | null>(null)
  useEffect(() => {
    let live = true
    async function build() {
      const older: ChainItem[] = []
      let cursor = item.id
      for (let step = 0; step < 20; step += 1) {
        const links = await api<{ items: { relation_type: string; from_memory_id: string; to_memory_id: string }[] }>(`/relationships?memory_id=${cursor}&limit=200`)
        const link = links.items.find(row => row.relation_type === 'supersedes' && row.from_memory_id === cursor)
        if (!link) break
        const row = await api<StoredMemory>(`/memories/${link.to_memory_id}`)
        older.unshift({ id: row.id, title: row.title, currency: row.currency ?? 'current', captured_at: row.captured_at })
        cursor = row.id
      }
      const newer: ChainItem[] = []
      let next = item.superseded_by
      for (let step = 0; next && step < 20; step += 1) {
        const row = await api<StoredMemory>(`/memories/${next}`)
        newer.push({ id: row.id, title: row.title, currency: row.currency ?? 'current', captured_at: row.captured_at })
        next = row.superseded_by ?? null
      }
      return [...older, { id: item.id, title: item.title, currency: item.currency ?? 'current', captured_at: item.captured_at }, ...newer]
    }
    build().then(value => { if (live) setChain(value) }).catch(() => { if (live) setChain([]) })
    return () => { live = false }
  }, [item.id, item.superseded_by])
  if (!chain) return <p className="field-help">Loading history…</p>
  if (chain.length < 2) return <p className="field-help">No earlier or later versions of this decision.</p>
  return <ol className="decision-history" aria-label="Decision history, oldest first">{chain.map(entry => <li key={entry.id} className={entry.id === item.id ? 'current-entry' : ''}><button className="link-button" onClick={() => onOpen(entry.id)}>{entry.title}</button><small>{formatDate(entry.captured_at)} · {entry.currency}{entry.id === item.id ? ' · this decision' : ''}</small></li>)}</ol>
}

function DecisionCard({ item, organization, onEdit, onChanged, onOpen, notify }: { item: Decision; organization: Organization; onEdit: () => void; onChanged: () => void; onOpen: (id: string) => void; notify: (text: string) => void }) {
  const [mode, setMode] = useState<'none' | 'history' | 'supersede'>('none')
  const [error, setError] = useState('')
  const d = item.details
  const pending = d.status === 'proposed'
  async function act(path: string, method: string, message: string, body?: unknown) {
    setError('')
    try { await api(path, { method, ...(body ? { body: JSON.stringify(body) } : {}) }); notify(message); onChanged() }
    catch (cause) { setError(errorText(cause, 'That action failed.')) }
  }
  const reasons = d.status === 'proposed' ? ['awaiting confirmation'] : d.status === 'superseded' ? ['superseded'] : d.status !== 'confirmed' ? [d.status] : []
  void organization
  return <article className={`typed-card ${pending ? 'proposal' : ''} ${d.status === 'superseded' ? 'superseded' : ''}`}>
    <div className="typed-card-head"><span className={`status-pill ${d.status}`}>{d.status}</span><ProposalLabel origin={d.origin} pending={pending} /><AuthorityBadge authoritative={item.authoritative} reasons={reasons} /></div>
    <h3><button className="link-button" onClick={() => onOpen(item.id)}>{item.title}</button></h3>
    {d.statement !== item.title && <p>{d.statement}</p>}
    {d.reasoning && <p className="typed-muted"><strong>Why:</strong> {d.reasoning}</p>}
    <dl className="typed-facts">
      {d.alternatives.length > 0 && <><dt>Alternatives</dt><dd>{d.alternatives.join(' · ')}</dd></>}
      {d.rejected_alternatives.length > 0 && <><dt>Rejected</dt><dd>{d.rejected_alternatives.join(' · ')}</dd></>}
      {d.assumptions.length > 0 && <><dt>Assumptions</dt><dd>{d.assumptions.join(' · ')}</dd></>}
      {d.constraints.length > 0 && <><dt>Constraints</dt><dd>{d.constraints.join(' · ')}</dd></>}
      {d.decided_at && <><dt>Decided</dt><dd>{formatDate(d.decided_at)}</dd></>}
      {d.review_at && <><dt>Review</dt><dd>{formatDate(d.review_at)}</dd></>}
      {d.expected_outcome && <><dt>Expected</dt><dd>{d.expected_outcome}</dd></>}
      {d.actual_outcome && <><dt>Actual</dt><dd>{d.actual_outcome}</dd></>}
    </dl>
    <div className="typed-actions">
      {d.status !== 'confirmed' && d.status !== 'superseded' && <button className="primary-button" onClick={() => void act(`/decisions/${item.id}/confirm`, 'POST', 'Decision confirmed')}><Check size={15} /> Confirm</button>}
      <button className="secondary-button" onClick={onEdit}><Pencil size={15} /> Edit</button>
      {d.status !== 'superseded' && <button className="secondary-button" aria-expanded={mode === 'supersede'} onClick={() => setMode(mode === 'supersede' ? 'none' : 'supersede')}>Superseded by…</button>}
      <button className="secondary-button" aria-expanded={mode === 'history'} onClick={() => setMode(mode === 'history' ? 'none' : 'history')}><History size={15} /> History</button>
      <button className="delete-button" onClick={() => { if (window.confirm(`Delete “${item.title}” permanently?`)) void act(`/decisions/${item.id}`, 'DELETE', 'Decision deleted') }}><Trash2 size={15} /> Delete</button>
    </div>
    {mode === 'history' && <History_ item={item} onOpen={onOpen} />}
    {mode === 'supersede' && <div className="supersede-box"><MemoryPicker label="Newer decision that replaces this one" memoryType="decision" exclude={[item.id]} onPick={row => void act(`/memories/${item.id}/supersede`, 'POST', 'Decision superseded. History is kept.', { superseded_by: row.id })} /></div>}
    {error && <p className="inline-error" role="alert">{error}</p>}
  </article>
}

export function DecisionsView({ organization, onOpen, notify }: { organization: Organization; onOpen: (id: string) => void; notify: (text: string) => void }) {
  const [status, setStatus] = useState<'all' | Status>('all')
  const [project, setProject] = useState('')
  const [form, setForm] = useState<{ editing: Decision | null } | null>(null)
  const params = new URLSearchParams({ limit: '100' })
  if (status !== 'all') params.set('status', status)
  if (project) params.set('project_id', project)
  const list = useTypedList<Decision>(`/decisions?${params}`)
  return <Section kicker="DECISION MEMORY" title="Decisions" intro="What you concluded, why, and what replaced it. AI-proposed decisions are never treated as settled until you confirm them."
    action={<button className="primary-button" onClick={() => setForm({ editing: null })}><Plus size={16} /> New decision</button>}>
    <div className="explore-toolbar">
      <select aria-label="Decision status" value={status} onChange={event => setStatus(event.target.value as 'all' | Status)}><option value="all">Any status</option>{STATUSES.map(value => <option key={value} value={value}>{value}</option>)}</select>
      <select aria-label="Decision project" value={project} onChange={event => setProject(event.target.value)}><option value="">All projects</option>{organization.projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
    </div>
    {form && <DecisionForm key={form.editing?.id ?? 'new'} editing={form.editing} organization={organization} onCancel={() => setForm(null)} onDone={message => { setForm(null); notify(message); list.reload() }} />}
    {list.error && <div className="inline-error" role="alert">{list.error}</div>}
    {list.loading && !list.items.length ? <div className="loading-state"><div className="spinner" /> Loading decisions…</div>
      : list.items.length ? <div className="typed-list">{list.items.map(item => <DecisionCard key={item.id} item={item} organization={organization} onOpen={onOpen} notify={notify} onChanged={list.reload} onEdit={() => setForm({ editing: item })} />)}</div>
      : <p className="explore-empty">{status === 'all' && !project ? 'No decisions yet. Record one to keep its reasoning and alternatives.' : 'No decisions match these filters.'}</p>}
  </Section>
}
