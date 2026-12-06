<template>
  <Transition name="td-pop">
    <aside
      v-if="terminalState.open && activeEntry"
      class="term-pop"
      :class="toneClass"
      role="dialog"
      aria-label="Terminal output"
    >
      <header class="tp-head">
        <div class="tp-head-l">
          <span class="tp-title" :class="{ live: isRunning }">{{ titleText }}</span>
          <span class="tp-state">{{ statusText }}</span>
          <span v-if="elapsedText" class="tp-dur">{{ elapsedText }}</span>
        </div>

        <div class="tp-head-r">
          <button
            type="button"
            class="tp-close"
            data-ftip="Close (Esc)"
            aria-label="Close"
            @click="closeTerminalDrawer"
          >×</button>
        </div>
      </header>

      <div ref="outEl" class="tp-body" @scroll="onOutputScroll">
        <div
          v-if="parsed.command"
          class="tp-cmd"
          data-ftip="Click to copy command"
          @click="copyCommand"
        >
          <span class="tp-prompt">$</span>
          <span class="tp-cmd-text">{{ parsed.command }}</span>
        </div>

        <pre v-if="displayOutput" class="tp-out" :class="{ err: activeEntry.call.status === 'failed' }">{{ displayOutput }}</pre>
        <div v-else class="tp-empty">
          <template v-if="isRunning">waiting for output…</template>
          <template v-else-if="activeEntry.call.status === 'cancelled'">interrupted by user</template>
          <template v-else>no output</template>
        </div>
      </div>

      <footer v-if="canAbort" class="tp-foot">
        <span class="tp-note">{{ isStopping ? 'stopping process…' : 'running' }}</span>
        <button
          type="button"
          class="tp-stop"
          :disabled="isStopping"
          @click="onAbort"
        >{{ isStopping ? 'Stopping…' : 'Stop' }}</button>
      </footer>
    </aside>
  </Transition>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  closeTerminalDrawer,
  findTerminalEntry,
  parseTerminalCommand,
  terminalState
} from '../data/terminal'
import { abortToolCall, copyMessage } from '../data/wire'

const activeEntry = computed(() => findTerminalEntry(terminalState.activeToolId))

const parsed = computed(() => {
  if (!activeEntry.value) return { command: '', summary: '', language: '' }
  const c = activeEntry.value.call
  return parseTerminalCommand(c.name, c.input, c.arg)
})

const titleText = computed(() => {
  const lang = parsed.value.language.toLowerCase()
  if (lang === 'powershell' || lang === 'pwsh') return 'powershell'
  if (lang === 'bash' || lang === 'sh' || lang === 'shell') return 'shell'
  return lang || 'terminal'
})

const isRunning = computed(() => {
  const s = activeEntry.value?.call.status
  return s === 'running' || s === 'streaming'
})

const canAbort = computed(() =>
  activeEntry.value?.call.status === 'running' && Boolean(activeEntry.value.call.id)
)

const isStopping = computed(() =>
  activeEntry.value ? Boolean(terminalState.stoppingIds[activeEntry.value.toolId]) : false
)

const toneClass = computed(() => {
  const s = activeEntry.value?.call.status
  if (s === 'completed') return 'is-done'
  if (s === 'failed') return 'is-failed'
  if (s === 'cancelled') return 'is-aborted'
  return 'is-running'
})

const statusText = computed(() => {
  const s = activeEntry.value?.call.status
  if (s === 'completed') return 'done'
  if (s === 'failed') return 'failed'
  if (s === 'cancelled') return 'stopped'
  return isStopping.value ? 'stopping' : 'running'
})

const displayOutput = computed(() => {
  const entry = activeEntry.value
  if (!entry) return ''
  const c = entry.call
  if (c.status === 'running' || c.status === 'streaming') {
    return terminalState.liveOutput[entry.toolId] || c.output || ''
  }
  return c.error || c.output || terminalState.liveOutput[entry.toolId] || ''
})

const nowTick = ref(Date.now())
let timer: number | null = null

function syncTimer() {
  if (terminalState.open && isRunning.value) {
    if (timer === null) {
      nowTick.value = Date.now()
      timer = window.setInterval(() => { nowTick.value = Date.now() }, 250)
    }
  } else if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

watch([() => terminalState.open, isRunning], syncTimer, { immediate: true })

const elapsedText = computed(() => {
  const entry = activeEntry.value
  if (!entry) return ''
  if (isRunning.value) {
    const start = terminalState.startedAt[entry.toolId]
    if (!start) return ''
    const sec = Math.max(0, (nowTick.value - start) / 1000)
    return sec < 10 ? sec.toFixed(1) + 's' : Math.floor(sec) + 's'
  }
  const d = entry.call.durationS
  if (!d) return ''
  return d.toFixed(d < 10 ? 2 : 1) + 's'
})

const outEl = ref<HTMLElement | null>(null)
const stickBottom = ref(true)

function onOutputScroll() {
  const el = outEl.value
  if (!el) return
  stickBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight < 24
}

watch(
  () => terminalState.activeToolId,
  () => {
    stickBottom.value = true
    void nextTick(() => {
      if (outEl.value) outEl.value.scrollTop = outEl.value.scrollHeight
    })
  }
)

watch(displayOutput, () => {
  if (!terminalState.open || !stickBottom.value) return
  void nextTick(() => {
    if (outEl.value) outEl.value.scrollTop = outEl.value.scrollHeight
  })
})

function copyCommand() {
  if (window.getSelection()?.toString()) return
  if (parsed.value.command) copyMessage(parsed.value.command)
}

function onAbort() {
  const id = activeEntry.value?.call.id
  if (!id || isStopping.value) return
  void abortToolCall(id)
}

function onKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && terminalState.open) closeTerminalDrawer()
}

onMounted(() => { window.addEventListener('keydown', onKeydown) })
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  if (timer !== null) window.clearInterval(timer)
})
</script>
