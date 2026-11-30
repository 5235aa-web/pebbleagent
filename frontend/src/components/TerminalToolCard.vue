<template>
  <button
    type="button"
    class="term-row"
    :class="[toneClass, { active: isSelected, 'is-live': isRunning }]"
    :aria-expanded="isSelected ? 'true' : 'false'"
    :data-ftip="parsed.command"
    @click="onOpen"
  >
    <span class="term-row-label">{{ labelText }}</span>
    <span class="term-row-cmd">{{ parsed.summary }}</span>
    <span v-if="metaText" class="term-row-meta">{{ metaText }}</span>
  </button>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { ToolCallView } from '../data/render'
import {
  parseTerminalCommand,
  resolveToolKey,
  terminalState,
  toggleTerminalDrawer
} from '../data/terminal'

const props = defineProps<{
  blockId: string
  call: ToolCallView
}>()

const toolKey = computed(() => resolveToolKey(props.blockId, props.call))
const parsed = computed(() => parseTerminalCommand(props.call.name, props.call.input, props.call.arg))

const isRunning = computed(() => props.call.status === 'running' || props.call.status === 'streaming')
const isStopping = computed(() => Boolean(terminalState.stoppingIds[toolKey.value]))
const isSelected = computed(() => terminalState.open && terminalState.activeToolId === toolKey.value)

const toneClass = computed(() => {
  const s = props.call.status
  if (s === 'completed') return 'is-done'
  if (s === 'failed') return 'is-failed'
  if (s === 'cancelled') return 'is-aborted'
  return 'is-running'
})

const labelText = computed(() => {
  const lang = parsed.value.language.toLowerCase()
  if (lang === 'powershell' || lang === 'pwsh') return 'powershell'
  if (lang === 'bash' || lang === 'sh' || lang === 'shell') return 'shell'
  return lang || 'terminal'
})

const nowTick = ref(Date.now())
let timer: number | null = null

function syncTimer() {
  if (isRunning.value) {
    if (timer === null) {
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
  if (isRunning.value) {
    if (isStopping.value) return 'stopping'
    const start = terminalState.startedAt[toolKey.value]
    if (!start) return ''
    const sec = Math.max(0, (nowTick.value - start) / 1000)
    return sec < 10 ? sec.toFixed(1) + 's' : Math.floor(sec) + 's'
  }
  if (props.call.status === 'cancelled') return 'stopped'
  if (props.call.status === 'failed') return 'failed'
  const d = props.call.durationS
  return d ? d.toFixed(d < 10 ? 2 : 1) + 's' : ''
})

function onOpen() {
  toggleTerminalDrawer(toolKey.value)
}
</script>
