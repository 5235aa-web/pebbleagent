<template>
  <Transition name="eb-pop">
    <aside
      v-show="embeddedBrowserState.open"
      ref="panelEl"
      class="emb-browser"
      :class="{
        'is-max': embeddedBrowserState.maximized,
        'is-loading': embeddedBrowserState.loading,
        'is-err': Boolean(embeddedBrowserState.error),
        'is-resizing': resizingEdge !== null
      }"
      :style="panelStyle"
      aria-label="Embedded browser"
    >
      <div
        v-if="!embeddedBrowserState.maximized"
        class="eb-resize-l"
        title="Drag to resize width"
        @pointerdown.prevent="startResize('left', $event)"
      ></div>
      <div
        v-if="!embeddedBrowserState.maximized"
        class="eb-resize-b"
        title="Drag to resize height"
        @pointerdown.prevent="startResize('bottom', $event)"
      ></div>
      <div
        v-if="!embeddedBrowserState.maximized"
        class="eb-resize-bl"
        title="Drag to resize"
        @pointerdown.prevent="startResize('both', $event)"
      ></div>

      <div v-if="desktopSupported" class="eb-tabbar" role="tablist" aria-label="Browser tabs">
        <div class="eb-tabs-scroll">
          <div
            v-for="tab in embeddedBrowserState.tabs"
            :key="tab.tabId"
            class="eb-tab"
            :class="{ active: tab.tabId === embeddedBrowserState.activeTabId, loading: tab.loading }"
            role="tab"
            :aria-selected="tab.tabId === embeddedBrowserState.activeTabId"
            :title="tab.title || tab.url"
            @click="switchTab(tab.tabId)"
          >
            <span class="eb-tab-dot"></span>
            <span class="eb-tab-title">{{ tabLabel(tab) }}</span>
            <button
              type="button"
              class="eb-tab-close"
              aria-label="Close tab"
              @click.stop="closeTab(tab.tabId)"
            >×</button>
          </div>
        </div>
        <button
          type="button"
          class="eb-ico-btn eb-new-tab"
          data-ftip="New tab"
          aria-label="New tab"
          @click="createNewTab"
        >+</button>
      </div>

      <header class="eb-head">
        <div class="eb-head-l">
          <span class="eb-dot"></span>
          <button
            type="button"
            class="eb-ico-btn"
            :disabled="!embeddedBrowserState.canGoBack"
            data-ftip="Back"
            aria-label="Back"
            @click="goBack"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>
          </button>
          <button
            type="button"
            class="eb-ico-btn"
            :disabled="!embeddedBrowserState.canGoForward"
            data-ftip="Forward"
            aria-label="Forward"
            @click="goForward"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>
          </button>
          <button
            type="button"
            class="eb-ico-btn"
            data-ftip="Reload"
            aria-label="Reload"
            @click="reloadPage"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><polyline points="21 3 21 9 15 9"/></svg>
          </button>

          <form class="eb-addr-form" @submit.prevent="submitUrl">
            <input
              v-model="urlInput"
              type="text"
              class="eb-addr-input"
              placeholder="Enter URL or search Google..."
              spellcheck="false"
              @focus="onAddressFocus"
            />
          </form>
        </div>

        <div class="eb-head-r">
          <button
            type="button"
            class="eb-ico-btn"
            :data-ftip="embeddedBrowserState.maximized ? 'Restore size' : 'Expand'"
            :aria-label="embeddedBrowserState.maximized ? 'Restore size' : 'Expand'"
            @click="toggleMaximize"
          >
            <svg v-if="!embeddedBrowserState.maximized" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
            <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
          </button>

          <button
            type="button"
            class="eb-ico-btn eb-close"
            data-ftip="Hide browser"
            aria-label="Close browser"
            @click="closeEmbeddedBrowser"
          >×</button>
        </div>
      </header>

      <div class="eb-body">
        <div v-if="!desktopSupported" class="eb-fallback">
          <b>Desktop shell required</b>
          <span>Embedded WebView2 browser runs inside the Tauri desktop app.</span>
        </div>
        <div v-else ref="hostEl" class="eb-webview-host">
          <div v-if="resizingEdge !== null" class="eb-resize-preview">
            <span class="eb-resize-dim">{{ embeddedBrowserState.width }} × {{ embeddedBrowserState.height }}</span>
          </div>
        </div>
      </div>
    </aside>
  </Transition>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { isTauriDesktop, closeProjectTerminal, projectTerminalState } from '../data/projectTerminal'
import {
  applyBrowserInfo,
  closeEmbeddedBrowser,
  embeddedBrowserState,
  saveBrowserSize,
  type BrowserInfoPayload,
  type BrowserTabPayload
} from '../data/embeddedBrowser'

interface BrowserStateEventPayload extends BrowserInfoPayload {
  loading: boolean
}

const desktopSupported = isTauriDesktop()
const panelEl = ref<HTMLElement | null>(null)
const hostEl = ref<HTMLElement | null>(null)
const urlInput = ref(embeddedBrowserState.url)
const resizingEdge = ref<'left' | 'bottom' | 'both' | null>(null)

interface SyncedBounds {
  x: number
  y: number
  width: number
  height: number
  visible: boolean
}

let resizeObserver: ResizeObserver | null = null
let workspaceEl: HTMLElement | null = null
let unlistenState: (() => void) | null = null
let boundsRaf: number | null = null
let transitionRaf: number | null = null
let transitionTimer: number | null = null
let lastSyncedBounds: SyncedBounds | null = null
let activeResizeCleanup: (() => void) | null = null

const panelStyle = computed(() =>
  embeddedBrowserState.maximized
    ? undefined
    : {
        width: `${embeddedBrowserState.width}px`,
        height: `${embeddedBrowserState.height}px`
      }
)

function tabLabel(tab: BrowserTabPayload): string {
  const title = (tab.title || '').trim()
  if (title && title !== 'New Tab') return title
  try {
    const u = new URL(tab.url)
    return u.hostname.replace(/^www\./, '') || tab.url
  } catch {
    return tab.url || 'New Tab'
  }
}

async function tauriInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<T>(cmd, args)
}

function boundsEqual(a: SyncedBounds | null, b: SyncedBounds): boolean {
  if (!a || a.visible !== b.visible) return false
  if (!b.visible) return true
  return (
    Math.abs(a.x - b.x) < 0.25 &&
    Math.abs(a.y - b.y) < 0.25 &&
    Math.abs(a.width - b.width) < 0.25 &&
    Math.abs(a.height - b.height) < 0.25
  )
}

function sendBounds(next: SyncedBounds, reportError = false): void {
  if (boundsEqual(lastSyncedBounds, next)) return
  lastSyncedBounds = next
  const call = tauriInvoke('browser_set_bounds', {
    x: next.x,
    y: next.y,
    width: next.width,
    height: next.height,
    visible: next.visible
  })
  if (reportError) {
    void call.catch(err => {
      lastSyncedBounds = null
      embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
    })
  } else {
    void call.catch(() => {
      lastSyncedBounds = null
    })
  }
}

function syncBoundsNow(): void {
  if (!desktopSupported) return
  if (!embeddedBrowserState.open || !hostEl.value || resizingEdge.value !== null) {
    sendBounds({ x: 0, y: 0, width: 1280, height: 800, visible: false })
    return
  }

  const rect = hostEl.value.getBoundingClientRect()
  if (rect.width < 40 || rect.height < 40) return
  sendBounds(
    {
      x: rect.left,
      y: rect.top,
      width: rect.width,
      height: rect.height,
      visible: true
    },
    true
  )
}

function scheduleBoundsSync(): void {
  if (!desktopSupported) return
  if (boundsRaf !== null) cancelAnimationFrame(boundsRaf)
  boundsRaf = requestAnimationFrame(() => {
    boundsRaf = null
    syncBoundsNow()
  })
}

function stopTransitionTracking(): void {
  if (transitionRaf !== null) {
    cancelAnimationFrame(transitionRaf)
    transitionRaf = null
  }
  if (transitionTimer !== null) {
    window.clearTimeout(transitionTimer)
    transitionTimer = null
  }
}

function startTransitionTracking(): void {
  if (!desktopSupported || !embeddedBrowserState.open) return
  stopTransitionTracking()
  const tick = () => {
    transitionRaf = null
    if (!embeddedBrowserState.open) return
    syncBoundsNow()
    transitionRaf = requestAnimationFrame(tick)
  }
  transitionRaf = requestAnimationFrame(tick)
  // Safety cap slightly longer than .workspace grid-template-columns (.26s)
  transitionTimer = window.setTimeout(() => {
    stopTransitionTracking()
    syncBoundsNow()
  }, 360)
}

function onWorkspaceTransitionStart(ev: TransitionEvent): void {
  if (ev.target === workspaceEl && ev.propertyName === 'grid-template-columns') {
    startTransitionTracking()
  }
}

function onWorkspaceTransitionEnd(ev: TransitionEvent): void {
  if (ev.target === workspaceEl && ev.propertyName === 'grid-template-columns') {
    stopTransitionTracking()
    scheduleBoundsSync()
  }
}

function onPanelTransitionEnd(ev: TransitionEvent): void {
  if (ev.target === panelEl.value && embeddedBrowserState.open) {
    scheduleBoundsSync()
  }
}

function ensureLayoutObservers(): void {
  if (!desktopSupported) return
  if (!resizeObserver) {
    resizeObserver = new ResizeObserver(() => {
      if (embeddedBrowserState.open) scheduleBoundsSync()
    })
  } else {
    resizeObserver.disconnect()
  }
  if (hostEl.value) resizeObserver.observe(hostEl.value)
  if (panelEl.value) resizeObserver.observe(panelEl.value)
  const streamEl = panelEl.value?.parentElement
  if (streamEl) resizeObserver.observe(streamEl)
  const ws = document.getElementById('workspace')
  if (ws) {
    resizeObserver.observe(ws)
    if (workspaceEl !== ws) {
      workspaceEl?.removeEventListener('transitionrun', onWorkspaceTransitionStart)
      workspaceEl?.removeEventListener('transitionstart', onWorkspaceTransitionStart)
      workspaceEl?.removeEventListener('transitionend', onWorkspaceTransitionEnd)
      workspaceEl?.removeEventListener('transitioncancel', onWorkspaceTransitionEnd)
      workspaceEl = ws
      workspaceEl.addEventListener('transitionrun', onWorkspaceTransitionStart)
      workspaceEl.addEventListener('transitionstart', onWorkspaceTransitionStart)
      workspaceEl.addEventListener('transitionend', onWorkspaceTransitionEnd)
      workspaceEl.addEventListener('transitioncancel', onWorkspaceTransitionEnd)
    }
  }
}

async function createNewTab(): Promise<void> {
  if (!desktopSupported) return
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_new_tab', { activate: true })
    applyBrowserInfo(info)
    urlInput.value = embeddedBrowserState.url
    scheduleBoundsSync()
  } catch (err) {
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

async function switchTab(tabId: string): Promise<void> {
  if (!desktopSupported || tabId === embeddedBrowserState.activeTabId) return
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_switch_tab', { tabId })
    applyBrowserInfo(info)
    urlInput.value = embeddedBrowserState.url
    scheduleBoundsSync()
  } catch (err) {
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

async function closeTab(tabId: string): Promise<void> {
  if (!desktopSupported) return
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_close_tab', { tabId })
    applyBrowserInfo(info)
    urlInput.value = embeddedBrowserState.url
    scheduleBoundsSync()
  } catch (err) {
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

async function submitUrl(): Promise<void> {
  if (!desktopSupported) return
  const target = urlInput.value.trim()
  if (!target) return
  embeddedBrowserState.error = ''
  embeddedBrowserState.loading = true
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_navigate', {
      url: target,
      waitMs: 250
    })
    applyBrowserInfo({ ...info, loading: false })
  } catch (err) {
    embeddedBrowserState.loading = false
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

async function goBack(): Promise<void> {
  if (!desktopSupported || !embeddedBrowserState.canGoBack) return
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_back')
    applyBrowserInfo({ ...info, loading: false })
  } catch (err) {
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

async function goForward(): Promise<void> {
  if (!desktopSupported || !embeddedBrowserState.canGoForward) return
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_forward')
    applyBrowserInfo({ ...info, loading: false })
  } catch (err) {
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

async function reloadPage(): Promise<void> {
  if (!desktopSupported) return
  try {
    const info = await tauriInvoke<BrowserInfoPayload>('browser_reload')
    applyBrowserInfo({ ...info, loading: false })
  } catch (err) {
    embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
  }
}

function onAddressFocus(ev: FocusEvent): void {
  const el = ev.target as HTMLInputElement | null
  el?.select()
}

function toggleMaximize(): void {
  embeddedBrowserState.maximized = !embeddedBrowserState.maximized
  void nextTick(() => {
    scheduleBoundsSync()
    setTimeout(scheduleBoundsSync, 200)
  })
}

function startResize(edge: 'left' | 'bottom' | 'both', startEvent: PointerEvent): void {
  if (startEvent.button !== 0 || embeddedBrowserState.maximized) return
  activeResizeCleanup?.()

  const handleEl = startEvent.currentTarget as HTMLElement | null
  const pointerId = startEvent.pointerId
  try {
    handleEl?.setPointerCapture?.(pointerId)
  } catch {
    // ignore if pointer capture is unsupported
  }

  resizingEdge.value = edge
  const prevCursor = document.body.style.cursor
  const prevUserSelect = document.body.style.userSelect
  document.body.style.cursor =
    edge === 'left' ? 'ew-resize' : edge === 'bottom' ? 'ns-resize' : 'nesw-resize'
  document.body.style.userSelect = 'none'
  // Hide the native WebView2 child HWND while dragging so it cannot intercept
  // pointermove/pointerup when shrinking or moving quickly across the panel.
  syncBoundsNow()

  const startX = startEvent.clientX
  const startY = startEvent.clientY
  const startW = panelEl.value?.offsetWidth || embeddedBrowserState.width
  const startH = panelEl.value?.offsetHeight || embeddedBrowserState.height
  const streamRect = panelEl.value?.parentElement?.getBoundingClientRect()
  const maxW = streamRect ? Math.max(360, Math.floor(streamRect.width - 44)) : 2200
  const maxH = streamRect ? Math.max(280, Math.floor(streamRect.height - 172)) : 1600

  const applyDelta = (clientX: number, clientY: number) => {
    const rawW = edge === 'left' || edge === 'both' ? startW + (startX - clientX) : startW
    const rawH = edge === 'bottom' || edge === 'both' ? startH + (clientY - startY) : startH
    saveBrowserSize(Math.min(rawW, maxW), Math.min(rawH, maxH))
  }

  const onMove = (ev: PointerEvent) => {
    if (ev.pointerId !== pointerId) return
    applyDelta(ev.clientX, ev.clientY)
  }

  const finish = () => {
    if (!activeResizeCleanup) return
    const cleanup = activeResizeCleanup
    activeResizeCleanup = null
    cleanup()
    resizingEdge.value = null
    void nextTick(() => {
      syncBoundsNow()
    })
  }

  const onUp = (ev: PointerEvent) => {
    if (ev.pointerId !== pointerId) return
    applyDelta(ev.clientX, ev.clientY)
    finish()
  }

  activeResizeCleanup = () => {
    document.body.style.cursor = prevCursor
    document.body.style.userSelect = prevUserSelect
    try {
      if (handleEl?.hasPointerCapture?.(pointerId)) {
        handleEl.releasePointerCapture(pointerId)
      }
    } catch {
      // ignore
    }
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', finish)
    window.removeEventListener('blur', finish)
  }

  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', finish)
  window.addEventListener('blur', finish)
}

watch(
  () => embeddedBrowserState.url,
  next => {
    if (document.activeElement?.className !== 'eb-addr-input') {
      urlInput.value = next
    }
  }
)

watch(
  () => embeddedBrowserState.open,
  async isOpen => {
    if (isOpen && projectTerminalState.open) {
      closeProjectTerminal()
    }
    await nextTick()
    if (isOpen && desktopSupported) {
      try {
        const info = await tauriInvoke<BrowserInfoPayload>('browser_ensure')
        applyBrowserInfo(info)
        urlInput.value = embeddedBrowserState.url
      } catch (err) {
        embeddedBrowserState.error = err instanceof Error ? err.message : String(err)
      }
      ensureLayoutObservers()
      scheduleBoundsSync()
      setTimeout(scheduleBoundsSync, 200)
    } else {
      activeResizeCleanup?.()
      activeResizeCleanup = null
      resizingEdge.value = null
      stopTransitionTracking()
      syncBoundsNow()
    }
  }
)

watch(
  () => projectTerminalState.open,
  termOpen => {
    if (termOpen && embeddedBrowserState.open) {
      closeEmbeddedBrowser()
    }
  }
)

onMounted(async () => {
  if (!desktopSupported) return
  try {
    const { listen } = await import('@tauri-apps/api/event')
    unlistenState = await listen<BrowserStateEventPayload>('browser:state', ev => {
      if (ev.payload) applyBrowserInfo(ev.payload)
    })
  } catch {
    // ignore event registration issues outside desktop
  }
  panelEl.value?.addEventListener('transitionend', onPanelTransitionEnd)
  ensureLayoutObservers()
  window.addEventListener('resize', scheduleBoundsSync)
})

onBeforeUnmount(() => {
  activeResizeCleanup?.()
  activeResizeCleanup = null
  resizingEdge.value = null
  stopTransitionTracking()
  if (boundsRaf !== null) cancelAnimationFrame(boundsRaf)
  resizeObserver?.disconnect()
  resizeObserver = null
  panelEl.value?.removeEventListener('transitionend', onPanelTransitionEnd)
  workspaceEl?.removeEventListener('transitionrun', onWorkspaceTransitionStart)
  workspaceEl?.removeEventListener('transitionstart', onWorkspaceTransitionStart)
  workspaceEl?.removeEventListener('transitionend', onWorkspaceTransitionEnd)
  workspaceEl?.removeEventListener('transitioncancel', onWorkspaceTransitionEnd)
  workspaceEl = null
  unlistenState?.()
  unlistenState = null
  window.removeEventListener('resize', scheduleBoundsSync)
  if (desktopSupported) {
    sendBounds({ x: 0, y: 0, width: 1280, height: 800, visible: false })
  }
})
</script>

<style scoped>
.emb-browser {
  position: absolute;
  top: 62px;
  right: 22px;
  max-width: calc(100% - 44px);
  max-height: calc(100% - 172px);
  display: flex;
  flex-direction: column;
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  background: var(--glass);
  backdrop-filter: blur(26px) saturate(1.4);
  -webkit-backdrop-filter: blur(26px) saturate(1.4);
  box-shadow: var(--shadow-1);
  overflow: hidden;
  z-index: 27;
}

.emb-browser.is-max {
  top: 62px;
  right: 22px;
  left: 22px;
  bottom: 110px;
  width: auto !important;
  height: auto !important;
  max-width: none;
  max-height: none;
  z-index: 31;
}

.eb-pop-enter-active,
.eb-pop-leave-active {
  transition: transform .18s var(--ease-out), opacity .16s var(--ease);
}
.eb-pop-enter-from,
.eb-pop-leave-to {
  transform: translateY(-6px) scale(.985);
  opacity: 0;
}

.eb-resize-l {
  position: absolute;
  top: 0;
  bottom: 10px;
  left: 0;
  width: 8px;
  cursor: ew-resize;
  touch-action: none;
  z-index: 6;
}
.eb-resize-l::after {
  content: '';
  position: absolute;
  top: 44px;
  bottom: 10px;
  left: 2px;
  width: 2px;
  border-radius: 999px;
  background: var(--accent);
  opacity: 0;
  transition: opacity .15s var(--ease);
}
.eb-resize-l:hover::after,
.emb-browser.is-resizing .eb-resize-l::after {
  opacity: .45;
}

.eb-resize-b {
  position: absolute;
  left: 10px;
  right: 0;
  bottom: 0;
  height: 8px;
  cursor: ns-resize;
  touch-action: none;
  z-index: 6;
}
.eb-resize-b::after {
  content: '';
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 2px;
  height: 2px;
  border-radius: 999px;
  background: var(--accent);
  opacity: 0;
  transition: opacity .15s var(--ease);
}
.eb-resize-b:hover::after,
.emb-browser.is-resizing .eb-resize-b::after {
  opacity: .45;
}

.eb-resize-bl {
  position: absolute;
  left: 0;
  bottom: 0;
  width: 12px;
  height: 12px;
  cursor: nesw-resize;
  touch-action: none;
  z-index: 7;
}
.eb-resize-bl::after {
  content: '';
  position: absolute;
  left: 3px;
  bottom: 3px;
  width: 5px;
  height: 5px;
  border-left: 1.5px solid var(--muted);
  border-bottom: 1.5px solid var(--muted);
  border-bottom-left-radius: 2px;
  opacity: .45;
  transition: opacity .15s var(--ease), border-color .15s var(--ease);
}
.eb-resize-bl:hover::after,
.emb-browser.is-resizing .eb-resize-bl::after {
  opacity: 1;
  border-color: var(--accent);
}

.eb-tabbar {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 5px 8px 3px 8px;
  border-bottom: 1px solid var(--line-2);
  user-select: none;
}

.eb-tabs-scroll {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 4px;
  overflow-x: auto;
  scrollbar-width: none;
}
.eb-tabs-scroll::-webkit-scrollbar {
  display: none;
}

.eb-tab {
  flex: 0 1 140px;
  min-width: 72px;
  max-width: 160px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 0 5px 0 8px;
  border-radius: 7px;
  border: 1px solid transparent;
  background: color-mix(in srgb, var(--surface-2) 55%, transparent);
  color: var(--muted);
  font-size: 10.5px;
  cursor: pointer;
  transition: background .15s var(--ease), color .15s var(--ease), border-color .15s var(--ease);
}
.eb-tab:hover {
  color: var(--ink);
  background: color-mix(in srgb, var(--surface-2) 85%, transparent);
}
.eb-tab.active {
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  border-color: var(--line);
  color: var(--ink);
  font-weight: 500;
}

.eb-tab-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  flex: none;
  background: var(--faint);
}
.eb-tab.active .eb-tab-dot {
  background: var(--ok);
}
.eb-tab.loading .eb-tab-dot {
  background: var(--accent);
}

.eb-tab-title {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.eb-tab-close {
  flex: none;
  width: 15px;
  height: 15px;
  display: inline-grid;
  place-items: center;
  border: none;
  background: none;
  border-radius: 4px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1;
  cursor: pointer;
}
.eb-tab-close:hover {
  background: color-mix(in srgb, var(--surface-3) 80%, transparent);
  color: var(--ink);
}

.eb-new-tab {
  font-size: 14px;
  font-weight: 500;
}

.eb-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 9px 6px 10px;
  border-bottom: 1px solid var(--line-2);
  background: transparent;
  user-select: none;
}

.eb-head-l {
  min-width: 0;
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  gap: 4px;
}

.eb-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
  margin-right: 2px;
  background: var(--ok);
}
.emb-browser.is-loading .eb-dot {
  background: var(--accent);
}
.emb-browser.is-err .eb-dot {
  background: var(--err);
}

.eb-addr-form {
  flex: 1 1 auto;
  min-width: 0;
  margin-left: 2px;
}

.eb-addr-input {
  width: 100%;
  height: 23px;
  padding: 0 9px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: color-mix(in srgb, var(--surface-2) 72%, transparent);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 11px;
  outline: none;
  transition: border-color .15s var(--ease), background .15s var(--ease);
}
.eb-addr-input:focus {
  border-color: color-mix(in srgb, var(--accent) 55%, transparent);
  background: color-mix(in srgb, var(--surface) 88%, transparent);
}

.eb-head-r {
  flex: none;
  display: flex;
  align-items: center;
  gap: 2px;
}

.eb-ico-btn {
  width: 22px;
  height: 22px;
  display: inline-grid;
  place-items: center;
  border: none;
  background: none;
  border-radius: 6px;
  color: var(--muted);
  cursor: pointer;
  transition: background .15s var(--ease), color .15s var(--ease);
}
.eb-ico-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--surface-3) 70%, transparent);
  color: var(--ink);
}
.eb-ico-btn:disabled {
  opacity: .35;
  cursor: default;
}
.eb-close {
  font-size: 16px;
  line-height: 1;
}

.eb-body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 0 7px 8px 8px;
  background: transparent;
  overflow: hidden;
}
.emb-browser.is-max .eb-body {
  padding: 0;
}

.eb-webview-host {
  position: relative;
  width: 100%;
  height: 100%;
  background: var(--surface);
  border: 1px solid var(--line-2);
  border-radius: 6px;
  overflow: hidden;
}
.emb-browser.is-max .eb-webview-host {
  border: none;
  border-radius: 0;
}

.eb-resize-preview {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: color-mix(in srgb, var(--surface) 88%, transparent);
  pointer-events: none;
}

.eb-resize-dim {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--glass);
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
}

.eb-fallback {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  padding: 16px;
  color: var(--muted);
  font-size: 11.5px;
}
.eb-fallback b {
  color: var(--ink);
  font-weight: 600;
}
</style>
