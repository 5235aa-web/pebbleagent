<template>
  <button
    type="button"
    class="term-row subagent-row"
    :class="[toneClass, { active: isSelected, 'is-live': isRunning }]"
    :aria-expanded="isSelected ? 'true' : 'false'"
    :data-ftip="parsed.task || labelText"
    @click="onOpen"
  >
    <span class="subagent-dot"><i></i></span>
    <span class="term-row-label">{{ labelText }}</span>
    <span v-if="parsed.task" class="term-row-cmd">{{ parsed.task }}</span>
    <span v-if="metaText" class="term-row-meta">{{ metaText }}</span>
  </button>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { ToolCallView } from '../data/render'
import { resolveToolKey } from '../data/terminal'
import {
  findSubagentRun,
  openSubagentViewer,
  subagentState
} from '../data/subagentViewer'

const props = defineProps<{
  blockId: string
  call: ToolCallView
}>()

const toolKey = computed(() => resolveToolKey(props.blockId, props.call))

const parsed = computed(() => {
  const raw = (props.call.input || props.call.arg || '').trim()
  let agent = 'explore'
  let task = ''
  if (raw.startsWith('{')) {
    try {
      const obj = JSON.parse(raw) as Record<string, unknown>
      if (typeof obj.agent === 'string' && obj.agent.trim()) agent = obj.agent.trim()
      if (typeof obj.task === 'string' && obj.task.trim()) task = obj.task.trim()
    } catch {
      // ignore partial streaming json
    }
  }
  const run = findSubagentRun(toolKey.value)
  if (run) {
    if (run.agent) agent = run.agent
    if (!task && run.task) task = run.task
  }
  return { agent, task }
})

const isRunning = computed(() => props.call.status === 'running' || props.call.status === 'streaming')
const matchedRun = computed(() => findSubagentRun(toolKey.value))
const isSelected = computed(() => {
  if (!subagentState.open) return false
  return Boolean(matchedRun.value && subagentState.activeRunId === matchedRun.value.subagentId)
})

const toneClass = computed(() => {
  const s = props.call.status
  if (s === 'completed') return 'is-done'
  if (s === 'failed') return 'is-failed'
  if (s === 'cancelled') return 'is-aborted'
  return 'is-running'
})

const labelText = computed(() => {
  const isReview = parsed.value.agent === 'code_review'
  if (isRunning.value) return isReview ? 'reviewing' : 'exploring'
  if (props.call.status === 'completed') return isReview ? 'reviewed' : 'explored'
  return isReview ? 'review' : 'exploring'
})

const nowTick = ref(Date.now())
const fallbackStart = ref(Date.now())
let timer: number | null = null

function syncTimer() {
  if (isRunning.value) {
    if (timer === null) {
      fallbackStart.value = Date.now()
      nowTick.value = Date.now()
      timer = window.setInterval(() => { nowTick.value = Date.now() }, 250)
    }
  } else if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

watch(isRunning, syncTimer, { immediate: true })
onBeforeUnmount(() => {
  if (timer !== null) window.clearInterval(timer)
})

const metaText = computed(() => {
  const run = matchedRun.value
  if (isRunning.value) {
    const stepCount = run ? run.steps.filter(s => s.kind === 'tool').length : 0
    const start = run?.startedAt || fallbackStart.value
    const sec = Math.max(0, (nowTick.value - start) / 1000)
    const timeStr = sec < 10 ? sec.toFixed(1) + 's' : Math.floor(sec) + 's'
    return stepCount > 0 ? `${stepCount} ops · ${timeStr}` : timeStr
  }
  if (props.call.status === 'cancelled') return 'stopped'
  if (props.call.status === 'failed') return 'failed'
  const d = props.call.durationS ?? run?.durationS
  return d ? (d < 10 ? d.toFixed(2) : d.toFixed(1)) + 's' : ''
})

function onOpen() {
  openSubagentViewer(toolKey.value)
}
</script>

<style scoped>
.subagent-dot {
  position: relative;
  width: 6px;
  height: 6px;
  flex: none;
  align-self: center;
  border-radius: 50%;
  background: var(--faint);
}
.subagent-dot i {
  display: none;
}
.subagent-row.is-live .subagent-dot {
  background: var(--accent);
}
.subagent-row.is-live .subagent-dot i {
  display: block;
  position: absolute;
  inset: -3px;
  border-radius: 50%;
  border: 1.5px solid var(--accent);
  opacity: .55;
  animation: sa-pulse 1.5s var(--ease) infinite;
}
.subagent-row.is-done .subagent-dot {
  background: var(--ok);
}
.subagent-row.is-failed .subagent-dot {
  background: var(--err);
}
@keyframes sa-pulse {
  0% { transform: scale(.8); opacity: .7; }
  70% { transform: scale(1.7); opacity: 0; }
  100% { transform: scale(1.7); opacity: 0; }
}
</style>
