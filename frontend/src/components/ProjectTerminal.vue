<template>
  <Transition name="pt-pop">
    <aside
      v-show="projectTerminalState.open"
      class="proj-term"
      :class="{
        'is-max': projectTerminalState.maximized,
        'is-live': projectTerminalState.status === 'live',
        'is-err': projectTerminalState.status === 'error'
      }"
      :style="panelStyle"
      aria-label="Project terminal"
    >
      <div
        v-if="!projectTerminalState.maximized"
        class="pt-resize-l"
        title="Drag to resize width"
        @mousedown.prevent="startResize('left', $event)"
      ></div>
      <div
        v-if="!projectTerminalState.maximized"
        class="pt-resize-b"
        title="Drag to resize height"
        @mousedown.prevent="startResize('bottom', $event)"
      ></div>
      <div
        v-if="!projectTerminalState.maximized"
        class="pt-resize-bl"
        title="Drag to resize"
        @mousedown.prevent="startResize('both', $event)"
      ></div>

      <header class="pt-head">
        <div class="pt-head-l">
          <span class="pt-dot"></span>
          <span class="pt-title">terminal</span>
          <span class="pt-cwd" :data-ftip="displayCwd">{{ shortCwd }}</span>
          <button
            v-if="canSyncProjectDir"
            type="button"
            class="pt-sync-btn"
            :data-ftip="`Switch directory to ${activeProject}`"
            @click="syncToProjectRoot"
          >cd</button>
        </div>

        <div class="pt-head-r">
          <div class="pt-shells" role="group" aria-label="Shell">
            <button
              type="button"
              class="pt-shell-btn"
              :class="{ on: projectTerminalState.shell === 'powershell' }"
              @click="switchShell('powershell')"
            >ps</button>
            <button
              type="button"
              class="pt-shell-btn"
              :class="{ on: projectTerminalState.shell === 'cmd' }"
              @click="switchShell('cmd')"
            >cmd</button>
          </div>

          <button
            type="button"
            class="pt-ico-btn"
            data-ftip="Clear buffer"
            aria-label="Clear buffer"
            @click="clearTerminal"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
          </button>

          <button
            type="button"
            class="pt-ico-btn"
            data-ftip="Restart shell in project root"
            aria-label="Restart shell"
            @click="restartTerminal"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><polyline points="21 3 21 9 15 9"/></svg>
          </button>

          <button
            type="button"
            class="pt-ico-btn"
            :data-ftip="projectTerminalState.maximized ? 'Restore size' : 'Expand'"
            :aria-label="projectTerminalState.maximized ? 'Restore size' : 'Expand'"
            @click="toggleMaximize"
          >
            <svg v-if="!projectTerminalState.maximized" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
            <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
          </button>

          <button
            type="button"
            class="pt-ico-btn pt-close"
            data-ftip="Hide terminal"
            aria-label="Close terminal"
            @click="closeProjectTerminal"
          >×</button>
        </div>
      </header>

      <div class="pt-body">
        <div v-if="!desktopSupported" class="pt-fallback">
          <b>Desktop shell required</b>
          <span>Native PTY terminal runs inside the Tauri desktop app.</span>
        </div>
        <div v-else-if="projectTerminalState.status === 'error'" class="pt-fallback is-err">
          <b>Failed to start terminal</b>
          <span>{{ projectTerminalState.error }}</span>
          <button type="button" class="pt-retry-btn" @click="restartTerminal">Retry</button>
        </div>
        <div
          v-show="desktopSupported && projectTerminalState.status !== 'error'"
          ref="termEl"
          class="pt-xterm-host"
          @click="focusTerminal"
        ></div>
      </div>
    </aside>
  </Transition>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Terminal, type ITheme } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import {
  closeProjectTerminal,
  currentProjectRoot,
  isTauriDesktop,
  projectTerminalState,
  saveTerminalSize,
  type ShellKind
} from '../data/projectTerminal'

interface PtySpawnResult {
  id: string
  cwd: string
  shell: string
}

interface PtyOutputPayload {
  id: string
  data: string
}

interface PtyExitPayload {
  id: string
  code: number | null
}

const desktopSupported = isTauriDesktop()
const termEl = ref<HTMLElement | null>(null)

let term: Terminal | null = null
let fitAddon: FitAddon | null = null
let resizeObserver: ResizeObserver | null = null
let themeObserver: MutationObserver | null = null
let unlistenOutput: (() => void) | null = null
let unlistenExit: (() => void) | null = null
let fitRaf: number | null = null
let spawning = false

const LIGHT_THEME: ITheme = {
  background: 'rgba(255, 253, 249, 0)',
  foreground: '#17130F',
  cursor: '#D64E2A',
  cursorAccent: '#FFFDF9',
  selectionBackground: 'rgba(214, 78, 42, 0.22)',
  black: '#17130F',
  red: '#B33225',
  green: '#236B42',
  yellow: '#946312',
  blue: '#22507A',
  magenta: '#7D389C',
  cyan: '#196A5F',
  white: '#3E362D',
  brightBlack: '#85796B',
  brightRed: '#D64E2A',
  brightGreen: '#2F7D4F',
  brightYellow: '#A87218',
  brightBlue: '#2B6396',
  brightMagenta: '#9646B8',
  brightCyan: '#1F7A6E',
  brightWhite: '#17130F'
}

const DARK_THEME: ITheme = {
  background: 'rgba(22, 19, 16, 0)',
  foreground: '#F4EDE2',
  cursor: '#FF7A4D',
  cursorAccent: '#161310',
  selectionBackground: 'rgba(255, 122, 77, 0.24)',
  black: '#1D1915',
  red: '#FF6B5E',
  green: '#5BC98A',
  yellow: '#E0AE55',
  blue: '#6BA4D9',
  magenta: '#C58AF9',
  cyan: '#5FD3C4',
  white: '#D6CCBE',
  brightBlack: '#9C9184',
  brightRed: '#FF8B7F',
  brightGreen: '#7BE0A5',
  brightYellow: '#F0C571',
  brightBlue: '#8BBDF0',
  brightMagenta: '#D8ADFF',
  brightCyan: '#7FE6D8',
  brightWhite: '#FFFDF9'
}

function resolveTheme(): ITheme {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? DARK_THEME : LIGHT_THEME
}

const panelStyle = computed(() =>
  projectTerminalState.maximized
    ? undefined
    : {
        width: `${projectTerminalState.width}px`,
        height: `${projectTerminalState.height}px`
      }
)

const activeProject = computed(() => currentProjectRoot())

const displayCwd = computed(() => projectTerminalState.cwd || activeProject.value || 'default directory')

const shortCwd = computed(() => {
  const raw = displayCwd.value.replace(/[\\/]+$/, '')
  if (!raw) return '—'
  const parts = raw.split(/[\\/]/).filter(Boolean)
  return parts[parts.length - 1] || raw
})

function normPath(p: string): string {
  return p.trim().replace(/[\\/]+$/, '').toLowerCase()
}

const canSyncProjectDir = computed(() => {
  if (projectTerminalState.status !== 'live') return false
  if (!activeProject.value || !projectTerminalState.cwd) return false
  return normPath(activeProject.value) !== normPath(projectTerminalState.cwd)
})

async function tauriInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<T>(cmd, args)
}

function scheduleFit(): void {
  if (!projectTerminalState.open || !term || !fitAddon) return
  if (fitRaf !== null) cancelAnimationFrame(fitRaf)
  fitRaf = requestAnimationFrame(() => {
    fitRaf = null
    if (!term || !fitAddon || !termEl.value) return
    if (termEl.value.clientWidth < 40 || termEl.value.clientHeight < 24) return
    try {
      fitAddon.fit()
    } catch {
      // ignore transient layout errors
    }
  })
}

function focusTerminal(): void {
  term?.focus()
}

function ensureXterm(): void {
  if (term || !termEl.value) return
  const instance = new Terminal({
    allowTransparency: true,
    minimumContrastRatio: 4.5,
    cursorBlink: true,
    cursorStyle: 'bar',
    fontFamily: '"JetBrains Mono", "Cascadia Code", "SF Mono", Consolas, monospace',
    fontSize: 12,
    lineHeight: 1.38,
    scrollback: 5000,
    allowProposedApi: false,
    theme: resolveTheme()
  })
  const addon = new FitAddon()
  instance.loadAddon(addon)
  instance.open(termEl.value)

  instance.attachCustomKeyEventHandler(ev => {
    if (ev.type === 'keydown' && ev.ctrlKey && !ev.altKey && (ev.key === 'c' || ev.key === 'C')) {
      if (instance.hasSelection()) {
        const text = instance.getSelection()
        if (text && navigator.clipboard?.writeText) {
          void navigator.clipboard.writeText(text)
        }
        instance.clearSelection()
        return false
      }
    }
    return true
  })

  instance.onData(data => {
    const id = projectTerminalState.sessionId
    if (!id || projectTerminalState.status !== 'live') return
    void tauriInvoke('pty_write', { id, data }).catch(err => {
      console.warn('[Terminal] write failed', err)
    })
  })

  instance.onResize(({ cols, rows }) => {
    const id = projectTerminalState.sessionId
    if (!id || projectTerminalState.status !== 'live') return
    void tauriInvoke('pty_resize', { id, cols, rows }).catch(() => {})
  })

  term = instance
  fitAddon = addon

  resizeObserver = new ResizeObserver(() => {
    scheduleFit()
  })
  resizeObserver.observe(termEl.value)
}

async function ensureListeners(): Promise<void> {
  if (!desktopSupported || (unlistenOutput && unlistenExit)) return
  const { listen } = await import('@tauri-apps/api/event')
  if (!unlistenOutput) {
    unlistenOutput = await listen<PtyOutputPayload>('pty-output', ev => {
      if (ev.payload.id !== projectTerminalState.sessionId) return
      term?.write(ev.payload.data)
    })
  }
  if (!unlistenExit) {
    unlistenExit = await listen<PtyExitPayload>('pty-exit', ev => {
      if (ev.payload.id !== projectTerminalState.sessionId) return
      projectTerminalState.status = 'exited'
      projectTerminalState.exitCode = ev.payload.code ?? null
      projectTerminalState.sessionId = null
      const codeStr = ev.payload.code != null ? ` (code ${ev.payload.code})` : ''
      term?.writeln(`\r\n\x1b[2m[exited${codeStr} — click Restart]\x1b[0m`)
    })
  }
}

async function spawnShell(): Promise<void> {
  if (!desktopSupported || spawning) return
  spawning = true
  projectTerminalState.status = 'starting'
  projectTerminalState.error = ''
  projectTerminalState.exitCode = null

  try {
    await ensureListeners()
    ensureXterm()
    await nextTick()
    if (term && fitAddon && termEl.value && termEl.value.clientWidth > 40) {
      try {
        fitAddon.fit()
      } catch {
        // ignore
      }
    }
    const cols = term?.cols || 50
    const rows = term?.rows || 18
    const targetCwd = currentProjectRoot()
    const res = await tauriInvoke<PtySpawnResult>('pty_spawn', {
      cwd: targetCwd || undefined,
      cols,
      rows,
      shell: projectTerminalState.shell
    })
    projectTerminalState.sessionId = res.id
    projectTerminalState.cwd = res.cwd
    projectTerminalState.status = 'live'
    await nextTick()
    scheduleFit()
    term?.focus()
  } catch (err) {
    projectTerminalState.status = 'error'
    projectTerminalState.error = err instanceof Error ? err.message : String(err)
  } finally {
    spawning = false
  }
}

async function closeActivePty(): Promise<void> {
  const id = projectTerminalState.sessionId
  projectTerminalState.sessionId = null
  if (!id || !desktopSupported) return
  try {
    await tauriInvoke('pty_close', { id })
  } catch {
    // ignore
  }
}

async function restartTerminal(): Promise<void> {
  await closeActivePty()
  term?.reset()
  await spawnShell()
}

async function switchShell(kind: ShellKind): Promise<void> {
  if (projectTerminalState.shell === kind && projectTerminalState.status === 'live') return
  projectTerminalState.shell = kind
  await restartTerminal()
}

function clearTerminal(): void {
  term?.clear()
  term?.focus()
}

function syncToProjectRoot(): void {
  const id = projectTerminalState.sessionId
  const target = activeProject.value
  if (!id || !target || projectTerminalState.status !== 'live') return
  const cmd =
    projectTerminalState.shell === 'cmd'
      ? `cd /d "${target.replace(/"/g, '')}"\r`
      : `Set-Location -LiteralPath '${target.replace(/'/g, "''")}'\r`
  void tauriInvoke('pty_write', { id, data: cmd }).then(() => {
    projectTerminalState.cwd = target
    term?.focus()
  })
}

function toggleMaximize(): void {
  projectTerminalState.maximized = !projectTerminalState.maximized
  void nextTick(() => {
    scheduleFit()
    term?.focus()
  })
}

function startResize(edge: 'left' | 'bottom' | 'both', startEvent: MouseEvent): void {
  const startX = startEvent.clientX
  const startY = startEvent.clientY
  const startW = projectTerminalState.width
  const startH = projectTerminalState.height
  const onMove = (ev: MouseEvent) => {
    const nextW = edge === 'left' || edge === 'both' ? startW + (startX - ev.clientX) : startW
    const nextH = edge === 'bottom' || edge === 'both' ? startH + (ev.clientY - startY) : startH
    saveTerminalSize(nextW, nextH)
    scheduleFit()
  }
  const onUp = () => {
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseup', onUp)
    scheduleFit()
  }
  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
}

watch(
  () => projectTerminalState.open,
  async isOpen => {
    if (!isOpen) return
    await nextTick()
    if (desktopSupported) {
      ensureXterm()
      if (!projectTerminalState.sessionId && projectTerminalState.status !== 'starting') {
        await spawnShell()
      } else {
        scheduleFit()
        term?.focus()
      }
    }
  }
)

onMounted(() => {
  themeObserver = new MutationObserver(() => {
    if (term) {
      term.options.theme = resolveTheme()
    }
  })
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme']
  })
})

onBeforeUnmount(() => {
  if (fitRaf !== null) cancelAnimationFrame(fitRaf)
  resizeObserver?.disconnect()
  themeObserver?.disconnect()
  unlistenOutput?.()
  unlistenExit?.()
  void closeActivePty()
  term?.dispose()
  term = null
  fitAddon = null
})
</script>

<style scoped>
.proj-term {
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
  z-index: 26;
}

.proj-term.is-max {
  top: 62px;
  right: 22px;
  left: 22px;
  bottom: 110px;
  width: auto !important;
  height: auto !important;
  max-width: none;
  max-height: none;
  z-index: 30;
}

.pt-pop-enter-active,
.pt-pop-leave-active {
  transition: transform .18s var(--ease-out), opacity .16s var(--ease);
}
.pt-pop-enter-from,
.pt-pop-leave-to {
  transform: translateY(-6px) scale(.985);
  opacity: 0;
}

.pt-resize-l {
  position: absolute;
  top: 0;
  bottom: 8px;
  left: 0;
  width: 6px;
  cursor: ew-resize;
  z-index: 4;
}

.pt-resize-b {
  position: absolute;
  left: 8px;
  right: 0;
  bottom: 0;
  height: 6px;
  cursor: ns-resize;
  z-index: 4;
}

.pt-resize-bl {
  position: absolute;
  left: 0;
  bottom: 0;
  width: 10px;
  height: 10px;
  cursor: nesw-resize;
  z-index: 5;
}

.pt-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 9px 7px 12px;
  border-bottom: 1px solid var(--line-2);
  background: transparent;
  user-select: none;
}

.pt-head-l {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.pt-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
  background: var(--faint);
}
.proj-term.is-live .pt-dot {
  background: var(--ok);
}
.proj-term.is-err .pt-dot {
  background: var(--err);
}

.pt-title {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--muted);
  flex: none;
}

.pt-cwd {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--ink-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 110px;
}

.pt-sync-btn {
  flex: none;
  padding: 1px 6px;
  border: 1px solid color-mix(in srgb, var(--accent) 32%, transparent);
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-family: var(--font-mono);
  font-size: 9.5px;
  cursor: pointer;
  transition: background .15s var(--ease);
}
.pt-sync-btn:hover {
  background: color-mix(in srgb, var(--accent) 18%, transparent);
}

.pt-head-r {
  flex: none;
  display: flex;
  align-items: center;
  gap: 2px;
}

.pt-shells {
  display: inline-flex;
  align-items: center;
  padding: 1.5px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent);
  margin-right: 3px;
}

.pt-shell-btn {
  border: none;
  background: none;
  font-family: var(--font-mono);
  font-size: 9.5px;
  padding: 1px 6px;
  border-radius: 999px;
  color: var(--muted);
  cursor: pointer;
  transition: color .15s var(--ease), background .15s var(--ease);
}
.pt-shell-btn:hover {
  color: var(--ink);
}
.pt-shell-btn.on {
  background: color-mix(in srgb, var(--surface) 82%, transparent);
  color: var(--ink);
  font-weight: 500;
}

.pt-ico-btn {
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
.pt-ico-btn:hover {
  background: color-mix(in srgb, var(--surface-3) 70%, transparent);
  color: var(--ink);
}
.pt-close {
  font-size: 16px;
  line-height: 1;
}

.pt-body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 6px 8px 8px 10px;
  background: transparent;
  overflow: hidden;
}

.pt-xterm-host {
  width: 100%;
  height: 100%;
}

.pt-xterm-host :deep(.xterm),
.pt-xterm-host :deep(.xterm-viewport) {
  height: 100%;
  background-color: transparent !important;
}

.pt-xterm-host :deep(.xterm-viewport) {
  scrollbar-width: thin;
  scrollbar-color: var(--scroll) transparent;
}

.pt-fallback {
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
.pt-fallback b {
  color: var(--ink);
  font-weight: 600;
}
.pt-fallback.is-err b {
  color: var(--err);
}

.pt-retry-btn {
  margin-top: 4px;
  padding: 4px 12px;
  border-radius: 6px;
  border: 1px solid var(--line-strong);
  background: color-mix(in srgb, var(--surface-2) 70%, transparent);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 11px;
  cursor: pointer;
}
.pt-retry-btn:hover {
  background: var(--surface-3);
}
</style>
