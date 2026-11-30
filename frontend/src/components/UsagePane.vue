<template>
  <!-- Pricing rows are rendered from the gateway table, not the prototype copy. -->
        <div class="dr-pane" data-pane="usage">
          <div class="usage-hero">
            <div class="usage-ring">
              <svg width="74" height="74" viewBox="0 0 74 74">
                <circle class="t" cx="37" cy="37" r="30" pathLength="100"></circle>
                <circle class="f" cx="37" cy="37" r="30" pathLength="100" :style="{ strokeDashoffset: ringOffset }"></circle>
              </svg>
              <div class="lbl"><b>{{ usage.contextLimit ? usage.contextPct + '%' : '—' }}</b><span>context</span></div>
            </div>
            <div class="usage-info">
              <div class="usage-top">
                <div class="usage-big">{{ fmtMoney(usage.costToday) }} <small>today</small></div>
                <div class="cur-switch">
                  <button :class="{ on: usage.displayCurrency === 'cny' }" @click="setDisplayCurrency('cny')">CNY</button>
                  <button :class="{ on: usage.displayCurrency === 'usd' }" @click="setDisplayCurrency('usd')">USD</button>
                </div>
              </div>
              <div class="usage-sub">{{ usage.tokensIn.toLocaleString() }} in / {{ usage.tokensOut.toLocaleString() }} out · {{ usage.calls }} calls</div>
              <div class="usage-tags">
                <div class="usage-tag">
                  <svg width="8" height="8" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="20 6 9 17 4 12"/></svg>
                  {{ priced ? 'priced · ' + tier : 'unpriced · ' + tier }}
                </div>
                <label class="usage-rate" data-ftip="Exchange rate used when converting between CNY and USD">
                  <span>1 USD =</span>
                  <input
                    type="number"
                    min="0.01"
                    step="0.01"
                    :value="usage.cnyPerUsd"
                    @change="onRateChange($event)"
                    @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
                  />
                  <span>CNY</span>
                </label>
              </div>
            </div>
          </div>

          <div class="stat-grid">
            <div class="stat-box"><div class="k">input tokens</div><div class="v">{{ fmtTokens(usage.tokensIn) }} <small>· {{ inShare }}%</small></div></div>
            <div class="stat-box"><div class="k">cache hit · session</div><div class="v">{{ fmtTokens(usage.cacheHit) }} <small>· {{ cacheRate }}% of input</small></div></div>
            <div class="stat-box"><div class="k">output tokens</div><div class="v">{{ fmtTokens(usage.tokensOut) }} <small>· {{ outShare }}%</small></div></div>
            <div class="stat-box"><div class="k">live rate</div><div class="v">{{ liveRate }} <small>tok/s</small></div></div>
          </div>

          <!-- Money is one quantity measured over four windows, so the four sit
               in a row and can be compared without moving the eye. -->
          <div class="cost-strip">
            <div class="cost-cell"><div class="k">session</div><div class="v">{{ fmtMoney(usage.sessionCost) }}</div></div>
            <div class="cost-cell is-today"><div class="k">today</div><div class="v">{{ fmtMoney(usage.costToday) }}</div></div>
            <div class="cost-cell"><div class="k">7 days</div><div class="v">{{ fmtMoney(usage.cost7d) }}</div></div>
            <div class="cost-cell"><div class="k">30 days</div><div class="v">{{ fmtMoney(usage.cost30d) }}</div></div>
          </div>

          <div class="section-h">call history</div>
          <div class="bill-row" v-for="(row, i) in usage.history" :key="i">
            <span class="bill-dot" :style="row.tint ? 'background:' + row.tint : ''"></span>
            <span class="bill-model">{{ row.model }}</span>
            <span class="bill-tok">{{ fmtTokens(row.tokensIn) }} / {{ fmtTokens(row.tokensOut) }}</span>
            <span class="bill-cost">{{ fmtMoney(row.cost, row.currency) }}</span>
          </div>

          <div class="section-h">models · rates &amp; windows
            <HelpTip title="Rates & Context Windows">
              <p>Configure per-model token rates (per 1M tokens), currency units (<code>CNY</code> / <code>USD</code>), and context window sizes (<code>ctx</code>).</p>
              <ul>
                <li><strong>Model ID:</strong> Click <code>+ model</code> and enter the exact model ID used in chat, then click <strong>Save</strong>.</li>
                <li><strong>Currency unit (<code>CNY</code> / <code>USD</code>):</strong> Use the header toggle to set the default unit for new models, or click the <code>CNY</code> / <code>USD</code> pill on any model card to switch that model independently (e.g. CNY for DeepSeek, USD for Claude/GPT). The top <code>CNY | USD</code> switch only converts display totals using the editable <code>1 USD = … CNY</code> rate.</li>
                <li><strong>Context window (<code>ctx</code>):</strong> Enter total token limit (e.g. <code>200000</code>) so the context ring and usage % stay accurate.</li>
                <li><strong>Rates (optional):</strong> Fill <code>cache miss</code>, <code>cache hit</code>, and <code>output</code> per period only for pay-as-you-go APIs.</li>
                <li><strong>Subscriptions (e.g. OpenCode Go):</strong> Leave all rates blank and fill <strong>only <code>ctx</code></strong> — cost stays unpriced while context tracking still works.</li>
              </ul>
            </HelpTip>
            <div class="px-cur-wrap" id="pxCur">
              <div class="px-seg px-cur-seg">
                <button type="button" :class="{ on: defaultPricingCurrency === 'CNY' }" @click="setDefaultPricingCurrency('CNY')">CNY</button>
                <button type="button" :class="{ on: defaultPricingCurrency === 'USD' }" @click="setDefaultPricingCurrency('USD')">USD</button>
              </div>
              <span class="px-per-m">· per 1M</span>
            </div>
          </div>

          <div class="px-bar">
            <div class="px-seg" id="pxSeg">
              <button :class="{ on: pricingPeriod === 'base' }" @click="pricingPeriod = 'base'">base</button>
              <button :class="{ on: pricingPeriod === 'peak' }" @click="pricingPeriod = 'peak'">peak</button>
              <button :class="{ on: pricingPeriod === 'off' }" @click="pricingPeriod = 'off'">off</button>
            </div>
            <button class="px-add" id="pxAdd" @click="addModel">+ model</button>
          </div>

          <div class="px-list" id="pxList">
            <article
              v-for="row in pricingRows"
              :key="row.name"
              class="px-card"
              :data-name="row.name"
            >
              <header class="px-head">
                <span class="px-dot" :style="{ background: row.tint }"></span>
                <input
                  class="px-model px-name"
                  :value="row.name"
                  spellcheck="false"
                  @change="renameModel(row.name, $event)"
                  @keydown.enter.prevent="onNameEnter($event)"
                />
                <span class="px-prov" v-if="row.vendor">{{ row.vendor }}</span>
                <button
                  type="button"
                  class="px-cur-pill"
                  :class="row.currency.toLowerCase()"
                  :data-ftip="'Pricing unit: ' + row.currency + ' (click to switch CNY / USD)'"
                  @click="toggleModelCurrency(row.name)"
                >{{ row.currency }}</button>
                <label class="px-ctx">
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
                <button class="px-del" data-tip="Delete" @click="dropModel(row.name)">&#215;</button>
              </header>
              <div v-if="row.block" class="px-cells">
                <label class="px-cell"><span>cache miss</span><input :value="row.block.input" @change="setRate(row.name, 'input', $event)" /></label>
                <label class="px-cell"><span>cache hit</span><input :value="row.block.cache_hit" @change="setRate(row.name, 'cache_hit', $event)" /></label>
                <label class="px-cell"><span>output</span><input :value="row.block.output" @change="setRate(row.name, 'output', $event)" /></label>
              </div>
              <div v-else class="px-cells">
                <button class="px-addrate" @click="addRate(row.name)">+ {{ pricingPeriod }} rate</button>
              </div>
            </article>
            <div v-if="!pricingRows.length" class="px-norate px-empty">no models in the pricing table</div>
          </div>

          <div class="px-foot">
            <span class="px-hint">{{ pricingNote }}</span>
            <button class="px-save" id="pxSave" :disabled="pricingSaving || !pricingDirty" @click="saveTable">{{ pricingSaving ? 'Saving…' : 'Save' }}</button>
          </div>
        </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { usage as usageState, llm, fmtTokens, fmtMoney, setDisplayCurrency, setExchangeRate } from '../data/panels'
import { streamState } from '../data/stream'
import { formatRate, getConfig, savePricing, saveExchangeRate, refreshLlm, refreshPanes } from '../data/wire'
import { askConfirm } from '../data/confirm'
import HelpTip from './HelpTip.vue'

const usage = usageState

/* The arc is a stroke over pathLength=100, so the dash offset is the fill in
   percent. It has to be driven by the same number the label prints: the offset
   was a fixed 33 in CSS, so a session at 4% still drew a two-thirds ring. An
   unreported window leaves it empty instead. */
const ringOffset = computed(() => (usage.contextLimit ? 100 - usage.contextPct : 100))
const total = computed(() => usage.tokensIn + usage.tokensOut || 1)

/* Two decimals, each rounded on its own. Whole percent turned a 79.1M/350.6k
   split into "100% / 0%", which reads as if nothing was ever written back.
   Rounding independently keeps each figure honest about its own share; deriving
   one from 100 minus the other just hands it the other's rounding error. */
const inShare = computed(() => ((usage.tokensIn / total.value) * 100).toFixed(2))
const outShare = computed(() => ((usage.tokensOut / total.value) * 100).toFixed(2))

/* Session-wide cache hit rate. `tokensIn` is the full input the gateway bills
   (cached + uncached, see `SUM(input_tokens + cache_hit_tokens)`), so the hit
   share divides straight into it. Clamped because a stale pair of payloads can
   briefly report a hit count from a newer session than the denominator. */
const cacheRate = computed(() => {
  const hit = usage.cacheHit || 0
  const input = usage.tokensIn || 0
  if (!input) return '—'
  return Math.min(100, (hit / input) * 100).toFixed(1)
})

/* Pricing comes from the table the gateway loaded out of model_pricing.json. A
   model with no entry has no rate at all, which is the honest state for a
   subscription provider whose cost only exists in its own dashboard. A model
   with a second tier reports the tier this request actually bills at, judged by
   the prompt size against the threshold the gateway sent. */
const pricingOf = computed(() => {
  const table = llm.pricing as
    | Record<string, { input?: number; cache_hit?: number; output?: number; tier_threshold?: number; priced?: boolean }>
    | undefined
  const name = streamState.model || llm.model || ''
  const entry = name && table ? table[name] : undefined
  /* A row exists for every entry in the price table, including one that only
     holds a context window, so presence is not proof of a rate. Older backends
     send no flag, hence the null check on the three rates. */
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

/* Same source as the island: one measurement, two readouts. */
const liveRate = computed(() => formatRate())

/* ---- pricing table ----

   `model_pricing.json` holds one entry per model with a block per billing
   period, and `pricing.save` validates those blocks verbatim. The pane
   therefore edits the raw table from `config.get` instead of a flattened list,
   which is what keeps `pricing_peak` / `pricing_tier_high` from being dropped
   on save. */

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
  /* Window size in tokens, typed by hand. Kept beside the rates because this
     table is the one place that lists models, but it is not a price: a row with
     only this field bills nothing and stays unpriced. */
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

const pricingData = ref<{ models: Record<string, PricingEntry>; default_currency: 'CNY' | 'USD' }>({
  models: {},
  default_currency: 'CNY'
})
const defaultPricingCurrency = computed(() => normCur(pricingData.value.default_currency))
const pricingPeriod = ref<'base' | 'peak' | 'off'>('base')
const pricingSaving = ref(false)
const pricingHint = ref('')
/* Models added during this session: removing one of those undoes a click, so it
   needs no confirmation, while removing a stored model does. */
const newModels = new Set<string>()
/* What the gateway last handed over. Comparing against it is what makes "unsaved
   edits" truthful instead of a guess. */
const pricingBaseline = ref(JSON.stringify({ models: {}, default_currency: 'CNY' }))
const pricingDirty = computed(() => JSON.stringify(pricingData.value) !== pricingBaseline.value)
const pricingNote = computed(() => {
  if (pricingSaving.value) return 'saving…'
  if (pricingHint.value) return pricingHint.value
  return pricingDirty.value ? 'unsaved edits · save to apply' : 'edits apply to the active period'
})
const TINTS = ['var(--accent)', 'var(--teal)', 'var(--gold)']

const pricingRows = computed(() =>
  Object.keys(pricingData.value.models || {}).map((name, i) => {
    const entry = pricingData.value.models[name] || {}
    const block =
      pricingPeriod.value === 'base'
        ? entry.pricing
        : pricingPeriod.value === 'peak'
          ? entry.pricing_peak
          : entry.pricing_offpeak
    return {
      name,
      vendor: String(entry.provider || entry.vendor || ''),
      currency: normCur(entry.currency, defaultPricingCurrency.value),
      tint: TINTS[i % TINTS.length],
      contextLimit: entry.context_limit ?? '',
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

/** The pane mounts before the socket handshake finishes, so an empty answer is
    retried for a few seconds instead of leaving the table blank for the rest of
    the session. */
async function loadPricing(): Promise<void> {
  const raw = (await getConfig('pricing')) as
    | {
        pricing?: { models?: Record<string, PricingEntry>; default_currency?: string; cny_per_usd?: number }
        models?: Record<string, PricingEntry>
        default_currency?: string
        cny_per_usd?: number
      }
    | null
  // `config.get` answers `{ pricing: {...}, period, cn_holidays }`, so the table
  // can arrive either at the root or under `pricing`.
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
  /* The table can arrive after the user started editing it: the first read is
     retried while the socket comes up, and "+ model" works on the empty shape.
     Replacing the editor would throw that work away, so the user picks a side. */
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

/* A block must carry all three rates or `pricing.save` rejects the whole table,
   so a period created on first touch starts at zero instead of empty. Editing
   one cell of a new peak block used to be unsaveable. */
const EMPTY_BLOCK = (): RateBlock => ({
  input_per_million: 0,
  cache_hit_per_million: 0,
  output_per_million: 0
})

/** The block the active period edits, created on first touch so a model that
    only has a base rate can gain a peak one. */
function blockOf(entry: PricingEntry): RateBlock {
  if (pricingPeriod.value === 'base') return (entry.pricing ||= EMPTY_BLOCK())
  if (pricingPeriod.value === 'peak') return (entry.pricing_peak ||= EMPTY_BLOCK())
  return (entry.pricing_offpeak ||= EMPTY_BLOCK())
}

function setRate(name: string, key: 'input' | 'cache_hit' | 'output', ev: Event): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  const value = parseFloat((ev.target as HTMLInputElement).value)
  blockOf(entry)[(key + '_per_million') as keyof RateBlock] = Number.isFinite(value) ? value : 0
}

/** Creates the rate block for the period on screen. Kept behind a click so a row
    that only holds a window never gains a zero rate by accident. */
function addRate(name: string): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  blockOf(entry)
  pricingHint.value = `set the ${pricingPeriod.value} rates, then save`
}

/** Window size belongs to the model, not to a billing period. Clearing the field
    drops the override so the backend falls back to its name heuristics instead
    of treating an empty box as a zero-token window. */
function setContextLimit(name: string, ev: Event): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  const input = ev.target as HTMLInputElement
  const raw = input.value.trim()
  if (!raw) {
    delete entry.context_limit
    return
  }
  const value = Math.round(Number(raw))
  if (!Number.isFinite(value) || value <= 0) {
    delete entry.context_limit
    input.value = ''
    pricingHint.value = 'window must be a positive number of tokens'
    return
  }
  entry.context_limit = value
}

/** Enter commits the name the same way leaving the field does. */
function onNameEnter(ev: KeyboardEvent): void {
  ;(ev.target as HTMLInputElement).blur()
}

/** Renames a model in the table being edited. The table is a map keyed by model
    name, so a duplicate would silently merge two rate sets: a name that already
    exists is refused and the field snaps back. */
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
    pricingHint.value = `"${next}" already exists`
    return
  }
  models[next] = models[from]
  delete models[from]
  if (newModels.has(from)) {
    newModels.delete(from)
    newModels.add(next)
  }
  pricingHint.value = `renamed to ${next} · save to apply`
}

function setDefaultPricingCurrency(cur: 'CNY' | 'USD'): void {
  pricingData.value.default_currency = cur
  pricingHint.value = `default unit set to ${cur} · save to apply`
}

function toggleModelCurrency(name: string): void {
  const entry = pricingData.value.models[name]
  if (!entry) return
  const current = normCur(entry.currency, defaultPricingCurrency.value)
  entry.currency = current === 'CNY' ? 'USD' : 'CNY'
  pricingHint.value = `${name} unit set to ${entry.currency} · save to apply`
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
  /* No price block by default. A row may exist only to hold a window, and a
     zero rate would read as "priced at zero" instead of "unpriced"; the block
     appears the moment a rate is typed. */
  pricingData.value.models[name] = { currency: defaultPricingCurrency.value }
  newModels.add(name)
  pricingHint.value = `added ${name} (${defaultPricingCurrency.value}) · set its rates or window, then save`
}

/** Removing a stored model edits the table that gets written on Save, so it asks
    first. A model added in this session is one click to take back, no prompt. */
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
  pricingHint.value = ''
}

async function saveTable(): Promise<void> {
  if (pricingSaving.value) return
  pricingSaving.value = true
  pricingHint.value = 'saving…'
  const res = await savePricing(
    pricingData.value.models as unknown as Record<string, unknown>,
    pricingData.value.default_currency,
    usage.cnyPerUsd
  )
  pricingSaving.value = false
  if (!res.ok) {
    /* Keep the reason on screen. A rejected table used to read as saved, and a
       note that cleared itself after three seconds would hide it again. */
    pricingHint.value = 'save failed · ' + res.error
    return
  }
  pricingBaseline.value = JSON.stringify(pricingData.value)
  newModels.clear()
  pricingHint.value = 'saved · applies to the next call'
  /* The unpriced/flat-rate tag reads `llm.pricing`, which only refreshes with the
     model options, so a save has to pull it again or the label keeps describing
     the previous table. The table itself is not re-read: the editor already holds
     exactly what the gateway accepted. */
  void refreshLlm()
  void refreshPanes()
  window.setTimeout(() => {
    if (pricingHint.value === 'saved · applies to the next call') pricingHint.value = ''
  }, 3200)
}

onMounted(() => {
  void loadPricing()
})
</script>

<style scoped>
.section-h {
  font-size: 12px;
}
.section-h .sh-note,
.px-per-m {
  font-size: 11px;
}

.usage-ring .lbl b {
  font-size: 16px;
}
.usage-ring .lbl span {
  font-size: 9.5px;
}

.usage-big {
  font-size: 26px;
}
.usage-big small {
  font-size: 12px;
}
.usage-sub {
  font-size: 11.5px;
}

.cur-switch button {
  height: 21px;
  padding: 0 8px;
  font-size: 10.5px;
}

.usage-tag {
  font-size: 11px;
  padding: 2px 7px;
}
.usage-rate {
  font-size: 11px;
  padding: 2px 7px;
}
.usage-rate input {
  width: 40px;
  font-size: 11px;
}

.stat-box {
  padding: 9px 10px;
}
.stat-box .k {
  font-size: 11.5px;
}
.stat-box .v {
  font-size: 14.5px;
}
.stat-box .v small {
  font-size: 11px;
}

.cost-cell {
  padding: 8px 8px;
}
.cost-cell .k {
  font-size: 11px;
}
.cost-cell .v {
  font-size: 13px;
}

.bill-row {
  padding: 7px 2px;
  font-size: 12px;
}
.bill-model {
  font-size: 12px;
}
.bill-tok {
  font-size: 11px;
}
.bill-cost {
  font-size: 12px;
  width: auto;
  min-width: 58px;
}

.px-seg button {
  height: 22px;
  padding: 0 9px;
  font-size: 11px;
}
.px-cur-seg button {
  height: 21px;
  padding: 0 7px;
  font-size: 10.5px;
}
.px-add {
  height: 24px;
  padding: 0 10px;
  font-size: 11px;
}
.px-card {
  padding: 9px 10px;
}
.px-model {
  font-size: 12px;
}
.px-prov {
  font-size: 10.5px;
  padding: 1px 4px;
}
.px-cur-pill {
  height: 20px;
  padding: 0 6px;
  font-size: 10.5px;
}
.px-ctx {
  padding: 1px 5px;
}
.px-ctx span {
  font-size: 10px;
}
.px-ctx input {
  width: 54px;
  font-size: 11.5px;
}
.px-del {
  width: 20px;
  height: 20px;
  font-size: 14px;
}
.px-cell {
  padding: 5px 7px;
}
.px-cell span {
  font-size: 10px;
}
.px-cell input {
  font-size: 12px;
}
.px-addrate {
  font-size: 11px;
  padding: 6px 0;
}
.px-hint,
.px-norate {
  font-size: 11px;
}
.px-save {
  height: 27px;
  padding: 0 14px;
  font-size: 11.5px;
}
</style>
