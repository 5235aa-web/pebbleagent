import { reactive } from 'vue'
import { gateway } from './gateway'
import { isTauriDesktop } from './projectTerminal'

const SIZE_STORAGE_KEY = 'pebble-orbit-browser-size'
const DEFAULT_WIDTH = 560
const DEFAULT_HEIGHT = 500
const MIN_WIDTH = 360
const MAX_WIDTH = 2200
const MIN_HEIGHT = 280
const MAX_HEIGHT = 1600

export interface BrowserTabPayload {
  tabId: string
  label: string
  url: string
  title: string
  loading: boolean
  canGoBack: boolean
  canGoForward: boolean
}

export interface BrowserInfoPayload {
  tabId?: string
  activeTabId?: string
  tabs?: BrowserTabPayload[]
  url: string
  title: string
  canGoBack: boolean
  canGoForward: boolean
}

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

const initialSize = loadSavedSize()

export const embeddedBrowserState = reactive({
  open: false,
  maximized: false,
  width: initialSize.width,
  height: initialSize.height,
  activeTabId: '',
  tabs: [] as BrowserTabPayload[],
  url: 'https://www.google.com/?hl=en',
  title: '',
  loading: false,
  canGoBack: false,
  canGoForward: false,
  error: ''
})

export function saveBrowserSize(width: number, height: number): void {
  const w = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, Math.round(width)))
  const h = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, Math.round(height)))
  embeddedBrowserState.width = w
  embeddedBrowserState.height = h
  try {
    window.localStorage.setItem(SIZE_STORAGE_KEY, JSON.stringify({ width: w, height: h }))
  } catch {
    // ignore storage failures
  }
}

export function openEmbeddedBrowser(): void {
  embeddedBrowserState.open = true
}

export function closeEmbeddedBrowser(): void {
  embeddedBrowserState.open = false
  embeddedBrowserState.maximized = false
}

export function toggleEmbeddedBrowser(): void {
  if (embeddedBrowserState.open) {
    closeEmbeddedBrowser()
  } else {
    openEmbeddedBrowser()
  }
}

export function applyBrowserInfo(info: Partial<BrowserInfoPayload> & { loading?: boolean }): void {
  if (typeof info.activeTabId === 'string') embeddedBrowserState.activeTabId = info.activeTabId
  if (Array.isArray(info.tabs)) embeddedBrowserState.tabs = info.tabs
  if (typeof info.url === 'string' && info.url) embeddedBrowserState.url = info.url
  if (typeof info.title === 'string') embeddedBrowserState.title = info.title
  if (typeof info.loading === 'boolean') embeddedBrowserState.loading = info.loading
  if (typeof info.canGoBack === 'boolean') embeddedBrowserState.canGoBack = info.canGoBack
  if (typeof info.canGoForward === 'boolean') embeddedBrowserState.canGoForward = info.canGoForward
}

async function tauriInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<T>(cmd, args)
}

export function registerDesktopBrowser(): void {
  gateway.post('browser.register', { available: isTauriDesktop() })
}

export async function handleBrowserCommand(payload: Record<string, unknown>): Promise<void> {
  const requestId = typeof payload.request_id === 'string' ? payload.request_id : ''
  const action = typeof payload.action === 'string' ? payload.action : ''
  const params = (payload.params && typeof payload.params === 'object')
    ? (payload.params as Record<string, unknown>)
    : {}

  if (!requestId || !action) return
  if (!isTauriDesktop()) {
    // Non-desktop clients (e.g. LAN mobile browser) must not respond for the desktop WebView.
    return
  }

  const tabId = typeof params.tab_id === 'string' && params.tab_id.trim()
    ? params.tab_id.trim()
    : undefined

  try {
    let result: unknown = null
    if (action === 'navigate') {
      const url = typeof params.url === 'string' ? params.url : ''
      const waitMs = typeof params.wait_ms === 'number' ? params.wait_ms : 500
      const info = await tauriInvoke<BrowserInfoPayload>('browser_navigate', { url, waitMs, tabId })
      applyBrowserInfo({ ...info, loading: false })
      result = info
    } else if (action === 'eval') {
      const script = typeof params.script === 'string' ? params.script : ''
      result = await tauriInvoke<unknown>('browser_eval', { script, tabId })
    } else if (action === 'cdp') {
      const method = typeof params.method === 'string' ? params.method : ''
      const cdpParams = params.params ?? {}
      result = await tauriInvoke<unknown>('browser_cdp', { method, params: cdpParams, tabId })
    } else if (action === 'screenshot') {
      result = await tauriInvoke<unknown>('browser_screenshot', { tabId })
    } else if (action === 'list_tabs') {
      const info = await tauriInvoke<BrowserInfoPayload>('browser_list_tabs')
      applyBrowserInfo(info)
      result = info
    } else if (action === 'new_tab') {
      const url = typeof params.url === 'string' ? params.url : undefined
      const activate = typeof params.activate === 'boolean' ? params.activate : true
      const info = await tauriInvoke<BrowserInfoPayload>('browser_new_tab', { url, activate })
      applyBrowserInfo(info)
      result = info
    } else if (action === 'switch_tab') {
      const targetTab = typeof params.tab_id === 'string' ? params.tab_id : ''
      const info = await tauriInvoke<BrowserInfoPayload>('browser_switch_tab', { tabId: targetTab })
      applyBrowserInfo(info)
      result = info
    } else if (action === 'close_tab') {
      const targetTab = typeof params.tab_id === 'string' ? params.tab_id : ''
      const info = await tauriInvoke<BrowserInfoPayload>('browser_close_tab', { tabId: targetTab })
      applyBrowserInfo(info)
      result = info
    } else if (action === 'back') {
      const info = await tauriInvoke<BrowserInfoPayload>('browser_back', { tabId })
      applyBrowserInfo({ ...info, loading: false })
      result = info
    } else if (action === 'forward') {
      const info = await tauriInvoke<BrowserInfoPayload>('browser_forward', { tabId })
      applyBrowserInfo({ ...info, loading: false })
      result = info
    } else if (action === 'reload') {
      const info = await tauriInvoke<BrowserInfoPayload>('browser_reload', { tabId })
      applyBrowserInfo({ ...info, loading: false })
      result = info
    } else if (action === 'info') {
      const info = await tauriInvoke<BrowserInfoPayload>('browser_get_info', { tabId })
      applyBrowserInfo(info)
      result = info
    } else if (action === 'get_logs') {
      const onlyNew = typeof params.only_new === 'boolean' ? params.only_new : false
      const includeWarnings = typeof params.include_warnings === 'boolean' ? params.include_warnings : true
      const clear = typeof params.clear === 'boolean' ? params.clear : false
      const limit = typeof params.limit === 'number' ? params.limit : undefined
      result = await tauriInvoke<unknown>('browser_get_logs', {
        tabId,
        onlyNew,
        includeWarnings,
        clear,
        limit
      })
    } else if (action === 'show') {
      openEmbeddedBrowser()
      result = { open: true }
    } else {
      throw new Error(`Unknown browser action: ${action}`)
    }
    await gateway.request('browser.result', { request_id: requestId, ok: true, result })
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    embeddedBrowserState.error = message
    try {
      await gateway.request('browser.result', { request_id: requestId, ok: false, error: message })
    } catch {
      // ignore if socket dropped mid-reply
    }
  }
}
