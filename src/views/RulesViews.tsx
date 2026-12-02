import { useState } from 'react'
import { Check, Pencil, Plus, Power, Trash2, X } from 'lucide-react'
import { api } from '../api'
import { errorText, formatDateTime, fromLocalInput, toLocalInput } from '../lib/memory'
import type { Organization } from '../Organization'
import { AuthorityBadge, ProposalLabel, ScopeFields, Section, scopeLabels, scopeText, useTypedList,
  type CorrectionDetails, type PreferenceDetails, type Scope, type TypedRow } from './typed'

type Correction = TypedRow<CorrectionDetails>
type Preference = TypedRow<PreferenceDetails>

function correctionReasons(item: Correction) {
  const d = item.details
  return [d.confirmation === 'proposed' && 'unconfirmed', !d.enabled && 'disabled',
    d.expires_at && new Date(d.expires_at) <= new Date() && 'expired'].filter(Boolean) as string[]
}

function preferenceReasons(item: Preference) {
  const d = item.details, now = new Date()
  return [d.confirmation === 'proposed' && 'unconfirmed', !d.enabled && 'disabled',
    d.effective_from && new Date(d.effective_from) > now && 'not yet effective',
    d.effective_to && new Date(d.effective_to) <= now && 'ended'].filter(Boolean) as string[]
}

function useAction(onChanged: () => void, notify: (text: string) => void) {
  const [error, setError] = useState('')
  async function act(path: string, method: string, message: string) {
    setError('')
    try { await api(path, { method }); notify(message); onChanged() }
    catch (cause) { setError(errorText(cause, 'That action failed.')) }
  }
  return { error, act }
}

function RuleActions({ base, item, pending, enabled, onEdit, onChanged, notify }: { base: string; item: { id: string; title: string }; pending: boolean; enabled: boolean; onEdit: () => void; onChanged: () => void; notify: (text: string) => void }) {
  const { error, act } = useAction(onChanged, notify)
  return <>
    <div className="typed-actions">
      {pending && <button className="primary-button" onClick={() => void act(`/${base}/${item.id}/confirm`, 'POST', 'Confirmed')}><Check size={15} /> Confirm</button>}
      <button className="secondary-button" onClick={onEdit}><Pencil size={15} /> Edit</button>
      <button className="secondary-button" onClick={() => void act(`/${base}/${item.id}/${enabled ? 'disable' : 'enable'}`, 'POST', enabled ? 'Disabled' : 'Enabled')}><Power size={15} /> {enabled ? 'Disable' : 'Enable'}</button>
      <button className="delete-button" onClick={() => { if (window.confirm(`Delete “${item.title}” permanently?`)) void act(`/${base}/${item.id}`, 'DELETE', 'Deleted') }}><Trash2 size={15} /> Delete</button>
    </div>
    {error && <p className="inline-error" role="alert">{error}</p>}
  </>
}

// Corrections ------------------------------------------------------------------------

type CorrectionForm = { title: string; original: string; corrected: string; scope: Scope; scopeRef: string; applicability: string; expiresAt: string; note: string }

function CorrectionEditor({ editing, organization, onDone, onCancel }: { editing: Correction | null; organization: Organization; onDone: (text: string) => void; onCancel: () => void }) {
  const d = editing?.details
  const [form, setForm] = useState<CorrectionForm>({ title: editing?.title ?? '', original: d?.original_statement ?? '', corrected: d?.corrected_statement ?? '',
    scope: d?.scope ?? 'global', scopeRef: d?.scope_ref ?? '', applicability: d?.applicability ?? '', expiresAt: toLocalInput(d?.expires_at), note: editing?.user_note ?? '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<CorrectionForm>) => setForm(value => ({ ...value, ...patch }))
  async function submit() {
    setBusy(true); setError('')
    const body = { title: form.title.trim() || undefined, original_statement: form.original, corrected_statement: form.corrected,
      scope: form.scope, scope_ref: form.scopeRef.trim() || null, applicability: form.applicability,
      expires_at: form.scope === 'temporary' ? fromLocalInput(form.expiresAt) : null, user_note: form.note }
    try {
      await api(editing ? `/corrections/${editing.id}` : '/corrections', { method: editing ? 'PATCH' : 'POST', body: JSON.stringify(body) })
      onDone(editing ? 'Correction updated' : 'Correction saved')
    } catch (cause) { setError(errorText(cause, 'Could not save the correction.')) }
    finally { setBusy(false) }
  }
  return <form className="explore-create typed-form" aria-label={editing ? 'Edit correction' : 'New correction'} onSubmit={event => { event.preventDefault(); void submit() }}>
    <div className="typed-form-head"><h3>{editing ? 'Edit correction' : 'Record a correction'}</h3><button type="button" className="icon-button" aria-label="Close form" onClick={onCancel}><X size={18} /></button></div>
    <div className="explore-form">
      <label>What was wrong (optional)<textarea autoFocus maxLength={4000} value={form.original} onChange={event => set({ original: event.target.value })} placeholder="The original statement or behaviour" /></label>
      <label>Correct version<textarea required maxLength={4000} value={form.corrected} onChange={event => set({ corrected: event.target.value })} placeholder="What should be remembered instead" /></label>
      <div className="explore-two"><ScopeFields scope={form.scope} scopeRef={form.scopeRef} organization={organization} allowTemporary lockedTemporary={d?.scope === 'temporary'} expiresAt={form.expiresAt} onChange={value => set({ ...(value.scope ? { scope: value.scope } : {}), ...(value.scopeRef !== undefined ? { scopeRef: value.scopeRef } : {}), ...(value.expiresAt !== undefined ? { expiresAt: value.expiresAt } : {}) })} /></div>
      <label>When it applies (optional)<input maxLength={2000} value={form.applicability} onChange={event => set({ applicability: event.target.value })} /></label>
      <label>Short title (optional)<input maxLength={240} value={form.title} onChange={event => set({ title: event.target.value })} /></label>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <div className="explore-two"><button className="primary-button" type="submit" disabled={busy || !form.corrected.trim() || (form.scope === 'temporary' && !form.expiresAt)}>{busy ? 'Saving…' : 'Save correction'}</button><button type="button" className="secondary-button" onClick={onCancel}>Cancel</button></div>
    </div>
  </form>
}

export function CorrectionsView({ organization, notify, onOpen }: { organization: Organization; notify: (text: string) => void; onOpen: (id: string) => void }) {
  const [scope, setScope] = useState<'all' | Scope>('all')
  const [confirmation, setConfirmation] = useState('all')
  const [form, setForm] = useState<{ editing: Correction | null } | null>(null)
  const params = new URLSearchParams({ limit: '100' })
  if (scope !== 'all') params.set('scope', scope)
  if (confirmation !== 'all') params.set('confirmation', confirmation)
  const list = useTypedList<Correction>(`/corrections?${params}`)
  return <Section kicker="CORRECTION MEMORY" title="Corrections" intro="Correct once, reuse the lesson. Only confirmed, enabled, unexpired corrections are in effect. A temporary correction expires and never becomes a lasting rule."
    action={<button className="primary-button" onClick={() => setForm({ editing: null })}><Plus size={16} /> New correction</button>}>
    <div className="explore-toolbar">
      <select aria-label="Correction scope" value={scope} onChange={event => setScope(event.target.value as 'all' | Scope)}><option value="all">Any scope</option>{(Object.keys(scopeLabels) as Scope[]).map(value => <option key={value} value={value}>{scopeLabels[value]}</option>)}</select>
      <select aria-label="Correction confirmation" value={confirmation} onChange={event => setConfirmation(event.target.value)}><option value="all">Confirmed and proposed</option><option value="confirmed">Confirmed</option><option value="proposed">Awaiting confirmation</option></select>
    </div>
    {form && <CorrectionEditor key={form.editing?.id ?? 'new'} editing={form.editing} organization={organization} onCancel={() => setForm(null)} onDone={text => { setForm(null); notify(text); list.reload() }} />}
    {list.error && <div className="inline-error" role="alert">{list.error}</div>}
    {list.items.length ? <div className="typed-list">{list.items.map(item => { const d = item.details; const pending = d.confirmation === 'proposed'; return <article key={item.id} className={`typed-card ${pending ? 'proposal' : ''} ${!item.authoritative ? 'inactive' : ''}`}>
      <div className="typed-card-head"><span className="status-pill">{scopeText(organization, d.scope, d.scope_ref)}</span><ProposalLabel origin={d.origin} pending={pending} /><AuthorityBadge authoritative={item.authoritative} reasons={correctionReasons(item)} /></div>
      <h3><button className="link-button" onClick={() => onOpen(item.id)}>{item.title}</button></h3>
      {d.original_statement && <p className="typed-muted"><s>{d.original_statement}</s></p>}
      {d.corrected_statement !== item.title && <p>{d.corrected_statement}</p>}
      <dl className="typed-facts">{d.applicability && <><dt>Applies when</dt><dd>{d.applicability}</dd></>}{d.expires_at && <><dt>Expires</dt><dd>{formatDateTime(d.expires_at)}</dd></>}</dl>
      <RuleActions base="corrections" item={item} pending={pending} enabled={d.enabled} onEdit={() => setForm({ editing: item })} onChanged={list.reload} notify={notify} />
    </article> })}</div> : !list.loading && <p className="explore-empty">{scope === 'all' && confirmation === 'all' ? 'No corrections yet. When an AI tool gets something wrong, record the fix here.' : 'No corrections match these filters.'}</p>}
  </Section>
}

// Preferences ------------------------------------------------------------------------

type PreferenceForm = { title: string; statement: string; category: string; scope: Scope; scopeRef: string; from: string; to: string; note: string }

function PreferenceEditor({ editing, organization, onDone, onCancel }: { editing: Preference | null; organization: Organization; onDone: (text: string) => void; onCancel: () => void }) {
  const d = editing?.details
  const [form, setForm] = useState<PreferenceForm>({ title: editing?.title ?? '', statement: d?.statement ?? '', category: d?.category ?? '', scope: d?.scope ?? 'global',
    scopeRef: d?.scope_ref ?? '', from: toLocalInput(d?.effective_from), to: toLocalInput(d?.effective_to), note: editing?.user_note ?? '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (patch: Partial<PreferenceForm>) => setForm(value => ({ ...value, ...patch }))
  async function submit() {
    setBusy(true); setError('')
    const body = { title: form.title.trim() || undefined, statement: form.statement, category: form.category, scope: form.scope,
      scope_ref: form.scopeRef.trim() || null, effective_from: fromLocalInput(form.from), effective_to: fromLocalInput(form.to), user_note: form.note }
    try {
      await api(editing ? `/preferences/${editing.id}` : '/preferences', { method: editing ? 'PATCH' : 'POST', body: JSON.stringify(body) })
      onDone(editing ? 'Preference updated' : 'Preference saved')
    } catch (cause) { setError(errorText(cause, 'Could not save the preference.')) }
    finally { setBusy(false) }
  }
  return <form className="explore-create typed-form" aria-label={editing ? 'Edit preference' : 'New preference'} onSubmit={event => { event.preventDefault(); void submit() }}>
    <div className="typed-form-head"><h3>{editing ? 'Edit preference' : 'Add a preference'}</h3><button type="button" className="icon-button" aria-label="Close form" onClick={onCancel}><X size={18} /></button></div>
    <div className="explore-form">
      <label>Preference<textarea required autoFocus maxLength={4000} value={form.statement} onChange={event => set({ statement: event.target.value })} placeholder="For example: prefer detailed explanations for technical topics" /></label>
      <label>Category<input required maxLength={80} value={form.category} onChange={event => set({ category: event.target.value })} placeholder="Writing style, languages, design…" /></label>
      <div className="explore-two"><ScopeFields scope={form.scope} scopeRef={form.scopeRef} organization={organization} allowTemporary={false} onChange={value => set({ ...(value.scope ? { scope: value.scope } : {}), ...(value.scopeRef !== undefined ? { scopeRef: value.scopeRef } : {}) })} /></div>
      <div className="explore-two"><label>Effective from (optional)<input type="datetime-local" value={form.from} onChange={event => set({ from: event.target.value })} /></label><label>Effective until (optional)<input type="datetime-local" value={form.to} onChange={event => set({ to: event.target.value })} /></label></div>
      <label>Short title (optional)<input maxLength={240} value={form.title} onChange={event => set({ title: event.target.value })} /></label>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <div className="explore-two"><button className="primary-button" type="submit" disabled={busy || !form.statement.trim() || !form.category.trim()}>{busy ? 'Saving…' : 'Save preference'}</button><button type="button" className="secondary-button" onClick={onCancel}>Cancel</button></div>
    </div>
  </form>
}

export function PreferencesView({ organization, notify, onOpen }: { organization: Organization; notify: (text: string) => void; onOpen: (id: string) => void }) {
  const [confirmation, setConfirmation] = useState('all')
  const [category, setCategory] = useState('')
  const [form, setForm] = useState<{ editing: Preference | null } | null>(null)
  const params = new URLSearchParams({ limit: '100' })
  if (confirmation !== 'all') params.set('confirmation', confirmation)
  if (category.trim()) params.set('category', category.trim())
  const list = useTypedList<Preference>(`/preferences?${params}`)
  return <Section kicker="PREFERENCE MEMORY" title="Preferences" intro="Preferences you approve, with a scope and optional effective dates. Inferred preferences stay proposals until you confirm them."
    action={<button className="primary-button" onClick={() => setForm({ editing: null })}><Plus size={16} /> New preference</button>}>
    <div className="explore-toolbar">
      <input aria-label="Filter by category" placeholder="Filter by category" value={category} onChange={event => setCategory(event.target.value)} />
      <select aria-label="Preference confirmation" value={confirmation} onChange={event => setConfirmation(event.target.value)}><option value="all">Confirmed and proposed</option><option value="confirmed">Confirmed</option><option value="proposed">Awaiting confirmation</option></select>
    </div>
    {form && <PreferenceEditor key={form.editing?.id ?? 'new'} editing={form.editing} organization={organization} onCancel={() => setForm(null)} onDone={text => { setForm(null); notify(text); list.reload() }} />}
    {list.error && <div className="inline-error" role="alert">{list.error}</div>}
    {list.items.length ? <div className="typed-list">{list.items.map(item => { const d = item.details; const pending = d.confirmation === 'proposed'; return <article key={item.id} className={`typed-card ${pending ? 'proposal' : ''} ${!item.authoritative ? 'inactive' : ''}`}>
      <div className="typed-card-head"><span className="status-pill">{d.category}</span><span className="status-pill">{scopeText(organization, d.scope, d.scope_ref)}</span><ProposalLabel origin={d.origin} pending={pending} /><AuthorityBadge authoritative={item.authoritative} reasons={preferenceReasons(item)} /></div>
      <h3><button className="link-button" onClick={() => onOpen(item.id)}>{item.title}</button></h3>
      {d.statement !== item.title && <p>{d.statement}</p>}
      <dl className="typed-facts">{d.effective_from && <><dt>From</dt><dd>{formatDateTime(d.effective_from)}</dd></>}{d.effective_to && <><dt>Until</dt><dd>{formatDateTime(d.effective_to)}</dd></>}</dl>
      <RuleActions base="preferences" item={item} pending={pending} enabled={d.enabled} onEdit={() => setForm({ editing: item })} onChanged={list.reload} notify={notify} />
    </article> })}</div> : !list.loading && <p className="explore-empty">{confirmation === 'all' && !category ? 'No preferences yet.' : 'No preferences match these filters.'}</p>}
  </Section>
}
