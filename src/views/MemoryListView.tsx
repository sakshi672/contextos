import type { RefObject } from 'react'
import { ArrowRight, BookOpen, Command, ExternalLink, FileText, Link2, Search, Sparkles } from 'lucide-react'
import type { MemoryList } from '../hooks/useMemoryList'
import type { InterpretedClues } from '../hooks/useMemoryList'
import { PAGE_SIZE, currencyLabels, domain, formatDate, kindLabel, matchReasonText, memoryStatus, memoryTypeLabels,
  statusLabelText, type Filter, type Memory, type Sort } from '../lib/memory'
import type { Organization } from '../Organization'
import type { Currency, MemoryType } from '../memoryModel'

export type CaptureAction = 'link' | 'webpage' | 'note' | 'snippet' | 'pdf' | 'docx' | 'image' | 'text'

const filters: [Filter, string][] = [['all', 'All'], ['web_page', 'Web pages'], ['link', 'Links'], ['note', 'Notes'],
  ['snippet', 'Pasted text'], ['image', 'Images'], ['pdf', 'PDFs'], ['document', 'Files']]

export function TrustLabels({ labels }: { labels?: string[] }) {
  if (!labels?.length) return null
  return <span className="trust-labels">{labels.map(value => <span key={value} className={`trust-label ${value}`}>{statusLabelText[value] ?? value}</span>)}</span>
}

export function TypeBadge({ item }: { item: Memory }) {
  const typed = item.memory_type && item.memory_type !== 'content'
  const old = item.currency && item.currency !== 'current'
  if (!typed && !old) return null
  return <span className="trust-labels">{typed && <span className="type-badge">{memoryTypeLabels[item.memory_type!]}{item.open_state ? ` · ${item.open_state}` : ''}</span>}{old && !item.status_labels?.length && <span className={`trust-label ${item.currency}`}>{currencyLabels[item.currency!]}</span>}</span>
}

function SearchResults({ items, alternatives, matchMode, aiStatus, lowConfidence, clues, onOpen }: { items: Memory[]; alternatives: Memory[]; matchMode: string; aiStatus: string; lowConfidence: boolean; clues: InterpretedClues; onOpen: (id: string, page?: number | null) => void }) {
  if (!items.length) return null
  const hints = [clues.approximate_date && `saved around ${clues.approximate_date}`, clues.source_domain && `source ${clues.source_domain}`, clues.source_type && `${clues.source_type} type`].filter(Boolean)
  return <div className="search-results">
    {hints.length > 0 && <p className="search-guidance">Ranking hints from your words: {hints.join(' · ')}. These do not exclude other results. Image type hints use saved text, not visual matching.</p>}
    {aiStatus === 'limit_reached' || aiStatus === 'provider_error' ? <p className="search-guidance">Semantic search is unavailable right now. Showing keyword results.</p> : lowConfidence ? <p className="search-guidance">These semantic matches are uncertain. Check the source and try another clue.</p> : matchMode === 'some_words' ? <p className="search-guidance">No result matched every word. Showing partial word matches, ranked by strength.</p> : items.length > 1 && <p className="search-guidance">Ranked by match strength. Current, confirmed knowledge ranks above superseded or unconfirmed items, which stay labelled.</p>}
    {items.map(item => <div className="search-result" key={item.id}><button className="search-result-main" onClick={() => onOpen(item.id, item.page_number)}>
      <span className={`memory-icon ${item.kind}`}>{['link', 'web_page'].includes(item.kind) ? <Link2 size={18} /> : <FileText size={18} />}</span>
      <span className="search-result-copy"><strong>{item.title}</strong><span className="search-result-meta">{item.kind.replace('_', ' ')} · {formatDate(item.captured_at)}{item.page_number ? ` · Page ${item.page_number}` : ''}</span>
        <TrustLabels labels={item.status_labels} /><TypeBadge item={item} />
        {item.snippet && <span className="search-snippet">{item.match_reasons?.includes('semantic_passage') && !item.match_reasons.includes('content') && <span className="snippet-kind">Matching passage{item.page_number ? `, page ${item.page_number}` : ''}: </span>}{item.snippet}</span>}
        {!!item.match_reasons?.length && <span className="search-reasons">Matched by {[...new Set(item.match_reasons)].map(reason => matchReasonText[reason] ?? reason).join(', ')}</span>}
        {item.status !== 'ready' && <span className="search-gap">Saved text {item.status === 'pending' || item.status === 'processing' ? 'is still processing' : 'may be incomplete'}.</span>}
      </span><ArrowRight size={16} className="row-arrow" /></button>
      {item.source_url && <a className="search-source" href={item.source_url} target="_blank" rel="noopener noreferrer">Open source <ExternalLink size={13} /></a>}
      {['document', 'pdf', 'image'].includes(item.kind) && <a className="search-source" href={`/v1/uploads/${item.id}/original`}>Open original <ExternalLink size={13} /></a>}
    </div>)}
    {lowConfidence && alternatives.length > 0 && <aside className="search-alternatives"><h3>Check exact-text matches</h3><p>Semantic similarity is weak for this query. These sources ranked highest by saved words.</p><div>{alternatives.map(item => <button key={item.id} onClick={() => onOpen(item.id, item.page_number)}>{item.title}{item.page_number ? ` · page ${item.page_number}` : ''}<ArrowRight size={14} /></button>)}</div></aside>}
  </div>
}

export function MemoryListView({ mode, list, organization, searchRef, onOpen, onCapture }: {
  mode: 'memories' | 'search'; list: MemoryList; organization: Organization; searchRef: RefObject<HTMLInputElement | null>
  onOpen: (id: string, page?: number | null) => void; onCapture: (action: CaptureAction) => void
}) {
  const { items, total, page, setPage, query } = list
  const searching = mode === 'search'
  const blankSearch = searching && !query.trim() && !list.hasSearchFilters && list.memoryType === 'all' && list.currency === 'all'
  return <div className="content-panel">
    <div className="content-header"><div><div className="section-kicker">{searching ? 'FIND A MEMORY' : 'YOUR COLLECTION'}</div><h2>{searching ? 'Search results' : 'All memories'} <span className="item-total">{list.totalIsEstimate ? `${total}+` : total}</span></h2></div><button className="text-action" onClick={() => onCapture('link')}>Add something <ArrowRight size={16} /></button></div>
    <div className="toolbar">
      <div className="search-box"><Search size={19} /><input ref={searchRef} aria-label="Search memories" placeholder="Search anything you remember..." value={query} onChange={event => { list.setQuery(event.target.value); setPage(0) }} /><span className="keycap"><Command size={12} /> K</span></div>
      <div className="filters" role="group" aria-label="Source type">{filters.map(([value, text]) => <button key={value} aria-pressed={list.filter === value} className={list.filter === value ? 'filter active' : 'filter'} onClick={() => { list.setFilter(value); setPage(0) }}>{text}</button>)}</div>
      {!searching && <select className="sort-select" aria-label="Sort memories" value={list.sort} onChange={event => { list.setSort(event.target.value as Sort); setPage(0) }}><option value="recent">Newest</option><option value="updated">Updated</option><option value="title">Title</option></select>}
    </div>
    <div className="search-filters">
      <label>Memory type<select aria-label="Memory type filter" value={list.memoryType} onChange={event => { list.setMemoryType(event.target.value as 'all' | MemoryType); setPage(0) }}><option value="all">Any type</option>{Object.entries(memoryTypeLabels).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      <label>Status in time<select aria-label="Temporal status filter" value={list.currency} onChange={event => { list.setCurrency(event.target.value as 'all' | Currency); setPage(0) }}><option value="all">Current and past</option>{Object.entries(currencyLabels).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      {searching && <>
        <label>Source domain<input aria-label="Source domain" placeholder="example.com" value={list.searchDomain} onChange={event => { list.setSearchDomain(event.target.value); setPage(0) }} /></label>
        <label>From<input aria-label="Captured from date" type="date" value={list.dateFrom} onChange={event => { list.setDateFrom(event.target.value); setPage(0) }} /></label>
        <label>To<input aria-label="Captured through date" type="date" value={list.dateTo} onChange={event => { list.setDateTo(event.target.value); setPage(0) }} /></label>
        <label>Project<select aria-label="Project filter" value={list.projectId} onChange={event => { list.setProjectId(event.target.value); setPage(0) }}><option value="">Any project</option>{organization.projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Tag<select aria-label="Tag filter" value={list.tagId} onChange={event => { list.setTagId(event.target.value); setPage(0) }}><option value="">Any tag</option>{organization.tags.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Collection<select aria-label="Collection filter" value={list.collectionId} onChange={event => { list.setCollectionId(event.target.value); setPage(0) }}><option value="">Any collection</option>{organization.collections.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      </>}
      {(list.hasSearchFilters || list.memoryType !== 'all' || list.currency !== 'all') && <button className="text-action" onClick={() => { list.clearSearchFilters(); list.setMemoryType('all'); list.setCurrency('all') }}>Clear filters</button>}
    </div>
    {list.error && <div className="inline-error" role="alert">{list.error}<button onClick={() => void list.load()}>Try again</button></div>}
    {list.loading ? <div className="loading-state"><div className="spinner" /> Gathering your memories...</div>
      : blankSearch ? <div className="search-prompt"><Search size={26} /><h3>What are you looking for?</h3><p>Search a title, a phrase from saved text, or a source you remember.</p></div>
      : searching && items.length ? <SearchResults items={items} alternatives={list.alternatives} clues={list.clues} matchMode={list.matchMode} aiStatus={list.aiStatus} lowConfidence={list.lowConfidence} onOpen={onOpen} />
      : searching ? <div className="search-prompt"><Search size={26} /><h3>No matching memories</h3><p>{query.trim() ? 'Try fewer words or a different phrase. Source text may be unavailable if extraction failed or is still processing.' : 'No memories match these filters yet. Clear a filter or save a new memory.'}</p></div>
      : items.length ? <div className="memory-list">{items.map(item => <button className="memory-row" key={item.id} onClick={() => onOpen(item.id)}><span className={`memory-icon ${item.kind}`}>{['link', 'web_page'].includes(item.kind) ? <Link2 size={18} /> : <FileText size={18} />}</span><span className="memory-copy"><span className="memory-title">{item.title} <TypeBadge item={item} /></span><span className="memory-subline">{['link', 'web_page'].includes(item.kind) ? domain(item.source_url) : item.kind === 'note' ? 'Personal note' : kindLabel(item.kind)}<span className="subline-dot">·</span>{memoryStatus(item)}</span></span><span className="memory-date">{formatDate(item.captured_at)}</span><ArrowRight size={16} className="row-arrow" /></button>)}</div>
      : <div className="empty-state"><div className="empty-art" aria-hidden="true"><div className="art-circle art-circle-one" /><div className="art-circle art-circle-two" /><div className="art-card art-card-back"><span /><span /></div><div className="art-card art-card-front"><BookOpen size={24} /><span /><span /></div><div className="art-sparkle"><Sparkles size={18} /></div></div><h3>{query ? 'Nothing matched that memory' : 'Your memory starts here'}</h3><p>{query ? 'Try a different phrase or change the filter.' : 'Save a useful link, note, or pasted passage. We’ll make it easy to find again.'}</p>{!query && <div className="empty-actions"><button className="primary-button" onClick={() => onCapture('link')}><Link2 size={16} /> Save a link</button><button className="secondary-button" onClick={() => onCapture('webpage')}><Link2 size={16} /> Save webpage</button><button className="secondary-button" onClick={() => onCapture('note')}><FileText size={16} /> Write a note</button><button className="secondary-button" onClick={() => onCapture('snippet')}><FileText size={16} /> Paste text</button><button className="secondary-button" onClick={() => onCapture('pdf')}><FileText size={16} /> Upload PDF</button><button className="secondary-button" onClick={() => onCapture('docx')}><FileText size={16} /> Upload DOCX</button><button className="secondary-button" onClick={() => onCapture('image')}><FileText size={16} /> Upload image</button><button className="secondary-button" onClick={() => onCapture('text')}><FileText size={16} /> Upload text</button></div>}</div>}
    {total > PAGE_SIZE && <div className="pagination"><span>{page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {list.totalIsEstimate ? `${total}+` : total}</span><div><button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button><button disabled={(page + 1) * PAGE_SIZE >= total} onClick={() => setPage(page + 1)}>Next</button></div></div>}
  </div>
}
