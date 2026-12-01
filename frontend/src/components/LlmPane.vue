<template>
  <div class="dr-pane llm-pane" data-pane="llm" data-live="1">
    <!-- 1. Editorial Masthead -->
    <header class="lm-mast">
      <div class="lm-mast-top">
        <span class="lm-eyebrow">
          <i class="lm-pulse" :class="{ idle: !activeReady }"></i>
          <span>Active route</span>
        </span>
        <div class="lm-mast-actions">
          <HelpTip title="OpenCode Go Setup Guide">
            <p>To route through <strong>OpenCode Go</strong>, create a provider and configure:</p>
            <ul>
              <li><strong>Name:</strong> <code>opencode-go</code> (or <code>opencode</code>) to unlock the OpenCode Go options below.</li>
              <li><strong>Base URL:</strong> <code>https://opencode.ai/inference/go/openai/v1</code></li>
              <li><strong>API Key:</strong> Paste your OpenCode Go API key.</li>
              <li><strong>OpenCode Go options:</strong> Set <strong>Max Effort</strong> (<code>downgrade</code> clamps max to high, or <code>keep</code>) and <strong>Reasoning Mode</strong> (<code>effort_only</code> or <code>thinking</code>). Session &amp; headers are handled automatically.</li>
              <li><strong>Context ring tip:</strong> In <strong>Usage → models · rates &amp; windows</strong>, add each model with its <code>ctx</code> size.</li>
            </ul>
          </HelpTip>
        </div>
      </div>

      <div class="lm-route-main">
        <div
          class="lm-hero-model"
          :class="{ empty: !llm.model }"
          :data-ftip="llm.model || undefined"
        >
          {{ llm.model || 'No active model' }}
        </div>
      </div>

      <div class="lm-route-specs">
        <span>T {{ activeSpecTemp }}</span>
        <span class="lm-spec-sep">/</span>
        <span>P {{ activeSpecTopP }}</span>
        <span class="lm-spec-sep">/</span>
        <span>reasoning {{ activeSpecReasoning }}</span>
      </div>
    </header>

    <!-- 2. Provider Index Rail (Hover Arrows / Drag / Wheel + Edge Fade) -->
    <div class="lm-rail-wrap">
      <div
        class="lm-rail-scroller"
        :class="{ 'fade-l': canScrollLeft, 'fade-r': canScrollRight }"
      >
        <button
          class="lm-rail-arrow left"
          type="button"
          aria-label="Scroll providers left"
          @click="scrollRailBy(-140)"
        >
          <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M7.5 2.5L4 6l3.5 3.5" />
          </svg>
        </button>

        <div
          ref="railRef"
          class="lm-rail"
          :class="{ dragging: isDraggingRail }"
          @scroll="updateRailFade"
          @wheel="onRailWheel"
          @pointerdown="onRailPointerDown"
          @pointermove="onRailPointerMove"
          @pointerup="onRailPointerUp"
          @pointercancel="onRailPointerUp"
        >
          <button
            v-for="(p, i) in llm.providers"
            :key="p.slug || `${i}-${p.name}`"
            type="button"
            class="lm-ptab"
            :class="{ sel: i === effectiveSelectedIndex, active: p.current }"
            :data-prov-idx="i"
            @click="onProviderTabClick(i, $event)"
          >
            <i class="lm-pdot" :class="providerDotClass(p)"></i>
            <span>{{ p.name || 'Unnamed' }}</span>
            <span v-if="p.dirty" class="lm-pdirty">*</span>
            <span v-else class="lm-pcnt">{{ p.models.length }}</span>
          </button>
        </div>

        <button
          class="lm-rail-arrow right"
          type="button"
          aria-label="Scroll providers right"
          @click="scrollRailBy(140)"
        >
          <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M4.5 2.5L8 6l-3.5 3.5" />
          </svg>
        </button>
      </div>

      <button
        class="lm-add-prov"
        type="button"
        data-ftip="Create a new provider"
        @click="createProvider"
      >+ New</button>
    </div>

    <!-- 3. Open Paper Workspace -->
    <div v-if="selectedProvider" class="lm-body">
      <!-- Endpoint Credentials Toggle -->
      <div class="lm-endpoint">
        <div class="lm-endpoint-row">
          <button
            type="button"
            class="lm-cred-btn"
            :class="{ open: credentialsOpen }"
            @click="credentialsOpen = !credentialsOpen"
          >
            {{ credentialsOpen ? 'Hide config' : 'Config' }}
          </button>
        </div>

        <div v-if="!isProviderReady(selectedProvider)" class="lm-callout">
          Add a base URL and at least one model before activating.
        </div>
        <div v-else-if="!selectedProvider.apiKey.trim()" class="lm-callout">
          No API key set — local endpoints work; hosted APIs require a key.
        </div>

        <div v-if="credentialsOpen" class="lm-cred-form">
          <label class="lm-kv-row">
            <span class="lm-kv-lbl">Name</span>
            <span class="lm-kv-inp-wrap">
              <input
                v-model="editingName"
                class="lm-kv-inp"
                placeholder="e.g. deepseek, opencode-go"
                spellcheck="false"
              />
            </span>
          </label>
          <label class="lm-kv-row">
            <span class="lm-kv-lbl">Base URL</span>
            <span class="lm-kv-inp-wrap">
              <input
                v-model="editingBaseUrl"
                class="lm-kv-inp"
                placeholder="https://api.example.com/v1"
                spellcheck="false"
              />
            </span>
          </label>
          <label class="lm-kv-row">
            <span class="lm-kv-lbl">API Key</span>
            <span class="lm-kv-inp-wrap">
              <input
                v-model="editingApiKey"
                class="lm-kv-inp"
                :type="showApiKey ? 'text' : 'password'"
                placeholder="sk-..."
                spellcheck="false"
              />
              <button
                type="button"
                class="lm-eye"
                @click="showApiKey = !showApiKey"
              >{{ showApiKey ? 'hide' : 'show' }}</button>
            </span>
          </label>
        </div>
      </div>

      <!-- Models Ledger -->
      <section class="lm-sec">
        <div class="lm-sec-head">
          <span class="lm-sec-title">Models</span>
        </div>

        <div v-if="selectedModels.length" class="lm-models-list">
          <div
            v-for="m in selectedModels"
            :key="m"
            class="lm-mrow"
            :class="{ on: isActiveModel(m) }"
            @click="chooseModel(m)"
          >
            <span class="lm-mrow-left">
              <i class="lm-mdot"></i>
              <span class="lm-mname">{{ m }}</span>
            </span>
            <span class="lm-mrow-right">
              <button
                type="button"
                class="lm-mdel"
                data-ftip="Remove model"
                @click.stop="removeModel(m)"
              >&#215;</button>
            </span>
          </div>
        </div>
        <div v-else class="lm-empty-models">No models configured yet</div>

        <div class="lm-madd-line">
          <span class="lm-madd-plus">+</span>
          <input
            v-model="newModel"
            class="lm-madd-inp"
            placeholder="Add model id (e.g. Qwen4-Max)…"
            spellcheck="false"
            @keydown.enter.prevent="addModel"
          />
          <button type="button" class="lm-madd-go" @click="addModel">Add</button>
        </div>
      </section>

      <!-- Sampling Precision Verniers -->
      <section class="lm-sec">
        <div class="lm-sec-head">
          <span class="lm-sec-title">Sampling</span>
        </div>

        <div class="lm-vernier">
          <div class="lm-ver-head">
            <span class="lm-ver-lbl">Temperature</span>
            <button
              type="button"
              class="lm-ver-val"
              data-ftip="Click to reset to 1.0"
              @click="resetSampling('temp')"
            >{{ selectedTemperature.toFixed(1) }}</button>
          </div>
          <div
            class="lm-ruler"
            :class="{ dragging: draggingVernier === 'temp' }"
            @pointerdown="startVernierDrag('temp', $event)"
            @pointermove="moveVernierDrag('temp', $event)"
            @pointerup="endVernierDrag('temp')"
            @pointercancel="endVernierDrag('temp')"
          >
            <div class="lm-ruler-base"></div>
            <div class="lm-ruler-fill" :style="{ width: tempPct + '%' }"></div>
            <div class="lm-ruler-ticks">
              <i v-for="n in 21" :key="n" class="lm-tick" :class="{ major: (n - 1) % 5 === 0 }"></i>
            </div>
            <div class="lm-needle" :style="{ left: tempPct + '%' }"></div>
          </div>
        </div>

        <div class="lm-vernier">
          <div class="lm-ver-head">
            <span class="lm-ver-lbl">Top P</span>
            <button
              type="button"
              class="lm-ver-val"
              data-ftip="Click to reset to 1.00"
              @click="resetSampling('topp')"
            >{{ selectedTopP.toFixed(2) }}</button>
          </div>
          <div
            class="lm-ruler"
            :class="{ dragging: draggingVernier === 'topp' }"
            @pointerdown="startVernierDrag('topp', $event)"
            @pointermove="moveVernierDrag('topp', $event)"
            @pointerup="endVernierDrag('topp')"
            @pointercancel="endVernierDrag('topp')"
          >
            <div class="lm-ruler-base"></div>
            <div class="lm-ruler-fill" :style="{ width: toppPct + '%' }"></div>
            <div class="lm-ruler-ticks">
              <i v-for="n in 21" :key="n" class="lm-tick" :class="{ major: (n - 1) % 5 === 0 }"></i>
            </div>
            <div class="lm-needle" :style="{ left: toppPct + '%' }"></div>
          </div>
        </div>
      </section>

      <!-- Open-Paper Dot Horizon Reasoning Selector -->
      <section class="lm-sec">
        <div class="lm-sec-head">
          <span class="lm-sec-title">Reasoning</span>
        </div>
        <div
          ref="depthTrackRef"
          class="lm-depth"
          :class="{ scrubbing: depthScrubbing }"
          role="radiogroup"
          aria-label="Reasoning effort"
          @pointerdown="startDepthScrub"
          @pointermove="moveDepthScrub"
          @pointerup="endDepthScrub"
          @pointercancel="cancelDepthScrub"
        >
          <div
            class="lm-depth-cursor"
            :class="{ lit: displayedStop !== 'off' }"
            :style="{ '--idx': displayedStopIdx }"
          ></div>
          <button
            v-for="(stop, idx) in EFFORT_STOPS"
            :key="stop"
            type="button"
            class="lm-depth-opt"
            :class="{ on: displayedStop === stop, 'is-active-lvl': displayedStop === stop && stop !== 'off' }"
            role="radio"
            :aria-checked="displayedStop === stop ? 'true' : 'false'"
          >
            <span class="lm-dots">
              <span v-if="idx === 0" class="lm-dash"></span>
              <span v-else v-for="dotIdx in idx" :key="dotIdx" class="lm-dot"></span>
            </span>
            <span class="lm-depth-lbl">{{ EFFORT_LABELS[stop] }}</span>
          </button>
        </div>
      </section>

      <!-- OpenCode Go Options (Max Effort + Reasoning Mode only) -->
      <section v-if="isOpencode" class="lm-sec">
        <div class="lm-sec-head">
          <span class="lm-sec-title">OpenCode Go</span>
        </div>
        <div class="lm-shaping">
          <div class="lm-seg-row">
            <div class="lm-seg-meta">
              <span class="lm-seg-lbl">Max Effort</span>
              <span class="lm-seg-sub">{{ selectedMaxEffort === 'keep' ? 'send max verbatim' : 'clamp max to high' }}</span>
            </div>
            <div class="lm-seg-tabs">
              <button
                v-for="e in MAX_EFFORTS"
                :key="e"
                type="button"
                class="lm-seg-tab"
                :class="{ on: selectedMaxEffort === e }"
                @click="pickMaxEffort(e)"
              >{{ e }}</button>
            </div>
          </div>

          <div class="lm-seg-row">
            <div class="lm-seg-meta">
              <span class="lm-seg-lbl">Reasoning Mode</span>
              <span class="lm-seg-sub">{{ selectedReasoningMode === 'effort_only' ? 'reasoning_effort only' : 'include thinking block' }}</span>
            </div>
            <div class="lm-seg-tabs">
              <button
                v-for="mode in MODES"
                :key="mode"
                type="button"
                class="lm-seg-tab"
                :class="{ on: selectedReasoningMode === mode }"
                @click="pickMode(mode)"
              >{{ mode }}</button>
            </div>
          </div>
        </div>
      </section>
    </div>

    <div v-else class="lm-body">
      <section class="lm-sec">
        <div class="lm-empty-models">No providers yet — click + New above.</div>
      </section>
    </div>

    <!-- 4. Sticky Editorial Footer -->
    <footer v-if="selectedProvider" class="lm-foot">
      <div class="lm-foot-left">
        <button
          id="lmDel"
          type="button"
          class="lm-del-btn"
          @click="onDelete"
        >Delete</button>
        <span v-if="selectedProvider.dirty" class="lm-dirty-cue"><i></i>unsaved</span>
      </div>
      <button
        id="llmSave"
        type="button"
        class="lm-save-btn"
        :class="{ primary: emphasizeSave }"
        @click="onSave"
      >{{ saveButtonLabel }}</button>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { llm, isOpenCodeProvider, isProviderReady, resolveModelThinking, type LlmProvider } from '../data/panels'
import { switchModel, setModelParams, setModelThinking, saveProvider, deleteProvider, addProvider, switchProvider } from '../data/wire'
import { askConfirm } from '../data/confirm'
import HelpTip from './HelpTip.vue'

type EffortStop = 'off' | 'low' | 'medium' | 'high' | 'max'

const EFFORT_STOPS: EffortStop[] = ['off', 'low', 'medium', 'high', 'max']
const EFFORT_LABELS: Record<EffortStop, string> = {
  off: 'off',
  low: 'low',
  medium: 'med',
  high: 'high',
  max: 'max'
}
/* Two shapes only: `thinking` sends the vendor reasoning block, `effort_only`
   drops it and keeps `reasoning_effort`, which is what the OpenCode CLI sends. */
const MODES = ['thinking', 'effort_only']
const MAX_EFFORTS = ['downgrade', 'keep']

const newModel = ref('')
const selectedIndex = ref(-1)
const credentialsOpen = ref(false)
const showApiKey = ref(false)

/* Provider rail horizontal scroll / hover arrow / drag state */
const railRef = ref<HTMLElement | null>(null)
const canScrollLeft = ref(false)
const canScrollRight = ref(false)
const isDraggingRail = ref(false)
let railPointerDown = false
let railSuppressClick = false
let railDragStartX = 0
let railDragStartLeft = 0
let railObserver: ResizeObserver | null = null

/* Vernier sampling drag state */
const draggingVernier = ref<'temp' | 'topp' | null>(null)

/* Reasoning scrub state */
const depthTrackRef = ref<HTMLElement | null>(null)
const depthScrubbing = ref(false)
const scrubPreviewStop = ref<EffortStop | null>(null)

const activeIndex = computed(() => {
  const i = llm.providers.findIndex(p => p.current)
  return i >= 0 ? i : 0
})

const activeProvider = computed<LlmProvider | undefined>(() => llm.providers[activeIndex.value])
const activeReady = computed(() => Boolean(activeProvider.value && isProviderReady(activeProvider.value)))

/* Keep the panel's selected tab aligned when the active provider changes from
   outside (for example, from the composer's upward model picker). */
watch(activeIndex, () => {
  selectedIndex.value = -1
})

const effectiveSelectedIndex = computed(() => {
  if (selectedIndex.value >= 0 && selectedIndex.value < llm.providers.length) return selectedIndex.value
  return activeIndex.value
})

const selectedProvider = computed<LlmProvider | undefined>(() => llm.providers[effectiveSelectedIndex.value])
const selectedModels = computed(() => selectedProvider.value?.models ?? [])
const isOpencode = computed(() => isOpenCodeProvider(selectedProvider.value?.name || ''))
const isActiveSelection = computed(() => effectiveSelectedIndex.value === activeIndex.value)

/* Auto-open credentials when inspecting a draft or unauthenticated provider so
   a new user immediately sees Base URL & API Key without hunting in Config. */
watch(
  [effectiveSelectedIndex, () => selectedProvider.value?.slug],
  () => {
    showApiKey.value = false
    const p = selectedProvider.value
    credentialsOpen.value = Boolean(p && (!isProviderReady(p) || !p.apiKey.trim()))
  },
  { immediate: true }
)

function markDirty() {
  const p = selectedProvider.value
  if (p) p.dirty = true
}

function toast(title: string, message: string, kind: 'ok' | 'warn' | 'err' = 'warn') {
  const fn = (window as unknown as { __pebbleToast?: (t: string, m: string, k?: string) => void }).__pebbleToast
  if (fn) fn(title, message, kind)
}

const editingName = computed({
  get: () => selectedProvider.value?.name ?? '',
  set: v => { const p = selectedProvider.value; if (p) { p.name = v; markDirty() } }
})
const editingBaseUrl = computed({
  get: () => selectedProvider.value?.baseUrl ?? '',
  set: v => { const p = selectedProvider.value; if (p) { p.baseUrl = v; markDirty() } }
})
const editingApiKey = computed({
  get: () => selectedProvider.value?.apiKey ?? '',
  set: v => { const p = selectedProvider.value; if (p) { p.apiKey = v; markDirty() } }
})
const selectedTemperature = computed({
  get: () => selectedProvider.value?.temperature ?? 1,
  set: v => { const p = selectedProvider.value; if (p) { p.temperature = v; markDirty() } }
})
const selectedTopP = computed({
  get: () => selectedProvider.value?.topP ?? 1,
  set: v => { const p = selectedProvider.value; if (p) { p.topP = v; markDirty() } }
})

const activeScopedModel = computed(() => {
  const p = selectedProvider.value
  if (!p || !isActiveSelection.value || !llm.model) return ''
  return p.models.includes(llm.model) ? llm.model : ''
})

const selectedReasoningEffort = computed(() => {
  const p = selectedProvider.value
  if (!p) return 'high'
  if (activeScopedModel.value) {
    return resolveModelThinking(p, activeScopedModel.value).reasoningEffort
  }
  return p.reasoningEffort ?? 'high'
})

const selectedThinkingEnabled = computed(() => {
  const p = selectedProvider.value
  if (!p) return true
  if (activeScopedModel.value) {
    return resolveModelThinking(p, activeScopedModel.value).thinkingEnabled
  }
  return p.thinkingEnabled !== false
})

const currentThinkingStop = computed<EffortStop>(() => {
  if (!selectedThinkingEnabled.value) return 'off'
  const e = selectedReasoningEffort.value
  return e === 'low' || e === 'medium' || e === 'high' || e === 'max' ? e : 'high'
})

const displayedStop = computed<EffortStop>(() => scrubPreviewStop.value ?? currentThinkingStop.value)
const displayedStopIdx = computed(() => Math.max(0, EFFORT_STOPS.indexOf(displayedStop.value)))

/* Masthead live specs reflect the currently active route */
const activeSpecTemp = computed(() => (activeProvider.value?.temperature ?? 1).toFixed(1))
const activeSpecTopP = computed(() => (activeProvider.value?.topP ?? 1).toFixed(2))
const activeSpecReasoning = computed(() => {
  const p = activeProvider.value
  if (!p) return 'high'
  const scoped = llm.model && p.models.includes(llm.model) ? llm.model : ''
  const resolved = scoped
    ? resolveModelThinking(p, scoped)
    : { thinkingEnabled: p.thinkingEnabled !== false, reasoningEffort: p.reasoningEffort ?? 'high' }
  if (!resolved.thinkingEnabled) return 'off'
  return resolved.reasoningEffort === 'medium' ? 'med' : (resolved.reasoningEffort || 'high')
})

const selectedReasoningMode = computed(() => selectedProvider.value?.reasoningMode ?? 'thinking')
const selectedMaxEffort = computed(() => selectedProvider.value?.maxEffort ?? 'downgrade')

const saveButtonLabel = computed(() => {
  const p = selectedProvider.value
  if (!p) return 'Save'
  if (isProviderReady(p) && !p.current) return 'Save & Activate'
  return 'Save'
})

const emphasizeSave = computed(() => {
  const p = selectedProvider.value
  if (!p) return false
  return Boolean(p.dirty || (isProviderReady(p) && !p.current))
})

const tempPct = computed(() => Math.max(0, Math.min(100, (selectedTemperature.value / 2) * 100)))
const toppPct = computed(() => Math.max(0, Math.min(100, selectedTopP.value * 100)))

function providerDotClass(p: LlmProvider): string {
  if (p.current) return 'active'
  if (!isProviderReady(p)) return 'draft'
  if (!p.apiKey.trim()) return 'nokey'
  return 'ready'
}

function isActiveModel(model: string): boolean {
  return isActiveSelection.value && model === llm.model
}

/* ---- Provider rail scrolling & fade helpers ---- */
function updateRailFade() {
  const rail = railRef.value
  if (!rail) {
    canScrollLeft.value = false
    canScrollRight.value = false
    return
  }
  const maxScroll = Math.max(0, rail.scrollWidth - rail.clientWidth)
  canScrollLeft.value = rail.scrollLeft > 4
  canScrollRight.value = maxScroll > 2 && rail.scrollLeft < maxScroll - 2
}

function scrollRailBy(dx: number) {
  railRef.value?.scrollBy({ left: dx, behavior: 'smooth' })
}

function onRailWheel(e: WheelEvent) {
  const rail = railRef.value
  if (!rail || rail.scrollWidth <= rail.clientWidth) return
  const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY
  if (delta !== 0) {
    e.preventDefault()
    rail.scrollLeft += delta
  }
}

function onRailPointerDown(e: PointerEvent) {
  if (e.button !== 0 || !railRef.value) return
  railPointerDown = true
  railSuppressClick = false
  railDragStartX = e.clientX
  railDragStartLeft = railRef.value.scrollLeft
}

function onRailPointerMove(e: PointerEvent) {
  if (!railPointerDown || !railRef.value) return
  const dx = e.clientX - railDragStartX
  if (!railSuppressClick && Math.abs(dx) > 5) {
    railSuppressClick = true
    isDraggingRail.value = true
    try { railRef.value.setPointerCapture(e.pointerId) } catch { /* ignore */ }
  }
  if (railSuppressClick) {
    railRef.value.scrollLeft = railDragStartLeft - dx
  }
}

function onRailPointerUp() {
  if (!railPointerDown) return
  railPointerDown = false
  isDraggingRail.value = false
  if (railSuppressClick) {
    setTimeout(() => { railSuppressClick = false }, 0)
  }
}

function scrollSelectedTabIntoView(index: number) {
  void nextTick(() => {
    const tab = railRef.value?.querySelector<HTMLElement>(`[data-prov-idx="${index}"]`)
    tab?.scrollIntoView({ inline: 'nearest', block: 'nearest', behavior: 'smooth' })
    updateRailFade()
  })
}

function onProviderTabClick(index: number, _e: MouseEvent) {
  if (railSuppressClick) return
  selectProvider(index)
  scrollSelectedTabIntoView(index)
}

watch(
  () => llm.providers.map(p => `${p.slug}|${p.name}|${p.models.length}|${p.dirty}`).join('::'),
  () => { void nextTick(updateRailFade) }
)

onMounted(() => {
  void nextTick(updateRailFade)
  if (typeof ResizeObserver !== 'undefined' && railRef.value) {
    railObserver = new ResizeObserver(() => updateRailFade())
    railObserver.observe(railRef.value)
  }
})

onBeforeUnmount(() => {
  railObserver?.disconnect()
  railObserver = null
})

/* ---- Sampling Verniers ---- */
function applyVernierClientX(kind: 'temp' | 'topp', target: HTMLElement, clientX: number) {
  const rect = target.getBoundingClientRect()
  if (!rect.width) return
  const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
  if (kind === 'temp') {
    const snapped = Math.round((ratio * 2) / 0.1) * 0.1
    selectedTemperature.value = Number(Math.max(0, Math.min(2, snapped)).toFixed(1))
  } else {
    const snapped = Math.round(ratio / 0.05) * 0.05
    selectedTopP.value = Number(Math.max(0, Math.min(1, snapped)).toFixed(2))
  }
}

function startVernierDrag(kind: 'temp' | 'topp', e: PointerEvent) {
  const target = e.currentTarget as HTMLElement | null
  if (!target || !selectedProvider.value) return
  e.preventDefault()
  draggingVernier.value = kind
  try { target.setPointerCapture(e.pointerId) } catch { /* ignore */ }
  applyVernierClientX(kind, target, e.clientX)
}

function moveVernierDrag(kind: 'temp' | 'topp', e: PointerEvent) {
  if (draggingVernier.value !== kind) return
  const target = e.currentTarget as HTMLElement | null
  if (target) applyVernierClientX(kind, target, e.clientX)
}

function endVernierDrag(kind: 'temp' | 'topp') {
  if (draggingVernier.value !== kind) return
  draggingVernier.value = null
  saveSampling()
}

function resetSampling(kind: 'temp' | 'topp') {
  if (!selectedProvider.value) return
  if (kind === 'temp') selectedTemperature.value = 1.0
  else selectedTopP.value = 1.0
  saveSampling()
}

function saveSampling() {
  if (!selectedProvider.value) return
  void setModelParams(effectiveSelectedIndex.value)
}

/* ---- Reasoning 5-stop scrub & click ---- */
function pickStopFromClientX(clientX: number): EffortStop {
  const track = depthTrackRef.value
  if (!track) return currentThinkingStop.value
  const rect = track.getBoundingClientRect()
  if (!rect.width) return currentThinkingStop.value
  const ratio = Math.max(0, Math.min(0.9999, (clientX - rect.left) / rect.width))
  const idx = Math.min(EFFORT_STOPS.length - 1, Math.floor(ratio * EFFORT_STOPS.length))
  return EFFORT_STOPS[idx]
}

function commitThinkingStop(stop: EffortStop) {
  const p = selectedProvider.value
  if (!p || stop === currentThinkingStop.value) return
  if (activeScopedModel.value) {
    if (stop === 'off') {
      void setModelThinking(effectiveSelectedIndex.value, activeScopedModel.value, { thinkingEnabled: false })
    } else {
      void setModelThinking(effectiveSelectedIndex.value, activeScopedModel.value, {
        thinkingEnabled: true,
        reasoningEffort: stop
      })
    }
    return
  }
  if (stop === 'off') {
    p.thinkingEnabled = false
  } else {
    p.thinkingEnabled = true
    p.reasoningEffort = stop
  }
  p.dirty = true
  void setModelParams(effectiveSelectedIndex.value)
}

function startDepthScrub(e: PointerEvent) {
  const track = depthTrackRef.value
  if (!track || !selectedProvider.value) return
  e.preventDefault()
  depthScrubbing.value = true
  try { track.setPointerCapture(e.pointerId) } catch { /* ignore */ }
  scrubPreviewStop.value = pickStopFromClientX(e.clientX)
}

function moveDepthScrub(e: PointerEvent) {
  if (!depthScrubbing.value) return
  scrubPreviewStop.value = pickStopFromClientX(e.clientX)
}

function endDepthScrub(e: PointerEvent) {
  if (!depthScrubbing.value) return
  const targetStop = pickStopFromClientX(e.clientX)
  depthScrubbing.value = false
  scrubPreviewStop.value = null
  commitThinkingStop(targetStop)
}

function cancelDepthScrub() {
  depthScrubbing.value = false
  scrubPreviewStop.value = null
}

/* ---- OpenCode Go options & Provider actions ---- */
function pickMode(mode: string) {
  const p = selectedProvider.value
  if (!p) return
  p.reasoningMode = mode
  p.dirty = true
  void saveProvider(effectiveSelectedIndex.value)
}

function pickMaxEffort(e: string) {
  const p = selectedProvider.value
  if (!p) return
  p.maxEffort = e
  p.dirty = true
  void saveProvider(effectiveSelectedIndex.value)
}

function selectProvider(index: number) {
  const provider = llm.providers[index]
  if (!provider) return
  selectedIndex.value = index
  if (index === activeIndex.value) return
  if (!isProviderReady(provider)) {
    toast('Draft selected', 'Add a base url and at least one model. The active provider is unchanged.', 'warn')
    return
  }
  const model = provider.models.includes(llm.model) ? llm.model : (provider.models[0] ?? '')
  void switchProvider(index, model)
}

async function createProvider() {
  const idx = await addProvider()
  if (idx !== null) {
    selectedIndex.value = idx
    credentialsOpen.value = true
    scrollSelectedTabIntoView(idx)
  }
}

function chooseModel(model: string) {
  const index = effectiveSelectedIndex.value
  const provider = selectedProvider.value
  if (!provider) return
  if (index === activeIndex.value) {
    void switchModel(model)
    return
  }
  if (!isProviderReady(provider)) {
    toast('Provider not ready', 'Add a base url and api key before activating a model.', 'warn')
    return
  }
  void switchProvider(index, model)
}

function addModel() {
  const name = newModel.value.trim()
  const index = effectiveSelectedIndex.value
  const provider = selectedProvider.value
  if (!name) return
  if (!provider) {
    newModel.value = ''
    return
  }
  newModel.value = ''
  if (/\s/.test(name)) {
    toast('Invalid model id', 'Model ids must not contain spaces. Use the provider\'s exact id.', 'err')
    return
  }
  if (provider.models.includes(name)) {
    chooseModel(name)
    return
  }
  const owned = provider.models.includes(llm.model)
  const previousModels = [...provider.models]
  const previousDirty = provider.dirty
  provider.models = [...provider.models, name]
  provider.dirty = true
  void saveProvider(index).then(ok => {
    if (!ok) {
      /* The backend rejected the write: the row must not stay behind as if it
         had been saved. Keep any other dirty credential edits for retry. */
      const current = llm.providers[index]
      if (current) {
        current.models = previousModels
        current.dirty = previousDirty
      }
      return
    }
    const saved = llm.providers[index]
    if (!saved || saved.dirty) return
    if (!isProviderReady(saved)) {
      toast('Saved as draft', 'Add the base url/key before this provider can become active.', 'warn')
      return
    }
    if (index === activeIndex.value) {
      if (!owned) void switchModel(name)
    } else if (effectiveSelectedIndex.value === index) {
      void switchProvider(index, name)
    }
  })
}

function removeModel(name: string) {
  const index = effectiveSelectedIndex.value
  const provider = selectedProvider.value
  if (!provider) return
  const wasCurrent = index === activeIndex.value && llm.model === name
  const previousModels = [...provider.models]
  const previousDirty = provider.dirty
  provider.models = provider.models.filter(m => m !== name)
  provider.dirty = true
  const next = provider.models[0] ?? ''
  void saveProvider(index).then(ok => {
    if (!ok) {
      const current = llm.providers[index]
      if (current) {
        current.models = previousModels
        current.dirty = previousDirty
      }
      return
    }
    const saved = llm.providers[index]
    if (!saved || saved.dirty) return
    if (wasCurrent && index === activeIndex.value && next) void switchModel(next)
  })
}

function onSave() {
  const index = effectiveSelectedIndex.value
  const provider = selectedProvider.value
  if (!provider) return
  void saveProvider(index).then(ok => {
    if (!ok) return
    if (effectiveSelectedIndex.value !== index) return
    const saved = llm.providers[index]
    if (!saved || saved.dirty || !isProviderReady(saved) || saved.current) return
    const model = saved.models.includes(llm.model) ? llm.model : (saved.models[0] ?? '')
    void switchProvider(index, model)
  })
}

async function onDelete() {
  const provider = selectedProvider.value
  if (!provider) return
  /* window.confirm does not follow the shell's theme or sizing, so the delete
     decision goes through the shared confirmation sheet. */
  const confirmed = await askConfirm({
    title: 'Delete provider?',
    body: `"${provider.name}" is removed from llm_providers.json, including its API key, base URL and models.`,
    confirmLabel: 'Delete',
    danger: true,
    hint: 'this cannot be undone'
  })
  if (!confirmed) return
  void deleteProvider(effectiveSelectedIndex.value).then(ok => {
    if (ok) selectedIndex.value = -1
  })
}
</script>

<style scoped>
/* Full-bleed paper layout inside .dr-content (which adds 12px padding) */
.llm-pane.on {
  display: flex;
  flex-direction: column;
  margin: -12px;
  min-height: calc(100% + 24px);
}

/* ============================================================
   1. EDITORIAL MASTHEAD
   ============================================================ */
.lm-mast {
  padding: 16px 18px 13px;
  border-bottom: 1px solid var(--line);
}

.lm-mast-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 9px;
}

.lm-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: .05em;
  text-transform: uppercase;
  color: var(--muted);
}

.lm-pulse {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ok);
  box-shadow: 0 0 0 0 rgba(47, 125, 79, .35);
  animation: lmRoutePulse 2.8s ease-out infinite;
}
.lm-pulse.idle {
  background: var(--warn);
  animation: none;
}
@keyframes lmRoutePulse {
  0% { box-shadow: 0 0 0 0 rgba(47, 125, 79, .36); }
  70% { box-shadow: 0 0 0 5px rgba(47, 125, 79, 0); }
  100% { box-shadow: 0 0 0 0 rgba(47, 125, 79, 0); }
}

.lm-mast-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.lm-mast-actions :deep(.help-tip-btn) {
  width: 21px;
  height: 21px;
  font-size: 10.5px;
  font-weight: 500;
  border-color: var(--line);
}

.lm-route-main {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.lm-hero-model {
  font-family: var(--font-serif);
  font-size: 20px;
  font-weight: 500;
  letter-spacing: -.015em;
  line-height: 1.2;
  color: var(--ink);
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lm-hero-model.empty {
  color: var(--muted);
  font-style: italic;
}

.lm-route-specs {
  margin-top: 6px;
  display: flex;
  align-items: center;
  gap: 9px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.lm-spec-sep {
  color: var(--faint);
}

/* ============================================================
   2. PROVIDER INDEX RAIL — Hover Edge Arrows + Mask Fade
   ============================================================ */
.lm-rail-wrap {
  padding: 9px 18px 0;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  gap: 6px;
}

.lm-rail-scroller {
  position: relative;
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.lm-rail {
  display: flex;
  align-items: center;
  gap: 14px;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
  padding: 0 18px 1px 0;
  cursor: grab;
  user-select: none;
  -webkit-overflow-scrolling: touch;
}
.lm-rail.dragging { cursor: grabbing; }
.lm-rail::-webkit-scrollbar { display: none; }

.lm-rail-scroller.fade-r .lm-rail {
  -webkit-mask-image: linear-gradient(to right, #000 0, #000 calc(100% - 30px), transparent 100%);
  mask-image: linear-gradient(to right, #000 0, #000 calc(100% - 30px), transparent 100%);
}
.lm-rail-scroller.fade-l .lm-rail {
  -webkit-mask-image: linear-gradient(to right, transparent 0, #000 22px, #000 100%);
  mask-image: linear-gradient(to right, transparent 0, #000 22px, #000 100%);
}
.lm-rail-scroller.fade-l.fade-r .lm-rail {
  -webkit-mask-image: linear-gradient(to right, transparent 0, #000 22px, #000 calc(100% - 30px), transparent 100%);
  mask-image: linear-gradient(to right, transparent 0, #000 22px, #000 calc(100% - 30px), transparent 100%);
}

.lm-rail-arrow {
  position: absolute;
  top: 50%;
  transform: translateY(calc(-50% - 1px)) scale(.92);
  width: 20px;
  height: 20px;
  padding: 0;
  border-radius: 50%;
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink-2);
  display: inline-grid;
  place-items: center;
  box-shadow: 0 2px 6px rgba(23, 19, 15, .10);
  opacity: 0;
  pointer-events: none;
  z-index: 4;
  transition: opacity .18s var(--ease), transform .18s var(--ease), color .15s var(--ease), border-color .15s var(--ease), background .15s var(--ease);
}
.lm-rail-arrow.left { left: 0; }
.lm-rail-arrow.right { right: 0; }
.lm-rail-scroller.fade-l:hover .lm-rail-arrow.left,
.lm-rail-scroller.fade-r:hover .lm-rail-arrow.right {
  opacity: 1;
  pointer-events: auto;
  transform: translateY(calc(-50% - 1px)) scale(1);
}
.lm-rail-arrow:hover {
  color: var(--ink);
  border-color: var(--ink-2);
  background: var(--surface-2);
}
.lm-rail-arrow svg {
  width: 11px;
  height: 11px;
  display: block;
}

.lm-ptab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 0 9px;
  font-family: var(--font-sans);
  font-size: 12px;
  color: var(--muted);
  background: none;
  border: none;
  white-space: nowrap;
  flex: none;
  cursor: pointer;
  transition: color .18s var(--ease);
}
.lm-ptab:hover { color: var(--ink-2); }
.lm-ptab.sel {
  color: var(--ink);
  font-weight: 500;
}
.lm-ptab.sel::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 1.5px;
  background: var(--ink);
}
.lm-ptab.active.sel::after {
  background: var(--accent);
}

.lm-pdot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
}
.lm-pdot.active { background: var(--ok); }
.lm-pdot.ready { background: var(--faint); }
.lm-pdot.nokey { background: var(--warn); }
.lm-pdot.draft {
  background: transparent;
  border: 1px dashed var(--warn);
}

.lm-pdirty {
  color: var(--accent);
  font-family: var(--font-mono);
  font-size: 11px;
  margin-left: -2px;
}
.lm-pcnt {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--faint);
}
.lm-ptab.sel .lm-pcnt { color: var(--muted); }

.lm-add-prov {
  flex: none;
  margin-bottom: 4px;
  height: 22px;
  padding: 0 7px;
  border-radius: 4px;
  border: none;
  background: none;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
  transition: color .15s var(--ease), background .15s var(--ease);
}
.lm-add-prov:hover {
  color: var(--ink);
  background: var(--surface-2);
}

/* ============================================================
   3. WORKSPACE BODY — Open Hairline Sections
   ============================================================ */
.lm-body {
  flex: 1 0 auto;
  padding: 0 18px 16px;
}

.lm-endpoint {
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
}
.lm-endpoint-row {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.lm-cred-btn {
  flex: none;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  padding: 2px 7px;
  border-radius: 4px;
  border: none;
  background: none;
  cursor: pointer;
  transition: color .15s var(--ease), background .15s var(--ease);
}
.lm-cred-btn:hover,
.lm-cred-btn.open {
  color: var(--ink);
  background: var(--surface-2);
}

.lm-callout {
  margin-top: 8px;
  padding: 6px 10px;
  border-left: 1.5px solid var(--warn);
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--ink-2);
  background: var(--warn-soft);
  border-radius: 0 4px 4px 0;
}

.lm-cred-form {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.lm-kv-row {
  display: grid;
  grid-template-columns: 72px 1fr;
  align-items: center;
  gap: 8px;
  min-height: 28px;
  margin: 0;
  border-bottom: 1px solid var(--line);
  padding-bottom: 3px;
  transition: border-color .15s var(--ease);
}
.lm-kv-row:focus-within {
  border-bottom-color: var(--ink-2);
}
.lm-kv-lbl {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
}
.lm-kv-inp-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.lm-kv-inp {
  width: 100%;
  min-width: 0;
  border: none;
  background: transparent;
  padding: 0;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
  outline: none;
}
.lm-kv-inp::placeholder { color: var(--faint); }
.lm-eye {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  border: none;
  background: none;
  padding: 0 2px;
  cursor: pointer;
  flex: none;
}
.lm-eye:hover { color: var(--ink); }

.lm-sec {
  padding: 13px 0;
  border-bottom: 1px solid var(--line);
}
.lm-sec:last-child { border-bottom: none; }

.lm-sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.lm-sec-title {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: .07em;
  text-transform: uppercase;
  color: var(--muted);
}

/* ============================================================
   4. MODELS LEDGER
   ============================================================ */
.lm-models-list {
  display: flex;
  flex-direction: column;
}
.lm-mrow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 5px;
  margin: 0 -5px;
  border-radius: 5px;
  cursor: pointer;
  transition: background .14s var(--ease);
}
.lm-mrow:hover { background: var(--surface-2); }

.lm-mrow-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}
.lm-mdot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
  border: 1px solid var(--faint);
  transition: all .18s var(--ease);
}
.lm-mrow.on .lm-mdot {
  border-color: var(--accent);
  background: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.lm-mname {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lm-mrow.on .lm-mname {
  color: var(--ink);
  font-weight: 500;
}

.lm-mrow-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.lm-mdel {
  width: 20px;
  height: 20px;
  padding: 0;
  border: none;
  background: none;
  border-radius: 4px;
  font-size: 14px;
  line-height: 1;
  color: var(--muted);
  display: inline-grid;
  place-items: center;
  cursor: pointer;
  opacity: 0;
  transition: opacity .14s var(--ease), color .14s var(--ease), background .14s var(--ease);
}
.lm-mrow:hover .lm-mdel { opacity: 1; }
.lm-mdel:hover {
  color: var(--err);
  background: var(--err-soft);
}

.lm-empty-models {
  font-size: 12px;
  color: var(--muted);
  font-style: italic;
  padding: 3px 0 6px;
}

.lm-madd-line {
  margin-top: 6px;
  display: flex;
  align-items: center;
  gap: 8px;
  border-bottom: 1px dashed var(--line);
  padding: 4px 0;
  transition: border-color .15s var(--ease);
}
.lm-madd-line:focus-within { border-bottom-color: var(--ink-2); }
.lm-madd-plus {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--faint);
  width: 14px;
  text-align: center;
}
.lm-madd-inp {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  padding: 0;
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--ink);
  outline: none;
}
.lm-madd-inp::placeholder { color: var(--faint); }
.lm-madd-go {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  padding: 2px 6px;
  border-radius: 3px;
  border: none;
  background: none;
  cursor: pointer;
}
.lm-madd-go:hover {
  color: var(--ink);
  background: var(--surface-2);
}

/* ============================================================
   5. SAMPLING — Precision Calibrated Vernier Rulers
   ============================================================ */
.lm-vernier {
  margin-bottom: 13px;
}
.lm-vernier:last-child { margin-bottom: 0; }

.lm-ver-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 5px;
}
.lm-ver-lbl {
  font-size: 12px;
  color: var(--ink-2);
}
.lm-ver-val {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  padding: 1px 5px;
  border-radius: 3px;
  border: none;
  background: none;
  cursor: pointer;
  transition: background .15s var(--ease);
}
.lm-ver-val:hover {
  background: var(--surface-2);
}

.lm-ruler {
  position: relative;
  height: 22px;
  cursor: ew-resize;
  user-select: none;
  touch-action: none;
  display: flex;
  align-items: flex-end;
}
.lm-ruler-base {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 6px;
  height: 1px;
  background: var(--line-strong);
}
.lm-ruler-fill {
  position: absolute;
  left: 0;
  bottom: 6px;
  height: 1.5px;
  background: var(--accent);
  pointer-events: none;
}
.lm-ruler-ticks {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 6px;
  height: 10px;
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  pointer-events: none;
}
.lm-tick {
  width: 1px;
  height: 4px;
  background: var(--line-strong);
}
.lm-tick.major {
  height: 8px;
  background: var(--muted);
}
.lm-needle {
  position: absolute;
  bottom: 1px;
  width: 2px;
  height: 16px;
  margin-left: -1px;
  background: var(--ink);
  border-radius: 1px;
  pointer-events: none;
  transition: background .15s var(--ease), transform .12s var(--ease);
}
.lm-needle::before {
  content: "";
  position: absolute;
  top: -3px;
  left: 50%;
  transform: translateX(-50%);
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
}
.lm-ruler:hover .lm-needle,
.lm-ruler.dragging .lm-needle {
  background: var(--accent);
  transform: scaleY(1.12);
}

/* ============================================================
   6. REASONING — Open-Paper Dot Horizon & Floating Capsule
   ============================================================ */
.lm-depth {
  position: relative;
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  user-select: none;
  touch-action: none;
  cursor: pointer;
}

.lm-depth-cursor {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 20%;
  border-radius: 7px;
  background: var(--surface-2);
  border: 1px solid var(--line-strong);
  transform: translateX(calc(var(--idx, 0) * 100%));
  transition: transform .26s var(--ease-spring), background .2s var(--ease), border-color .2s var(--ease);
  pointer-events: none;
  z-index: 1;
}
.lm-depth.scrubbing .lm-depth-cursor {
  transition: transform .08s linear, background .15s var(--ease), border-color .15s var(--ease);
}
.lm-depth-cursor.lit {
  background: var(--accent-soft);
  border-color: rgba(214, 78, 42, .32);
}

.lm-depth-opt {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 2px 8px;
  border: none;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: color .18s var(--ease), transform .14s var(--ease);
}
.lm-depth-opt:hover {
  color: var(--ink-2);
}
.lm-depth-opt:active {
  transform: scale(.96);
}

.lm-dots {
  height: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
}
.lm-dash {
  width: 9px;
  height: 1.5px;
  border-radius: 1px;
  background: var(--faint);
  transition: background .18s var(--ease);
}
.lm-dot {
  width: 3.5px;
  height: 3.5px;
  border-radius: 50%;
  background: var(--faint);
  transition: background .18s var(--ease), transform .22s var(--ease-spring);
}
.lm-depth-opt:hover .lm-dot,
.lm-depth-opt:hover .lm-dash {
  background: var(--muted);
}
.lm-depth-opt.on .lm-dash {
  background: var(--ink);
}
.lm-depth-opt.on.is-active-lvl .lm-dot {
  background: var(--accent);
  transform: scale(1.12);
}

.lm-depth-lbl {
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1;
  letter-spacing: .01em;
  color: var(--muted);
  transition: color .18s var(--ease);
}
.lm-depth-opt.on .lm-depth-lbl {
  color: var(--ink);
  font-weight: 600;
}
.lm-depth-opt.on.is-active-lvl .lm-depth-lbl {
  color: var(--accent);
}

/* ============================================================
   7. OPENCODE GO OPTIONS
   ============================================================ */
.lm-shaping {
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.lm-seg-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.lm-seg-meta {
  min-width: 0;
}
.lm-seg-lbl {
  font-size: 12px;
  color: var(--ink-2);
  display: block;
}
.lm-seg-sub {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
}
.lm-seg-tabs {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--line);
  flex: none;
}
.lm-seg-tab {
  position: relative;
  padding: 3px 2px 5px;
  border: none;
  background: none;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
  transition: color .15s var(--ease);
}
.lm-seg-tab:hover { color: var(--ink-2); }
.lm-seg-tab.on {
  color: var(--ink);
  font-weight: 500;
}
.lm-seg-tab.on::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -1px;
  height: 1.5px;
  background: var(--accent);
}

/* ============================================================
   8. STICKY EDITORIAL FOOTER
   ============================================================ */
.lm-foot {
  position: sticky;
  bottom: -12px;
  z-index: 6;
  margin-top: auto;
  padding: 10px 18px;
  border-top: 1px solid var(--line);
  background: var(--surface);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.lm-foot-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.lm-del-btn {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  padding: 4px 8px;
  border-radius: 5px;
  border: 1px solid transparent;
  background: none;
  cursor: pointer;
  transition: all .16s var(--ease);
}
.lm-del-btn:hover {
  color: var(--err);
  background: var(--err-soft);
}

.lm-dirty-cue {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--warn);
}
.lm-dirty-cue i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--warn);
}

.lm-save-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 13px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  font-size: 11.5px;
  font-weight: 500;
  color: var(--ink);
  background: var(--surface);
  cursor: pointer;
  transition: all .18s var(--ease);
}
.lm-save-btn:hover {
  border-color: var(--ink-2);
  background: var(--surface-2);
}
.lm-save-btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--accent-ink);
}
.lm-save-btn.primary:hover {
  filter: brightness(1.06);
}
</style>
