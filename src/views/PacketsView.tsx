import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, ArrowDown, ArrowUp, Check, Copy, Download, FileText, Pencil, Plus, Trash2, X } from 'lucide-react'
import { api } from '../api'
import { errorText, formatDateTime } from '../lib/memory'
import type { Organization } from '../Organization'
import { navigate } from '../router'

type Mode = 'quick' | 'balanced' | 'deep' | 'custom'
type Destination = 'generic_ai' | 'markdown' | 'json'
type Item = { id: string; section: string; memory_id: string; passage_id: string | null; page_number: number | null; title: string; text: string; included: boolean; exclusion_reason: string | null; user_edited: boolean; reason: string; trust_label: string; estimated_tokens: number; ordinal: number }
type Finding = { item_id: string | null; field: string; kind: string; excerpt: string }
export type Packet = { id: string; project_id: string | null; project_name?: string | null; objective: string; mode: Mode; destination: Destination; token_budget: number; estimated_tokens: number; include_history: boolean; include_proposals: boolean; status: 'draft' | 'approved'; active_context: Record<string, string> | null; created_via: string; approved_at: string | null; secrets_acknowledged_at: string | null; updated_at: string; sections: { key: string; title: string; items: Item[] }[]; excluded: Item[]; secret_findings: Finding[]; retrieval?: string }
type Summary = { id: string; objective: string; mode: Mode; status: string; estimated_tokens: number; token_budget: number; project_name: string | null; item_count: number; updated_at: string; created_via: string }

const EXCLUSION_TEXT: Record<string, string> = { superseded: 'Superseded or outdated', duplicate: 'Duplicate of an included item', over_budget: 'Did not fit the token budget', unconfirmed: 'Proposal you have not confirmed', out_of_scope: 'Applies to a different project, app, or task', inactive: 'Disabled or expired' }
const TRUST_TEXT: Record<string, string> = { confirmed: 'Confirmed by you', evidence: 'Saved source text', historical: 'Historical', proposal: 'Unconfirmed proposal', conflict: 'Conflict to check' }
const SECRET_TEXT: Record<string, string> = { private_key: 'private key', aws_access_key: 'AWS access key', github_token: 'GitHub token', slack_token: 'Slack token', google_api_key: 'Google API key', api_key: 'API key', contextos_token: 'Context OS token', jwt: 'signed token (JWT)', password_in_url: 'password in a URL', password_assignment: 'password or secret value', payment_card: 'payment card number' }
const RETRIEVAL_TEXT: Record<string, string> = { keyword: 'Keyword retrieval (Intelligent Memory is off).', hybrid: 'Keyword and semantic retrieval.', keyword_budget: 'Keyword retrieval (monthly AI limit reached).', keyword_provider_error: 'Keyword retrieval (AI provider unavailable).' }

function Composer({ organization, initialProject, onCompiled }: { organization: Organization; initialProject: string; onCompiled: (packet: Packet) => void }) {
  const [objective, setObjective] = useState('')
  const [project, setProject] = useState(initialProject)
  const [mode, setMode] = useState<Mode>('balanced')
  const [budget, setBudget] = useState(3000)
  const [destination, setDestination] = useState<Destination>('generic_ai')
  const [history, setHistory] = useState(false)
  const [proposals, setProposals] = useState(false)
  const [app, setApp] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => setProject(initialProject), [initialProject])
  async function compile() {
    setBusy(true); setError('')
    try {
      onCompiled(await api<Packet>('/context/compile', { method: 'POST', body: JSON.stringify({ objective, project_id: project || null, mode,
        token_budget: mode === 'custom' ? budget : null, destination, include_history: history, include_proposals: proposals,
        active_context: app.trim() ? { app: app.trim() } : null }) }))
    } catch (cause) { setError(errorText(cause, 'Could not compile context.')) }
    finally { setBusy(false) }
  }
  return <form className="explore-create" aria-label="Compile context" onSubmit={event => { event.preventDefault(); void compile() }}>
    <div className="section-kicker">CONTEXT COMPILER</div><h3>What are you trying to do?</h3>
    <p>Context OS gathers relevant saved sources, your confirmed decisions, corrections, preferences, and open questions into a packet you review before copying it anywhere. Nothing is sent automatically.</p>
    <div className="explore-form">
      <label>Objective<textarea required autoFocus maxLength={2000} value={objective} onChange={event => setObjective(event.target.value)} placeholder="For example: continue implementing offline sync in the mobile app" /></label>
      <div className="explore-two">
        <label>Project<select value={project} onChange={event => setProject(event.target.value)}><option value="">All memories (no project)</option>{organization.projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Depth<select value={mode} onChange={event => setMode(event.target.value as Mode)}><option value="quick">Quick (about 1,000 tokens)</option><option value="balanced">Balanced (about 3,000 tokens)</option><option value="deep">Deep (about 8,000 tokens)</option><option value="custom">Custom budget</option></select></label>
        {mode === 'custom' && <label>Token budget<input type="number" min={200} max={32000} step={100} value={budget} onChange={event => setBudget(Number(event.target.value))} /></label>}
        <label>Format<select value={destination} onChange={event => setDestination(event.target.value as Destination)}><option value="generic_ai">For an AI assistant (Markdown with a short preamble)</option><option value="markdown">Plain Markdown</option><option value="json">JSON</option></select></label>
        <label>App you will paste into (optional)<input maxLength={120} value={app} onChange={event => setApp(event.target.value)} placeholder="Used only to apply app-specific corrections" /></label>
      </div>
      <label className="ai-checkbox"><input type="checkbox" checked={history} onChange={event => setHistory(event.target.checked)} /> Include superseded and outdated items, labelled as historical</label>
      <label className="ai-checkbox"><input type="checkbox" checked={proposals} onChange={event => setProposals(event.target.checked)} /> Include unconfirmed proposals, labelled as such</label>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <button className="primary-button" type="submit" disabled={busy || !objective.trim() || (mode === 'custom' && (budget < 200 || budget > 32000))}>{busy ? 'Compiling…' : 'Compile context'}</button>
    </div>
  </form>
}

function ItemRow({ item, first, last, onPatch, onOpen }: { item: Item; first: boolean; last: boolean; onPatch: (id: string, body: Record<string, unknown>) => Promise<void>; onOpen: (id: string, page?: number | null) => void }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(item.text)
  useEffect(() => setText(item.text), [item.text])
  return <li className={`packet-item trust-${item.trust_label}`}>
    {editing ? <div className="explore-form"><textarea aria-label="Item text" value={text} maxLength={8000} onChange={event => setText(event.target.value)} /><div className="explore-two"><button className="primary-button" onClick={() => void onPatch(item.id, { text }).then(() => setEditing(false))}>Save text</button><button className="secondary-button" onClick={() => { setText(item.text); setEditing(false) }}>Cancel</button></div></div>
      : <p className="packet-item-text">{item.text}</p>}
    <div className="packet-item-meta">
      <span className={`trust-label packet-trust ${item.trust_label}`}>{TRUST_TEXT[item.trust_label] ?? item.trust_label}</span>
      {item.user_edited && <span className="trust-label">Edited by you</span>}
      <button className="link-button" onClick={() => onOpen(item.memory_id, item.page_number)}>{item.title}{item.page_number ? `, p. ${item.page_number}` : ''}</button>
      <span className="packet-reason">{item.reason}</span>
    </div>
    <div className="packet-item-actions">
      <button className="icon-button" aria-label="Move up" disabled={first} onClick={() => void onPatch(item.id, { ordinal: Math.max(0, item.ordinal - 1) })}><ArrowUp size={15} /></button>
      <button className="icon-button" aria-label="Move down" disabled={last} onClick={() => void onPatch(item.id, { ordinal: item.ordinal + 2 })}><ArrowDown size={15} /></button>
      <button className="icon-button" aria-label="Edit text" onClick={() => setEditing(true)}><Pencil size={15} /></button>
      <button className="icon-button" aria-label="Remove from packet" onClick={() => void onPatch(item.id, { included: false })}><X size={15} /></button>
    </div>
  </li>
}

function PacketDetail({ packet, onChange, onDeleted, onOpen, notify }: { packet: Packet; onChange: (packet: Packet) => void; onDeleted: () => void; onOpen: (id: string, page?: number | null) => void; notify: (text: string) => void }) {
  const [objective, setObjective] = useState(packet.objective)
  const [error, setError] = useState('')
  useEffect(() => setObjective(packet.objective), [packet.objective])
  const base = `/context/packets/${packet.id}`
  async function run(path: string, init: RequestInit, message?: string) {
    setError('')
    try { onChange(await api<Packet>(path, init)); if (message) notify(message) }
    catch (cause) { setError(errorText(cause, 'That action failed.')) }
  }
  const patchItem = (id: string, body: Record<string, unknown>) => run(`${base}/items/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
  async function exportText(format: 'markdown' | 'json') {
    const response = await fetch(`/v1${base}/export?format=${format}`, { credentials: 'same-origin' })
    if (!response.ok) throw new Error('Approve the packet before copying it.')
    return response.text()
  }
  async function copy(format: 'markdown' | 'json') {
    try { await navigator.clipboard.writeText(await exportText(format)); notify(`Copied as ${format === 'json' ? 'JSON' : 'Markdown'}`) }
    catch (cause) { setError(errorText(cause, 'Could not copy the packet.')) }
  }
  const percent = Math.min(100, Math.round(packet.estimated_tokens / packet.token_budget * 100))
  const approved = packet.status === 'approved'
  const findings = packet.secret_findings
  return <section className="explore-create packet-detail" aria-label="Context packet">
    <div className="typed-form-head"><div><div className="section-kicker">CONTEXT PACKET</div><h3>{packet.project_name ? `${packet.project_name} · ` : ''}{packet.mode} context</h3></div>
      <span className={`status-pill ${approved ? 'confirmed' : 'proposed'}`}>{approved ? 'Approved' : 'Draft · review before use'}</span></div>
    <label className="field-label" htmlFor="packet-objective">Objective</label>
    <div className="packet-objective"><input id="packet-objective" className="field-input" maxLength={2000} value={objective} onChange={event => setObjective(event.target.value)} /><button className="secondary-button" disabled={objective.trim() === packet.objective || !objective.trim()} onClick={() => void run(base, { method: 'PATCH', body: JSON.stringify({ objective }) }, 'Objective updated')}>Save</button></div>
    <div className="token-meter" role="meter" aria-label="Estimated tokens" aria-valuemin={0} aria-valuemax={packet.token_budget} aria-valuenow={packet.estimated_tokens}><div style={{ width: `${percent}%` }} /></div>
    <p className="field-help">About {packet.estimated_tokens.toLocaleString()} of {packet.token_budget.toLocaleString()} tokens (estimated as characters ÷ 4). {packet.retrieval ? RETRIEVAL_TEXT[packet.retrieval] ?? '' : ''} {packet.active_context ? `Signals: ${Object.entries(packet.active_context).filter(([key]) => key !== 'provenance').map(([key, value]) => `${key} “${value}”`).join(', ')} (${packet.active_context.provenance}).` : 'No active-context signals were used.'}</p>
    {findings.length > 0 && <div className="secret-warning" role="alert"><AlertTriangle size={18} /><div><strong>Possible secrets in this packet</strong><ul>{findings.map((finding, index) => <li key={index}>{SECRET_TEXT[finding.kind] ?? finding.kind} ({finding.excerpt}) in {finding.item_id ? 'an item' : 'the objective'}</li>)}</ul>
      <div className="typed-actions"><button className="primary-button" onClick={() => void run(`${base}/redact`, { method: 'POST' }, 'Possible secrets replaced with [redacted]')}>Redact all</button>{!approved && <button className="secondary-button" onClick={() => void run(`${base}/approve`, { method: 'POST', body: JSON.stringify({ acknowledge_secrets: true }) }, 'Approved with your acknowledgement')}>These are safe, approve anyway</button>}</div></div></div>}
    {error && <div className="inline-error" role="alert">{error}</div>}
    <div className="typed-actions">
      {!approved && <button className="primary-button" disabled={!packet.sections.length || findings.length > 0} onClick={() => void run(`${base}/approve`, { method: 'POST', body: '{}' }, 'Packet approved')}><Check size={15} /> Approve</button>}
      <button className="secondary-button" disabled={!approved} onClick={() => void copy('markdown')}><Copy size={15} /> Copy as Markdown</button>
      <button className="secondary-button" disabled={!approved} onClick={() => void copy('json')}><Copy size={15} /> Copy as JSON</button>
      {approved ? <a className="secondary-button" href={`/v1${base}/export?format=${packet.destination === 'json' ? 'json' : 'markdown'}`} download><Download size={15} /> Download</a> : <button className="secondary-button" disabled><Download size={15} /> Download</button>}
      <button className="delete-button" onClick={() => { if (window.confirm('Delete this context packet?')) void api(base, { method: 'DELETE' }).then(() => { notify('Packet deleted'); onDeleted() }).catch(cause => setError(errorText(cause, 'Could not delete.'))) }}><Trash2 size={15} /> Delete</button>
    </div>
    {!approved && <p className="field-help">Copy and download unlock after you approve. Editing an approved packet returns it to draft.</p>}
    {packet.sections.length ? packet.sections.map(section => <div key={section.key} className="packet-section"><h4>{section.title}</h4><ol>{section.items.map((item, index) => <ItemRow key={item.id} item={item} first={index === 0} last={index === section.items.length - 1} onPatch={patchItem} onOpen={onOpen} />)}</ol></div>)
      : <p className="explore-empty">Nothing matched this objective. Try different words, a project, or a larger budget.</p>}
    {packet.excluded.length > 0 && <details className="packet-excluded"><summary>Left out ({packet.excluded.length}) and why</summary><ul>{packet.excluded.map(item => <li key={item.id}><span className="trust-label">{item.exclusion_reason ? EXCLUSION_TEXT[item.exclusion_reason] ?? item.exclusion_reason : 'Removed by you'}</span><button className="link-button" onClick={() => onOpen(item.memory_id, item.page_number)}>{item.title}</button><span className="packet-reason">{item.text.slice(0, 140)}{item.text.length > 140 ? '…' : ''}</span><button className="text-action" onClick={() => void patchItem(item.id, { included: true })}><Plus size={14} /> Include</button></li>)}</ul></details>}
  </section>
}

export function PacketsView({ param, organization, onOpen, notify }: { param: string | null; organization: Organization; onOpen: (id: string, page?: number | null) => void; notify: (text: string) => void }) {
  const [packets, setPackets] = useState<Summary[]>([])
  const [packet, setPacket] = useState<Packet | null>(null)
  const [error, setError] = useState('')
  const initialProject = param?.startsWith('project:') ? param.slice(8) : ''
  const packetId = param && !param.startsWith('project:') ? param : null
  const load = useCallback(() => { api<{ items: Summary[] }>('/context/packets').then(value => setPackets(value.items)).catch(cause => setError(errorText(cause, 'Could not load packets.'))) }, [])
  useEffect(load, [load])
  useEffect(() => {
    if (!packetId) { setPacket(null); return }
    let live = true
    api<Packet>(`/context/packets/${packetId}`).then(value => { if (live) setPacket(value) }).catch(cause => { if (live) setError(errorText(cause, 'Could not open the packet.')) })
    return () => { live = false }
  }, [packetId])
  return <div className="explore-stack packets-view">
    {error && <div className="inline-error" role="alert">{error}</div>}
    {packet ? <><button className="text-action" onClick={() => navigate('packets')}>← New packet</button><PacketDetail packet={packet} onOpen={onOpen} notify={notify} onChange={value => { setPacket(current => ({ ...value, retrieval: value.retrieval ?? current?.retrieval })); load() }} onDeleted={() => { setPacket(null); load(); navigate('packets') }} /></>
      : <Composer organization={organization} initialProject={initialProject} onCompiled={value => { setPacket(value); load(); navigate('packets', value.id) }} />}
    <section className="explore-create" aria-labelledby="saved-packets"><div className="section-kicker">SAVED</div><h3 id="saved-packets">Context packets</h3>
      {packets.length ? <ul className="packet-list">{packets.map(item => <li key={item.id}><button className={`packet-list-item ${item.id === packet?.id ? 'active' : ''}`} onClick={() => navigate('packets', item.id)}><FileText size={16} /><span><strong>{item.objective}</strong><small>{item.project_name ?? 'No project'} · {item.mode} · {item.item_count} items · {item.estimated_tokens.toLocaleString()} tokens · {formatDateTime(item.updated_at)}{item.created_via === 'token' ? ' · via access token' : ''}</small></span><span className={`status-pill ${item.status === 'approved' ? 'confirmed' : 'proposed'}`}>{item.status}</span></button></li>)}</ul>
        : <p className="explore-empty">No packets yet. Compile one above.</p>}
    </section>
  </div>
}

