import { useEffect, useState } from 'react'

export type ThemeChoice = 'light' | 'dark' | 'system'
const KEY = 'contextos-theme'

function stored(): ThemeChoice {
  try {
    const value = window.localStorage.getItem(KEY)
    return value === 'dark' || value === 'system' ? value : 'light'
  } catch { return 'light' }
}

export function resolveTheme(choice: ThemeChoice): 'light' | 'dark' {
  if (choice !== 'system') return choice
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function applyTheme(choice: ThemeChoice) {
  const theme = resolveTheme(choice)
  document.documentElement.dataset.theme = theme
  document.documentElement.style.colorScheme = theme
}

/** Light is the default; the choice is remembered in localStorage and 'system' follows the OS. */
export function useTheme(): [ThemeChoice, (value: ThemeChoice) => void] {
  const [choice, setChoice] = useState<ThemeChoice>(stored)
  useEffect(() => {
    applyTheme(choice)
    if (choice !== 'system' || !window.matchMedia) return
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => applyTheme('system')
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [choice])
  function update(value: ThemeChoice) {
    try { window.localStorage.setItem(KEY, value) } catch { /* storage unavailable: keep for this session */ }
    setChoice(value)
  }
  return [choice, update]
}

// Apply before React renders so the first paint uses the remembered theme.
applyTheme(stored())
