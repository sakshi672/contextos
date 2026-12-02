// Shared vocabularies mirrored from the backend memory model (migration 0013).
export type MemoryType = 'content' | 'decision' | 'correction' | 'preference' | 'question' | 'assumption' | 'task' | 'session'
export type Currency = 'current' | 'superseded' | 'outdated' | 'historical'
export type OpenState = 'open' | 'resolved'
export type RelationType =
  | 'related' | 'supports' | 'contradicts' | 'inspired_by' | 'references'
  | 'supersedes' | 'corrects' | 'depends_on' | 'resolves' | 'derived_from' | 'belongs_to'
  | 'mentioned_in' | 'resulted_in' | 'associated_with'
export type EntityType = 'person' | 'organization' | 'place' | 'product' | 'concept' | 'project' | 'idea' | 'technology' | 'event'

// 'supersedes' is created only by the supersede action, never as a free-standing link.
export const manualRelationTypes: RelationType[] = [
  'related', 'supports', 'contradicts', 'inspired_by', 'references', 'corrects', 'depends_on',
  'resolves', 'derived_from', 'belongs_to', 'mentioned_in', 'resulted_in', 'associated_with',
]

export type TemporalFields = {
  memory_type?: MemoryType
  open_state?: OpenState | null
  currency?: Currency
  valid_from?: string | null
  valid_to?: string | null
  superseded_by?: string | null
}
