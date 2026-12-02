// Narrow, typed wrapper over the Rust commands. Uses Tauri's internal IPC directly so the UI
// needs no extra npm dependency. Outside the desktop shell every call fails with a clear message.
type Internals = { invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown> }
declare global { interface Window { __TAURI_INTERNALS__?: Internals; __contextosSetMode?: (mode: string) => void } }

export const insideDesktop = () => Boolean(window.__TAURI_INTERNALS__)

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const ipc = window.__TAURI_INTERNALS__
  if (!ipc) throw new Error('This screen only works inside the Context OS desktop app.')
  try { return await ipc.invoke(command, args) as T }
  catch (cause) { throw new Error(typeof cause === 'string' ? cause : cause instanceof Error ? cause.message : 'The desktop app could not complete that action.') }
}

export type ShortcutAction = 'palette' | 'remember' | 'recall' | 'compile' | 'resume'
export type Status = {
  paired: boolean; connected: boolean; email: string | null; device_name: string | null; base_url: string
  private_mode: boolean; autostart: boolean; shortcuts: [string, string][]; shortcut_errors: string[]; excluded_apps: string[]; problem: string | null
}
export type SearchItem = { id: string; title: string; kind: string; captured_at: string; snippet?: string | null; page_number?: number | null; status_labels?: string[]; match_reasons?: string[]; source_uri?: string | null }
export type Preview = SearchItem & { preview: string; preview_truncated: boolean; user_note: string; related: { id: string; title: string; relation_type: string; direction: string }[]; currency?: string; memory_type?: string }
export type PacketItem = { id: string; memory_id: string; title: string; text: string; reason: string; trust_label: string; page_number: number | null; passage_id: string | null }
export type Packet = { id: string; objective: string; estimated_tokens: number; token_budget: number; sections: { key: string; title: string; items: PacketItem[] }[]; secret_findings: { kind: string; excerpt: string }[] }

type Line = { text: string; why?: string; source: { type: string; id: string; title: string } }
export type Resume = {
  working_on: { text: string; project: string | null; started_at: string; ended_at: string | null }
  why: Line[]; completed: Line[]; problems: Line[]; decisions: Line[]; unresolved: Line[]; next_steps: Line[]
  resources: { kind: string; value: string; title: string; openable: boolean }[]; note: string
}

export const bridge = {
  status: () => call<Status>('status'),
  pair: (baseUrl: string, code: string, deviceName: string) => call<Status>('pair', { baseUrl, code, deviceName }),
  unpair: () => call<Status>('unpair'),
  search: (query: string) => call<{ items: SearchItem[]; ai_status?: string }>('search', { query }),
  getMemory: (id: string) => call<Preview>('get_memory', { id }),
  captureText: (text: string, title?: string, note?: string) => call<SearchItem>('capture_text', { text, title: title || null, note: note || null }),
  compile: (objective: string, mode: 'quick' | 'balanced' | 'deep') => call<Packet>('compile', { objective, mode }),
  resume: () => call<Resume>('resume'),
  checkpoint: (objective: string, reason: string, completed: string[], nextSteps: string[], openQuestions: string[]) =>
    call<{ id: string }>('checkpoint', { objective, reason, completed, nextSteps, openQuestions }),
  copy: (text: string) => call<void>('copy_to_clipboard', { text }),
  openUrl: (url: string) => call<void>('open_url', { url }),
  hide: () => call<void>('hide_palette'),
  setPrivateMode: (enabled: boolean) => call<boolean>('set_private_mode', { enabled }),
  setAutostart: (enabled: boolean) => call<boolean>('set_autostart', { enabled }),
  setExcludedApps: (apps: string[]) => call<string[]>('set_excluded_apps', { apps }),
  setShortcut: (action: ShortcutAction, accelerator: string) => call<Status>('set_shortcut', { action, accelerator }),
}
