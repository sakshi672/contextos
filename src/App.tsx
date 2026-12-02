import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import {
  ArrowRight, BookOpen, Check, CheckCircle2, ChevronDown, Clock3, Compass, FileText, FolderKanban, GitBranch,
  History, Home, Inbox, Layers, Link2, ShieldCheck, Menu, Plus, Scale, Search, Settings, SlidersHorizontal, Sparkles,
} from 'lucide-react'
import { api, type Session } from './api'
import { type AIConfig } from './AISettings'
import { AssistPanel } from './AssistPanel'
import { useCapture } from './components/Capture'
import { MemoryDetail } from './components/MemoryDetail'
import { ConnectionsView, ProjectOverview, TimelineView } from './Exploration'
import { useMemoryList } from './hooks/useMemoryList'
import { OrganizationView, emptyOrganization, type Organization, type OrgEntity } from './Organization'
import { navigate, useRoute, type RouteName } from './router'
import { SuggestionPanel } from './SuggestionPanel'
import { useTheme } from './theme'
import { DecisionsView } from './views/DecisionsView'
import { PacketsView } from './views/PacketsView'
import { ResumeView, SessionsView } from './views/SessionsViews'
import { CheckpointForm } from './components/CheckpointForm'
import { HomeView, InboxView } from './views/HomeViews'
import { MemoryListView, type CaptureAction } from './views/MemoryListView'
import { CorrectionsView, PreferencesView } from './views/RulesViews'
import { SettingsView } from './views/SettingsView'
import { PrivacyView } from './views/PrivacyView'

const HEADINGS: Record<RouteName, [ReactNode, string, string]> = {
  home: [<>Good things are worth<br /><em>remembering.</em></>, 'An overview of what you saved and what needs you.', 'Home'],
  inbox: [<>Things waiting<br /><em>for you.</em></>, 'Processing that needs attention and proposals awaiting your confirmation.', 'Inbox'],
  memories: [<>Everything you<br /><em>saved.</em></>, 'Everything you save, ready when you need it.', 'Memories'],
  search: [<>Find what matters<br /><em>again.</em></>, 'Search titles, notes, sources, and saved text.', 'Search'],
  projects: [<>Keep ideas<br /><em>connected.</em></>, 'Projects, collections, and tags give your memories a home.', 'Projects'],
  graph: [<>Follow the<br /><em>connections.</em></>, 'Make the relationships between memories visible.', 'Graph'],
  timeline: [<>See how ideas<br /><em>unfold.</em></>, 'Explore what you saved and when.', 'Timeline'],
  decisions: [<>Remember what<br /><em>you decided.</em></>, 'Decisions with their reasoning, alternatives, and history.', 'Decisions'],
  corrections: [<>Correct once,<br /><em>reuse the lesson.</em></>, 'Corrections you have made, with where and when they apply.', 'Corrections'],
  preferences: [<>Your way of<br /><em>working.</em></>, 'Preferences you have approved, with scopes and dates.', 'Preferences'],
  packets: [<>Bring your context<br /><em>with you.</em></>, 'Compile reviewed, cited context to paste into an AI assistant or document.', 'Context packets'],
  sessions: [<>Pick up where<br /><em>you left off.</em></>, 'Checkpoints you saved before meetings, breaks, and switches.', 'Work sessions'],
  resume: [<>Resume the task,<br /><em>not just the tabs.</em></>, 'Rebuilt from your last checkpoint and what changed since.', 'Resume'],
  privacy: [<>What you keep,<br /><em>what you share.</em></>, 'What is stored, what left Context OS, and who has access.', 'Privacy center'],
  settings: [<>Your memory,<br /><em>your choice.</em></>, 'Appearance, access tokens, and Intelligent Memory.', 'Settings'],
}

type NavItem = [RouteName, string, typeof Home, string?]
const NAV: [string, NavItem[]][] = [
  ['WORKSPACE', [['home', 'Home', Home], ['inbox', 'Inbox', Inbox], ['memories', 'Memories', Compass], ['search', 'Search', Search, '⌘ K'], ['sessions', 'Work sessions', History], ['packets', 'Context packets', Layers]]],
  ['KNOWLEDGE', [['decisions', 'Decisions', Scale], ['corrections', 'Corrections', CheckCircle2], ['preferences', 'Preferences', SlidersHorizontal]]],
  ['EXPLORE', [['projects', 'Projects', FolderKanban], ['graph', 'Graph', GitBranch], ['timeline', 'Timeline', Clock3]]],
]

function App({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const route = useRoute()
  const [theme, setTheme] = useTheme()
  const [aiSettings, setAISettings] = useState<AIConfig | null>(null)
  const [organization, setOrganization] = useState<Organization>(emptyOrganization)
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    const id = new URLSearchParams(window.location.search).get('memory')
    return id && /^[0-9a-f-]{36}$/i.test(id) ? id : null
  })
  const [targetPage, setTargetPage] = useState<number | null>(null)
  const [projectRevision, setProjectRevision] = useState(0)
  const [refreshKey, setRefreshKey] = useState(0)
  const [toast, setToast] = useState('')
  const [shellError, setShellError] = useState('')
  const [mobileNav, setMobileNav] = useState(false)
  // undefined: closed; otherwise the project to preselect ('' for none).
  const [checkpointFor, setCheckpointFor] = useState<string | undefined>(undefined)
  useEffect(() => {
    const onCheckpoint = (event: Event) => setCheckpointFor((event as CustomEvent<string | undefined>).detail ?? '')
    window.addEventListener('contextos:checkpoint', onCheckpoint)
    return () => window.removeEventListener('contextos:checkpoint', onCheckpoint)
  }, [])
  const searchRef = useRef<HTMLInputElement>(null)
  const listMode = route.name === 'memories' || route.name === 'search' ? route.name : null
  const list = useMemoryList(listMode, Boolean(aiSettings?.enabled))

  const refreshOrganization = useCallback(async () => { setOrganization(await api<Organization>('/organization')) }, [])
  useEffect(() => { void refreshOrganization().catch(() => setShellError('Could not load projects, tags, and collections.')) }, [refreshOrganization, route.name])
  useEffect(() => { void api<AIConfig>('/ai/settings').then(setAISettings).catch(() => setAISettings(null)) }, [])
  useEffect(() => { if (!toast) return; const timer = window.setTimeout(() => setToast(''), 3400); return () => window.clearTimeout(timer) }, [toast])

  const changed = useCallback(async () => {
    setRefreshKey(value => value + 1)
    list.setPage(0)
    await list.load(true, 0)
    void refreshOrganization().catch(() => setShellError('Organization could not refresh.'))
  }, [list, refreshOrganization])

  const open = useCallback((id: string, page?: number | null) => { setTargetPage(page ?? null); setSelectedId(id) }, [])
  const preview = list.items.find(item => item.id === selectedId) ?? null
  const capture = useCapture({ onChanged: changed, notify: setToast, fail: message => { list.setError(message); setShellError(message) },
    onSavedSelected: () => setSelectedId(null) })
  const focusSearch = () => window.requestAnimationFrame(() => searchRef.current?.focus())

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); navigate('search'); focusSearch() }
      if (event.key === 'Escape') { capture.closeAll(); setSelectedId(null); setMobileNav(false) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [capture])

  function go(name: RouteName) {
    setSelectedId(null); setMobileNav(false)
    if (name === 'memories') { list.setQuery(''); list.setPage(0) }
    if (name === 'search') { list.setPage(0); focusSearch() }
    navigate(name)
  }
  function runCapture(action: CaptureAction) { setMobileNav(false); capture.run(action) }
  function openScope(entity: OrgEntity, id: string) {
    if (entity === 'projects') { setSelectedId(null); navigate('projects', id); return }
    list.setProjectId(''); list.setTagId(entity === 'tags' ? id : ''); list.setCollectionId(entity === 'collections' ? id : '')
    list.setQuery(''); list.setFilter('all'); list.setPage(0); navigate('search'); focusSearch()
  }

  const [heading, intro, crumb] = HEADINGS[route.name]
  const projectId = route.name === 'projects' ? route.param : null
  let content: ReactNode
  switch (route.name) {
    case 'home': content = <HomeView refreshKey={refreshKey} onOpen={open} onCapture={runCapture} />; break
    case 'inbox': content = <InboxView refreshKey={refreshKey} aiEnabled={Boolean(aiSettings?.enabled)} onOpen={open} />; break
    case 'memories': case 'search': content = <MemoryListView mode={route.name} list={list} organization={organization} searchRef={searchRef} onOpen={open} onCapture={runCapture} />; break
    case 'projects': content = projectId ? <><ProjectOverview projectId={projectId} refreshKey={projectRevision} organization={organization} onOpen={open} onSearch={() => { list.setProjectId(projectId); list.setTagId(''); list.setCollectionId(''); list.setQuery(''); list.setFilter('all'); list.setPage(0); navigate('search') }} />{aiSettings?.enabled && <><SuggestionPanel projectId={projectId} onOpen={open} onChanged={() => { setProjectRevision(value => value + 1); void refreshOrganization() }} /><AssistPanel projectId={projectId} onOpen={open} /></>}</>
      : <OrganizationView data={organization} refresh={refreshOrganization} onScope={openScope} />; break
    case 'graph': content = <ConnectionsView organization={organization} onOpen={open} />; break
    case 'timeline': content = <TimelineView organization={organization} onOpen={open} />; break
    case 'decisions': content = <DecisionsView organization={organization} onOpen={open} notify={setToast} />; break
    case 'corrections': content = <CorrectionsView organization={organization} onOpen={open} notify={setToast} />; break
    case 'preferences': content = <PreferencesView organization={organization} onOpen={open} notify={setToast} />; break
    case 'packets': content = <PacketsView param={route.param} organization={organization} onOpen={open} notify={setToast} />; break
    case 'sessions': content = <SessionsView param={route.param} organization={organization} notify={setToast} onCheckpoint={project => setCheckpointFor(project ?? '')} />; break
    case 'resume': content = <ResumeView projectId={route.param} organization={organization} onOpen={open} notify={setToast} onCheckpoint={project => setCheckpointFor(project ?? '')} />; break
    case 'privacy': content = <PrivacyView email={session.email} aiSettings={aiSettings} onAIChanged={setAISettings} notify={setToast} onAccountDeleted={() => { window.location.hash = ''; window.location.reload() }} />; break
    case 'settings': content = <SettingsView section={route.param} aiSettings={aiSettings} onAIChanged={setAISettings} organization={organization} theme={theme} onTheme={setTheme} notify={setToast} />; break
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`} aria-label="Main navigation">
        <div className="brand"><span className="brand-mark"><span /></span><span>context<span className="brand-os">OS</span></span></div>
        <nav className="sidebar-scroll">
          <div className="workspace-pill"><span className="workspace-avatar">C</span><span className="workspace-name">My workspace</span><ChevronDown size={14} /></div>
          {NAV.map(([group, items], index) => <div key={group}><div className={index ? 'nav-label nav-label-spaced' : 'nav-label'}>{group}</div>
            {items.map(([name, text, Icon, shortcut]) => <button key={name} aria-current={route.name === name ? 'page' : undefined} className={route.name === name ? 'nav-item active' : 'nav-item'} onClick={() => go(name)}><Icon size={18} /> {text}{shortcut && <span className="nav-shortcut">{shortcut}</span>}</button>)}</div>)}
          <div className="sidebar-divider" />
          <div className="nav-label">QUICK CAPTURE</div>
          <button className="nav-item" onClick={() => runCapture('link')}><Link2 size={18} /> Save a link <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" onClick={() => runCapture('webpage')}><Link2 size={18} /> Save webpage <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" onClick={() => runCapture('note')}><FileText size={18} /> Write a note <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" onClick={() => runCapture('snippet')}><FileText size={18} /> Save pasted text <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" disabled={capture.uploading} onClick={() => runCapture('text')}><FileText size={18} /> {capture.uploading ? 'Uploading...' : 'Upload text file'} <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" disabled={capture.uploading} onClick={() => runCapture('image')}><FileText size={18} /> Upload image <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" disabled={capture.uploading} onClick={() => runCapture('pdf')}><FileText size={18} /> Upload PDF <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" disabled={capture.uploading} onClick={() => runCapture('docx')}><FileText size={18} /> Upload DOCX <Plus size={15} className="nav-end" /></button>
          <button className="nav-item" disabled={capture.pairingBusy} onClick={() => { setMobileNav(false); void capture.createPairing() }}><Link2 size={18} /> {capture.pairingBusy ? 'Creating code...' : 'Connect extension'} <ArrowRight size={15} className="nav-end" /></button>
          <div className="sidebar-divider" />
          <div className="nav-label">YOUR DATA</div>
          <a className="nav-item" href="/v1/export" download="contextos-export.zip"><BookOpen size={18} /> Export your data <ArrowRight size={15} className="nav-end" /></a>
          <button className="nav-item" disabled={capture.importing} onClick={() => { setMobileNav(false); capture.importPick() }}><BookOpen size={18} /> {capture.importing ? 'Importing...' : 'Import data'} <Plus size={15} className="nav-end" /></button>
          <button aria-current={route.name === 'privacy' ? 'page' : undefined} className={route.name === 'privacy' ? 'nav-item active' : 'nav-item'} onClick={() => go('privacy')}><ShieldCheck size={18} /> Privacy center</button>
          <button aria-current={route.name === 'settings' ? 'page' : undefined} className={route.name === 'settings' ? 'nav-item active' : 'nav-item'} onClick={() => go('settings')}><Settings size={18} /> Settings</button>
        </nav>
        <div className="sidebar-bottom"><div className="phase-chip"><span className="phase-dot" /> Building the foundation</div><div className="sidebar-footer">A quieter way to remember.</div></div>
      </aside>

      <div className="main-shell">
        <header className="topbar">
          <div className="topbar-left"><button className="icon-button mobile-menu" aria-label="Open menu" onClick={() => setMobileNav(true)}><Menu size={20} /></button><span className="breadcrumb-muted">Workspace</span><span className="breadcrumb-separator">/</span><span className="breadcrumb-current">{crumb}</span></div>
          <div className="topbar-right"><button className="secondary-button topbar-checkpoint" onClick={() => setCheckpointFor(route.name === 'projects' && route.param ? route.param : '')}><History size={15} /> Checkpoint</button><span className="topbar-caption">{session.email}</span><button className="signout-button" onClick={onSignOut}>Sign out</button><div className="top-avatar">{session.email[0]?.toUpperCase()}</div></div>
        </header>
        <main className="page" id="main">
          <div className="page-heading"><div><div className="eyebrow"><span className="eyebrow-dot" /> YOUR KNOWLEDGE, IN ONE PLACE</div><h1>{heading}</h1><p className="page-intro">{intro}</p></div><button className="primary-button heading-save" onClick={() => runCapture('link')}><Plus size={17} /> New memory</button></div>
          {shellError && !listMode && <div className="inline-error" role="alert">{shellError}<button onClick={() => setShellError('')}>Dismiss</button></div>}
          {content}
          <div className="page-footnote"><Sparkles size={14} /> A place for ideas, references, and everything in between.</div>
        </main>
      </div>

      {selectedId && <MemoryDetail key={selectedId} memoryId={selectedId} preview={preview} organization={organization} aiEnabled={Boolean(aiSettings?.enabled)}
        targetPage={targetPage} backLabel={route.name === 'search' ? 'Back to results' : `Back to ${HEADINGS[route.name][2].toLowerCase()}`}
        onOpen={open} onClose={() => setSelectedId(null)} onEdit={item => void capture.openEdit(item)} notify={setToast}
        onDeleted={() => { setSelectedId(null); void changed() }} onChanged={() => { setRefreshKey(value => value + 1); void list.load(true) }}
        refreshOrganization={refreshOrganization} />}
      {checkpointFor !== undefined && <CheckpointForm organization={organization} initialProject={checkpointFor} onClose={() => setCheckpointFor(undefined)} onSaved={saved => { setCheckpointFor(undefined); setToast('Checkpoint saved'); setRefreshKey(value => value + 1); navigate('sessions', saved.id) }} />}
      {capture.elements}
      {toast && <div className="toast" role="status"><Check size={16} /> {toast}</div>}
      {mobileNav && <button className="nav-scrim" aria-label="Close menu" onClick={() => setMobileNav(false)} />}
    </div>
  )
}

export default App
