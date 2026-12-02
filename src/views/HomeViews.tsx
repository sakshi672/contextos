import { useEffect, useState } from 'react'
import { AlertCircle, ArrowRight, CheckCircle2, FileText, History, Inbox, Layers, Link2, ListChecks, Scale } from 'lucide-react'
import { api } from '../api'
import { SuggestionPanel } from '../SuggestionPanel'
import { formatDate, fromStored, kindLabel, memoryStatus, memoryTypeLabels, type Memory, type StoredMemory } from '../lib/memory'
import { navigate } from '../router'
import { TypeBadge } from './MemoryListView'
import type { CaptureAction } from './MemoryListView'

type Counts = { memories: number; attention: number; proposals: number; open: number }
type Page = { items: StoredMemory[]; total: number }

async function total(path: string) {
  return (await api<{ total: number }>(path)).total
}

function useCounts(refreshKey: number) {
  const [counts, setCounts] = useState<Counts | null>(null)
  const [recent, setRecent] = useState<Memory[]>([])
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    Promise.all([
      api<Page>('/memories?limit=5'), total('/memories?limit=1&status=attention'),
      total('/decisions?status=proposed&limit=1'), total('/corrections?confirmation=proposed&limit=1'),
      total('/preferences?confirmation=proposed&limit=1'),
      ...(['question', 'assumption', 'task'] as const).map(type => total(`/memories?limit=1&memory_type=${type}`)),
    ]).then(([page, attention, decisions, corrections, preferences, questions, assumptions, tasks]) => {
      if (!live) return
      const list = page as Page
      setRecent(list.items.map(fromStored))
      setCounts({ memories: list.total, attention: attention as number,
        proposals: (decisions as number) + (corrections as number) + (preferences as number),
        open: (questions as number) + (assumptions as number) + (tasks as number) })
    }).catch(cause => { if (live) setError(cause instanceof Error ? cause.message : 'Could not load your overview.') })
    return () => { live = false }
  }, [refreshKey])
  return { counts, recent, error }
}

type LatestSession = { id: string; objective: string; project_id: string | null; project_name: string | null; started_at: string; ended_at: string | null; next_step_count: number }

function ResumeCard({ refreshKey }: { refreshKey: number }) {
  const [latest, setLatest] = useState<LatestSession | null>(null)
  useEffect(() => {
    let live = true
    // Prefer the most recent unfinished session; otherwise the most recent one.
    api<{ items: LatestSession[] }>('/sessions?status=open&limit=1')
      .then(open => open.items.length ? open : api<{ items: LatestSession[] }>('/sessions?limit=1'))
      .then(value => { if (live) setLatest(value.items[0] ?? null) }).catch(() => { if (live) setLatest(null) })
    return () => { live = false }
  }, [refreshKey])
  if (!latest) return null
  return <button className="resume-banner" onClick={() => navigate('resume', latest.project_id)}>
    <History size={18} /><span><strong>Resume {latest.project_name ?? latest.objective}</strong><small>{latest.objective} · {latest.ended_at ? 'stopped' : 'started'} {formatDate(latest.ended_at ?? latest.started_at)} · {latest.next_step_count} next steps</small></span><ArrowRight size={16} />
  </button>
}

export function HomeView({ refreshKey, onOpen, onCapture }: { refreshKey: number; onOpen: (id: string) => void; onCapture: (action: CaptureAction) => void }) {
  const { counts, recent, error } = useCounts(refreshKey)
  const tiles: [string, number | undefined, string, () => void, typeof Inbox][] = [
    ['Memories saved', counts?.memories, 'Open library', () => navigate('memories'), FileText],
    ['Need attention', counts?.attention, 'Open inbox', () => navigate('inbox'), AlertCircle],
    ['Awaiting confirmation', counts?.proposals, 'Review proposals', () => navigate('inbox'), CheckCircle2],
    ['Questions, assumptions, tasks', counts?.open, 'Browse them', () => navigate('memories'), ListChecks],
  ]
  return <div className="explore-stack home-view">
    {error && <div className="inline-error" role="alert">{error}</div>}
    <ResumeCard refreshKey={refreshKey} />
    <div className="home-tiles">{tiles.map(([title, value, action, go, Icon]) => <button key={title} className="home-tile" onClick={go}><Icon size={18} /><span className="home-tile-value">{value ?? '—'}</span><span className="home-tile-title">{title}</span><span className="home-tile-action">{action} <ArrowRight size={14} /></span></button>)}</div>
    <div className="home-columns">
      <section className="explore-create"><div className="section-kicker">RECENTLY SAVED</div><h3>Pick up where you left off</h3>
        {recent.length ? <div className="memory-list compact">{recent.map(item => <button className="memory-row" key={item.id} onClick={() => onOpen(item.id)}><span className={`memory-icon ${item.kind}`}>{['link', 'web_page'].includes(item.kind) ? <Link2 size={16} /> : <FileText size={16} />}</span><span className="memory-copy"><span className="memory-title">{item.title} <TypeBadge item={item} /></span><span className="memory-subline">{kindLabel(item.kind)}<span className="subline-dot">·</span>{memoryStatus(item)}</span></span><span className="memory-date">{formatDate(item.captured_at)}</span></button>)}</div>
          : counts && <p className="explore-empty">Nothing saved yet.</p>}
      </section>
      <section className="explore-create"><div className="section-kicker">CAPTURE</div><h3>Save something</h3>
        <div className="home-actions"><button className="secondary-button" onClick={() => onCapture('link')}><Link2 size={16} /> Save a link</button><button className="secondary-button" onClick={() => onCapture('note')}><FileText size={16} /> Write a note</button><button className="secondary-button" onClick={() => navigate('decisions')}><Scale size={16} /> Record a decision</button><button className="secondary-button" onClick={() => navigate('corrections')}><CheckCircle2 size={16} /> Record a correction</button><button className="secondary-button" onClick={() => navigate('packets')}><Layers size={16} /> Compile context</button></div>
        <p className="field-help">Not built yet: the privacy center. They will appear here when they exist.</p>
      </section>
    </div>
  </div>
}

type Proposal = { id: string; title: string; kind: 'decisions' | 'corrections' | 'preferences'; origin: string }

export function InboxView({ refreshKey, aiEnabled, onOpen }: { refreshKey: number; aiEnabled: boolean; onOpen: (id: string, page?: number | null) => void }) {
  const [attention, setAttention] = useState<Memory[] | null>(null)
  const [proposals, setProposals] = useState<Proposal[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    api<Page>('/memories?status=attention&limit=50').then(value => { if (live) setAttention(value.items.map(fromStored)) }).catch(cause => { if (live) setError(cause.message) })
    Promise.all([
      api<{ items: (StoredMemory & { details: { origin: string } })[] }>('/decisions?status=proposed&limit=50'),
      api<{ items: (StoredMemory & { details: { origin: string } })[] }>('/corrections?confirmation=proposed&limit=50'),
      api<{ items: (StoredMemory & { details: { origin: string } })[] }>('/preferences?confirmation=proposed&limit=50'),
    ]).then(([decisions, corrections, preferences]) => {
      if (!live) return
      const map = (kind: Proposal['kind'], rows: typeof decisions.items) => rows.map(row => ({ id: row.id, title: row.title, kind, origin: row.details.origin }))
      setProposals([...map('decisions', decisions.items), ...map('corrections', corrections.items), ...map('preferences', preferences.items)])
    }).catch(cause => { if (live) setError(cause.message) })
    return () => { live = false }
  }, [refreshKey])
  return <div className="explore-stack inbox-view">
    {error && <div className="inline-error" role="alert">{error}</div>}
    <section className="explore-create"><div className="section-kicker">PROCESSING</div><h3>Still processing or failed</h3>
      {attention === null ? <p className="field-help">Loading…</p> : attention.length ? <div className="memory-list compact">{attention.map(item => <button className="memory-row" key={item.id} onClick={() => onOpen(item.id)}><span className={`memory-icon ${item.kind}`}><FileText size={16} /></span><span className="memory-copy"><span className="memory-title">{item.title}</span><span className="memory-subline">{kindLabel(item.kind)}<span className="subline-dot">·</span>{item.status}{item.capture_reason ? ` · ${item.capture_reason.replaceAll('_', ' ')}` : ''}</span></span><ArrowRight size={16} className="row-arrow" /></button>)}</div> : <p className="explore-empty">Nothing is waiting. Every upload and fetch has finished.</p>}
    </section>
    <section className="explore-create"><div className="section-kicker">AWAITING YOUR CONFIRMATION</div><h3>Proposed decisions, corrections, and preferences</h3>
      {proposals === null ? <p className="field-help">Loading…</p> : proposals.length ? <ul className="proposal-list">{proposals.map(item => <li key={item.id}><span className="proposal-label">{item.origin === 'reviewed_ai' ? 'AI proposal' : 'Proposed'}</span><span className="status-pill">{memoryTypeLabels[item.kind.slice(0, -1) as 'decision']}</span><button className="link-button" onClick={() => onOpen(item.id)}>{item.title}</button><button className="text-action" onClick={() => navigate(item.kind)}>Review <ArrowRight size={14} /></button></li>)}</ul> : <p className="explore-empty">No proposals are waiting for confirmation.</p>}
    </section>
    {aiEnabled ? <SuggestionPanel onOpen={onOpen} /> : <p className="field-help">AI suggestions appear here when Intelligent Memory is enabled in Settings.</p>}
  </div>
}
