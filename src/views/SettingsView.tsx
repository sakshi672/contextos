import { useCallback, useEffect, useState } from 'react'
import { Copy, KeyRound, Monitor, Moon, Plus, Sun, X } from 'lucide-react'
import { api } from '../api'
import { AISettings, type AIConfig } from '../AISettings'
import { errorText, formatDateTime } from '../lib/memory'
import type { Organization } from '../Organization'
import type { ThemeChoice } from '../theme'

type Scope = 'capture' | 'read' | 'compile' | 'write_proposals'
type ClientKind = 'extension' | 'desktop' | 'mcp' | 'api'
type Token = { id: string; name: string; client_kind: ClientKind; scopes: Scope[]; project_ids: string[] | null; created_at: string; expires_at: string; revoked_at: string | null; last_used_at: string | null; active: boolean }
type LogEntry = { id: string; at: string; method: string; route: string; status_code: number | null; memories: { id: string; title: string | null }[] }

const scopeHelp: Record<Scope, string> = {
  capture: 'Save new captures', read: 'Search and read memories', compile: 'Compile and read context packets',
  write_proposals: 'Propose decisions or corrections for your review (not built yet)',
}
const kindLabels: Record<ClientKind, string> = { desktop: 'Desktop app', mcp: 'MCP client', api: 'API script', extension: 'Browser extension' }

function AccessLog({ token }: { token: Token }) {
  const [entries, setEntries] = useState<LogEntry[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    api<{ items: LogEntry[] }>(`/tokens/${token.id}/access-log?limit=50`).then(value => { if (live) setEntries(value.items) }).catch(cause => { if (live) setError(errorText(cause, 'Could not load the access log.')) })
    return () => { live = false }
  }, [token.id])
  if (error) return <p className="inline-error" role="alert">{error}</p>
  if (!entries) return <p className="field-help">Loading access log…</p>
  if (!entries.length) return <p className="field-help">This token has not been used yet.</p>
  return <table className="access-log"><caption>Last {entries.length} requests (routes and memory titles only, never content)</caption><thead><tr><th scope="col">Time</th><th scope="col">Request</th><th scope="col">Result</th><th scope="col">Memories returned</th></tr></thead>
    <tbody>{entries.map(entry => <tr key={entry.id}><td>{formatDateTime(entry.at)}</td><td><code>{entry.method} {entry.route}</code></td><td>{entry.status_code === 403 ? 'Denied' : 'Allowed'}</td><td>{entry.memories.length ? entry.memories.map(item => item.title ?? 'Deleted memory').join(', ') : '—'}</td></tr>)}</tbody></table>
}

function DesktopPairing({ onPaired, notify }: { onPaired: () => void; notify: (text: string) => void }) {
  const [code, setCode] = useState<{ code: string; expires: number } | null>(null)
  const [error, setError] = useState('')
  async function create() {
    setError('')
    try { const value = await api<{ code: string; expires_in_seconds: number }>('/desktop/pairings', { method: 'POST' }); setCode({ code: value.code, expires: Date.now() + value.expires_in_seconds * 1000 }) }
    catch (cause) { setError(errorText(cause, 'Could not create a pairing code.')) }
  }
  return <div className="desktop-pairing">
    <h4>Desktop app</h4>
    <p className="field-help">Pair the Windows desktop app with a one-time code. It receives its own token (search, quick capture, and context compile; 90 days) and stores it in Windows Credential Manager. Paired devices appear in the list below, where you can revoke them.</p>
    {code ? <div className="token-secret" role="status"><p><strong>Enter this code in the desktop app.</strong> It works once and expires at {new Date(code.expires).toLocaleTimeString()}.</p><div className="token-secret-row"><code aria-label="Desktop pairing code">{code.code}</code><button className="secondary-button" onClick={() => { void navigator.clipboard.writeText(code.code); notify('Pairing code copied') }}><Copy size={15} /> Copy</button><button className="secondary-button" onClick={() => { setCode(null); onPaired() }}>Done</button></div></div>
      : <button className="secondary-button" onClick={() => void create()}><Monitor size={15} /> Pair desktop app</button>}
    {error && <div className="inline-error" role="alert">{error}</div>}
  </div>
}

function TokensPanel({ organization, notify }: { organization: Organization; notify: (text: string) => void }) {
  const [tokens, setTokens] = useState<Token[]>([])
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [kind, setKind] = useState<ClientKind>('desktop')
  const [scopes, setScopes] = useState<Scope[]>(['read'])
  const [restrict, setRestrict] = useState(false)
  const [projects, setProjects] = useState<string[]>([])
  const [days, setDays] = useState(90)
  const [secret, setSecret] = useState<{ name: string; token: string } | null>(null)
  const [logFor, setLogFor] = useState<string | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => { api<{ items: Token[] }>('/tokens').then(value => setTokens(value.items)).catch(cause => setError(errorText(cause, 'Could not load tokens.'))) }, [])
  useEffect(load, [load])
  async function create() {
    setError('')
    try {
      const result = await api<Token & { token: string }>('/tokens', { method: 'POST', body: JSON.stringify({ name, client_kind: kind, scopes,
        project_ids: restrict ? projects : null, expires_in_days: days }) })
      setSecret({ name: result.name, token: result.token }); setCreating(false); setName(''); setScopes(['read']); setRestrict(false); setProjects([]); load()
    } catch (cause) { setError(errorText(cause, 'Could not create the token.')) }
  }
  async function revoke(token: Token) {
    if (!window.confirm(`Revoke “${token.name}”? Clients using it stop working immediately.`)) return
    try { await api(`/tokens/${token.id}/revoke`, { method: 'POST' }); notify('Token revoked'); load() }
    catch (cause) { setError(errorText(cause, 'Could not revoke the token.')) }
  }
  const projectNames = (ids: string[] | null) => ids ? ids.map(id => organization.projects.find(project => project.id === id)?.name ?? 'deleted project').join(', ') : 'All projects'
  return <section className="explore-create" aria-labelledby="tokens-title">
    <div className="typed-form-head"><div><div className="section-kicker">INTEGRATIONS</div><h3 id="tokens-title">Access tokens</h3></div>{!creating && <button className="primary-button" onClick={() => { setCreating(true); setSecret(null) }}><Plus size={16} /> New token</button>}</div>
    <p>Tokens let a desktop app, MCP client, or script read your memories with limited scopes. Each token expires, can be revoked at any time, and every request it makes is logged. The browser extension still uses its own pairing code.</p>
    <DesktopPairing onPaired={load} notify={notify} />
    {secret && <div className="token-secret" role="status"><p><strong>Copy the token for “{secret.name}” now.</strong> It is shown only once and cannot be recovered.</p><div className="token-secret-row"><code aria-label="New token secret">{secret.token}</code><button className="secondary-button" onClick={() => { void navigator.clipboard.writeText(secret.token); notify('Token copied') }}><Copy size={15} /> Copy</button><button className="icon-button" aria-label="Hide token" onClick={() => setSecret(null)}><X size={16} /></button></div></div>}
    {creating && <form className="explore-form token-form" aria-label="New access token" onSubmit={event => { event.preventDefault(); void create() }}>
      <div className="explore-two"><label>Name<input required autoFocus maxLength={120} value={name} onChange={event => setName(event.target.value)} placeholder="Work laptop" /></label>
        <label>Client<select value={kind} onChange={event => setKind(event.target.value as ClientKind)}>{(Object.keys(kindLabels) as ClientKind[]).map(value => <option key={value} value={value}>{kindLabels[value]}</option>)}</select></label></div>
      <fieldset><legend>Scopes</legend>{(Object.keys(scopeHelp) as Scope[]).map(value => <label key={value} className="ai-checkbox"><input type="checkbox" checked={scopes.includes(value)} onChange={event => setScopes(current => event.target.checked ? [...current, value] : current.filter(item => item !== value))} /> <code>{value}</code> · {scopeHelp[value]}</label>)}</fieldset>
      <fieldset><legend>Projects</legend><label className="ai-checkbox"><input type="checkbox" checked={restrict} onChange={event => setRestrict(event.target.checked)} /> Only memories in selected projects</label>
        {restrict && (organization.projects.length ? organization.projects.map(project => <label key={project.id} className="ai-checkbox"><input type="checkbox" checked={projects.includes(project.id)} onChange={event => setProjects(current => event.target.checked ? [...current, project.id] : current.filter(item => item !== project.id))} /> {project.name}</label>) : <p className="field-help">Create a project first.</p>)}</fieldset>
      <label>Expires after<select value={days} onChange={event => setDays(Number(event.target.value))}>{[7, 30, 90, 180, 365].map(value => <option key={value} value={value}>{value} days</option>)}</select></label>
      <div className="explore-two"><button className="primary-button" type="submit" disabled={!name.trim() || !scopes.length || (restrict && !projects.length)}>Create token</button><button type="button" className="secondary-button" onClick={() => setCreating(false)}>Cancel</button></div>
    </form>}
    {error && <div className="inline-error" role="alert">{error}</div>}
    {tokens.length ? <ul className="token-list">{tokens.map(token => <li key={token.id} className={token.active ? '' : 'inactive'}>
      <div className="token-head">{token.client_kind === 'desktop' ? <Monitor size={16} /> : <KeyRound size={16} />}<strong>{token.client_kind === 'desktop' ? `Desktop app · ${token.name}` : token.name}</strong><span className="status-pill">{kindLabels[token.client_kind]}</span><span className={token.active ? 'authority-badge active' : 'authority-badge inactive'}>{token.revoked_at ? 'Revoked' : token.active ? 'Active' : 'Expired'}</span></div>
      <p className="typed-muted">Scopes: {token.scopes.join(', ')} · {projectNames(token.project_ids)} · Expires {formatDateTime(token.expires_at)} · {token.last_used_at ? `Last used ${formatDateTime(token.last_used_at)}` : 'Never used'}</p>
      <div className="typed-actions"><button className="secondary-button" aria-expanded={logFor === token.id} onClick={() => setLogFor(logFor === token.id ? null : token.id)}>Access log</button>{token.active && <button className="delete-button" onClick={() => void revoke(token)}>Revoke</button>}</div>
      {logFor === token.id && <AccessLog token={token} />}
    </li>)}</ul> : <p className="explore-empty">No access tokens yet.</p>}
  </section>
}

function Appearance({ theme, onTheme }: { theme: ThemeChoice; onTheme: (value: ThemeChoice) => void }) {
  const options: [ThemeChoice, string, typeof Sun][] = [['light', 'Light', Sun], ['dark', 'Dark', Moon], ['system', 'Match system', Monitor]]
  return <section className="explore-create" aria-labelledby="appearance-title"><div className="section-kicker">APPEARANCE</div><h3 id="appearance-title">Theme</h3><p>Light is the default. “Match system” follows your operating system setting. The choice is stored in this browser.</p>
    <div className="explore-switch" role="radiogroup" aria-label="Theme">{options.map(([value, text, Icon]) => <button key={value} role="radio" aria-checked={theme === value} className={theme === value ? 'active' : ''} onClick={() => onTheme(value)}><Icon size={16} /> {text}</button>)}</div></section>
}

export function SettingsView({ section, aiSettings, onAIChanged, organization, theme, onTheme, notify }: {
  section: string | null; aiSettings: AIConfig | null; onAIChanged: (value: AIConfig) => void; organization: Organization
  theme: ThemeChoice; onTheme: (value: ThemeChoice) => void; notify: (text: string) => void
}) {
  useEffect(() => { if (section) document.getElementById(`settings-${section}`)?.scrollIntoView({ block: 'start' }) }, [section])
  return <div className="explore-stack settings-view">
    <div id="settings-appearance"><Appearance theme={theme} onTheme={onTheme} /></div>
    <div id="settings-tokens"><TokensPanel organization={organization} notify={notify} /></div>
    <div id="settings-ai"><AISettings settings={aiSettings} onChanged={onAIChanged} /></div>
  </div>
}
