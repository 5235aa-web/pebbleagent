<template>
  <Transition name="sv-pop">
    <aside
      v-show="subagentState.open"
      class="subagent-viewer"
      :class="{
        'is-max': maximized,
        'is-live': currentRun?.status === 'running',
        'is-err': currentRun?.status === 'failed'
      }"
      :style="panelStyle"
      aria-label="Subagent activity"
    >
      <div
        v-if="!maximized"
        class="sv-resize-l"
        title="Drag to resize width"
        @mousedown.prevent="startResize('left', $event)"
      ></div>
      <div
        v-if="!maximized"
        class="sv-resize-b"
        title="Drag to resize height"
        @mousedown.prevent="startResize('bottom', $event)"
      ></div>
      <div
        v-if="!maximized"
        class="sv-resize-bl"
        title="Drag to resize"
        @mousedown.prevent="startResize('both', $event)"
      ></div>

      <header class="sv-head">
        <div class="sv-head-l">
          <span class="sv-dot"></span>
          <span class="sv-title">subagent</span>
          <span v-if="currentRun" class="sv-pill">{{ currentRun.agent }}</span>
          <span v-if="currentRun?.model" class="sv-model" :data-ftip="currentRun.model">{{ currentRun.model }}</span>
          <span v-if="currentMeta" class="sv-meta">{{ currentMeta }}</span>
        </div>

        <div class="sv-head-r">
          <button
            v-if="canStop"
            type="button"
            class="sv-stop"
            :disabled="isStopping"
            data-ftip="Stop subagent immediately and notify main agent"
            aria-label="Stop subagent"
            @click="onStop"
          >
            <svg width="9" height="9" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>
            <span>{{ isStopping ? 'Stopping…' : 'Stop' }}</span>
          </button>
          <button
            type="button"
            class="sv-ico-btn"
            :data-ftip="maximized ? 'Restore size' : 'Expand'"
            :aria-label="maximized ? 'Restore size' : 'Expand'"
            @click="maximized = !maximized"
          >
            <svg v-if="!maximized" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
            <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
          </button>
          <button
            type="button"
            class="sv-ico-btn sv-close"
            data-ftip="Hide subagent viewer"
            aria-label="Close subagent viewer"
            @click="closeSubagentViewer"
          >×</button>
        </div>
      </header>

      <div v-if="subagentState.runs.length > 0" class="sv-tabs">
        <div
          v-for="(r, idx) in subagentState.runs"
          :key="r.subagentId"
          class="sv-tab-wrap"
        >
          <button
            type="button"
            class="sv-tab"
            :class="{
              active: currentRun?.subagentId === r.subagentId,
              live: r.status === 'running',
              err: r.status === 'failed'
            }"
            @click="selectSubagentRun(r.subagentId)"
          >
            <span class="sv-tab-dot"></span>
            <span>#{{ idx + 1 }} {{ r.agent }}</span>
          </button>
          <button
            v-if="r.status !== 'running'"
            type="button"
            class="sv-tab-del"
            data-ftip="Delete subagent record"
            aria-label="Delete subagent record"
            @click.stop="onDeleteRun(r.subagentId)"
          >×</button>
        </div>
      </div>

      <div ref="bodyEl" class="sv-body" @scroll="onBodyScroll">
        <div v-if="!currentRun" class="sv-empty">
          <b>No subagent runs yet</b>
          <span>When the agent delegates exploration or code review, its live steps and findings appear here.</span>
        </div>

        <template v-else>
          <section v-if="currentRun.task" class="sv-task">
            <div class="sv-sec-label">Task</div>
            <div class="sv-task-text">{{ currentRun.task }}</div>
          </section>

          <section v-if="currentRun.steps.length" class="sv-steps">
            <div v-for="step in currentRun.steps" :key="step.id" class="sv-step" :class="'kind-' + step.kind">
              <template v-if="step.kind === 'thinking'">
                <div class="sv-step-head">
                  <span class="sv-step-tag">thinking</span>
                  <span v-if="step.iteration" class="sv-step-iter">step {{ step.iteration }}</span>
                </div>
                <pre class="sv-pre is-think">{{ step.content }}</pre>
              </template>

              <template v-else-if="step.kind === 'tool'">
                <button
                  type="button"
                  class="sv-tool-head"
                  :class="{ open: isToolOpen(step.id), err: step.toolStatus === 'failed' }"
                  @click="toggleTool(step.id)"
                >
                  <span class="sv-tool-name">{{ step.toolName }}</span>
                  <span class="sv-tool-arg">{{ formatArg(step.input) }}</span>
                  <span class="sv-tool-meta">
                    {{ toolStatusLabel(step) }}
                  </span>
                </button>
                <div v-if="isToolOpen(step.id)" class="sv-tool-body">
                  <div v-if="step.input" class="sv-kv">
                    <span class="sv-kv-k">args</span>
                    <pre class="sv-pre">{{ prettyInput(step.input) }}</pre>
                  </div>
                  <div v-if="step.output" class="sv-kv">
                    <span class="sv-kv-k">output</span>
                    <pre class="sv-pre">{{ step.output }}</pre>
                  </div>
                </div>
              </template>

              <template v-else>
                <div class="sv-step-head">
                  <span class="sv-step-tag">response</span>
                  <span v-if="step.iteration" class="sv-step-iter">step {{ step.iteration }}</span>
                </div>
                <pre class="sv-pre is-text">{{ step.content }}</pre>
              </template>
            </div>
          </section>

          <div v-else-if="currentRun.status === 'running'" class="sv-waiting">
            Running {{ currentRun.agent }}…
          </div>

          <section v-if="currentRun.summary && currentRun.status !== 'running'" class="sv-summary">
            <div class="sv-sec-label">Returned Summary</div>
            <pre class="sv-pre is-summary">{{ currentRun.summary }}</pre>
          </section>
        </template>
      </div>
    </aside>
  </Transition>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import {
  activeSubagentRun,
  closeSubagentViewer,
  selectSubagentRun,
  subagentState,
  type SubagentStep
} from '../data/subagentViewer'
import { abortSubagentRun, deleteSubagentRun } from '../data/wire'

const DEFAULT_WIDTH = 440
const DEFAULT_HEIGHT = 460
const MIN_WIDTH = 320
const MAX_WIDTH = 860
const MIN_HEIGHT = 240
const MAX_HEIGHT = 760

const width = ref(DEFAULT_WIDTH)
const height = ref(DEFAULT_HEIGHT)
const maximized = ref(false)
const bodyEl = ref<HTMLElement | null>(null)
const stickBottom = ref(true)
const openTools = reactive<Record<string, boolean>>({})

const currentRun = computed(() => activeSubagentRun())
const isStopping = computed(() =>
  Boolean(currentRun.value && subagentState.stoppingRunIds[currentRun.value.subagentId])
)
const canStop = computed(() =>
  currentRun.value?.status === 'running' && Boolean(currentRun.value?.parentToolCallId)
)

const panelStyle = computed(() => {
  if (maximized.value) return {}
  return {
    width: `${width.value}px`,
    height: `${height.value}px`
  }
})

const currentMeta = computed(() => {
  const r = currentRun.value
  if (!r) return ''
  const parts: string[] = []
  if (r.status === 'running') {
    parts.push(isStopping.value ? 'stopping' : 'running')
  } else if (r.durationS !== undefined) {
    parts.push(`${r.durationS < 10 ? r.durationS.toFixed(2) : r.durationS.toFixed(1)}s`)
  } else {
    parts.push(r.status)
  }
  if (r.iterations > 0) parts.push(`${r.iterations} steps`)
  const tok = (r.inputTokens || 0) + (r.outputTokens || 0)
  if (tok > 0) parts.push(`${tok} tok`)
  return parts.join(' · ')
})

function isToolOpen(id: string): boolean {
  return Boolean(openTools[id])
}

function toggleTool(id: string): void {
  openTools[id] = !openTools[id]
}

function onStop(): void {
  const r = currentRun.value
  if (!r || r.status !== 'running' || !r.parentToolCallId || isStopping.value) return
  void abortSubagentRun(r.subagentId, r.parentToolCallId)
}

function onDeleteRun(subagentId: string): void {
  void deleteSubagentRun(subagentId)
}

function formatArg(raw?: string): string {
  if (!raw) return ''
  const s = raw.trim()
  if (s.startsWith('{')) {
    try {
      const obj = JSON.parse(s) as Record<string, unknown>
      const val = obj.file_path ?? obj.pattern ?? obj.path ?? obj.action ?? obj.query ?? ''
      if (val) return String(val).slice(0, 60)
    } catch {
      // ignore
    }
  }
  return s.length > 60 ? s.slice(0, 60) + '…' : s
}

function prettyInput(raw: string): string {
  const s = raw.trim()
  if (s.startsWith('{')) {
    try {
      return JSON.stringify(JSON.parse(s), null, 2)
    } catch {
      return raw
    }
  }
  return raw
}

function toolStatusLabel(step: SubagentStep): string {
  if (step.toolStatus === 'running') return 'running'
  if (step.toolStatus === 'failed') return 'failed'
  if (step.toolStatus === 'cancelled') return 'stopped'
  if (step.durationMs && step.durationMs > 0) {
    return step.durationMs >= 1000 ? `${(step.durationMs / 1000).toFixed(1)}s` : `${step.durationMs}ms`
  }
  return 'done'
}

function onBodyScroll() {
  const el = bodyEl.value
  if (!el) return
  stickBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight < 28
}

watch(
  () => [subagentState.open, currentRun.value?.steps.length, currentRun.value?.summary],
  async () => {
    if (!subagentState.open || !stickBottom.value) return
    await nextTick()
    if (bodyEl.value) {
      bodyEl.value.scrollTop = bodyEl.value.scrollHeight
    }
  }
)

let dragCleanup: (() => void) | null = null

function startResize(edge: 'left' | 'bottom' | 'both', ev: MouseEvent) {
  const startX = ev.clientX
  const startY = ev.clientY
  const startW = width.value
  const startH = height.value

  const onMove = (m: MouseEvent) => {
    if (edge === 'left' || edge === 'both') {
      width.value = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, startW + (startX - m.clientX)))
    }
    if (edge === 'bottom' || edge === 'both') {
      height.value = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, startH + (m.clientY - startY)))
    }
  }

  const onUp = () => {
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseup', onUp)
    dragCleanup = null
  }

  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
  dragCleanup = onUp
}

function onKeyDown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && subagentState.open) {
    closeSubagentViewer()
  }
}

window.addEventListener('keydown', onKeyDown)
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeyDown)
  if (dragCleanup) dragCleanup()
})
</script>

<style scoped>
.subagent-viewer {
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

.subagent-viewer.is-max {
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

.sv-pop-enter-active,
.sv-pop-leave-active {
  transition: transform .18s var(--ease-out), opacity .16s var(--ease);
}
.sv-pop-enter-from,
.sv-pop-leave-to {
  transform: translateY(-6px) scale(.985);
  opacity: 0;
}

.sv-resize-l {
  position: absolute;
  top: 0;
  bottom: 8px;
  left: 0;
  width: 6px;
  cursor: ew-resize;
  z-index: 4;
}
.sv-resize-b {
  position: absolute;
  left: 8px;
  right: 0;
  bottom: 0;
  height: 6px;
  cursor: ns-resize;
  z-index: 4;
}
.sv-resize-bl {
  position: absolute;
  left: 0;
  bottom: 0;
  width: 10px;
  height: 10px;
  cursor: nesw-resize;
  z-index: 5;
}

.sv-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 9px 7px 12px;
  border-bottom: 1px solid var(--line-2);
  user-select: none;
}

.sv-head-l {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.sv-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
  background: var(--faint);
}
.subagent-viewer.is-live .sv-dot {
  background: var(--accent);
}
.subagent-viewer.is-err .sv-dot {
  background: var(--err);
}

.sv-title {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--muted);
  flex: none;
}

.sv-pill {
  flex: none;
  padding: 1px 6px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-2) 70%, transparent);
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--ink);
}

.sv-model {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--faint);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 110px;
}

.sv-meta {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  white-space: nowrap;
}

.sv-head-r {
  flex: none;
  display: flex;
  align-items: center;
  gap: 2px;
}

.sv-ico-btn {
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
.sv-ico-btn:hover {
  background: color-mix(in srgb, var(--surface-3) 70%, transparent);
  color: var(--ink);
}
.sv-stop {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--err) 40%, transparent);
  background: color-mix(in srgb, var(--err) 11%, transparent);
  color: var(--err);
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background .15s var(--ease), border-color .15s var(--ease), opacity .15s var(--ease);
}
.sv-stop:hover:not(:disabled) {
  background: color-mix(in srgb, var(--err) 18%, transparent);
  border-color: color-mix(in srgb, var(--err) 65%, transparent);
}
.sv-stop:disabled {
  opacity: .55;
  cursor: default;
}
.sv-close {
  font-size: 16px;
  line-height: 1;
}

.sv-tabs {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px 6px 10px;
  border-bottom: 1px solid var(--line-2);
  overflow-x: auto;
  scrollbar-width: none;
}
.sv-tabs::-webkit-scrollbar {
  display: none;
}

.sv-tab-wrap {
  position: relative;
  display: inline-flex;
  flex: none;
}

.sv-tab {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: transparent;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  cursor: pointer;
}
.sv-tab.active {
  background: color-mix(in srgb, var(--surface-2) 85%, transparent);
  border-color: var(--line-strong);
  color: var(--ink);
}
.sv-tab-del {
  position: absolute;
  top: -4px;
  right: -4px;
  width: 13px;
  height: 13px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--surface);
  background: var(--err);
  color: #fff;
  display: inline-grid;
  place-items: center;
  font-size: 9.5px;
  font-weight: 700;
  line-height: 1;
  cursor: pointer;
  opacity: .88;
  transition: opacity .14s var(--ease), transform .14s var(--ease);
}
.sv-tab-del:hover {
  opacity: 1;
  transform: scale(1.1);
}
.sv-tab-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--ok);
}
.sv-tab.live .sv-tab-dot {
  background: var(--accent);
}
.sv-tab.err .sv-tab-dot {
  background: var(--err);
}

.sv-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  scrollbar-width: thin;
  scrollbar-color: var(--scroll) transparent;
}

.sv-empty {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  padding: 20px;
  color: var(--muted);
  font-size: 11.5px;
}
.sv-empty b {
  color: var(--ink);
}

.sv-sec-label {
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: .05em;
  text-transform: uppercase;
  color: var(--faint);
  margin-bottom: 4px;
}

.sv-task,
.sv-summary {
  padding: 8px 10px;
  border: 1px solid var(--line-2);
  border-radius: 8px;
  background: color-mix(in srgb, var(--surface) 60%, transparent);
}

.sv-task-text {
  font-size: 12px;
  line-height: 1.45;
  color: var(--ink);
  white-space: pre-wrap;
  word-break: break-word;
}

.sv-steps {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.sv-step-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 3px;
}

.sv-step-tag {
  font-family: var(--font-mono);
  font-size: 9.5px;
  text-transform: uppercase;
  letter-spacing: .04em;
  color: var(--muted);
}

.sv-step-iter {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--faint);
}

.sv-pre {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--ink-2);
}

.sv-pre.is-think {
  color: var(--muted);
  padding-left: 8px;
  border-left: 2px solid var(--line);
}

.sv-pre.is-summary {
  color: var(--ink);
  font-family: var(--font-sans);
  font-size: 12px;
}

.sv-tool-head {
  width: 100%;
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding: 5px 8px;
  border: 1px solid var(--line-2);
  border-radius: 7px;
  background: color-mix(in srgb, var(--surface-2) 45%, transparent);
  text-align: left;
  cursor: pointer;
}
.sv-tool-head:hover {
  border-color: var(--line-strong);
}
.sv-tool-head.err .sv-tool-name {
  color: var(--err);
}

.sv-tool-name {
  flex: none;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--ink);
}

.sv-tool-arg {
  flex: 1 1 auto;
  min-width: 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sv-tool-meta {
  flex: none;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--faint);
}

.sv-tool-body {
  margin-top: 4px;
  padding: 6px 8px;
  border: 1px solid var(--line-2);
  border-radius: 7px;
  background: color-mix(in srgb, var(--surface) 75%, transparent);
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 220px;
  overflow-y: auto;
}

.sv-kv-k {
  display: block;
  font-family: var(--font-mono);
  font-size: 9px;
  text-transform: uppercase;
  color: var(--faint);
  margin-bottom: 2px;
}

.sv-waiting {
  padding: 12px 0;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
}
</style>
