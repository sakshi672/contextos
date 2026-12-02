import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, ExternalLink, FileText, History, Link2, Trash2, X } from 'lucide-react'
import { api } from '../api'
import { Annotations, MarkedText, type Annotation, type PdfPage } from '../Annotations'
import { AssistPanel } from '../AssistPanel'
import { ConnectionsView } from '../Exploration'
import { OrganizationPicker, type Organization } from '../Organization'
import { SuggestionPanel } from '../SuggestionPanel'
import { currencyLabels, domain, errorText, formatDate, formatDateTime, fromLocalInput, fromStored, kindLabel,
  memoryTypeLabels, toLocalInput, type Memory, type StoredMemory } from '../lib/memory'
import type { Currency } from '../memoryModel'
import type { RouteName } from '../router'
import { TrustLabels } from '../views/MemoryListView'
import { MemoryPicker } from './MemoryPicker'

const TYPED_ROUTES: Record<string, RouteName> = { decision: 'decisions', correction: 'corrections', preference: 'preferences' }

function TemporalSection({ memory, onOpen, onChanged, notify }: { memory: Memory; onOpen: (id: string) => void; onChanged: (row: StoredMemory) => void; notify: (text: string) => void }) {
  const [replacedTitle, setReplacedTitle] = useState<string | null>(null)
  const [superseding, setSuperseding] = useState(false)
  const [replacement, setReplacement] = useState<StoredMemory | null>(null)
  const [explanation, setExplanation] = useState('')
  const [validFrom, setValidFrom] = useState(toLocalInput(memory.valid_from))
  const [validTo, setValidTo] = useState(toLocalInput(memory.valid_to))
  const [error, setError] = useState('')
  useEffect(() => { setValidFrom(toLocalInput(memory.valid_from)); setValidTo(toLocalInput(memory.valid_to)) }, [memory.valid_from, memory.valid_to])
  useEffect(() => {
    let live = true
    setReplacedTitle(null)
    if (memory.superseded_by) api<StoredMemory>(`/memories/${memory.superseded_by}`).then(row => { if (live) setReplacedTitle(row.title) }).catch(() => { if (live) setReplacedTitle('Unavailable memory') })
    return () => { live = false }
  }, [memory.superseded_by])
  async function patch(body: Record<string, unknown>, message: string) {
    setError('')
    try { onChanged(await api<StoredMemory>(`/memories/${memory.id}`, { method: 'PATCH', body: JSON.stringify(body) })); notify(message) }
    catch (cause) { setError(errorText(cause, 'Could not update this memory.')) }
  }
  async function supersede() {
    if (!replacement) return
    setError('')
    try {
      onChanged(await api<StoredMemory>(`/memories/${memory.id}/supersede`, { method: 'POST', body: JSON.stringify({
        superseded_by: replacement.id, ...(explanation.trim() ? { explanation: explanation.trim() } : {}) }) }))
      setSuperseding(false); setReplacement(null); setExplanation(''); notify('Marked as superseded. History is kept.')
    } catch (cause) { setError(errorText(cause, 'Could not supersede this memory.')) }
  }
  const type = memory.memory_type ?? 'content'
  const currency = memory.currency ?? 'current'
  const typedRoute = TYPED_ROUTES[type]
  return <>
    <div className="detail-section-title">Memory and time</div>
    <div className="detail-meta">
      <span>Memory type</span><strong>{memoryTypeLabels[type]}{typedRoute && <> · <a href={`#/${typedRoute}`}>Open in {typedRoute}</a></>}</strong>
      <span>Status in time</span><strong><span className={`trust-label ${currency}`}>{currencyLabels[currency]}</span></strong>
      {memory.superseded_by && <><span>Replaced by</span><button className="link-button" onClick={() => onOpen(memory.superseded_by!)}>{replacedTitle ?? 'Loading…'} <ArrowRight size={13} /></button></>}
      {memory.valid_from && <><span>Valid from</span><strong>{formatDateTime(memory.valid_from)}</strong></>}
      {memory.valid_to && <><span>Valid until</span><strong>{formatDateTime(memory.valid_to)}</strong></>}
      {memory.capture_context && <><span>Captured from</span><strong>{[memory.capture_context.device && `desktop app “${memory.capture_context.device}”`, memory.capture_context.app, memory.capture_context.window_title].filter(Boolean).join(' · ')}{memory.capture_context.url && <> · <a href={memory.capture_context.url} target="_blank" rel="noopener noreferrer">source</a></>}</strong></>}
    </div>
    {memory.open_state && <div className="open-state" role="group" aria-label={`${memoryTypeLabels[type]} state`}>
      <button aria-pressed={memory.open_state === 'open'} className={memory.open_state === 'open' ? 'filter active' : 'filter'} onClick={() => void patch({ open_state: 'open' }, 'Marked open')}>Open</button>
      <button aria-pressed={memory.open_state === 'resolved'} className={memory.open_state === 'resolved' ? 'filter active' : 'filter'} onClick={() => void patch({ open_state: 'resolved' }, 'Marked resolved')}>Resolved</button>
    </div>}
    <details className="temporal-edit"><summary>Edit time and status</summary>
      <div className="explore-form">
        {currency !== 'superseded' && <label>Status in time<select value={currency} onChange={event => void patch({ currency: event.target.value as Currency }, 'Status updated')}>{(['current', 'outdated', 'historical'] as Currency[]).map(value => <option key={value} value={value}>{currencyLabels[value]}</option>)}</select></label>}
        {currency === 'superseded' && <p className="field-help">A superseded memory keeps its history; it cannot be made current again.</p>}
        <div className="explore-two"><label>Valid from<input type="datetime-local" value={validFrom} onChange={event => setValidFrom(event.target.value)} /></label><label>Valid until<input type="datetime-local" value={validTo} onChange={event => setValidTo(event.target.value)} /></label></div>
        <button className="secondary-button" onClick={() => void patch({ valid_from: fromLocalInput(validFrom), valid_to: fromLocalInput(validTo) }, 'Validity dates saved')}>Save dates</button>
      </div>
    </details>
    {currency !== 'superseded' && (superseding ? <div className="supersede-box">
      {replacement ? <p>Replace with <strong>{replacement.title}</strong>. <button className="link-button" onClick={() => setReplacement(null)}>Choose another</button></p>
        : <MemoryPicker label="Newer memory that replaces this one" exclude={[memory.id]} onPick={setReplacement} />}
      <label className="field-label" htmlFor="supersede-why">Why it changed (optional)</label>
      <textarea id="supersede-why" className="field-input" maxLength={2000} value={explanation} onChange={event => setExplanation(event.target.value)} placeholder="Replaces an earlier memory" />
      <div className="explore-two"><button className="primary-button" disabled={!replacement} onClick={() => void supersede()}>Mark as superseded</button><button className="secondary-button" onClick={() => setSuperseding(false)}>Cancel</button></div>
    </div> : <button className="secondary-button" onClick={() => setSuperseding(true)}><History size={16} /> Superseded by a newer memory…</button>)}
    {error && <p className="inline-error" role="alert">{error}</p>}
    <div className="detail-divider" />
  </>
}

export function MemoryDetail({ memoryId, preview, organization, aiEnabled, targetPage, backLabel, onOpen, onClose, onEdit, onDeleted, onChanged, refreshOrganization, notify }: {
  memoryId: string; preview: Memory | null; organization: Organization; aiEnabled: boolean; targetPage: number | null
  backLabel: string; onOpen: (id: string, page?: number | null) => void; onClose: () => void; onEdit: (item: Memory) => void
  onDeleted: () => void; onChanged: () => void; refreshOrganization: () => Promise<void>; notify: (text: string) => void
}) {
  const [loaded, setLoaded] = useState<Memory | null>(null)
  const [extracted, setExtracted] = useState<string | null>(null)
  const [pdfPages, setPdfPages] = useState<PdfPage[]>([])
  const [annotations, setAnnotations] = useState<Annotation[]>([])
  const [error, setError] = useState('')
  const previewStatus = preview?.status
  const [secrets, setSecrets] = useState<{ findings: { field: string; kind: string; excerpt: string }[]; can_redact_saved_text: boolean } | null>(null)
  const [redactVersion, setRedactVersion] = useState(0)
  useEffect(() => {
    let live = true
    setSecrets(null)
    api<{ redact_on_capture: boolean }>('/account/preferences').then(prefs => prefs.redact_on_capture
      ? api<{ findings: { field: string; kind: string; excerpt: string }[]; can_redact_saved_text: boolean }>(`/memories/${memoryId}/secrets`).then(value => { if (live) setSecrets(value) })
      : undefined).catch(() => undefined)
    return () => { live = false }
  }, [memoryId, redactVersion])
  useEffect(() => {
    let live = true
    api<StoredMemory>(`/memories/${memoryId}`).then(row => { if (live) setLoaded(fromStored(row)) })
      .catch(() => { if (live) { notify('This memory is no longer available.'); onClose() } })
    return () => { live = false }
  }, [memoryId, previewStatus])
  const selected = (loaded?.id === memoryId ? loaded : null) ?? (preview?.id === memoryId ? preview : null)
  useEffect(() => { setAnnotations([]) }, [selected?.id])
  useEffect(() => {
    setExtracted(null)
    if (!selected || !['document', 'web_page', 'snippet', 'pdf', 'image'].includes(selected.kind)) return
    let live = true
    api<{ body: string }>(`/memories/${selected.id}/content`).then(value => { if (live) setExtracted(value.body) }).catch(() => { if (live) setExtracted(null) })
    return () => { live = false }
  }, [selected?.id, selected?.kind, selected?.status, redactVersion])
  useEffect(() => {
    if (selected?.kind !== 'pdf') { setPdfPages([]); return }
    let live = true
    api<{ items: PdfPage[] }>(`/memories/${selected.id}/passages`).then(value => { if (live) setPdfPages(value.items) }).catch(() => { if (live) setPdfPages([]) })
    return () => { live = false }
  }, [selected?.id, selected?.kind, selected?.status])
  useEffect(() => {
    if (!targetPage || !pdfPages.length) return
    window.requestAnimationFrame(() => document.getElementById(`pdf-page-${targetPage}`)?.scrollIntoView({ block: 'start', behavior: 'smooth' }))
  }, [targetPage, pdfPages])
  if (!selected) return null

  async function reprocess(item: Memory) {
    setError('')
    try {
      await api(`/memories/${item.id}/reprocess`, { method: 'POST' })
      notify(item.kind === 'web_page' ? 'Page refresh queued' : 'Extraction queued from the saved original')
      setLoaded({ ...item, status: 'pending' }); onChanged()
    } catch (cause) { setError(errorText(cause, 'Could not queue extraction.')) }
  }
  async function remove(item: Memory) {
    if (!window.confirm(`Delete “${item.title}” permanently?`)) return
    try { await api(`/memories/${item.id}`, { method: 'DELETE' }); notify('Memory deleted'); onDeleted() }
    catch (cause) { setError(errorText(cause, 'Could not delete memory.')) }
  }
  const kicker = selected.kind === 'web_page' ? 'BROWSER CAPTURE' : selected.kind === 'link' ? 'SAVED LINK' : selected.kind === 'document' ? 'TEXT DOCUMENT' : selected.kind === 'pdf' ? 'SAVED PDF' : selected.kind === 'image' ? 'SAVED IMAGE' : selected.kind === 'snippet' ? 'PASTED TEXT' : 'PERSONAL NOTE'
  const typed = selected.memory_type && !['content', 'question', 'assumption', 'task', 'session'].includes(selected.memory_type)
  return <div className="overlay" onMouseDown={event => { if (event.target === event.currentTarget) onClose() }}>
    <section className="detail-panel" role="dialog" aria-modal="true" aria-label="Memory details">
      <div className="detail-top"><button className="back-button" onClick={onClose}><ArrowLeft size={18} /> {backLabel}</button><button className="icon-button" aria-label="Close details" onClick={onClose}><X size={20} /></button></div>
      <div className="detail-body">
        <div className={`detail-icon ${selected.kind}`}>{['link', 'web_page'].includes(selected.kind) ? <Link2 size={23} /> : <FileText size={23} />}</div>
        <div className="detail-kicker">{kicker} <span>·</span> {formatDate(selected.captured_at)}</div>
        <h2>{selected.title}</h2>
        <TrustLabels labels={selected.status_labels} />
        {secrets && secrets.findings.length > 0 && <div className="secret-warning" role="status"><div><strong>Possible secrets in this memory</strong><ul>{secrets.findings.map((item, index) => <li key={index}>{item.kind.replaceAll('_', ' ')} ({item.excerpt}) in the {item.field === 'note' ? 'note — edit the note to remove it' : 'saved text'}</li>)}</ul>
          {secrets.can_redact_saved_text && <button className="primary-button" onClick={() => void api(`/memories/${selected.id}/redact`, { method: 'POST' }).then(() => { notify('Saved a redacted version; the original version is kept'); setRedactVersion(value => value + 1); onChanged() }).catch(cause => setError(errorText(cause, 'Could not redact.')))}>Use a redacted copy of the saved text</button>}</div></div>}
        {typed && selected.details && <p className="detail-note typed-statement">{String(selected.details.statement ?? selected.details.corrected_statement ?? '')}</p>}
        {selected.source_url && <a className="source-link" href={selected.source_url} target="_blank" rel="noopener noreferrer">{domain(selected.source_url)} <ExternalLink size={15} /></a>}
        {['document', 'image', 'pdf'].includes(selected.kind) && <a className="source-link" href={`/v1/uploads/${selected.id}/original`}>Download original <ExternalLink size={15} /></a>}
        {(['document', 'pdf', 'image'].includes(selected.kind) || selected.kind === 'web_page' && selected.capture_method === 'manual') && <button className="source-link" disabled={['pending', 'processing'].includes(selected.status)} onClick={() => void reprocess(selected)}>{selected.kind === 'web_page' ? 'Refresh page text' : 'Reprocess original'} <ArrowRight size={15} /></button>}
        {selected.kind === 'web_page' && selected.has_screenshot && <a className="source-link" href={`/v1/uploads/${selected.id}/screenshot`} target="_blank" rel="noopener noreferrer">View saved screenshot <ExternalLink size={15} /></a>}
        <div className="detail-divider" />
        {selected.kind === 'image' && <><div className="detail-section-title">Preview</div><img className="memory-image-preview" src={`/v1/uploads/${selected.id}/preview`} alt={selected.title} /><div className="detail-section-title">Recognized text</div><p className="detail-note"><MarkedText text={extracted ?? (selected.status === 'pending' || selected.status === 'processing' ? 'Recognizing text...' : selected.status === 'failed' ? 'Text recognition failed. The original is still available.' : 'No text was detected in this image.')} annotations={annotations} kind="content" /></p><div className="detail-divider" /></>}
        {['web_page', 'snippet'].includes(selected.kind) && <><div className="detail-section-title">Your note</div><p className="detail-note"><MarkedText text={selected.note || 'No note added yet.'} annotations={annotations} kind="note" /></p><div className="detail-divider" /></>}
        {selected.kind !== 'image' && <><div className="detail-section-title">{selected.kind === 'document' || selected.kind === 'pdf' ? 'Extracted text' : selected.kind === 'web_page' ? 'Captured page text' : selected.kind === 'snippet' ? 'Pasted text' : 'Your note'}</div>
          {selected.kind === 'pdf' ? <div className="pdf-pages">{pdfPages.length ? pdfPages.map(page => <section id={`pdf-page-${page.page_number}`} key={page.page_number}><strong>Page {page.page_number}</strong><p className="detail-note"><MarkedText text={page.body} annotations={annotations} kind="content" start={page.start_offset} page={page.page_number} /></p></section>) : <p className="detail-note">{selected.status === 'partial' ? 'No text was detected on this PDF. The original is still available.' : selected.status === 'failed' ? 'PDF processing failed. The original is still available.' : 'Extracting PDF text...'}</p>}{selected.status === 'failed' && pdfPages.length > 0 && <p className="detail-note">Latest retry failed. Showing previously extracted text.</p>}{selected.status === 'partial' && pdfPages.length > 0 && <p className="detail-note">Some pages have no detectable text.</p>}</div>
            : <p className="detail-note"><MarkedText text={selected.kind === 'document' ? extracted ?? (selected.status === 'failed' ? 'Text extraction failed. The original file is still available.' : selected.status === 'partial' ? 'No readable text was found in this document.' : 'Extracting text from the original file...') : selected.kind === 'web_page' ? extracted ?? (selected.status === 'pending' || selected.status === 'processing' ? 'Fetching page text...' : selected.capture_method === 'manual' ? `Only the URL was saved (${selected.capture_reason || 'text unavailable'}). You can refresh the page text later.` : `Only the URL and title were saved (${selected.capture_reason || 'text unavailable'}). Try saving the page again from the extension.`) : selected.kind === 'snippet' ? extracted ?? 'Loading pasted text...' : selected.note || 'No note added yet.'} annotations={annotations} kind={selected.kind === 'note' || selected.kind === 'link' ? 'note' : 'content'} /></p>}
          <div className="detail-divider" /></>}
        <TemporalSection memory={selected} onOpen={id => onOpen(id)} notify={notify} onChanged={row => { setLoaded(fromStored({ ...row, organization: selected.organization, details: selected.details })); onChanged() }} />
        <div className="detail-section-title">Details</div><div className="detail-meta"><span>Type</span><strong>{kindLabel(selected.kind)}</strong><span>Saved</span><strong>{formatDate(selected.captured_at)}</strong><span>Updated</span><strong>{formatDate(selected.updated_at)}</strong><span>Status</span><strong>{selected.status}</strong>{selected.capture_reason && <><span>Processing</span><strong>{selected.capture_reason.replaceAll('_', ' ')}</strong></>}{selected.source_author && <><span>Author</span><strong>{selected.source_author}</strong></>}{selected.published_at && <><span>Published</span><strong>{formatDate(selected.published_at)}</strong></>}{selected.source_image_uri && <><span>Page image</span><a href={selected.source_image_uri} target="_blank" rel="noopener noreferrer">View at source</a></>}{selected.kind === 'web_page' && selected.capture_method === 'manual' && <><span>Saved copy</span><strong>{extracted ? 'Extracted text only' : selected.status === 'ready' ? 'Extracted text only' : 'URL only'}</strong></>}{selected.original_asset && <><span>File</span><strong>{selected.original_asset.source_filename}</strong><span>Format</span><strong>{selected.original_asset.mime_type}</strong><span>Size</span><strong>{(selected.original_asset.byte_size / 1024).toFixed(1)} KiB</strong></>}{selected.project_name && <><span>Project</span><strong>{selected.project_name}</strong></>}</div>
        {selected.organization ? <OrganizationPicker memoryId={selected.id} selected={selected.organization} data={organization} onChanged={value => { setLoaded(previous => previous?.id === selected.id ? { ...previous, organization: value } : previous); void refreshOrganization() }} /> : <p className="organization-picker-empty">Loading organization...</p>}
        <Annotations key={selected.id} memoryId={selected.id} note={selected.note} content={extracted} pdfPages={pdfPages} onChange={setAnnotations} />
        {aiEnabled && <><SuggestionPanel memoryId={selected.id} onOpen={onOpen} /><AssistPanel memoryIds={[selected.id]} onOpen={onOpen} /></>}
        <div className="detail-section-title">Connections</div>
        <ConnectionsView organization={organization} memoryId={selected.id} onOpen={id => onOpen(id)} />
        {error && <p className="inline-error" role="alert">{error}</p>}
        <div className="detail-actions">{['note', 'link', 'snippet'].includes(selected.kind) && !typed && <button className="secondary-button" onClick={() => onEdit(selected)}>Edit memory</button>}{typed && <a className="secondary-button" href={`#/${TYPED_ROUTES[selected.memory_type!]}`}>Edit in {TYPED_ROUTES[selected.memory_type!]}</a>}<button className="delete-button" onClick={() => void remove(selected)}><Trash2 size={16} /> Delete</button></div>
      </div>
    </section>
  </div>
}
