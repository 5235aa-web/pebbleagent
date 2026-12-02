<template>
  <div class="dr-pane context-pane" data-pane="context">
    <!-- 1. Masthead — Context Window Occupancy & Allocation Ledger -->
    <header class="cx-mast">
      <div class="cx-eyebrow-row">
        <div class="cx-eyebrow">
          <span class="cx-dot" :class="dotTone"></span>
          <span>context window</span>
        </div>
        <span class="cx-cap">{{ hasWindow ? `${fmtTokens(usedDisplay)} / ${fmtTokens(windowSize)}` : 'unreported' }}</span>
      </div>

      <div class="cx-hero-row">
        <div class="cx-hero-main">
          <span class="cx-hero-num">{{ hasWindow ? occupiedPct + '%' : '—' }}</span>
          <span class="cx-hero-unit">{{ hasWindow ? 'occupied' : 'waiting' }}</span>
        </div>
      </div>

      <div class="cx-ribbon" :data-hover="hoverSegment || undefined">
        <div
          v-for="(g, i) in segments"
          :key="i"
          class="cx-seg"
          :class="g.cls"
          :style="{ width: g.pct + '%' }"
        ></div>
      </div>

      <div class="cx-alloc">
        <div
          v-for="(g, i) in segments"
          :key="i"
          class="cx-arow"
          @mouseenter="hoverSegment = g.cls"
          @mouseleave="hoverSegment = null"
        >
          <span class="cx-swatch" :style="{ background: g.color }"></span>
          <span class="cx-ak">{{ g.label }}</span>
          <span class="cx-av">{{ g.raw }}</span>
          <span class="cx-apct">{{ g.pctLabel }}</span>
        </div>
      </div>
    </header>

    <!-- 2. Workspace Body -->
    <div class="cx-body">
      <!-- Token Balance Flow -->
      <section>
        <div class="cx-sec-h">
          <span class="cx-sec-title">token balance</span>
          <span class="cx-sec-meta">{{ fmtTokens(usage.tokensIn + usage.tokensOut) }} total</span>
        </div>
        <div class="cx-bal-ribbon" :data-hover="hoverBalanceSegment || undefined">
          <div class="cx-bal-seg uncached" :style="{ width: uncachedSharePct + '%' }"></div>
          <div class="cx-bal-seg cached" :style="{ width: cachedSharePct + '%' }"></div>
          <div class="cx-bal-seg output" :style="{ width: outputSharePct + '%' }"></div>
        </div>
        <div class="cx-bal-metrics">
          <div
            class="cx-bal-metric"
            @mouseenter="hoverBalanceSegment = 'uncached'"
            @mouseleave="hoverBalanceSegment = null"
          >
            <div class="mk"><span class="mdot" style="background: var(--ink-2)"></span>input tokens</div>
            <div class="mv">{{ fmtTokens(usage.tokensIn) }} <small>{{ inShare }}%</small></div>
          </div>
          <div
            class="cx-bal-metric"
            @mouseenter="hoverBalanceSegment = 'cached'"
            @mouseleave="hoverBalanceSegment = null"
          >
            <div class="mk"><span class="mdot" style="background: var(--ok)"></span>cache hit</div>
            <div class="mv">{{ fmtTokens(usage.cacheHit) }} <small>{{ cacheRate }}% of in</small></div>
          </div>
          <div
            class="cx-bal-metric"
            @mouseenter="hoverBalanceSegment = 'output'"
            @mouseleave="hoverBalanceSegment = null"
          >
            <div class="mk"><span class="mdot" style="background: var(--accent)"></span>output tokens</div>
            <div class="mv">{{ fmtTokens(usage.tokensOut) }} <small>{{ outShare }}%</small></div>
          </div>
          <div class="cx-bal-metric">
            <div class="mk"><span class="mdot" style="background: var(--muted)"></span>live rate</div>
            <div class="mv">{{ liveRate }} <small>tok/s</small></div>
          </div>
        </div>
      </section>

      <!-- Skills Loaded -->
      <section>
        <div class="cx-sec-h">
          <span class="cx-sec-title">skills loaded</span>
          <span class="cx-sec-meta">{{ skillsMeta }}</span>
        </div>
        <div v-if="skills.length" class="cx-skills">
          <span
            v-for="k in skills"
            :key="k"
            class="cx-skill"
            :class="{ turn: isTurnLoaded(k) }"
            :data-ftip="isTurnLoaded(k) ? 'Loaded this turn via load_skill' : 'Preloaded in agent prompt'"
          >
            <i></i><span>{{ k }}</span>
          </span>
        </div>
        <div v-else class="cx-empty">no skills loaded</div>
        <div v-if="!hasUserSkills" class="cx-subnote">no user skills · ~/.pebble/skills</div>
      </section>

      <!-- Tool · Tokens This Turn (max 6 visible, expandable) -->
      <section>
        <div class="cx-sec-h">
          <span class="cx-sec-title">tool · tokens this turn</span>
          <span class="cx-sec-meta">{{ turnToolTokens ? fmtTokens(turnToolTokens) : '—' }}</span>
        </div>
        <template v-if="visibleTools.length">
          <div class="cx-tool-list">
            <div v-for="(t, i) in visibleTools" :key="i" class="cx-trow">
              <div v-if="t.barPct > 0" class="cx-tbar" :style="{ width: t.barPct + '%' }"></div>
              <span class="cx-tmark">→</span>
              <span class="cx-tname">{{ t.text }}</span>
              <span v-if="t.calls > 1" class="cx-tcnt">×{{ t.calls }}</span>
              <span v-if="t.time" class="cx-ttok">{{ t.time }}</span>
            </div>
          </div>
          <button
            v-if="hiddenToolCount > 0"
            type="button"
            class="cx-more-btn"
            @click="toolsExpanded = !toolsExpanded"
          >
            {{ toolsExpanded ? 'collapse ▴' : `+${hiddenToolCount} more ▾` }}
          </button>
        </template>
        <div v-else class="cx-empty">no tool outputs this turn</div>
      </section>

      <!-- Session Totals (Tool Calls & Memory) -->
      <section class="cx-pair">
        <div class="cx-pcell">
          <span class="cx-pk">tool calls</span>
          <div class="cx-pv">{{ totalToolCalls.toLocaleString() }}</div>
          <span class="cx-psub">{{ toolCallsSub }}</span>
        </div>
        <div class="cx-pcell">
          <span class="cx-pk">memory</span>
          <div class="cx-pv">{{ context.ledgerTotal }}<small>entries</small></div>
          <span class="cx-psub">{{ ledgerSub }}</span>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { context, ledger, usage, fmtTokens } from '../data/panels'
import { catalog, sessionState } from '../data/store'
import { streamState } from '../data/stream'
import { formatRate, turnSkills } from '../data/wire'

const MAX_TOOL_ROWS = 6
const hoverSegment = ref<string | null>(null)
const toolsExpanded = ref(false)

const usedTokens = computed(() => (usage.contextTokens || 0) + (usage.contextOut || 0))
const windowSize = computed(() => {
  if (usage.contextLimit) return usage.contextLimit
  if (usage.contextPct > 0 && usedTokens.value > 0) {
    return Math.round(usedTokens.value / (usage.contextPct / 100))
  }
  return 1_000_000
})

const hasWindow = computed(() => Boolean(usage.contextLimit || usedTokens.value > 0))
const usedDisplay = computed(() => Math.min(usedTokens.value, windowSize.value))

const split = computed(() => {
  const limit = windowSize.value
  if (!limit) return null
  const used = Math.min(usedTokens.value, limit)
  const prompt = Math.min(usage.contextTokens || used, used)

  let base = usage.contextBase
  let skills = usage.contextSkills
  let tool = usage.contextTools
  const conv = usage.contextConv
  if (!base && !skills && !tool && !conv) {
    return { base: 0, skills: 0, conv: used, tool: 0, free: Math.max(0, limit - used), limit }
  }
  const localTotal = base + skills + tool + conv
  if (conv > 0 && localTotal > 0 && prompt > 0) {
    const scale = prompt / localTotal
    if (scale >= 0.2 && scale <= 3) {
      base = Math.round(base * scale)
      skills = Math.round(skills * scale)
      tool = Math.round(tool * scale)
      const convInput = Math.round(conv * scale)
      const convTotal = Math.max(0, Math.min(convInput + Math.max(0, used - prompt), used - base - skills - tool))
      return { base, skills, conv: convTotal, tool, free: Math.max(0, limit - used), limit }
    }
  }
  const known = base + skills + tool
  if (known > prompt && known > 0) {
    const scale = prompt / known
    base = Math.round(base * scale)
    skills = Math.round(skills * scale)
    tool = Math.round(tool * scale)
  }
  const convFallback = Math.max(0, used - base - skills - tool)
  return { base, skills, conv: convFallback, tool, free: Math.max(0, limit - used), limit }
})

const occupiedPct = computed(() => {
  if (!hasWindow.value || !windowSize.value) return 0
  return Math.min(100, Math.round((usedDisplay.value / windowSize.value) * 100))
})

const dotTone = computed(() => {
  if (!hasWindow.value) return 'idle'
  if (occupiedPct.value >= 85) return 'err'
  if (occupiedPct.value >= 70) return 'warn'
  return ''
})

const segments = computed(() => {
  const s = split.value
  if (!s) {
    return [{ cls: 'seg-free', pct: 100, color: 'var(--surface-3)', label: 'no window reported', raw: '—', pctLabel: '' }]
  }
  const barPct = (n: number) => (n > 0 ? Math.max(1, Math.round((n / s.limit) * 100)) : 0)
  const pctLabel = (n: number) => {
    if (n <= 0) return '0%'
    const rounded = Math.round((n / s.limit) * 100)
    return rounded > 0 ? `${rounded}%` : '<1%'
  }
  return [
    { cls: 'seg-sys', pct: barPct(s.base), color: 'var(--teal)', label: 'system prompt', raw: s.base.toLocaleString(), pctLabel: pctLabel(s.base) },
    { cls: 'seg-skill', pct: barPct(s.skills), color: 'var(--ok)', label: 'preloaded skills', raw: s.skills.toLocaleString(), pctLabel: pctLabel(s.skills) },
    { cls: 'seg-hist', pct: barPct(s.conv), color: 'var(--gold)', label: 'conversation', raw: s.conv.toLocaleString(), pctLabel: pctLabel(s.conv) },
    { cls: 'seg-tool', pct: barPct(s.tool), color: 'var(--accent)', label: 'tool schemas', raw: s.tool.toLocaleString(), pctLabel: pctLabel(s.tool) },
    { cls: 'seg-free', pct: barPct(s.free), color: 'var(--surface-3)', label: 'free', raw: s.free.toLocaleString(), pctLabel: pctLabel(s.free) }
  ]
})

/* Token Balance */
const hoverBalanceSegment = ref<'uncached' | 'cached' | 'output' | null>(null)
const balanceTotal = computed(() => usage.tokensIn + usage.tokensOut || 1)
const inShare = computed(() => ((usage.tokensIn / balanceTotal.value) * 100).toFixed(2))
const outShare = computed(() => ((usage.tokensOut / balanceTotal.value) * 100).toFixed(2))

const cachedIn = computed(() => Math.min(usage.cacheHit || 0, usage.tokensIn || 0))
const uncachedIn = computed(() => Math.max(0, (usage.tokensIn || 0) - cachedIn.value))
const uncachedSharePct = computed(() => ((uncachedIn.value / balanceTotal.value) * 100).toFixed(2))
const cachedSharePct = computed(() => ((cachedIn.value / balanceTotal.value) * 100).toFixed(2))
const outputSharePct = computed(() => (((usage.tokensOut || 0) / balanceTotal.value) * 100).toFixed(2))

const cacheRate = computed(() => {
  const hit = usage.cacheHit || 0
  const input = usage.tokensIn || 0
  if (!input) return '—'
  return Math.min(100, (hit / input) * 100).toFixed(1)
})

const liveRate = computed(() => formatRate())

/* Skills Loaded */
const preloadedSkills = computed(() => catalog.agentSkills)
const turnLoaded = computed(() => turnSkills.names)
const skills = computed(() => {
  const merged = new Set<string>([...preloadedSkills.value, ...turnLoaded.value])
  return [...merged].sort((a, b) => a.localeCompare(b))
})
const isTurnLoaded = (name: string) => turnLoaded.value.includes(name)
const hasUserSkills = computed(() => catalog.skillGroups.some(g => g.name === 'User'))

const skillsMeta = computed(() => {
  if (!skills.value.length) return '0'
  const turnCount = skills.value.filter(k => isTurnLoaded(k)).length
  const preCount = skills.value.length - turnCount
  const parts: string[] = []
  if (preCount) parts.push(`${preCount} preloaded`)
  if (turnCount) parts.push(`${turnCount} turn`)
  return parts.join(' · ')
})

/* Tool · Tokens This Turn (max 6 visible by default, expandable) */
const toolRows = computed(() => {
  if (usage.toolResults.length) {
    const maxTok = Math.max(1, ...usage.toolResults.map(r => r.tokens || 0))
    return usage.toolResults.map(r => ({
      text: r.name,
      calls: r.calls || 1,
      tokens: r.tokens || 0,
      time: fmtTokens(r.tokens),
      barPct: r.tokens > 0 ? Math.max(4, Math.round((r.tokens / maxTok) * 100)) : 0
    }))
  }
  for (let i = streamState.items.length - 1; i >= 0; i--) {
    const item = streamState.items[i]
    if (!item.blocks) continue
    return item.blocks
      .filter(b => b.kind === 'tool')
      .map(b => ({
        text: String((b as { call?: { name?: string } }).call?.name ?? 'tool'),
        calls: 1,
        tokens: 0,
        time: '',
        barPct: 0
      }))
  }
  return []
})

const visibleTools = computed(() => (toolsExpanded.value ? toolRows.value : toolRows.value.slice(0, MAX_TOOL_ROWS)))
const hiddenToolCount = computed(() => Math.max(0, toolRows.value.length - MAX_TOOL_ROWS))
const turnToolTokens = computed(() => toolRows.value.reduce((sum, r) => sum + r.tokens, 0))

watch(toolRows, () => { toolsExpanded.value = false })

const totalToolCalls = computed(() => sessionState.toolCalls)
const turnToolCalls = computed(() => {
  if (usage.toolResults.length) {
    return usage.toolResults.reduce((n, r) => n + Math.max(0, r.calls || 0), 0)
  }
  return toolRows.value.length
})
const toolCallsSub = computed(() => {
  if (!totalToolCalls.value) return 'no calls yet in this session'
  return turnToolCalls.value > 0
    ? `${turnToolCalls.value} this turn · across session`
    : 'across all turns in this session'
})

const ledgerSub = computed(() => {
  const by: Record<string, number> = {}
  for (const e of ledger.entries) by[e.kind] = (by[e.kind] ?? 0) + 1
  const parts = Object.entries(by).map(([kind, n]) => `${n} ${kind}`)
  return parts.length ? parts.join(' · ') : 'no entries yet'
})
</script>

<style scoped>
/* Full-bleed open-paper layout inside .dr-content (12px padding) */
.context-pane.on {
  display: flex;
  flex-direction: column;
  margin: -12px;
  min-height: calc(100% + 24px);
}

/* ============================================================
   1. MASTHEAD — Context Occupancy & Allocation Ledger
   ============================================================ */
.cx-mast {
  padding: 15px 18px 14px;
  border-bottom: 1px solid var(--line);
}

.cx-eyebrow-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 9px;
}

.cx-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: .05em;
  text-transform: uppercase;
  color: var(--muted);
}

.cx-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ok);
}
.cx-dot.warn { background: var(--warn); }
.cx-dot.err { background: var(--err); }
.cx-dot.idle { background: var(--faint); }

.cx-cap {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.cx-hero-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 12px;
}

.cx-hero-main {
  display: flex;
  align-items: baseline;
  gap: 7px;
  line-height: 1;
}

.cx-hero-num {
  font-family: var(--font-serif);
  font-size: 30px;
  font-weight: 500;
  letter-spacing: -.02em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.cx-hero-unit {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
}

/* Segmented Context Ribbon */
.cx-ribbon {
  height: 5.5px;
  border-radius: 99px;
  background: var(--surface-3);
  display: flex;
  overflow: hidden;
  gap: 2px;
  margin-bottom: 11px;
}

.cx-seg {
  height: 100%;
  border-radius: 99px;
  transition: width .45s var(--ease), opacity .18s var(--ease);
}
.cx-seg.seg-sys { background: var(--teal); }
.cx-seg.seg-skill { background: var(--ok); }
.cx-seg.seg-hist { background: var(--gold); }
.cx-seg.seg-tool { background: var(--accent); }
.cx-seg.seg-free { background: var(--surface-3); }

.cx-ribbon[data-hover] .cx-seg { opacity: .24; }
.cx-ribbon[data-hover="seg-sys"] .cx-seg.seg-sys,
.cx-ribbon[data-hover="seg-skill"] .cx-seg.seg-skill,
.cx-ribbon[data-hover="seg-hist"] .cx-seg.seg-hist,
.cx-ribbon[data-hover="seg-tool"] .cx-seg.seg-tool,
.cx-ribbon[data-hover="seg-free"] .cx-seg.seg-free {
  opacity: 1;
}

/* Open-Paper Allocation Ledger */
.cx-alloc {
  display: flex;
  flex-direction: column;
}

.cx-arow {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 2px;
  border-bottom: 1px solid var(--line);
  font-family: var(--font-mono);
  font-size: 10.5px;
  cursor: default;
  transition: background .14s var(--ease);
}
.cx-arow:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.cx-arow:hover { background: var(--surface-2); }

.cx-swatch {
  width: 7px;
  height: 7px;
  border-radius: 2px;
  flex: none;
}

.cx-ak {
  flex: 1;
  color: var(--ink-2);
}

.cx-av {
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.cx-apct {
  width: 32px;
  text-align: right;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

/* ============================================================
   2. WORKSPACE BODY
   ============================================================ */
.cx-body {
  padding: 15px 18px 18px;
  display: flex;
  flex-direction: column;
  gap: 18px;
  flex: 1 0 auto;
}

.cx-sec-h {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.cx-sec-title {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--muted);
}

.cx-sec-meta {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

/* ============================================================
   3. TOKEN BALANCE FLOW
   ============================================================ */
.cx-bal-ribbon {
  height: 4px;
  border-radius: 99px;
  background: var(--surface-3);
  display: flex;
  overflow: hidden;
  gap: 2px;
  margin-bottom: 9px;
}
.cx-bal-seg {
  height: 100%;
  border-radius: 99px;
  transition: width .45s var(--ease), opacity .18s var(--ease);
}
.cx-bal-seg.uncached { background: var(--ink-2); }
.cx-bal-seg.cached { background: var(--ok); }
.cx-bal-seg.output { background: var(--accent); }
.cx-bal-ribbon[data-hover="uncached"] .cx-bal-seg:not(.uncached),
.cx-bal-ribbon[data-hover="cached"] .cx-bal-seg:not(.cached),
.cx-bal-ribbon[data-hover="output"] .cx-bal-seg:not(.output) {
  opacity: .22;
}

.cx-bal-metrics {
  display: grid;
  grid-template-columns: 1fr 1fr;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
.cx-bal-metric {
  padding: 8px 10px 8px 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  border-bottom: 1px solid var(--line);
  transition: background .15s var(--ease);
}
.cx-bal-metric:nth-child(even) {
  padding-left: 12px;
  padding-right: 0;
  border-left: 1px solid var(--line);
}
.cx-bal-metric:nth-last-child(-n+2) {
  border-bottom: none;
}
.cx-bal-metric .mk {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
}
.cx-bal-metric .mdot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  flex: none;
}
.cx-bal-metric .mv {
  display: flex;
  align-items: baseline;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.cx-bal-metric .mv small {
  font-size: 9.5px;
  font-weight: 400;
  color: var(--muted);
}

/* ============================================================
   4. SKILLS LOADED
   ============================================================ */
.cx-skills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cx-skill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  padding: 3px 8px;
  border-radius: 5px;
  border: 1px solid var(--line);
  color: var(--ink-2);
  background: var(--surface-2);
  transition: border-color .15s var(--ease), color .15s var(--ease);
}

.cx-skill i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--faint);
}

.cx-skill.turn {
  background: var(--ok-soft);
  border-color: color-mix(in srgb, var(--ok) 30%, transparent);
  color: var(--ink);
}
.cx-skill.turn i {
  background: var(--ok);
}

.cx-subnote {
  margin-top: 7px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  font-style: italic;
}

/* ============================================================
   5. TOOL · TOKENS THIS TURN
   ============================================================ */
.cx-tool-list {
  border-top: 1px solid var(--line);
}

.cx-trow {
  position: relative;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7.5px 2px;
  border-bottom: 1px solid var(--line);
  font-family: var(--font-mono);
  transition: background .14s var(--ease);
}
.cx-trow:hover { background: var(--surface-2); }

.cx-tbar {
  position: absolute;
  left: 0;
  bottom: -1px;
  height: 1.5px;
  background: var(--accent);
  opacity: .55;
  transition: width .35s var(--ease), opacity .15s var(--ease);
}
.cx-trow:hover .cx-tbar { opacity: 1; }

.cx-tmark {
  color: var(--accent);
  font-size: 11px;
  flex: none;
}

.cx-tname {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cx-tcnt {
  font-size: 9.5px;
  color: var(--muted);
  background: var(--surface-2);
  padding: 1px 5px;
  border-radius: 4px;
  flex: none;
}

.cx-ttok {
  font-size: 10.5px;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
  flex: none;
}

.cx-more-btn {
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
.cx-more-btn:hover {
  color: var(--ink);
  background: var(--surface-2);
}

.cx-empty {
  padding: 6px 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  font-style: italic;
}

/* ============================================================
   6. SESSION STATS — Open-Paper Dual Ledger
   ============================================================ */
.cx-pair {
  margin-top: auto;
  display: grid;
  grid-template-columns: 1fr 1fr;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}

.cx-pcell {
  padding: 11px 12px 11px 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.cx-pcell + .cx-pcell {
  padding-left: 14px;
  padding-right: 0;
  border-left: 1px solid var(--line);
}

.cx-pk {
  font-family: var(--font-mono);
  font-size: 9.5px;
  text-transform: uppercase;
  letter-spacing: .05em;
  color: var(--muted);
}

.cx-pv {
  font-family: var(--font-serif);
  font-size: 21px;
  font-weight: 500;
  line-height: 1.1;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.cx-pv small {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 400;
  color: var(--muted);
  margin-left: 3px;
}

.cx-psub {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
  line-height: 1.35;
}
</style>
