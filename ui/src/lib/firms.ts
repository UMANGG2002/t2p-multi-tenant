// Firms this browser knows the API key for, kept in localStorage so you can switch between
// them (handy for checking that one firm never sees another's data).
// Local development tool only: a real product would never keep API keys in the browser.

import { useSyncExternalStore } from "react"

export type SavedFirm = {
  id: string
  name: string
  apiKey: string
  webhookSecret?: string
  addedAt: string
}

type State = { firms: SavedFirm[]; activeId: string | null }

const STORAGE_KEY = "t2p-ui.firms.v1"
const EMPTY: State = { firms: [], activeId: null }

let state: State = load()
const listeners = new Set<() => void>()

function load(): State {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return EMPTY
    const parsed = JSON.parse(raw) as State
    return Array.isArray(parsed.firms) ? parsed : EMPTY
  } catch {
    return EMPTY
  }
}

function save(next: State) {
  state = next
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Storage full or blocked: keep working in memory for this tab.
  }
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  const onStorage = (event: StorageEvent) => {
    if (event.key === STORAGE_KEY) {
      state = load()
      listener()
    }
  }
  window.addEventListener("storage", onStorage) // keep several tabs in step
  return () => {
    listeners.delete(listener)
    window.removeEventListener("storage", onStorage)
  }
}

export const firmsStore = {
  // activate: false keeps the current page on screen, e.g. while new credentials are shown.
  add(firm: SavedFirm, { activate = true }: { activate?: boolean } = {}) {
    const others = state.firms.filter((existing) => existing.id !== firm.id)
    save({ firms: [...others, firm], activeId: activate ? firm.id : state.activeId })
  },
  activate(id: string) {
    if (state.firms.some((firm) => firm.id === id)) save({ ...state, activeId: id })
  },
  // Ends the session without forgetting the firm's API key, so it's one click to log back in.
  logout() {
    save({ ...state, activeId: null })
  },
  rename(id: string, name: string) {
    save({ ...state, firms: state.firms.map((f) => (f.id === id ? { ...f, name } : f)) })
  },
  remove(id: string) {
    const firms = state.firms.filter((firm) => firm.id !== id)
    const activeId = state.activeId === id ? (firms.at(-1)?.id ?? null) : state.activeId
    save({ firms, activeId })
  },
}

export function useFirms() {
  const current = useSyncExternalStore(subscribe, () => state)
  const active = current.firms.find((firm) => firm.id === current.activeId) ?? null
  return { firms: current.firms, active }
}
