import { useEffect, useState } from 'react'

// Dependency-free hash routing: #/decisions, #/projects/<id>, #/settings/tokens.
export type RouteName = 'home' | 'inbox' | 'memories' | 'search' | 'projects' | 'graph' | 'timeline'
  | 'decisions' | 'corrections' | 'preferences' | 'packets' | 'sessions' | 'resume' | 'privacy' | 'settings'

const NAMES: RouteName[] = ['home', 'inbox', 'memories', 'search', 'projects', 'graph', 'timeline',
  'decisions', 'corrections', 'preferences', 'packets', 'sessions', 'resume', 'privacy', 'settings']
// Earlier builds used view names; keep old bookmarks working.
const ALIASES: Record<string, RouteName> = { library: 'memories', connections: 'graph', organization: 'projects', ai_settings: 'settings' }

export type Route = { name: RouteName; param: string | null }

export function parseRoute(hash: string): Route {
  const [first = '', second = null] = hash.replace(/^#\/?/, '').split('?')[0].split('/').filter(Boolean)
  const name = (NAMES as string[]).includes(first) ? first as RouteName : ALIASES[first] ?? 'home'
  return { name, param: second }
}

export function navigate(name: RouteName, param?: string | null) {
  const next = `#/${name}${param ? `/${param}` : ''}`
  if (window.location.hash !== next) window.location.hash = next
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash))
  useEffect(() => {
    const onChange = () => setRoute(parseRoute(window.location.hash))
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}
