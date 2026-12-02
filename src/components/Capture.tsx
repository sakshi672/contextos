import { useRef, useState } from 'react'
import { ArrowRight, FileText, Link2, X } from 'lucide-react'
import { api } from '../api'
import { errorText, memoryTypeLabels, type Kind, type Memory, type StoredMemory } from '../lib/memory'
import type { MemoryType } from '../memoryModel'
import type { CaptureAction } from '../views/MemoryListView'

type NoteType = 'content' | 'question' | 'assumption' | 'task' | 'session'
type Draft = { title: string; kind: Kind; source_url: string; note: string; body: string; memory_type: NoteType }
const emptyDraft: Draft = { title: '', kind: 'link', source_url: '', note: '', body: '', memory_type: 'content' }
const uploads = {
  text: { path: 'text', accept: '.txt,.md,text/plain,text/markdown', pattern: /\.(txt|md)$/i, max: 10, wrong: 'Choose a UTF-8 TXT or Markdown file.', done: 'File saved. Extracting text...' },
  image: { path: 'image', accept: '.png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp', pattern: /\.(png|jpe?g|webp)$/i, max: 20, wrong: 'Choose a PNG, JPEG, or WebP image.', done: 'Image saved to your library' },
  pdf: { path: 'pdf', accept: '.pdf,application/pdf', pattern: /\.pdf$/i, max: 50, wrong: 'Choose a PDF file.', done: 'PDF saved. Extracting text...' },
  docx: { path: 'docx', accept: '.docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document', pattern: /\.docx$/i, max: 25, wrong: 'Choose a DOCX file.', done: 'DOCX saved. Extracting text...' },
} as const
type UploadKind = keyof typeof uploads
const mime: Record<UploadKind, string | null> = { text: null, image: null, pdf: 'application/pdf', docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' }

/** Capture, upload, import, and pairing flows plus their dialogs (moved unchanged from the old App). */
export function useCapture({ onChanged, notify, fail, onSavedSelected }: {
  onChanged: () => Promise<void> | void; notify: (message: string) => void; fail: (message: string) => void
  onSavedSelected: () => void
}) {
  const [editTarget, setEditTarget] = useState<Memory | null>(null)
  const [editor, setEditor] = useState<'new' | 'edit' | null>(null)
  const [draft, setDraft] = useState<Draft>(emptyDraft)
  const [saving, setSaving] = useState(false)
  const [editorError, setEditorError] = useState('')
  const [manualUrlOpen, setManualUrlOpen] = useState(false)
  const [manualUrl, setManualUrl] = useState('')
  const [manualNote, setManualNote] = useState('')
  const [pairingOpen, setPairingOpen] = useState(false)
  const [pairingCode, setPairingCode] = useState('')
  const [pairingBusy, setPairingBusy] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [importing, setImporting] = useState(false)
  const refs = { text: useRef<HTMLInputElement>(null), image: useRef<HTMLInputElement>(null), pdf: useRef<HTMLInputElement>(null), docx: useRef<HTMLInputElement>(null) }
  const importRef = useRef<HTMLInputElement>(null)

  function openNew(kind: Kind = 'link', memoryType: NoteType = 'content') {
    setDraft({ ...emptyDraft, kind, memory_type: memoryType }); setEditorError(''); setEditor('new')
  }

  async function openEdit(item: Memory) {
    if (!['note', 'link', 'snippet'].includes(item.kind)) return
    let body = ''
    if (item.kind === 'snippet') {
      try { body = (await api<{ body: string }>(`/memories/${item.id}/content`)).body }
      catch { fail('Could not load the pasted text for editing.'); return }
    }
    setDraft({ title: item.title, kind: item.kind as Kind, source_url: item.source_url, note: item.note, body,
      memory_type: (item.memory_type ?? 'content') as NoteType })
    setEditTarget(item); setEditorError(''); setEditor('edit')
  }

  async function upload(kind: UploadKind, file: File | undefined) {
    if (!file) return
    const spec = uploads[kind]
    if (!spec.pattern.test(file.name)) { fail(spec.wrong); return }
    if (file.size > spec.max * 1024 * 1024) { fail(`File exceeds the ${spec.max} MiB limit.`); return }
    setUploading(true)
    try {
      await api(`/uploads/${spec.path}?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST', headers: { 'Content-Type': mime[kind] ?? (file.type || 'application/octet-stream') }, body: file,
      })
      notify(spec.done)
      await onChanged()
    } catch (cause) { fail(errorText(cause, 'Could not upload file.')) }
    finally { setUploading(false); if (refs[kind].current) refs[kind].current!.value = '' }
  }

  async function importFile(file: File | undefined) {
    if (!file) return
    const format = /\.zip$/i.test(file.name) ? 'contextos' : /\.html?$/i.test(file.name) ? 'bookmarks' : null
    if (!format) { fail('Choose a Context OS ZIP export or browser bookmarks HTML file.'); return }
    if (file.size > 60 * 1024 * 1024) { fail('Import exceeds the 60 MiB limit.'); return }
    setImporting(true)
    try {
      const result = await api<{ imported: number; duplicates: number; failed: number; relationships: number; annotations: number; context_skipped: number; items: { index: number; status: string; reason?: string }[] }>(`/import?format=${format}`, {
        method: 'POST', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file,
      })
      notify(`Imported ${result.imported} memories, ${result.relationships} connections, ${result.annotations} annotations · ${result.duplicates} duplicates · ${result.failed} failed`)
      await onChanged()
      if (result.failed) {
        const first = result.items.find(item => item.status === 'failed')
        fail(`${result.failed} import item${result.failed === 1 ? '' : 's'} failed. First failure (item ${(first?.index ?? 0) + 1}): ${first?.reason ?? 'Unsupported data'}`)
      } else if (result.context_skipped) {
        fail(`${result.context_skipped} connection or annotation could not be restored because its memory or saved text was unavailable.`)
      }
    } catch (cause) { fail(errorText(cause, 'Could not import file.')) }
    finally { setImporting(false); if (importRef.current) importRef.current.value = '' }
  }

  async function saveManualUrl() {
    setSaving(true); setEditorError('')
    try {
      await api('/urls', { method: 'POST', body: JSON.stringify({ source_url: manualUrl, user_note: manualNote }) })
      setManualUrlOpen(false); setManualUrl(''); setManualNote('')
      notify('Page saved. Fetching readable text...')
      await onChanged()
    } catch (cause) { setEditorError(errorText(cause, 'Could not save this URL.')) }
    finally { setSaving(false) }
  }

  async function save() {
    setSaving(true); setEditorError('')
    try {
      const body = { kind: draft.kind, title: draft.title, source_uri: draft.kind === 'link' ? draft.source_url : null,
        user_note: draft.note, ...(draft.kind === 'snippet' ? { body: draft.body } : {}) }
      if (editor === 'edit' && editTarget) {
        await api<StoredMemory>(`/memories/${editTarget.id}`, { method: 'PATCH', body: JSON.stringify(body) })
        notify('Memory updated'); onSavedSelected()
      } else {
        await api<StoredMemory>('/memories', { method: 'POST', body: JSON.stringify({ ...body,
          memory_type: draft.kind === 'note' ? draft.memory_type : 'content' }) })
        notify('Saved to your library')
      }
      setEditor(null)
      await onChanged()
    } catch (cause) { setEditorError(errorText(cause, 'Could not save memory.')) }
    finally { setSaving(false) }
  }

  async function createPairing() {
    setPairingBusy(true)
    try {
      const value = await api<{ code: string }>('/extension/pairings', { method: 'POST' })
      setPairingCode(value.code); setPairingOpen(true)
    } catch (cause) { fail(errorText(cause, 'Could not create pairing code.')) }
    finally { setPairingBusy(false) }
  }

  function run(action: CaptureAction) {
    if (action === 'link' || action === 'note' || action === 'snippet') openNew(action)
    else if (action === 'webpage') { setEditorError(''); setManualUrlOpen(true) }
    else refs[action].current?.click()
  }

  const closeAll = () => { setEditor(null); setManualUrlOpen(false); setPairingOpen(false) }
  const open = Boolean(editor || manualUrlOpen || pairingOpen)

  const elements = <>
    {(Object.keys(uploads) as UploadKind[]).map(kind => <input key={kind} ref={refs[kind]} type="file" accept={uploads[kind].accept} hidden onChange={event => { void upload(kind, event.target.files?.[0]) }} />)}
    <input ref={importRef} type="file" accept=".zip,.html,.htm,application/zip,text/html" hidden onChange={event => { void importFile(event.target.files?.[0]) }} />

    {pairingOpen && <div className="overlay modal-overlay" onMouseDown={event => { if (event.target === event.currentTarget) setPairingOpen(false) }}><section className="editor-modal" role="dialog" aria-modal="true" aria-label="Connect extension"><div className="modal-header"><div><div className="modal-kicker">BROWSER CAPTURE</div><h2>Connect your extension</h2></div><button className="icon-button" aria-label="Close pairing" onClick={() => setPairingOpen(false)}><X size={20} /></button></div><p className="pairing-help">Load the unpacked extension from <code>extension/dist</code>, click its icon, and paste this one-time code. It expires in 10 minutes.</p><div className="pairing-code">{pairingCode}</div><div className="modal-footer"><button className="secondary-button" onClick={() => { void navigator.clipboard.writeText(pairingCode); notify('Pairing code copied') }}>Copy code</button><button className="primary-button" onClick={() => setPairingOpen(false)}>Done</button></div></section></div>}

    {manualUrlOpen && <div className="overlay modal-overlay" onMouseDown={event => { if (event.target === event.currentTarget) setManualUrlOpen(false) }}><section className="editor-modal" role="dialog" aria-modal="true" aria-label="Save webpage"><div className="modal-header"><div><div className="modal-kicker">SAVE FROM A URL</div><h2>Save a webpage</h2></div><button className="icon-button" aria-label="Close" onClick={() => setManualUrlOpen(false)}><X size={20} /></button></div><p className="pairing-help">Enter a public webpage URL. We’ll save readable text when the site permits access; otherwise, your URL and note remain available.</p><label className="field-label" htmlFor="manual-url">Page URL</label><input id="manual-url" className="field-input" type="url" autoFocus placeholder="https://example.com/article" value={manualUrl} onChange={event => setManualUrl(event.target.value)} /><label className="field-label" htmlFor="manual-note">Your note (optional)</label><textarea id="manual-note" className="field-input field-textarea" value={manualNote} onChange={event => setManualNote(event.target.value)} maxLength={20000} />{editorError && <div className="form-error" role="alert">{editorError}</div>}<div className="modal-footer"><button className="secondary-button" onClick={() => setManualUrlOpen(false)}>Cancel</button><button className="primary-button" disabled={saving || !manualUrl.trim()} onClick={() => void saveManualUrl()}>{saving ? 'Saving...' : 'Save webpage'} <ArrowRight size={16} /></button></div></section></div>}

    {editor && <div className="overlay modal-overlay" onMouseDown={event => { if (event.target === event.currentTarget) setEditor(null) }}>
      <section className="editor-modal" role="dialog" aria-modal="true" aria-label={editor === 'new' ? 'New memory' : 'Edit memory'}>
        <div className="modal-header"><div><div className="modal-kicker">{editor === 'new' ? 'CAPTURE SOMETHING' : 'MAKE A CHANGE'}</div><h2>{editor === 'new' ? 'A new memory' : 'Edit memory'}</h2></div><button className="icon-button" aria-label="Close editor" onClick={() => setEditor(null)}><X size={20} /></button></div>
        {editor === 'new' && <div className="type-switch" role="group" aria-label="Memory kind"><button aria-pressed={draft.kind === 'link'} className={draft.kind === 'link' ? 'selected' : ''} onClick={() => setDraft({ ...draft, kind: 'link' })}><Link2 size={17} /> Link</button><button aria-pressed={draft.kind === 'note'} className={draft.kind === 'note' ? 'selected' : ''} onClick={() => setDraft({ ...draft, kind: 'note' })}><FileText size={17} /> Note</button><button aria-pressed={draft.kind === 'snippet'} className={draft.kind === 'snippet' ? 'selected' : ''} onClick={() => setDraft({ ...draft, kind: 'snippet' })}><FileText size={17} /> Pasted text</button></div>}
        {editor === 'new' && draft.kind === 'note' && <><label className="field-label" htmlFor="memory-type">What kind of note?</label><select id="memory-type" className="field-input" value={draft.memory_type} onChange={event => setDraft({ ...draft, memory_type: event.target.value as NoteType })}>{(['content', 'question', 'assumption', 'task', 'session'] as MemoryType[]).map(value => <option key={value} value={value}>{value === 'content' ? 'Note' : memoryTypeLabels[value]}</option>)}</select></>}
        <label className="field-label" htmlFor="memory-title">Title</label><input id="memory-title" className="field-input" autoFocus placeholder={draft.kind === 'link' ? 'What did you find?' : 'Give this a name'} value={draft.title} onChange={event => setDraft({ ...draft, title: event.target.value })} maxLength={240} />
        {draft.kind === 'link' && <><label className="field-label" htmlFor="memory-url">URL</label><input id="memory-url" className="field-input" type="url" placeholder="https://example.com/article" value={draft.source_url} onChange={event => setDraft({ ...draft, source_url: event.target.value })} /></>}
        {draft.kind === 'snippet' && <><label className="field-label" htmlFor="memory-body">Pasted text</label><textarea id="memory-body" className="field-input field-textarea" placeholder="Paste text you want to keep..." value={draft.body} onChange={event => setDraft({ ...draft, body: event.target.value })} maxLength={2 * 1024 * 1024} /></>}
        <label className="field-label" htmlFor="memory-note">{draft.kind === 'link' ? 'Why it matters' : draft.kind === 'snippet' ? 'Your note (optional)' : 'Your note'}</label><textarea id="memory-note" className="field-input field-textarea" placeholder={draft.kind === 'link' ? 'Add a little context for your future self...' : draft.kind === 'snippet' ? 'Add context about this text...' : 'Write what you want to remember...'} value={draft.note} onChange={event => setDraft({ ...draft, note: event.target.value })} maxLength={20000} />
        {editorError && <div className="form-error" role="alert">{editorError}</div>}<div className="modal-footer"><button className="secondary-button" onClick={() => setEditor(null)}>Cancel</button><button className="primary-button" disabled={saving} onClick={() => void save()}>{saving ? 'Saving...' : editor === 'new' ? 'Save memory' : 'Save changes'} <ArrowRight size={16} /></button></div>
      </section>
    </div>}
  </>

  return { run, openNew, openEdit, createPairing, importPick: () => importRef.current?.click(), uploading, importing, pairingBusy, closeAll, open, elements }
}
