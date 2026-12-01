import { reactive } from 'vue'
import { projects, sessionState } from './store'

export type ShellKind = 'powershell' | 'cmd'
export type TerminalStatus = 'idle' | 'starting' | 'live' | 'exited' | 'error'

const SIZE_STORAGE_KEY = 'pebble-orbit-term-size'
const DEFAULT_WIDTH = 380
const DEFAULT_HEIGHT = 340
const MIN_WIDTH = 280
const MAX_WIDTH = 760
const MIN_HEIGHT = 200
const MAX_HEIGHT = 640

function loadSavedSize(): { width: number; height: number } {
  try {
    const raw = window.localStorage.getItem(SIZE_STORAGE_KEY)
    if (raw) {
      const parsed = JSON.parse(raw) as { width?: number; height?: number }
      const width = Number(parsed.width)
      const height = Number(parsed.height)
      return {
        width: Number.isFinite(width) ? Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.round(width))) : DEFAULT_WIDTH,
        height: Number.isFinite(height) ? Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, Math.round(height))) : DEFAULT_HEIGHT
      }
    }
  } catch {
    // ignore storage failures
  }
  return { width: DEFAULT_WIDTH, height: DEFAULT_HEIGHT }
}

export function saveTerminalSize(width: number, height: number): void {
  const w = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.round(width)))
  const h = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, Math.round(height)))
  projectTerminalState.width = w
  projectTerminalState.height = h
  try {
    window.localStorage.setItem(SIZE_STORAGE_KEY, JSON.stringify({ width: w, height: h }))
  } catch {
    // ignore storage failures
  }
}

export function isTauriDesktop(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

export function currentProjectRoot(): string {
  return (projects.active || sessionState.projectPath || '').trim()
}

const initialSize = loadSavedSize()

export const projectTerminalState = reactive({
  open: false,
  maximized: false,
  width: initialSize.width,
  height: initialSize.height,
  sessionId: null as string | null,
  cwd: '',
  shell: 'powershell' as ShellKind,
  status: 'idle' as TerminalStatus,
  exitCode: null as number | null,
  error: ''
})

export function openProjectTerminal(): void {
  projectTerminalState.open = true
}

export function closeProjectTerminal(): void {
  projectTerminalState.open = false
  projectTerminalState.maximized = false
}

export function toggleProjectTerminal(): void {
  if (projectTerminalState.open) {
    closeProjectTerminal()
  } else {
    openProjectTerminal()
  }
}
