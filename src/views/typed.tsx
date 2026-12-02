import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api } from '../api'
import type { StoredMemory } from '../lib/memory'
import type { Organization } from '../Organization'

export type Origin = 'user' | 'reviewed_ai'
export type Scope = 'global' | 'project' | 'application' | 'task' | 'temporary' | 'communication'
export type TypedRow<D> = StoredMemory & { details: D; authoritative: boolean }
export type Page<T> = { items: T[]; total: number }

export type DecisionDetails = {
  statement: string; reasoning: string; alternatives: string[]; rejected_alternatives: string[]; assumptions: string[]
  constraints: string[]; status: 'proposed' | 'confirmed' | 'rejected' | 'superseded' | 'unresolved'; origin: Origin
  decided_at: string | null; review_at: string | null; expected_outcome: string; actual_outcome: string; confirmed_at: string | null
}
export type CorrectionDetails = {
  original_statement: string; corrected_statement: string; scope: Scope; scope_ref: string | null; applicability: string
  expires_at: string | null; confirmation: 'proposed' | 'confirmed'; origin: Origin; enabled: boolean; confirmed_at: string | null
}
export type PreferenceDetails = {
  statement: string; category: string; scope: Exclude<Scope, 'temporary'>; scope_ref: string | null
  effective_from: string | null; effective_to: string | null; confirmation: 'proposed' | 'confirmed'; origin: Origin
  enabled: boolean; confirmed_at: string | null
}

export const scopeLabels: Record<Scope, string> = {
  global: 'Everywhere', project: 'One project', application: 'One application', task: 'One task',
  temporary: 'Temporary', communication: 'Communication style',
}

/** Load a typed list endpoint and reload on demand. */
export function useTypedList<T>(path: string) {
  const [data, setData] = useState<Page<T>>({ items: [], total: 0 })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [version, setVersion] = useState(0)
  const reload = useCallback(() => setVersion(value => value + 1), [])
  useEffect(() => {
    let live = true
    setLoading(true)
    api<Page<T>>(path).then(value => { if (live) { setData(value); setError('') } })
      .catch(cause => { if (live) setError(cause instanceof Error ? cause.message : 'Could not load this list.') })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [path, version])
  return { ...data, error, loading, reload }
}

export function projectName(organization: Organization, id: string | null) {
  return organization.projects.find(project => project.id === id)?.name ?? 'Deleted or unknown project'
}

export function scopeText(organization: Organization, scope: Scope, ref: string | null) {
  if (scope === 'project') return `Project: ${projectName(organization, ref)}`
  if (ref) return `${scopeLabels[scope]}: ${ref}`
  return scopeLabels[scope]
}

/** Explain in words why an item does or does not currently guide Context OS. */
export function AuthorityBadge({ authoritative, reasons }: { authoritative: boolean; reasons: string[] }) {
  return <span className={authoritative ? 'authority-badge active' : 'authority-badge inactive'}>
    {authoritative ? 'In effect' : `Not in effect · ${reasons.join(', ') || 'inactive'}`}
  </span>
}

export function ProposalLabel({ origin, pending }: { origin: Origin; pending: boolean }) {
  if (!pending) return null
  return <span className="proposal-label">{origin === 'reviewed_ai' ? 'AI proposal · needs your confirmation' : 'Proposed · not confirmed'}</span>
}

export function ScopeFields({ scope, scopeRef, organization, allowTemporary, lockedTemporary, expiresAt, onChange }: {
  scope: Scope; scopeRef: string; organization: Organization; allowTemporary: boolean; lockedTemporary?: boolean
  expiresAt?: string; onChange: (value: { scope?: Scope; scopeRef?: string; expiresAt?: string }) => void
}) {
  const options = (Object.keys(scopeLabels) as Scope[]).filter(value => allowTemporary || value !== 'temporary')
  return <>
    <label>Applies to<select value={scope} onChange={event => onChange({ scope: event.target.value as Scope, scopeRef: '' })}>
      {options.map(value => <option key={value} value={value} disabled={lockedTemporary && value !== 'temporary'}>{scopeLabels[value]}</option>)}
    </select></label>
    {lockedTemporary && <p className="field-help">A temporary correction stays temporary. Save a new correction to make a lasting rule.</p>}
    {scope === 'project' && <label>Project<select required value={scopeRef} onChange={event => onChange({ scopeRef: event.target.value })}><option value="">Choose a project</option>{organization.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>}
    {['application', 'task', 'communication'].includes(scope) && <label>{scope === 'application' ? 'Application name' : scope === 'task' ? 'Task' : 'Channel or audience (optional)'}<input value={scopeRef} maxLength={240} required={scope !== 'communication'} onChange={event => onChange({ scopeRef: event.target.value })} /></label>}
    {scope === 'temporary' && <label>Expires<input type="datetime-local" required value={expiresAt ?? ''} onChange={event => onChange({ expiresAt: event.target.value })} /></label>}
  </>
}

export function Section({ kicker, title, intro, action, children }: { kicker: string; title: string; intro: string; action?: ReactNode; children: ReactNode }) {
  return <section className="explore-stack typed-view">
    <div className="explore-project-head"><div><div className="section-kicker">{kicker}</div><h2>{title}</h2><p>{intro}</p></div>{action}</div>
    {children}
  </section>
}

export const lines = (value: string) => value.split('\n').map(line => line.trim()).filter(Boolean)
