import { useEffect, useId, useState } from 'react'
import { Search } from 'lucide-react'
import { api } from '../api'
import { formatDate, memoryTypeLabels, type StoredMemory } from '../lib/memory'
import type { MemoryType } from '../memoryModel'

/** Search-as-you-type memory chooser; excludes the given IDs (for example the memory being replaced). */
export function MemoryPicker({ label, exclude = [], memoryType, onPick }: {
  label: string; exclude?: string[]; memoryType?: MemoryType; onPick: (item: StoredMemory) => void
}) {
  const id = useId()
  const [query, setQuery] = useState('')
  const [items, setItems] = useState<StoredMemory[]>([])
  useEffect(() => {
    let live = true
    const params = new URLSearchParams({ q: query.trim(), limit: '8' })
    if (memoryType) params.set('memory_type', memoryType)
    const timer = window.setTimeout(() => {
      api<{ items: StoredMemory[] }>(`/memories?${params}`).then(value => { if (live) setItems(value.items) }).catch(() => { if (live) setItems([]) })
    }, 200)
    return () => { live = false; window.clearTimeout(timer) }
  }, [query, memoryType])
  const visible = items.filter(item => !exclude.includes(item.id))
  return <div className="memory-picker">
    <label className="field-label" htmlFor={id}>{label}</label>
    <div className="explore-search"><Search size={16} /><input id={id} value={query} placeholder="Type to search memories…" onChange={event => setQuery(event.target.value)} /></div>
    <div className="memory-picker-list" role="listbox" aria-label={label}>
      {visible.length ? visible.map(item => <button key={item.id} role="option" aria-selected="false" onClick={() => onPick(item)}><strong>{item.title}</strong><small>{item.memory_type && item.memory_type !== 'content' ? `${memoryTypeLabels[item.memory_type]} · ` : ''}{formatDate(item.captured_at)}{item.currency && item.currency !== 'current' ? ` · ${item.currency}` : ''}</small></button>) : <p className="explore-empty">No matching memories.</p>}
    </div>
  </div>
}
