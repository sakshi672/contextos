import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { bridge, insideDesktop, type Packet, type Preview, type Resume as ResumeData, type SearchItem, type ShortcutAction, type Status } from './bridge'
import { packetMarkdown } from './markdown'
import { scan } from './secretScan'
import { applyTheme, type ThemeChoice } from '../../src/theme'

type Mode = 'recall' | 'remember' | 'resume' | 'compile' | 'settings'
const MODES: [Mode, string][] = [['recall', 'Recall'], ['remember', 'Remember'], ['resume', 'Resume'], ['compile', 'Compile'], ['settings', 'Settings']]
const LABELS: Record<string, string> = { superseded: 'Superseded', outdated: 'Outdated', historical: 'Historical', unconfirmed: 'Unconfirmed' }
const ACTIONS: [ShortcutAction, string][] = [['palette', 'Open palette'], ['remember', 'Remember'], ['recall', 'Recall'], ['resume', 'Resume'], ['compile', 'Compile context']]

function StatusBar({ status, error }: { status: Status | null; error: string }) {
  const text = !insideDesktop() ? 'Preview only: run inside the desktop app' : !status ? 'Checking connection…'
    : !status.paired ? 'Not paired' : status.connected ? `Connected as ${status.email} · ${status.device_name}` : `Not connected: ${status.problem ?? 'server unreachable'}`
  const tone = status?.connected ? 'ok' : 'warn'
  return <div className={`status-bar ${tone}`} role="status">
    <span className="status-dot" aria-hidden="true" />{text}
    {status?.private_mode && <span className="private-chip">Private mode: capture paused</span>}
    {status?.shortcut_errors.map(message => <span key={message} className="shortcut-error" role="alert">{message}</span>)}
    {error && <span className="shortcut-error" role="alert">{error}</span>}
  </div>
}

function Recall({ onError }: { onError: (text: string) => void }) {
  const [query, setQuery] = useState('')
  const [items, setItems] = useState<SearchItem[]>([])
  const [active, setActive] = useState(0)
  const [preview, setPreview] = useState<Preview | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => { input.current?.focus() }, [])
  useEffect(() => {
    if (!query.trim()) { setItems([]); return }
    let live = true
    const timer = window.setTimeout(() => {
      bridge.search(query).then(result => { if (live) { setItems(result.items); setActive(0); onError('') } }).catch(cause => { if (live) onError(cause.message) })
    }, 160)
    return () => { live = false; window.clearTimeout(timer) }
  }, [query, onError])
  const open = useCallback((item: { id: string } | undefined) => {
    if (!item) return
    bridge.getMemory(item.id).then(setPreview).catch(cause => onError(cause.message))
  }, [onError])
  function keys(event: KeyboardEvent) {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive(value => Math.min(items.length - 1, value + 1)) }
    if (event.key === 'ArrowUp') { event.preventDefault(); setActive(value => Math.max(0, value - 1)) }
    if (event.key === 'Enter') { event.preventDefault(); open(items[active]) }
  }
  return <div className="recall">
    <div className="recall-main">
      <input ref={input} className="palette-input" aria-label="Search your memories" placeholder="Search anything you remember…" value={query} onChange={event => setQuery(event.target.value)} onKeyDown={keys} />
      <ul className="results" role="listbox" aria-label="Results">
        {items.map((item, index) => <li key={item.id} role="option" aria-selected={index === active} className={index === active ? 'active' : ''} onMouseEnter={() => setActive(index)} onClick={() => open(item)}>
          <strong>{item.title}</strong>
          <span className="meta">{item.kind.replace('_', ' ')} · {new Date(item.captured_at).toLocaleDateString()}{item.page_number ? ` · p. ${item.page_number}` : ''}{item.status_labels?.map(label => <em key={label} className="label">{LABELS[label] ?? label}</em>)}</span>
          {item.snippet && <span className="snippet">{item.snippet}</span>}
        </li>)}
        {query.trim() && !items.length && <li className="empty">No matching memories.</li>}
      </ul>
      <p className="hint">↑ ↓ to move · Enter to preview · Ctrl+Tab to switch mode · Esc to hide</p>
    </div>
    {preview && <aside className="preview" aria-label="Memory preview">
      <div className="preview-head"><h2>{preview.title}</h2><button className="ghost" aria-label="Close preview" onClick={() => setPreview(null)}>×</button></div>
      {preview.status_labels?.map(label => <em key={label} className="label">{LABELS[label] ?? label}</em>)}
      <p className="preview-text">{preview.preview || preview.user_note || 'No saved text.'}{preview.preview_truncated ? '…' : ''}</p>
      <div className="preview-actions">
        <button onClick={() => void bridge.copy(preview.preview).catch(cause => onError(cause.message))}>Copy text</button>
        {preview.source_uri && <button onClick={() => void bridge.openUrl(preview.source_uri!).catch(cause => onError(cause.message))}>Open source</button>}
      </div>
      {preview.related.length > 0 && <><h3>Related</h3><ul className="related">{preview.related.map(item => <li key={item.id}><button className="link" onClick={() => open(item)}>{item.title}</button> <span className="meta">{item.relation_type.replace('_', ' ')} ({item.direction})</span></li>)}</ul></>}
    </aside>}
  </div>
}

function Remember({ status, onError, onSaved }: { status: Status | null; onError: (text: string) => void; onSaved: (text: string) => void }) {
  const [text, setText] = useState('')
  const [title, setTitle] = useState('')
  const area = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { area.current?.focus() }, [])
  const paused = Boolean(status?.private_mode)
  async function save() {
    try { await bridge.captureText(text, title); setText(''); setTitle(''); onSaved('Saved to your library') }
    catch (cause) { onError(cause instanceof Error ? cause.message : 'Could not save.') }
  }
  return <form className="remember" onSubmit={event => { event.preventDefault(); void save() }}>
    {paused && <p className="notice">Private mode is on. Turn it off in Settings or the tray menu to save.</p>}
    <label>Text to remember<textarea ref={area} value={text} maxLength={200000} onChange={event => setText(event.target.value)} placeholder="Type a note or paste text you copied yourself" onKeyDown={event => { if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); void save() } }} /></label>
    <label>Title (optional)<input value={title} maxLength={240} onChange={event => setTitle(event.target.value)} /></label>
    <p className="hint">Only what you type or paste here is saved. Context OS does not read your clipboard or screen. Ctrl+Enter saves.</p>
    <button className="primary" type="submit" disabled={paused || !text.trim()}>Save memory</button>
  </form>
}

const list = (value: string) => value.split('\n').map(line => line.trim()).filter(Boolean)

function Resume({ status, onError, onSaved }: { status: Status | null; onError: (text: string) => void; onSaved: (text: string) => void }) {
  const [data, setData] = useState<ResumeData | null>(null)
  const [form, setForm] = useState(false)
  const [objective, setObjective] = useState('')
  const [reason, setReason] = useState('task_switch')
  const [done, setDone] = useState('')
  const [next, setNext] = useState('')
  const [questions, setQuestions] = useState('')
  const load = useCallback(() => { bridge.resume().then(setData).catch(cause => onError(cause.message)) }, [onError])
  useEffect(load, [load])
  async function save() {
    try { await bridge.checkpoint(objective, reason, list(done), list(next), list(questions)); setForm(false); setObjective(''); setDone(''); setNext(''); setQuestions(''); onSaved('Checkpoint saved'); load() }
    catch (cause) { onError(cause instanceof Error ? cause.message : 'Could not save.') }
  }
  const block = (title: string, items: { text: string; why?: string; source: { type: string; title: string } }[]) => items.length > 0 &&
    <section><h3>{title}</h3><ul>{items.map((item, index) => <li key={index}>{item.text}{item.why ? <span className="meta"> · {item.why}</span> : null} <span className="meta">[{item.source.type === 'session' ? 'checkpoint' : item.source.title}]</span></li>)}</ul></section>
  return <div className="resume">
    <div className="preview-actions"><button className="primary" disabled={Boolean(status?.private_mode)} onClick={() => setForm(value => !value)}>{form ? 'Cancel' : 'Save a checkpoint'}</button><button onClick={load}>Refresh</button></div>
    {form && <form className="remember" onSubmit={event => { event.preventDefault(); void save() }}>
      <label>What are you working on?<input autoFocus value={objective} maxLength={2000} onChange={event => setObjective(event.target.value)} /></label>
      <label>Why are you stopping?<select value={reason} onChange={event => setReason(event.target.value)}><option value="meeting">Meeting</option><option value="task_switch">Switching tasks</option><option value="break">Break</option><option value="end_of_day">End of the day</option><option value="project_switch">Switching projects</option><option value="other">Other</option></select></label>
      <label>Done so far (one per line)<textarea value={done} onChange={event => setDone(event.target.value)} /></label>
      <label>Next steps (one per line)<textarea value={next} onChange={event => setNext(event.target.value)} /></label>
      <label>Open questions (one per line)<textarea value={questions} onChange={event => setQuestions(event.target.value)} /></label>
      <button className="primary" type="submit" disabled={!objective.trim()}>Save checkpoint</button>
    </form>}
    {data ? <div className="packet">
      <h2>{data.working_on.text}</h2>
      <p className="hint">{data.working_on.project ?? 'No project'} · {data.working_on.ended_at ? `stopped ${new Date(data.working_on.ended_at).toLocaleString()}` : 'still open'}. {data.note}</p>
      {block('Why', data.why)}{block('Done', data.completed)}{block('Problem', data.problems)}{block('Decisions', data.decisions)}{block('Still unresolved', data.unresolved)}{block('Next steps', data.next_steps)}
      {data.resources.length > 0 && <section><h3>Resources</h3><ul>{data.resources.map((item, index) => <li key={index}>{item.openable ? <button className="link" onClick={() => void bridge.openUrl(item.value).catch(cause => onError(cause.message))}>{item.title}</button> : <span>{item.title} <span className="meta">({item.kind})</span></span>}</li>)}</ul></section>}
    </div> : <p className="empty">No work sessions yet.</p>}
  </div>
}

function Compile({ onError, onSaved }: { onError: (text: string) => void; onSaved: (text: string) => void }) {
  const [objective, setObjective] = useState('')
  const [mode, setMode] = useState<'quick' | 'balanced' | 'deep'>('quick')
  const [packet, setPacket] = useState<Packet | null>(null)
  const [approved, setApproved] = useState(false)
  const [busy, setBusy] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => { field.current?.focus() }, [])
  const markdown = packet ? packetMarkdown(packet) : ''
  const findings = packet ? scan(markdown) : []
  async function compile() {
    setBusy(true); setApproved(false)
    try { setPacket(await bridge.compile(objective, mode)) } catch (cause) { onError(cause instanceof Error ? cause.message : 'Could not compile.') } finally { setBusy(false) }
  }
  return <div className="compile">
    <form className="compile-form" onSubmit={event => { event.preventDefault(); void compile() }}>
      <input ref={field} className="palette-input" aria-label="Objective" placeholder="What are you about to do?" value={objective} maxLength={2000} onChange={event => setObjective(event.target.value)} />
      <select aria-label="Depth" value={mode} onChange={event => setMode(event.target.value as 'quick' | 'balanced' | 'deep')}><option value="quick">Quick</option><option value="balanced">Balanced</option><option value="deep">Deep</option></select>
      <button className="primary" type="submit" disabled={busy || !objective.trim()}>{busy ? 'Compiling…' : 'Compile'}</button>
    </form>
    {packet && <div className="packet">
      <p className="hint">About {packet.estimated_tokens} of {packet.token_budget} tokens. Review below; edit or remove items in the dashboard's Context packets view.</p>
      {packet.sections.length ? packet.sections.map(section => <section key={section.key}><h3>{section.title}</h3><ul>{section.items.map(item => <li key={item.id}><span>{item.text}</span><span className="meta">{item.title} · {item.reason}</span></li>)}</ul></section>) : <p className="empty">Nothing matched. Try other words.</p>}
      {findings.length > 0 && <p className="notice" role="alert">Possible secrets: {findings.join(', ')}. Redact them in the dashboard before copying.</p>}
      <label className="approve"><input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} /> I reviewed this packet and want to copy it</label>
      <button className="primary" disabled={!approved || findings.length > 0 || !packet.sections.length} onClick={() => void bridge.copy(markdown).then(() => onSaved('Copied as Markdown')).catch(cause => onError(cause.message))}>Copy as Markdown</button>
    </div>}
  </div>
}

function SettingsPanel({ status, refresh, onError, onSaved }: { status: Status | null; refresh: (value?: Status) => void; onError: (text: string) => void; onSaved: (text: string) => void }) {
  const [baseUrl, setBaseUrl] = useState(status?.base_url ?? 'http://127.0.0.1:8766')
  const [code, setCode] = useState('')
  const [device, setDevice] = useState('My Windows PC')
  const [excluded, setExcluded] = useState((status?.excluded_apps ?? []).join('\n'))
  const [theme, setTheme] = useState<ThemeChoice>(() => (localStorage.getItem('contextos-theme') as ThemeChoice) || 'system')
  const shortcutFor = (action: ShortcutAction) => status?.shortcuts.find(([name]) => name.toLowerCase() === action)?.[1] ?? ''
  const run = (promise: Promise<Status | unknown>, message: string) => promise.then(value => { if (value && typeof value === 'object' && 'paired' in (value as object)) refresh(value as Status); else refresh(); onSaved(message) }).catch(cause => onError(cause.message))
  return <div className="settings">
    {status?.paired ? <section><h3>This device</h3><p>{status.device_name} · {status.email} · {status.base_url}</p><button onClick={() => void run(bridge.unpair(), 'Unpaired and revoked')}>Unpair</button></section>
      : <form onSubmit={event => { event.preventDefault(); void run(bridge.pair(baseUrl, code, device), 'Paired') }}><h3>Pair with your account</h3>
        <p className="hint">In the web app open Settings → Access tokens → Pair desktop app, then enter the one-time code here. The credential is stored in Windows Credential Manager.</p>
        <label>Server<input value={baseUrl} onChange={event => setBaseUrl(event.target.value)} /></label>
        <label>Pairing code<input value={code} onChange={event => setCode(event.target.value)} autoComplete="off" /></label>
        <label>Device name<input value={device} maxLength={120} onChange={event => setDevice(event.target.value)} /></label>
        <button className="primary" type="submit" disabled={!code.trim() || !device.trim()}>Pair</button></form>}
    <section><h3>Privacy</h3>
      <label className="check"><input type="checkbox" checked={Boolean(status?.private_mode)} onChange={event => void run(bridge.setPrivateMode(event.target.checked), event.target.checked ? 'Private mode on' : 'Private mode off')} /> Private mode (pause all capture)</label>
      <label>Never use these apps as capture context (one per line)<textarea value={excluded} onChange={event => setExcluded(event.target.value)} /></label>
      <button onClick={() => void run(bridge.setExcludedApps(excluded.split('\n')), 'Exclusion list saved')}>Save exclusions</button></section>
    <section><h3>Shortcuts</h3>{ACTIONS.map(([action, label]) => <ShortcutRow key={action} label={label} current={shortcutFor(action)} onSave={value => void run(bridge.setShortcut(action, value), 'Shortcut updated')} />)}</section>
    <section><h3>Startup and appearance</h3>
      <label className="check"><input type="checkbox" checked={Boolean(status?.autostart)} onChange={event => void run(bridge.setAutostart(event.target.checked), 'Startup setting saved')} /> Start Context OS when I sign in to Windows</label>
      <label>Theme<select value={theme} onChange={event => { const value = event.target.value as ThemeChoice; setTheme(value); localStorage.setItem('contextos-theme', value); applyTheme(value) }}><option value="system">Match system</option><option value="light">Light</option><option value="dark">Dark</option></select></label></section>
  </div>
}

function ShortcutRow({ label, current, onSave }: { label: string; current: string; onSave: (value: string) => void }) {
  const [value, setValue] = useState(current)
  useEffect(() => setValue(current), [current])
  return <div className="shortcut-row"><span>{label}</span><input aria-label={`${label} shortcut`} value={value} onChange={event => setValue(event.target.value)} /><button disabled={!value.trim() || value === current} onClick={() => onSave(value.trim())}>Save</button></div>
}

export function Palette() {
  const [mode, setMode] = useState<Mode>('recall')
  const [status, setStatus] = useState<Status | null>(null)
  const [error, setError] = useState('')
  const [toast, setToast] = useState('')
  const refresh = useCallback((value?: Status) => {
    if (value) { setStatus(value); return }
    if (insideDesktop()) bridge.status().then(setStatus).catch(cause => setError(cause.message))
  }, [])
  useEffect(() => {
    refresh()
    window.__contextosSetMode = (next: string) => { if (MODES.some(([value]) => value === next)) setMode(next as Mode); refresh() }
  }, [refresh])
  useEffect(() => { if (!toast) return; const timer = window.setTimeout(() => setToast(''), 2400); return () => window.clearTimeout(timer) }, [toast])
  const onError = useCallback((text: string) => setError(text), [])
  function keys(event: KeyboardEvent) {
    if (event.key === 'Escape') { event.preventDefault(); void bridge.hide().catch(() => undefined) }
    if (event.key === 'Tab' && event.ctrlKey) {
      event.preventDefault()
      const index = MODES.findIndex(([value]) => value === mode)
      setMode(MODES[(index + (event.shiftKey ? MODES.length - 1 : 1)) % MODES.length][0])
    }
  }
  return <div className="palette" onKeyDown={keys}>
    <nav className="modes" role="tablist" aria-label="Palette mode">{MODES.map(([value, label]) => <button key={value} role="tab" aria-selected={mode === value} className={mode === value ? 'active' : ''} onClick={() => setMode(value)}>{label}</button>)}<span className="mode-hint">Ctrl+Tab</span></nav>
    <main className="palette-body">
      {mode === 'recall' && <Recall onError={onError} />}
      {mode === 'remember' && <Remember status={status} onError={onError} onSaved={setToast} />}
      {mode === 'resume' && <Resume status={status} onError={onError} onSaved={setToast} />}
      {mode === 'compile' && <Compile onError={onError} onSaved={setToast} />}
      {mode === 'settings' && <SettingsPanel status={status} refresh={refresh} onError={onError} onSaved={text => { setError(''); setToast(text) }} />}
    </main>
    <StatusBar status={status} error={error} />
    {toast && <div className="toast" role="status">{toast}</div>}
  </div>
}
