import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { PAGE_SIZE, fromStored, type Filter, type Memory, type Sort, type StoredMemory } from '../lib/memory'
import type { Currency, MemoryType } from '../memoryModel'

export type InterpretedClues = { approximate_date?: string | null; source_domain?: string | null; source_type?: string | null }
type ListResponse = {
  items: StoredMemory[]; total: number; total_is_estimate?: boolean; match_mode?: string; ai_status?: string
  low_confidence?: boolean; alternative_items?: StoredMemory[]; interpreted_clues?: InterpretedClues
}

/**
 * Library and search state. It lives in the app shell so filters, page, and query survive
 * moving between views and opening a memory, as before the view split.
 */
export function useMemoryList(mode: 'memories' | 'search' | null, aiEnabled: boolean) {
  const [items, setItems] = useState<Memory[]>([])
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [sort, setSort] = useState<Sort>('recent')
  const [memoryType, setMemoryType] = useState<'all' | MemoryType>('all')
  const [currency, setCurrency] = useState<'all' | Currency>('all')
  const [page, setPage] = useState(0)
  const [total, setTotal] = useState(0)
  const [totalIsEstimate, setTotalIsEstimate] = useState(false)
  const [searchDomain, setSearchDomain] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [projectId, setProjectId] = useState('')
  const [tagId, setTagId] = useState('')
  const [collectionId, setCollectionId] = useState('')
  const [matchMode, setMatchMode] = useState('all_words')
  const [aiStatus, setAIStatus] = useState('disabled')
  const [lowConfidence, setLowConfidence] = useState(false)
  const [alternatives, setAlternatives] = useState<Memory[]>([])
  const [clues, setClues] = useState<InterpretedClues>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const requestId = useRef(0)

  const load = useCallback(async (silent = false, pageNumber = page) => {
    const current = ++requestId.current
    if (!mode) { setItems([]); setTotal(0); setLoading(false); return }
    if (!silent) { setLoading(true); setError('') }
    try {
      const params = new URLSearchParams({ q: query, kind: filter, limit: String(PAGE_SIZE), offset: String(pageNumber * PAGE_SIZE) })
      if (memoryType !== 'all') params.set('memory_type', memoryType)
      if (currency !== 'all') params.set('currency', currency)
      if (mode === 'memories') params.set('sort', sort)
      if (mode === 'search') {
        if (searchDomain.trim()) params.set('domain', searchDomain.trim())
        if (dateFrom) params.set('date_from', dateFrom)
        if (dateTo) params.set('date_to', dateTo)
        if (projectId) params.set('project_id', projectId)
        if (tagId) params.set('tag_id', tagId)
        if (collectionId) params.set('collection_id', collectionId)
      }
      const endpoint = mode === 'search' ? aiEnabled ? 'ai/search' : 'search' : 'memories'
      const result = await api<ListResponse>(`/${endpoint}?${params}`)
      if (current !== requestId.current) return
      setItems(result.items.map(fromStored)); setTotal(result.total); setTotalIsEstimate(result.total_is_estimate ?? false)
      setMatchMode(result.match_mode ?? 'all_words'); setAIStatus(result.ai_status ?? 'disabled')
      setLowConfidence(result.low_confidence ?? false); setAlternatives((result.alternative_items ?? []).map(fromStored))
      setClues(result.interpreted_clues ?? {})
    } catch (cause) {
      if (!silent && current === requestId.current) setError(cause instanceof Error ? cause.message : 'Could not load memories.')
    } finally {
      if (!silent && current === requestId.current) setLoading(false)
    }
  }, [mode, query, filter, page, sort, memoryType, currency, searchDomain, dateFrom, dateTo, projectId, tagId, collectionId, aiEnabled])

  useEffect(() => {
    const timer = window.setTimeout(() => { void load() }, 180)
    return () => window.clearTimeout(timer)
  }, [load])

  // Poll while uploads or fetches are still processing.
  useEffect(() => {
    if (!items.some(item => item.status === 'pending' || item.status === 'processing')) return
    const timer = window.setInterval(() => { void load(true) }, 3000)
    return () => window.clearInterval(timer)
  }, [items, load])

  const hasSearchFilters = Boolean(searchDomain || dateFrom || dateTo || projectId || tagId || collectionId)
  function clearSearchFilters() {
    setSearchDomain(''); setDateFrom(''); setDateTo(''); setProjectId(''); setTagId(''); setCollectionId(''); setPage(0)
  }

  return {
    items, total, totalIsEstimate, loading, error, setError, load,
    query, setQuery, filter, setFilter, sort, setSort, page, setPage, memoryType, setMemoryType, currency, setCurrency,
    searchDomain, setSearchDomain, dateFrom, setDateFrom, dateTo, setDateTo, projectId, setProjectId,
    tagId, setTagId, collectionId, setCollectionId, hasSearchFilters, clearSearchFilters,
    matchMode, aiStatus, lowConfidence, alternatives, clues,
  }
}

export type MemoryList = ReturnType<typeof useMemoryList>
