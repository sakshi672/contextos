import { useCallback, useEffect, useState } from 'react'
import { BookOpen, KeyRound, Monitor, ShieldCheck, Trash2 } from 'lucide-react'
import { api } from '../api'
import type { AIConfig } from '../AISettings'
import { errorText, formatDate, formatDateTime, memoryTypeLabels } from '../lib/memory'
import type { MemoryType } from '../memoryModel'
import { navigate } from '../router'

type Summary = {
  stored: { by_type: { memory_type: MemoryType; kind: string; n: number }[]; original_files: number; original_bytes: number; derived: Record<string, number> }
  ai: { enabled: boolean; monthly_token_limit: number; consented_at: string | null; usage: { month: string; used_tokens: number }[]
    provider_calls: { month: string; provider: string; purpose: string; calls: number; tokens: number; redactions: number }[]
    memories_sent: { id: string; title: string; last_sent: string; times: number }[] }
  access: { tokens: { id: string; name: string; client_kind: string; scopes: string[]; project_ids: string[] | null; expires_at: string; last_used_at: string | null; requests: number }[]
    extension_connections: number; recent_requests: { at: string; method: string; route: string; status_code: number | null; token_name: string; client_kind: string; memory_count: number }[] }
  redact_on_capture: boolean; notes: string[]
}

const PURPOSE: Record<string, string> = { embedding: 'Indexing saved text', search_query: 'Search queries', answer: 'Assistant answers', analysis: 'Suggestions', question_embedding: 'Assistant questions', compile_embedding: 'Context compiling' }
const size = (bytes: number) => bytes < 1024 ? `${bytes} B` : bytes < 1048576 ? `${(bytes / 1024).toFixed(1)} KiB` : `${(bytes / 1048576).toFixed(1)} MiB`

function DeleteAccount({ email, onDeleted }: { email: string; onDeleted: () => void }) {
  const [password, setPassword] = useState('')
  const [phrase, setPhrase] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function remove() {
    setBusy(true); setError('')
    try { await api('/account/delete', { method: 'POST', body: JSON.stringify({ password, confirmation: phrase }) }); onDeleted() }
    catch (cause) { setError(errorText(cause, 'Could not delete the account.')) }
    finally { setBusy(false) }
  }
  return <form className="explore-create danger-zone" aria-label="Delete account" onSubmit={event => { event.preventDefault(); void remove() }}>
    <div className="section-kicker">DELETE ACCOUNT</div><h3>Permanently delete {email}</h3>
    <p>This deletes every memory, original file, embedding, context packet, work session, access token, and log for this account, and signs you out everywhere. It cannot be undone. Export your data first if you want a copy.</p>
    <div className="explore-form">
      <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)} /></label>
      <label>Type DELETE MY ACCOUNT to confirm<input value={phrase} onChange={event => setPhrase(event.target.value)} autoComplete="off" /></label>
      {error && <div className="inline-error" role="alert">{error}</div>}
      <button className="danger-button" type="submit" disabled={busy || !password || phrase !== 'DELETE MY ACCOUNT'}><Trash2 size={15} /> {busy ? 'Deleting…' : 'Delete my account permanently'}</button>
    </div>
  </form>
}

export function PrivacyView({ email, aiSettings, onAIChanged, notify, onAccountDeleted }: { email: string; aiSettings: AIConfig | null; onAIChanged: (value: AIConfig) => void; notify: (text: string) => void; onAccountDeleted: () => void }) {
  const [data, setData] = useState<Summary | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => { api<Summary>('/privacy/summary').then(setData).catch(cause => setError(errorText(cause, 'Could not load the privacy summary.'))) }, [])
  useEffect(load, [load])
  async function revoke(id: string, name: string) {
    if (!window.confirm(`Revoke “${name}” now?`)) return
    try { await api(`/tokens/${id}/revoke`, { method: 'POST' }); notify('Access revoked'); load() } catch (cause) { setError(errorText(cause, 'Could not revoke.')) }
  }
  async function disableAI() {
    if (!window.confirm('Turn off Intelligent Memory and delete embeddings, suggestions, and cached answers?')) return
    try { onAIChanged(await api<AIConfig>('/ai/settings', { method: 'PUT', body: JSON.stringify({ enabled: false, monthly_token_limit: 0, delete_derived_data: true }) })); notify('AI turned off and derived data deleted'); load() }
    catch (cause) { setError(errorText(cause, 'Could not update AI settings.')) }
  }
  async function toggleRedaction(value: boolean) {
    try { await api('/account/preferences', { method: 'PUT', body: JSON.stringify({ redact_on_capture: value }) }); load() } catch (cause) { setError(errorText(cause, 'Could not save.')) }
  }
  if (!data) return <div className="explore-stack">{error ? <div className="inline-error" role="alert">{error}</div> : <div className="loading-state"><div className="spinner" /> Loading…</div>}</div>
  const total = data.stored.by_type.reduce((sum, row) => sum + row.n, 0)
  return <div className="explore-stack privacy-view">
    {error && <div className="inline-error" role="alert">{error}</div>}
    <section className="explore-create"><div className="section-kicker">WHAT IS STORED</div><h3>{total} memories · {data.stored.original_files} original files ({size(Number(data.stored.original_bytes))})</h3>
      <table className="access-log"><thead><tr><th scope="col">Type</th><th scope="col">Source</th><th scope="col">Count</th></tr></thead><tbody>{data.stored.by_type.map(row => <tr key={`${row.memory_type}-${row.kind}`}><td>{memoryTypeLabels[row.memory_type]}</td><td>{row.kind.replace('_', ' ')}</td><td>{row.n}</td></tr>)}</tbody></table>
      <p className="field-help">Derived data: {data.stored.derived.memory_vectors} memory vectors, {data.stored.derived.passage_vectors} passage vectors, {data.stored.derived.cached_answers} cached answers, {data.stored.derived.context_packets} context packets, {data.stored.derived.work_sessions} work sessions. {data.notes.join(' ')}</p>
      <div className="typed-actions"><a className="secondary-button" href="/v1/export" download="contextos-export.zip"><BookOpen size={15} /> Export everything</a></div>
    </section>
    <section className="explore-create"><div className="section-kicker">WHAT LEFT CONTEXT OS</div><h3>AI provider</h3>
      <p>Intelligent Memory is <strong>{data.ai.enabled ? 'on' : 'off'}</strong>{data.ai.consented_at ? ` (you agreed on ${formatDate(data.ai.consented_at)})` : ''}. Likely secrets are replaced with [redacted] before any text is sent; only counts are kept here, never the text.</p>
      {data.ai.provider_calls.length ? <table className="access-log"><thead><tr><th scope="col">Month</th><th scope="col">Provider</th><th scope="col">Purpose</th><th scope="col">Calls</th><th scope="col">Tokens</th><th scope="col">Secrets redacted</th></tr></thead><tbody>{data.ai.provider_calls.map((row, index) => <tr key={index}><td>{row.month.slice(0, 7)}</td><td>{row.provider}</td><td>{PURPOSE[row.purpose] ?? row.purpose}</td><td>{row.calls}</td><td>{row.tokens.toLocaleString()}</td><td>{row.redactions}</td></tr>)}</tbody></table> : <p className="field-help">Nothing has been sent to an AI provider from this account.</p>}
      {data.ai.memories_sent.length > 0 && <details><summary>Memories whose text was sent ({data.ai.memories_sent.length})</summary><ul className="sent-list">{data.ai.memories_sent.map(item => <li key={item.id}>{item.title} <small>· {item.times}× · last {formatDateTime(item.last_sent)}</small></li>)}</ul></details>}
      <div className="typed-actions">{data.ai.enabled || aiSettings?.enabled ? <button className="delete-button" onClick={() => void disableAI()}>Turn off AI and delete derived data</button> : null}<button className="secondary-button" onClick={() => navigate('settings', 'ai')}>AI settings</button></div>
    </section>
    <section className="explore-create"><div className="section-kicker">WHO HAS ACCESS</div><h3>Apps, devices, and tokens</h3>
      {data.access.tokens.length ? <ul className="token-list">{data.access.tokens.map(token => <li key={token.id}><div className="token-head">{token.client_kind === 'desktop' ? <Monitor size={16} /> : <KeyRound size={16} />}<strong>{token.name}</strong><span className="status-pill">{token.client_kind}</span><span className="typed-muted">{token.scopes.join(', ')} · {token.project_ids ? `${token.project_ids.length} project(s)` : 'all projects'} · {token.last_used_at ? `last used ${formatDateTime(token.last_used_at)}` : 'never used'} · {token.requests} requests · expires {formatDate(token.expires_at)}</span><button className="delete-button" onClick={() => void revoke(token.id, token.name)}>Revoke</button></div></li>)}</ul> : <p className="field-help">No active access tokens or desktop devices.</p>}
      <p className="field-help">Browser extension connections: {data.access.extension_connections}. Manage tokens in <button className="link-button" onClick={() => navigate('settings', 'tokens')}>Settings → Access tokens</button>. The desktop app’s private mode pauses all capture on that device.</p>
      {data.access.recent_requests.length > 0 && <table className="access-log"><caption>Recent requests by tokens (no content)</caption><thead><tr><th scope="col">Time</th><th scope="col">Client</th><th scope="col">Request</th><th scope="col">Result</th><th scope="col">Memories</th></tr></thead><tbody>{data.access.recent_requests.map((row, index) => <tr key={index}><td>{formatDateTime(row.at)}</td><td>{row.token_name}</td><td><code>{row.method} {row.route}</code></td><td>{row.status_code === 403 ? 'Denied' : 'Allowed'}</td><td>{row.memory_count}</td></tr>)}</tbody></table>}
    </section>
    <section className="explore-create"><div className="section-kicker">CAPTURE</div><h3><ShieldCheck size={18} /> Secret detection</h3>
      <label className="ai-checkbox"><input type="checkbox" checked={data.redact_on_capture} onChange={event => void toggleRedaction(event.target.checked)} /> Flag likely secrets (keys, tokens, passwords, card numbers) in saved text and offer a redacted copy. Your original is always kept.</label>
    </section>
    <DeleteAccount email={email} onDeleted={onAccountDeleted} />
  </div>
}
