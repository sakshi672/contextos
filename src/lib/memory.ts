import type { Organization } from '../Organization'
import type { Currency, MemoryType, TemporalFields } from '../memoryModel'

export type Kind = 'note' | 'link' | 'snippet'
export type MemoryKind = Kind | 'document' | 'web_page' | 'image' | 'pdf'
export type Filter = 'all' | MemoryKind
export type Sort = 'recent' | 'updated' | 'title'
export const PAGE_SIZE = 20

type Shared = TemporalFields & {
  id: string
  title: string
  kind: MemoryKind
  captured_at: string
  updated_at: string
  status: string
  capture_reason: string | null
  has_screenshot?: boolean
  project_name?: string | null
  original_asset?: { source_filename: string; mime_type: string; byte_size: number } | null
  capture_method?: string
  source_author?: string | null
  source_image_uri?: string | null
  published_at?: string | null
  match_reasons?: string[]
  status_labels?: string[]
  snippet?: string | null
  page_number?: number | null
  organization?: Organization
  details?: Record<string, unknown> | null
  capture_context?: { source?: string; device?: string; app?: string; window_title?: string; url?: string } | null
}
export type Memory = Shared & { source_url: string; note: string }
export type StoredMemory = Shared & { source_uri: string | null; user_note: string }

export function fromStored(row: StoredMemory): Memory {
  const { source_uri, user_note, ...rest } = row
  return { ...rest, source_url: source_uri ?? '', note: user_note }
}

export function formatDate(value: string) {
  return new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

export function formatDateTime(value: string) {
  return new Date(value).toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export function domain(url: string) {
  try { return new URL(url).hostname.replace(/^www\./, '') } catch { return 'Website' }
}

export const label = (value: string) => value.replaceAll('_', ' ')

export function memoryStatus(item: Memory) {
  if (item.kind === 'document') return item.status === 'ready' ? 'Ready to read' : `Extraction ${item.status}`
  if (item.kind === 'pdf') return item.status === 'ready' ? 'Page text ready' : item.status === 'partial' ? 'Some pages have no text' : `Processing ${item.status}`
  if (item.kind === 'web_page') return item.status === 'ready' ? 'Page text saved' : item.status === 'partial' ? 'URL saved · text unavailable' : `Page ${item.status}`
  if (item.kind === 'image') return item.status === 'ready' ? 'Text searchable' : item.status === 'partial' ? 'No text detected' : item.status === 'failed' ? 'Recognition failed' : 'Recognizing text'
  return item.note || (item.kind === 'snippet' ? 'Ready to read' : 'No note added')
}

export function kindLabel(kind: MemoryKind) {
  return { web_page: 'Web page', link: 'Link', document: 'Document', pdf: 'PDF', image: 'Image', snippet: 'Pasted text', note: 'Note' }[kind]
}

export const memoryTypeLabels: Record<MemoryType, string> = {
  content: 'Saved content', decision: 'Decision', correction: 'Correction', preference: 'Preference',
  question: 'Question', assumption: 'Assumption', task: 'Task', session: 'Work session',
}

export const currencyLabels: Record<Currency, string> = {
  current: 'Current', superseded: 'Superseded', outdated: 'Outdated', historical: 'Historical',
}

export const statusLabelText: Record<string, string> = {
  superseded: 'Superseded', outdated: 'Outdated', historical: 'Historical', unconfirmed: 'Unconfirmed proposal',
}

export const matchReasonText: Record<string, string> = {
  source: 'source details', content: 'saved text', semantic: 'semantic similarity to title and note',
  semantic_passage: 'semantic similarity to a saved passage', approximate_date: 'approximate saved date',
  source_hint: 'remembered source', type_hint: 'remembered file type', title: 'title', note: 'note',
}

export function errorText(cause: unknown, fallback: string) {
  return cause instanceof Error ? cause.message : fallback
}

/** Convert an ISO timestamp to the value a datetime-local input expects (local time). */
export function toLocalInput(value: string | null | undefined) {
  if (!value) return ''
  const date = new Date(value)
  const offset = date.getTimezoneOffset() * 60000
  return new Date(date.getTime() - offset).toISOString().slice(0, 16)
}

export function fromLocalInput(value: string) {
  return value ? new Date(value).toISOString() : null
}
