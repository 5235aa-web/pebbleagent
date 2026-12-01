<template>
  <!-- Pricing rows are rendered from the gateway table, not the prototype copy. -->
  <div class="dr-pane usage-pane" data-pane="usage">
    <!-- 1. Editorial Spend & Context Masthead -->
    <header class="us-mast">
      <div class="us-mast-top">
        <div class="us-eyebrow">
          <span class="us-pulse" :class="{ unpriced: !priced }"></span>
          <span>{{ priced ? 'priced · ' + tier : 'unpriced · ' + tier }}</span>
        </div>
        <div class="us-fx">
          <label class="us-rate" data-ftip="Exchange rate used when converting between CNY and USD">
            <span>1$=</span>
            <input
              type="number"
              min="0.01"
              step="0.01"
              :value="usage.cnyPerUsd"
              @change="onRateChange($event)"
              @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
            />
            <span>¥</span>
          </label>
          <div class="us-cur">
            <button type="button" :class="{ on: usage.displayCurrency === 'cny' }" @click="setDisplayCurrency('cny')">CNY</button>
            <button type="button" :class="{ on: usage.displayCurrency === 'usd' }" @click="setDisplayCurrency('usd')">USD</button>
          </div>
        </div>
      </div>

      <div class="us-hero">
        <div class="us-hero-main">
          <div class="us-hero-amt">
            <span class="us-hero-num">{{ fmtMoney(focusCost) }}</span>
            <span class="us-hero-win">{{ focusLabel }}</span>
          </div>
          <div class="us-hero-sub">
            {{ usage.tokensIn.toLocaleString() }} in · {{ usage.tokensOut.toLocaleString() }} out · {{ usage.calls }} calls
          </div>
        </div>
      </div>
    </header>

    <!-- 2. Open-Paper 4-Window Spend Ledger -->
    <div class="us-horizons">
      <button
        v-for="cell in horizonCells"
        :key="cell.id"
        type="button"
        class="us-hcell"
        :class="{ 'is-focus': focusHorizon === cell.id }"
        @click="focusHorizon = cell.id"
      >
        <div class="k">{{ cell.label }}</div>
        <div class="v">{{ fmtMoney(cell.value) }}</div>
      </button>
    </div>

    <!-- 3. Workspace Body -->
    <div class="us-body">
      <!-- Token Balance Flow -->
      <section>
        <div class="us-sec-h">
          <span class="us-sec-title">token balance</span>
          <span class="us-sec-meta">{{ fmtTokens(usage.tokensIn + usage.tokensOut) }} total</span>
        </div>
        <div class="us-ribbon" :data-hover="hoverSegment || undefined">
          <div class="us-seg uncached" :style="{ width: uncachedSharePct + '%' }"></div>
          <div class="us-seg cached" :style="{ width: cachedSharePct + '%' }"></div>
          <div class="us-seg output" :style="{ width: outputSharePct + '%' }"></div>
        </div>
        <div class="us-metrics">
          <div
            class="us-metric"
            @mouseenter="hoverSegment = 'uncached'"
            @mouseleave="hoverSegment = null"
          >
            <div class="mk"><span class="mdot" style="background: var(--ink-2)"></span>input tokens</div>
            <div class="mv">{{ fmtTokens(usage.tokensIn) }} <small>{{ inShare }}%</small></div>
          </div>
          <div
            class="us-metric"
            @mouseenter="hoverSegment = 'cached'"
            @mouseleave="hoverSegment = null"
          >
            <div class="mk"><span class="mdot" style="background: var(--ok)"></span>cache hit</div>
            <div class="mv">{{ fmtTokens(usage.cacheHit) }} <small>{{ cacheRate }}% of in</small></div>
          </div>
          <div
            class="us-metric"
            @mouseenter="hoverSegment = 'output'"
            @mouseleave="hoverSegment = null"
          >
            <div class="mk"><span class="mdot" style="background: var(--accent)"></span>output tokens</div>
            <div class="mv">{{ fmtTokens(usage.tokensOut) }} <small>{{ outShare }}%</small></div>
          </div>
          <div class="us-metric">
            <div class="mk"><span class="mdot" style="background: var(--muted)"></span>live rate</div>
            <div class="mv">{{ liveRate }} <small>tok/s</small></div>
          </div>
        </div>
      </section>

      <!-- Call History -->
      <section>
        <div class="us-sec-h">
          <span class="us-sec-title">call history</span>
          <span class="us-sec-meta" v-if="usage.history.length">{{ usage.history.length }} recent</span>
        </div>
        <div v-if="visibleHistory.length" class="us-bill-list">
          <div class="us-bill-row" v-for="(row, i) in visibleHistory" :key="i">
            <span class="us-bill-dot" :style="row.tint ? { background: row.tint } : undefined"></span>
            <span class="us-bill-model">{{ row.model }}</span>
            <span class="us-bill-tok">{{ fmtTokens(row.tokensIn) }} / {{ fmtTokens(row.tokensOut) }}</span>
            <span class="us-bill-cost">{{ fmtMoney(row.cost, row.currency) }}</span>
          </div>
        </div>
        <div v-else class="px-empty">no calls yet</div>
        <button
          v-if="hiddenHistoryCount > 0"
          type="button"
          class="us-more-btn"
          @click="showAllHistory = !showAllHistory"
        >
          {{ showAllHistory ? 'show fewer ▴' : `show ${hiddenHistoryCount} earlier calls ▾` }}
        </button>
      </section>

      <!-- Models · Rates & Windows -->
      <section>
        <div class="us-sec-h">
          <div class="us-sec-title">
            <span>rates &amp; windows</span>
            <HelpTip title="Rates & Context Windows">
              <p>Configure per-model token rates (per 1M tokens), currency units (<code>CNY</code> / <code>USD</code>), and context window sizes (<code>ctx</code>).</p>
              <ul>
                <li><strong>Model ID:</strong> Click <code>+ model</code> or expand any row to rename its exact chat model ID inline, then click <strong>Save</strong>.</li>
                <li><strong>Currency unit:</strong> Header switch sets the default unit for new models; expand any row to switch that model independently between <code>CNY</code> and <code>USD</code>.</li>
                <li><strong>Context window (<code>ctx</code>):</strong> Enter total token limit (e.g. <code>200000</code>) so context usage % stays accurate.</li>
                <li><strong>Rates (optional):</strong> Fill <code>cache miss</code>, <code>cache hit</code>, and <code>output</code> per period for pay-as-you-go APIs.</li>
                <li><strong>Subscriptions (e.g. OpenCode Go):</strong> Leave rates empty and fill only <code>ctx</code> — spend stays unpriced while context tracking still works.</li>
              </ul>
            </HelpTip>
          </div>
          <div class="px-top-right">
            <div class="us-cur">
              <button
                type="button"
                :class="{ on: defaultPricingCurrency === 'CNY' }"
                @click="setDefaultPricingCurrency('CNY')"
              >CNY</button>
              <button
                type="button"
                :class="{ on: defaultPricingCurrency === 'USD' }"
                @click="setDefaultPricingCurrency('USD')"
              >USD</button>
            </div>
            <span class="px-per">· per 1M</span>
          </div>
        </div>

        <div class="px-toolbar">
          <div class="px-periods">
            <button
              v-for="p in (['base', 'peak', 'off'] as const)"
              :key="p"
              type="button"
              class="px-ptab"
              :class="{ on: pricingPeriod === p }"
              @click="pricingPeriod = p"
            >{{ p }}</button>
          </div>
          <button type="button" class="px-add-btn" @click="addModel">+ model</button>
        </div>

        <div v-if="pricingRows.length">
          <article
            v-for="row in pricingRows"
            :key="row.name"
            class="px-item"
            :class="{ open: expandedModel === row.name }"
            :data-name="row.name"
          >
            <div class="px-item-row" @click="toggleExpand(row.name, $event)">
              <span class="px-dot" :style="{ background: row.tint }"></span>
              <input
                v-if="expandedModel === row.name"
                :ref="el => setNameInputRef(row.name, el)"
                class="px-row-name-inp"
                :value="row.name"
                spellcheck="false"
                @click.stop
                @change="renameModel(row.name, $event)"
                @keydown.enter.prevent="onNameEnter($event)"
              />
              <span v-else class="px-row-name">{{ row.name }}</span>
              <span
                v-if="expandedModel !== row.name"
                class="px-summary"
                :class="{ muted: !row.block }"
              >{{ row.summary }}</span>
              <span
                v-if="expandedModel !== row.name && row.contextLimit"
                class="px-ctx-chip"
              >{{ fmtTokens(Number(row.contextLimit)) }}</span>
              <span class="px-chev">›</span>
            </div>

            <div v-if="expandedModel === row.name" class="px-drawer">
              <div class="px-drawer-top">
                <div class="us-cur">
                  <button
                    type="button"
                    :class="{ on: row.currency === 'CNY' }"
                    @click="setModelCurrency(row.name, 'CNY')"
                  >CNY</button>
                  <button
                    type="button"
                    :class="{ on: row.currency === 'USD' }"
                    @click="setModelCurrency(row.name, 'USD')"
                  >USD</button>
                </div>
                <label class="px-ctx-edit" data-ftip="Context window limit (tokens)">
                  <span>ctx</span>
                  <input
                    type="number"
                    min="1"
                    step="1000"
                    placeholder="—"
                    :value="row.contextLimit"
                    @change="setContextLimit(row.name, $event)"
                  />
                </label>
                <button type="button" class="px-del-btn" @click="dropModel(row.name)">Delete</button>
              </div>

              <div v-if="row.block" class="px-rate-grid">
                <label class="px-field">
                  <span>cache miss</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    :value="row.block.input"
                    @change="setRate(row.name, 'input', $event)"
                  />
                </label>
                <label class="px-field">
                  <span>cache hit</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    :value="row.block.cache_hit"
                    @change="setRate(row.name, 'cache_hit', $event)"
                  />
                </label>
                <label class="px-field">
                  <span>output</span>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    :value="row.block.output"
                    @change="setRate(row.name, 'output', $event)"
                  />
                </label>
              </div>
              <button v-else type="button" class="px-addrate-btn" @click="addRate(row.name)">
                + add {{ pricingPeriod }} rate
              </button>
            </div>
          </article>
        </div>
        <div v-else class="px-empty">no models in the pricing table</div>
      </section>
    </div>

    <!-- 4. Sticky Action Bar -->
    <footer class="us-foot">
      <span v-if="pricingError" class="us-status-err">{{ pricingError }}</span>
      <button
        type="button"
        class="us-save"
        :class="{ dirty: pricingDirty }"
        :disabled="pricingSaving || !pricingDirty"
        @click="saveTable"
      >{{ pricingSaving ? 'Saving…' : 'Save' }}</button>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { usage as usageState, llm, fmtTokens, fmtMoney, setDisplayCurrency, setExchangeRate } from '../data/panels'
import { streamState } from '../data/stream'
import { formatRate, getConfig, savePricing, saveExchangeRate, refreshLlm, refreshPanes } from '../data/wire'
import { askConfirm } from '../data/confirm'
import HelpTip from './HelpTip.vue'

const usage = usageState

type HorizonId = 'session' | 'today' | '7d' | '30d'
const focusHorizon = ref<HorizonId>('today')
const hoverSegment = ref<'uncached' | 'cached' | 'output' | null>(null)
const showAllHistory = ref(false)
const HISTORY_PREVIEW = 4

const horizonCells = computed(() => [
  { id: 'session' as HorizonId, label: 'session', value: usage.sessionCost },
  { id: 'today' as HorizonId, label: 'today', value: usage.costToday },
  { id: '7d' as HorizonId, label: '7 days', value: usage.cost7d },
  { id: '30d' as HorizonId, label: '30 days', value: usage.cost30d }
])

const focusCost = computed(() => {
  if (focusHorizon.value === 'session') return usage.sessionCost
  if (focusHorizon.value === '7d') return usage.cost7d
  if (focusHorizon.value === '30d') return usage.cost30d
  return usage.costToday
})

const focusLabel = computed(() => {
  if (focusHorizon.value === 'session') return 'session'
  if (focusHorizon.value === '7d') return '7 days'
  if (focusHorizon.value === '30d') return '30 days'
  return 'today'
})

const total = computed(() => usage.tokensIn + usage.tokensOut || 1)
const inShare = computed(() => ((usage.tokensIn / total.value) * 100).toFixed(2))
const outShare = computed(() => ((usage.tokensOut / total.value) * 100).toFixed(2))

const cachedIn = computed(() => Math.min(usage.cacheHit || 0, usage.tokensIn || 0))
const uncachedIn = computed(() => Math.max(0, (usage.tokensIn || 0) - cachedIn.value))
const uncachedSharePct = computed(() => ((uncachedIn.value / total.value) * 100).toFixed(2))
const cachedSharePct = computed(() => ((cachedIn.value / total.value) * 100).toFixed(2))
const outputSharePct = computed(() => (((usage.tokensOut || 0) / total.value) * 100).toFixed(2))

const cacheRate = computed(() => {
  const hit = usage.cacheHit || 0
  const input = usage.tokensIn || 0
  if (!input) return '—'
  return Math.min(100, (hit / input) * 100).toFixed(1)
})

const visibleHistory = computed(() =>
  showAllHistory.value ? usage.history : usage.history.slice(0, HISTORY_PREVIEW)
)
const hiddenHistoryCount = computed(() =>
  Math.max(0, usage.history.length - HISTORY_PREVIEW)
)

const pricingOf = computed(() => {
  const table = llm.pricing as
    | Record<string, { input?: number; cache_hit?: number; output?: number; tier_threshold?: number; priced?: boolean }>
    | undefined
  const name = streamState.model || llm.model || ''
  const entry = name && table ? table[name] : undefined
  const known = Boolean(
    entry && (entry.priced ?? (entry.input != null || entry.cache_hit != null || entry.output != null))
  )
  return { known, threshold: Number(entry?.tier_threshold ?? 0) }
})
const priced = computed(() => pricingOf.value.known)
const tier = computed(() => {
  const threshold = pricingOf.value.threshold
  if (!threshold) return 'flat rate'
  const prompt = usage.contextTokens || 0
  return prompt >= threshold ? 'high tier' : 'standard tier'
})

const liveRate = computed(() => formatRate())

/* ---- pricing table ---- */

type RateBlock = {
  input_per_million?: number
  cache_hit_per_million?: number
  output_per_million?: number
}
type PricingEntry = {
  pricing?: RateBlock
  pricing_peak?: RateBlock
  pricing_offpeak?: RateBlock
  pricing_tier_high?: RateBlock
  context_limit?: number
  currency?: string
  provider?: string
  vendor?: string
}

function normCur(val: unknown, fallback = 'CNY'): 'CNY' | 'USD' {
  const s = String(val ?? '').trim().toUpperCase()
  if (s === 'USD' || s === 'CNY') return s
  return fallback.toUpperCase() === 'USD' ? 'USD' : 'CNY'
}

function fmtRateCompact(val: unknown): string {
  const n = Number(val ?? 0)
  if (!Number.isFinite(n)) return '0'
  return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/0$/, '')
}

const pricingData = ref<{ models: Record<string, PricingEntry>; default_currency: 'CNY' | 'USD' }>({
  models: {},
  default_currency: 'CNY'
})
const defaultPricingCurrency = computed(() => normCur(pricingData.value.default_currency))
const pricingPeriod = ref<'base' | 'peak' | 'off'>('base')
const expandedModel = ref<string | null>(null)
const pricingSaving = ref(false)
const pricingError = ref('')
const newModels = new Set<string>()
const pricingBaseline = ref(JSON.stringify({ models: {}, default_currency: 'CNY' }))
const pricingDirty = computed(() => JSON.stringify(pricingData.value) !== pricingBaseline.value)
const TINTS = ['var(--accent)', 'var(--teal)', 'var(--gold)']
const nameInputRefs = new Map<string, HTMLInputElement>()

function setNameInputRef(name: string, el: unknown): void {
  if (el instanceof HTMLInputElement) nameInputRefs.set(name, el)
  else nameInputRefs.delete(name)
}

const pricingRows = computed(() =>
  Object.keys(pricingData.value.models || {}).map((name, i) => {
    const entry = pricingData.value.models[name] || {}
    const block =
      pricingPeriod.value === 'base'
        ? entry.pricing
        : pricingPeriod.value === 'peak'
          ? entry.pricing_peak
          : entry.pricing_offpeak
    const summary = block
      ? `${fmtRateCompact(block.input_per_million)} / ${fmtRateCompact(block.cache_hit_per_million)} / ${fmtRateCompact(block.output_per_million)}`
      : 'ctx only'
    return {
      name,
      currency: normCur(entry.currency, defaultPricingCurrency.value),
      tint: TINTS[i % TINTS.length],
      contextLimit: entry.context_limit ?? '',
      summary,
      block: block
        ? {
            input: Number(block.input_per_million ?? 0).toFixed(2),
            cache_hit: Number(block.cache_hit_per_million ?? 0).toFixed(2),
            output: Number(block.output_per_million ?? 0).toFixed(2)
          }
        : null
    }
  })
)

let pricingRetries = 0

async function loadPricing(): Promise<void> {
  const raw = (await getConfig('pricing')) as
    | {
        pricing?: { models?: Record<string, PricingEntry>; default_currency?: string; cny_per_usd?: number }
        models?: Record<string, PricingEntry>
        default_currency?: string
        cny_per_usd?: number
      }
    | null
  const payload = raw?.pricing ?? raw
  if (typeof payload?.cny_per_usd === 'number' && payload.cny_per_usd > 0) {
    setExchangeRate(payload.cny_per_usd)
  }
  if (!payload?.models || !Object.keys(payload.models).length) {
    if (pricingRetries < 20) {
      pricingRetries += 1
      window.setTimeout(() => { void loadPricing() }, 500)
    }
    return
  }
  pricingRetries = 0
  if (pricingDirty.value) {
    const useStored = await askConfirm({
      title: 'Pricing table loaded',
      body: 'The stored table finished loading. Your unsaved edits will be replaced if you take it.',
      confirmLabel: 'Use stored table',
      cancelLabel: 'Keep my edits',
      danger: true
    })
    if (!useStored) return
  }
  pricingData.value = {
    models: payload.models,
    default_currency: normCur(payload.default_currency)
  }
  pricingBaseline.value = JSON.stringify(pricingData.value)
  newModels.clear()
}

const EMPTY_BLOCK = (): RateBlock => ({
  input_per_million: 0,
  cache_hit_per_million: 0,
  output_per_million: 0
})

function blockOf(entry: PricingEntry): RateBlock {
  if (pricingPeriod.value === 'base') return (entry.pricing ||= EMPTY_BLOCK())
  if (pricingPeriod.value === 'peak') return (entry.pricing_peak ||= EMPTY_BLOCK())
  return (entry.pricing_offpeak ||= EMPTY_BLOCK())
}

function toggleExpand(name: string, ev: MouseEvent): void {
  const target = ev.target as HTMLElement | null
  if (target?.closest('input')) return
  expandedModel.value = expandedModel.value === name ? null : name
}

function setRate(name: string, key: 'input' | 'cache_hit' | 'output', ev: Event): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  const value = parseFloat((ev.target as HTMLInputElement).value)
  blockOf(entry)[(key + '_per_million') as keyof RateBlock] = Number.isFinite(value) ? Math.max(0, value) : 0
  pricingError.value = ''
}

function addRate(name: string): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  blockOf(entry)
  pricingError.value = ''
}

function setContextLimit(name: string, ev: Event): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  const input = ev.target as HTMLInputElement
  const raw = input.value.trim()
  if (!raw) {
    delete entry.context_limit
    pricingError.value = ''
    return
  }
  const value = Math.round(Number(raw))
  if (!Number.isFinite(value) || value <= 0) {
    delete entry.context_limit
    input.value = ''
    pricingError.value = 'window must be a positive number of tokens'
    return
  }
  entry.context_limit = value
  pricingError.value = ''
}

function onNameEnter(ev: KeyboardEvent): void {
  ;(ev.target as HTMLInputElement).blur()
}

function renameModel(from: string, ev: Event): void {
  const input = ev.target as HTMLInputElement
  const next = input.value.trim()
  if (!next || next === from) {
    input.value = from
    return
  }
  const models = pricingData.value.models
  if (models[next]) {
    input.value = from
    pricingError.value = `"${next}" already exists`
    return
  }
  const rebuilt: Record<string, PricingEntry> = {}
  for (const key of Object.keys(models)) {
    rebuilt[key === from ? next : key] = models[key]
  }
  pricingData.value.models = rebuilt
  if (newModels.has(from)) {
    newModels.delete(from)
    newModels.add(next)
  }
  if (expandedModel.value === from) expandedModel.value = next
  pricingError.value = ''
}

function setDefaultPricingCurrency(cur: 'CNY' | 'USD'): void {
  pricingData.value.default_currency = cur
  pricingError.value = ''
}

function setModelCurrency(name: string, cur: 'CNY' | 'USD'): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  entry.currency = cur
  pricingError.value = ''
}

async function onRateChange(ev: Event): Promise<void> {
  const input = ev.target as HTMLInputElement
  const val = Number(input.value)
  if (!Number.isFinite(val) || val <= 0) {
    input.value = String(usage.cnyPerUsd)
    return
  }
  setExchangeRate(val)
  input.value = String(usage.cnyPerUsd)
  const ok = await saveExchangeRate(usage.cnyPerUsd)
  if (ok) void refreshPanes()
}

function addModel(): void {
  let n = 1
  while (pricingData.value.models['new-model-' + n]) n++
  const name = 'new-model-' + n
  pricingData.value.models[name] = { currency: defaultPricingCurrency.value }
  newModels.add(name)
  expandedModel.value = name
  pricingError.value = ''
  void nextTick(() => {
    const el = nameInputRefs.get(name)
    if (el) {
      el.focus()
      el.select()
    }
  })
}

async function dropModel(name: string): Promise<void> {
  if (!newModels.has(name)) {
    const ok = await askConfirm({
      title: 'Remove model from the table?',
      body: `"${name}" and its rates for every period are removed when you save.`,
      confirmLabel: 'Remove',
      cancelLabel: 'Keep',
      danger: true
    })
    if (!ok) return
  }
  delete pricingData.value.models[name]
  newModels.delete(name)
  if (expandedModel.value === name) expandedModel.value = null
  pricingError.value = ''
}

async function saveTable(): Promise<void> {
  if (pricingSaving.value) return
  pricingSaving.value = true
  pricingError.value = ''
  const res = await savePricing(
    pricingData.value.models as unknown as Record<string, unknown>,
    pricingData.value.default_currency,
    usage.cnyPerUsd
  )
  pricingSaving.value = false
  if (!res.ok) {
    pricingError.value = 'save failed · ' + res.error
    return
  }
  pricingBaseline.value = JSON.stringify(pricingData.value)
  newModels.clear()
  void refreshLlm()
  void refreshPanes()
}

onMounted(() => {
  void loadPricing()
})
</script>

<style scoped>
/* Full-bleed open-paper layout inside .dr-content (12px padding) */
.usage-pane.on {
  display: flex;
  flex-direction: column;
  margin: -12px;
  min-height: calc(100% + 24px);
}

/* ============================================================
   1. MASTHEAD — Editorial Spend + Context Orbit Ring
   ============================================================ */
.us-mast {
  padding: 15px 18px 13px;
  border-bottom: 1px solid var(--line);
}

.us-mast-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 11px;
}

.us-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: .04em;
  text-transform: uppercase;
  color: var(--muted);
  min-width: 0;
}

.us-pulse {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ok);
  flex: none;
}
.us-pulse.unpriced {
  background: var(--muted);
}

.us-fx {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.us-cur {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 1.5px;
  background: var(--surface-2);
}
.us-cur button {
  background: none;
  border: none;
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 500;
  padding: 2px 7px;
  border-radius: 999px;
  color: var(--muted);
  cursor: pointer;
  transition: color .16s var(--ease), background .16s var(--ease);
}
.us-cur button:hover {
  color: var(--ink);
}
.us-cur button.on {
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(23, 19, 15, .08);
}

.us-rate {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
  padding: 2px 5px;
  border-radius: 5px;
  transition: background .16s var(--ease), color .16s var(--ease);
}
.us-rate:hover,
.us-rate:focus-within {
  background: var(--surface-2);
  color: var(--ink);
}
.us-rate input {
  width: 34px;
  background: none;
  border: 0;
  border-bottom: 1px solid var(--line-strong);
  border-radius: 0;
  padding: 0;
  outline: none;
  text-align: center;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 500;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.us-rate input:focus {
  border-bottom-color: var(--accent);
}
.us-rate input::-webkit-outer-spin-button,
.us-rate input::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.us-rate input[type=number] {
  -moz-appearance: textfield;
}

.us-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.us-hero-main {
  min-width: 0;
  flex: 1;
}
.us-hero-amt {
  display: flex;
  align-items: baseline;
  gap: 7px;
  line-height: 1;
}
.us-hero-num {
  font-family: var(--font-serif);
  font-size: 29px;
  font-weight: 500;
  letter-spacing: -.02em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.us-hero-win {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: .02em;
}
.us-hero-sub {
  margin-top: 7px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* ============================================================
   2. HORIZON SPEND LEDGER — Open-Paper 4 Columns
   ============================================================ */
.us-horizons {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  border-bottom: 1px solid var(--line);
}
.us-hcell {
  position: relative;
  padding: 9px 10px 10px;
  background: none;
  border: 0;
  border-right: 1px solid var(--line);
  border-radius: 0;
  text-align: left;
  cursor: pointer;
  transition: background .16s var(--ease);
}
.us-hcell:last-child { border-right: none; }
.us-hcell:hover { background: var(--surface-2); }
.us-hcell .k {
  font-family: var(--font-mono);
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: .04em;
  color: var(--muted);
}
.us-hcell .v {
  margin-top: 3px;
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 500;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.us-hcell.is-focus::after {
  content: "";
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: -1px;
  height: 1.5px;
  background: var(--accent);
}
.us-hcell.is-focus .k {
  color: var(--accent);
}

/* ============================================================
   3. WORKSPACE BODY & TOKEN BALANCE FLOW
   ============================================================ */
.us-body {
  padding: 15px 18px 18px;
  display: flex;
  flex-direction: column;
  gap: 18px;
  flex: 1 0 auto;
}

.us-sec-h {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.us-sec-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--muted);
}
.us-sec-meta {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
}

.us-ribbon {
  height: 4px;
  border-radius: 99px;
  background: var(--surface-3);
  display: flex;
  overflow: hidden;
  gap: 2px;
  margin-bottom: 9px;
}
.us-seg {
  height: 100%;
  border-radius: 99px;
  transition: width .45s var(--ease), opacity .18s var(--ease);
}
.us-seg.uncached { background: var(--ink-2); }
.us-seg.cached { background: var(--ok); }
.us-seg.output { background: var(--accent); }
.us-ribbon[data-hover="uncached"] .us-seg:not(.uncached),
.us-ribbon[data-hover="cached"] .us-seg:not(.cached),
.us-ribbon[data-hover="output"] .us-seg:not(.output) {
  opacity: .22;
}

.us-metrics {
  display: grid;
  grid-template-columns: 1fr 1fr;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
.us-metric {
  padding: 8px 10px 8px 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  border-bottom: 1px solid var(--line);
  transition: background .15s var(--ease);
}
.us-metric:nth-child(even) {
  padding-left: 12px;
  padding-right: 0;
  border-left: 1px solid var(--line);
}
.us-metric:nth-last-child(-n+2) {
  border-bottom: none;
}
.us-metric .mk {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
}
.us-metric .mdot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  flex: none;
}
.us-metric .mv {
  display: flex;
  align-items: baseline;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.us-metric .mv small {
  font-size: 9.5px;
  font-weight: 400;
  color: var(--muted);
}

/* ============================================================
   4. CALL HISTORY
   ============================================================ */
.us-bill-list {
  border-top: 1px solid var(--line);
}
.us-bill-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6.5px 2px;
  border-bottom: 1px solid var(--line);
  font-family: var(--font-mono);
  transition: background .14s var(--ease);
}
.us-bill-row:hover { background: var(--surface-2); }
.us-bill-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  flex: none;
  background: var(--accent);
}
.us-bill-model {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.us-bill-tok {
  font-size: 10px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  flex: none;
}
.us-bill-cost {
  font-size: 11px;
  font-weight: 500;
  color: var(--ink);
  min-width: 54px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  flex: none;
}

.us-more-btn {
  margin-top: 4px;
  width: 100%;
  padding: 5px 0;
  background: none;
  border: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  text-align: center;
  border-radius: 4px;
  cursor: pointer;
  transition: color .15s var(--ease), background .15s var(--ease);
}
.us-more-btn:hover {
  color: var(--ink);
  background: var(--surface-2);
}

/* ============================================================
   5. RATES & WINDOWS — Progressive-Disclosure Price Book
   ============================================================ */
.px-top-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.px-per {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
}

.px-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  margin-bottom: 2px;
}

.px-periods {
  display: inline-flex;
  align-items: center;
  gap: 14px;
}
.px-ptab {
  position: relative;
  padding: 6px 1px 8px;
  background: none;
  border: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
  transition: color .16s var(--ease);
}
.px-ptab:hover { color: var(--ink); }
.px-ptab.on {
  color: var(--ink);
  font-weight: 500;
}
.px-ptab.on::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -1px;
  height: 1.5px;
  background: var(--accent);
}

.px-add-btn {
  background: none;
  border: 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  padding: 4px 8px;
  border-radius: 5px;
  cursor: pointer;
  transition: color .15s var(--ease), background .15s var(--ease);
}
.px-add-btn:hover {
  color: var(--ink);
  background: var(--surface-2);
}

.px-item {
  border-bottom: 1px solid var(--line);
}
.px-item-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8.5px 2px;
  cursor: pointer;
  transition: background .14s var(--ease);
}
.px-item-row:hover { background: var(--surface-2); }

.px-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
}

.px-row-name {
  flex: 1;
  min-width: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 500;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.px-row-name-inp {
  flex: 1;
  min-width: 0;
  background: none;
  border: 0;
  border-bottom: 1px solid color-mix(in srgb, var(--accent) 45%, transparent);
  border-radius: 0;
  outline: none;
  padding: 1px 0;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 500;
  color: var(--ink);
}
.px-row-name-inp:focus {
  border-bottom-color: var(--accent);
}

.px-summary {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  flex: none;
}
.px-summary.muted {
  font-style: italic;
  color: var(--faint);
}

.px-ctx-chip {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--ink-2);
  background: var(--surface-2);
  padding: 1.5px 5px;
  border-radius: 4px;
  font-variant-numeric: tabular-nums;
  flex: none;
}

.px-chev {
  font-size: 11px;
  color: var(--faint);
  transition: transform .18s var(--ease), color .15s var(--ease);
  flex: none;
  width: 12px;
  text-align: center;
}
.px-item.open .px-chev {
  transform: rotate(90deg);
  color: var(--ink);
}

/* Inline Editorial Drawer */
.px-drawer {
  padding: 4px 2px 12px 13px;
  margin-left: 3px;
  border-left: 1.5px solid color-mix(in srgb, var(--accent) 36%, transparent);
  display: flex;
  flex-direction: column;
  gap: 10px;
  animation: pxSlide .18s var(--ease);
}
@keyframes pxSlide {
  from { opacity: 0; transform: translateY(-3px); }
  to { opacity: 1; transform: translateY(0); }
}

.px-drawer-top {
  display: flex;
  align-items: center;
  gap: 10px;
}

.px-ctx-edit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  border-bottom: 1px solid var(--line);
  padding: 2px 0;
}
.px-ctx-edit:focus-within { border-bottom-color: var(--accent); }
.px-ctx-edit input {
  width: 56px;
  background: none;
  border: 0;
  outline: none;
  text-align: right;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.px-ctx-edit input::-webkit-outer-spin-button,
.px-ctx-edit input::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.px-ctx-edit input[type=number] {
  -moz-appearance: textfield;
}

.px-del-btn {
  margin-left: auto;
  background: none;
  border: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  padding: 3px 7px;
  border-radius: 4px;
  cursor: pointer;
  transition: color .14s var(--ease), background .14s var(--ease);
}
.px-del-btn:hover {
  color: var(--err);
  background: var(--err-soft);
}

.px-rate-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.px-field {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-bottom: 3px;
  border-bottom: 1px solid var(--line);
  transition: border-color .15s var(--ease);
}
.px-field:focus-within { border-bottom-color: var(--accent); }
.px-field span {
  font-family: var(--font-mono);
  font-size: 9px;
  color: var(--muted);
  white-space: nowrap;
}
.px-field input {
  width: 100%;
  min-width: 0;
  background: none;
  border: 0;
  outline: none;
  padding: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.px-field input::-webkit-outer-spin-button,
.px-field input::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.px-field input[type=number] {
  -moz-appearance: textfield;
}

.px-addrate-btn {
  align-self: flex-start;
  background: none;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  padding: 4px 9px;
  border: 1px dashed var(--line-strong);
  border-radius: 5px;
  cursor: pointer;
  transition: color .15s var(--ease), border-color .15s var(--ease), background .15s var(--ease);
}
.px-addrate-btn:hover {
  color: var(--ink);
  border-color: var(--ink-2);
  background: var(--surface-2);
}

.px-empty {
  padding: 10px 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  font-style: italic;
}

/* ============================================================
   6. STICKY ACTION BAR
   ============================================================ */
.us-foot {
  position: sticky;
  bottom: -12px;
  margin-top: auto;
  padding: 10px 18px 12px;
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  backdrop-filter: blur(8px);
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  z-index: 5;
}
.us-status-err {
  margin-right: auto;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--err);
}

.us-save {
  font-family: var(--font-sans);
  font-size: 11px;
  font-weight: 500;
  padding: 5.5px 15px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  color: var(--muted);
  background: var(--surface);
  cursor: pointer;
  transition: all .18s var(--ease);
}
.us-save:disabled {
  opacity: .45;
  cursor: default;
}
.us-save.dirty {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--accent-ink);
  box-shadow: 0 2px 10px -3px color-mix(in srgb, var(--accent) 45%, transparent);
}
.us-save.dirty:hover:not(:disabled) {
  filter: brightness(1.06);
}
</style>
