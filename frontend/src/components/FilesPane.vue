<template>
  <div ref="paneEl" class="dr-pane on fp-root" data-pane="files">
    <!-- 1. Editorial Header + Vernier Ruler -->
    <header class="fp-head">
      <div class="fp-head-row">
        <div class="fp-title">
          <span class="fp-num">{{ String(files.totalFiles).padStart(2, '0') }}</span>
          <span class="fp-word">{{ files.totalFiles === 1 ? 'file' : 'files' }}</span>
          <span v-if="files.totalAdded || files.totalRemoved" class="fp-delta">
            <span v-if="files.totalAdded" class="a">+{{ files.totalAdded.toLocaleString() }}</span>
            <span v-if="files.totalRemoved" class="d">&minus;{{ files.totalRemoved.toLocaleString() }}</span>
          </span>
        </div>

        <button
          type="button"
          class="fp-accept"
          :disabled="!files.changes.length || accepting"
          data-ftip="Accept all pending changes"
          @click="acceptAll"
        >
          {{ accepting ? 'Accepting…' : 'Accept' }}
        </button>
      </div>

      <!-- Vernier Ruler Timeline (Snapshots) -->
      <div v-if="files.changes.length && rulerTicks.length" class="fp-ruler">
        <div
          class="fp-ruler-scroller"
          :class="{ 'fade-l': canScrollRulerLeft, 'fade-r': canScrollRulerRight }"
        >
          <button
            class="fp-ruler-arrow left"
            type="button"
            aria-label="Scroll snapshots left"
            @click="scrollRulerBy(-140)"
          >
            <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M7.5 2.5L4 6l3.5 3.5" />
            </svg>
          </button>

          <div
            ref="rulerRef"
            class="fp-ruler-track"
            :class="{ dragging: isDraggingRuler }"
            @scroll="updateRulerFade"
            @wheel="onRulerWheel"
            @pointerdown="onRulerPointerDown"
            @pointermove="onRulerPointerMove"
            @pointerup="onRulerPointerUp"
            @pointercancel="onRulerPointerUp"
          >
            <div class="fp-ruler-inner">
              <div class="fp-ruler-line"></div>
              <button
                v-for="(s, idx) in rulerTicks"
                :key="s.id"
                type="button"
                class="fp-tick"
                :class="{
                  now: idx === rulerTicks.length - 1 && !s.reverted,
                  on: activeTickId === s.id,
                  reverted: s.reverted
                }"
                :data-ftip="`before ${s.tool || 'edit'}${(s.count ?? 1) > 1 ? ' ×' + s.count : ''} · ${s.files} file${s.files === 1 ? '' : 's'} · ${clock(s.createdAt)}`"
                @mouseenter="hoverTickId = s.id"
                @mouseleave="hoverTickId = null"
                @click="onTickClick(s.id)"
              >
                <span class="fp-tick-mark"></span>
              </button>
            </div>
          </div>

          <button
            class="fp-ruler-arrow right"
            type="button"
            aria-label="Scroll snapshots right"
            @click="scrollRulerBy(140)"
          >
            <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M4.5 2.5L8 6l-3.5 3.5" />
            </svg>
          </button>
        </div>

        <div class="fp-ruler-caption">
          <template v-if="shownSnap">
            <span class="fp-cap-main">
              <b>{{ (shownSnap.count ?? 1) > 1 ? `×${shownSnap.count} ` : '' }}before {{ shownSnap.tool || 'edit' }}</b>
              <span> · {{ shownSnap.files }}f · {{ clock(shownSnap.createdAt) }}</span>
              <button
                v-if="activeTickId"
                type="button"
                class="fp-ghost-btn"
                data-ftip="Show all files"
                @click="activeTickId = null"
              >all</button>
            </span>
            <button
              v-if="!shownSnap.reverted"
              type="button"
              class="fp-rewind-btn"
              data-ftip="Revert to this snapshot"
              @click="onRewindSnap(shownSnap)"
            >&#8634; rewind</button>
            <span v-else class="fp-cap-muted">reverted</span>
          </template>
          <template v-else>
            <span class="fp-cap-muted">{{ snapshotLoaded ? 'session start · no snapshots yet' : 'loading snapshots…' }}</span>
            <span class="fp-cap-muted">—</span>
          </template>
        </div>
      </div>
    </header>

    <!-- 2. Subbar: By turn / By file + Inline Search -->
    <div v-if="files.changes.length" class="fp-subbar">
      <template v-if="searchOpen">
        <div class="fp-search-inline">
          <input
            ref="searchInputEl"
            v-model="searchQuery"
            type="text"
            placeholder="Filter filename or path…"
            @keydown.escape.prevent="closeSearch"
          />
          <button type="button" class="fp-ghost-btn" data-ftip="Close filter (Esc)" @click="closeSearch">esc</button>
        </div>
      </template>
      <template v-else>
        <div class="fp-mode-tabs" role="group" aria-label="Change view mode">
          <button type="button" class="fp-mode-tab" :class="{ on: viewMode === 'turn' }" @click="viewMode = 'turn'">By turn</button>
          <button type="button" class="fp-mode-tab" :class="{ on: viewMode === 'all' }" @click="viewMode = 'all'">By file</button>
        </div>
        <button
          type="button"
          class="fp-search-btn"
          data-ftip="Filter files (/)"
          aria-label="Filter files"
          @click="openSearch"
        >
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><circle cx="11" cy="11" r="7.5"/><line x1="20" y1="20" x2="16.4" y2="16.4"/></svg>
        </button>
      </template>
    </div>

    <!-- 3. Open Paper File List -->
    <div class="fp-list">
      <div v-if="!files.changes.length" class="fp-empty">
        <div class="fp-empty-ring"></div>
        <div class="fp-empty-title">No changes</div>
        <div class="fp-empty-sub">
          {{ files.state === 'ok' ? 'no file edited in this session' : files.state === 'failed' ? 'could not read the change list' : 'loading…' }}
        </div>
      </div>

      <!-- By turn view -->
      <template v-else-if="viewMode === 'turn' && files.turns.length">
        <div v-if="!filteredTurns.length" class="fp-empty">
          <div class="fp-empty-title">No matching files</div>
          <div class="fp-empty-sub">clear filter to see all edits</div>
        </div>

        <div v-for="(t, ti) in filteredTurns" :key="t.messageId || ti" class="fp-turn">
          <div class="fp-turn-sep" @click="toggleTurn(t, ti)">
            <span class="fp-turn-title">
              <b>Turn #{{ t.turnIndex }}</b>
            </span>
            <div class="fp-turn-acts">
              <button
                v-if="t.messageId > 0"
                type="button"
                class="fp-turn-act"
                data-ftip="Locate turn in chat"
                @click.stop="locateTurn(t, ti)"
              >&#8599;</button>
              <button
                v-if="t.messageId > 0"
                type="button"
                class="fp-turn-act"
                data-ftip="Revert this turn"
                @click.stop="revertTurn(t)"
              >&#8634; turn</button>
            </div>
          </div>

          <template v-if="isTurnOpen(t, ti)">
            <div
              v-for="(f, fi) in t.files"
              :key="f.path + '-' + fi"
              class="fp-item"
              :class="[f.status, { open: f.open, dim: isFileDimmed(f.path) }]"
            >
              <button type="button" class="fp-row" @click="toggleDiff(f, t.messageId)">
                <span class="fp-glyph" :class="f.status" v-html="fileGlyph(f.base, 'file', 14)"></span>
                <div class="fp-meta">
                  <div class="fp-name-line">
                    <span class="fp-name">{{ f.base }}</span>
                    <span v-if="f.status === 'add'" class="fp-tag-new">new</span>
                  </div>
                  <div class="fp-dir" :data-ftip="f.path">{{ f.dir || 'root' }}</div>
                </div>
                <div class="fp-right">
                  <span class="fp-nums">
                    <span v-if="f.added" class="a">+{{ f.added.toLocaleString() }}</span>
                    <span v-if="f.removed" class="d">&minus;{{ f.removed.toLocaleString() }}</span>
                  </span>
                  <span class="fp-ver">{{ f.versions }}v</span>
                  <span
                    class="fp-rev"
                    :data-ftip="f.versions > 1 ? `Step back 1 version (v${f.versions} → v${f.versions - 1})` : `Revert ${f.base}`"
                    @click.stop="revertOne(f)"
                  >&#8634;</span>
                </div>
              </button>
              <div class="fp-rule"></div>

              <div v-if="f.open" class="fp-diff">
                <div v-if="f.hunks.length" class="fp-diff-scroll">
                  <template v-for="(h, hi) in f.hunks" :key="hi">
                    <div class="fp-dh">{{ h.header }}</div>
                    <div
                      v-for="(l, li) in h.lines"
                      :key="li"
                      class="fp-dl"
                      :class="l.prefix === '+' ? 'add' : l.prefix === '-' ? 'del' : ''"
                    >
                      <span class="fp-dl-sign">{{ l.prefix }}</span>
                      <span class="fp-dl-txt">{{ l.text }}</span>
                    </div>
                  </template>
                </div>
                <div v-else class="fp-diff-empty">no text diff</div>
              </div>
            </div>
          </template>
        </div>
      </template>

      <!-- By file (flat session) view -->
      <template v-else>
        <div v-if="!filteredChanges.length" class="fp-empty">
          <div class="fp-empty-title">No matching files</div>
          <div class="fp-empty-sub">clear filter to see all edits</div>
        </div>

        <div
          v-for="(f, i) in filteredChanges"
          :key="f.path + '-' + i"
          class="fp-item"
          :class="[f.status, { open: f.open, dim: isFileDimmed(f.path) }]"
        >
          <button type="button" class="fp-row" @click="toggleDiff(f)">
            <span class="fp-glyph" :class="f.status" v-html="fileGlyph(f.base, 'file', 14)"></span>
            <div class="fp-meta">
              <div class="fp-name-line">
                <span class="fp-name">{{ f.base }}</span>
                <span v-if="f.status === 'add'" class="fp-tag-new">new</span>
              </div>
              <div class="fp-dir" :data-ftip="f.path">{{ f.dir || 'root' }}</div>
            </div>
            <div class="fp-right">
              <span class="fp-nums">
                <span v-if="f.added" class="a">+{{ f.added.toLocaleString() }}</span>
                <span v-if="f.removed" class="d">&minus;{{ f.removed.toLocaleString() }}</span>
              </span>
              <span class="fp-ver">{{ f.versions }}v</span>
              <span
                class="fp-rev"
                :data-ftip="f.versions > 1 ? `Step back 1 version (v${f.versions} → v${f.versions - 1})` : `Revert ${f.base}`"
                @click.stop="revertOne(f)"
              >&#8634;</span>
            </div>
          </button>
          <div class="fp-rule"></div>

          <div v-if="f.open" class="fp-diff">
            <div v-if="f.hunks.length" class="fp-diff-scroll">
              <template v-for="(h, hi) in f.hunks" :key="hi">
                <div class="fp-dh">{{ h.header }}</div>
                <div
                  v-for="(l, li) in h.lines"
                  :key="li"
                  class="fp-dl"
                  :class="l.prefix === '+' ? 'add' : l.prefix === '-' ? 'del' : ''"
                >
                  <span class="fp-dl-sign">{{ l.prefix }}</span>
                  <span class="fp-dl-txt">{{ l.text }}</span>
                </div>
              </template>
            </div>
            <div v-else class="fp-diff-empty">no text diff</div>
          </div>
        </div>
      </template>
    </div>

    <!-- 4. Bottom Margin Seal (Whitelisted Roots) -->
    <footer class="fp-scope">
      <button type="button" class="fp-scope-bar" @click="scopeOpen = !scopeOpen">
        <span class="fp-scope-left">
          <i class="fp-scope-dot" :class="{ warn: files.rejected.length > 0 }"></i>
          <span>Scope · <b>{{ files.paths.length }}/5</b> roots</span>
        </span>
        <span class="fp-scope-act">
          {{ scopeOpen ? 'Done' : files.rejected.length ? `${files.rejected.length} invalid` : 'Edit' }}
        </span>
      </button>

      <div v-if="scopeOpen" class="fp-scope-sheet">
        <div v-if="!files.paths.length" class="fp-root-empty">
          no root yet · tool writes are scoped to these paths
        </div>

        <div v-for="(p, i) in files.paths" :key="p.path" class="fp-root-row">
          <span class="fp-root-path" :data-ftip="`${p.path} (${p.mode})`">{{ p.path }}</span>
          <div class="fp-root-acts">
            <button type="button" class="fp-root-btn" @click="startEditRoot(i)">edit</button>
            <button type="button" class="fp-root-btn del" @click="removeRoot(p.path)">remove</button>
          </div>
        </div>

        <div v-if="files.rejected.length" class="fp-rej-note">
          <span :data-ftip="files.rejected.map(r => `${r.path}: ${r.reason}`).join('\n')">
            invalid: {{ files.rejected.map(r => r.path).join(', ') }}
          </span>
          <button type="button" @click="purgeRejected">purge</button>
        </div>

        <div class="fp-root-input">
          <input
            v-model="rootDraft"
            type="text"
            :placeholder="editingRoot >= 0 ? 'Replace path…' : 'Add allowed path…'"
            @keydown.enter.prevent="submitRoot"
          />
          <button v-if="editingRoot >= 0" type="button" class="fp-ghost-btn" @click="cancelEditRoot">cancel</button>
          <button type="button" class="fp-root-add" @click="submitRoot">{{ editingRoot >= 0 ? 'Save' : 'Add' }}</button>
        </div>
      </div>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { files, type DiffHunk, type FileChange, type TurnFileGroup } from '../data/panels'
import {
  acceptFileChanges,
  addWhitelistPath,
  dropRejectedPaths,
  fileDiff,
  refreshFileChanges,
  removeWhitelistPath,
  revertFileChange,
  revertToMessage,
  toast,
  updateWhitelistPath
} from '../data/wire'
import { gateway } from '../data/gateway'
import { sessionState } from '../data/store'
import { streamRowEl, streamState } from '../data/stream'
import { clockOf } from '../data/render'
import { fileGlyph } from '../data/fileicons'

const paneEl = ref<HTMLElement | null>(null)
const searchInputEl = ref<HTMLInputElement | null>(null)

const viewMode = ref<'turn' | 'all'>('turn')
const turnOpen = reactive<Record<string, boolean>>({})

/* Pure UI state for minimalist presentation */
const searchOpen = ref(false)
const searchQuery = ref('')
const activeTickId = ref<string | null>(null)
const hoverTickId = ref<string | null>(null)
const accepting = ref(false)

/* Snapshot Vernier ruler horizontal scroll / hover arrows / drag state */
const rulerRef = ref<HTMLElement | null>(null)
const canScrollRulerLeft = ref(false)
const canScrollRulerRight = ref(false)
const isDraggingRuler = ref(false)
let rulerPointerDown = false
let rulerSuppressClick = false
let rulerDragStartX = 0
let rulerDragStartLeft = 0
let rulerObserver: ResizeObserver | null = null

const scopeOpen = ref(false)
const rootDraft = ref('')
const editingRoot = ref(-1)

function turnKey(t: TurnFileGroup): string {
  return String(t.messageId || t.turnIndex)
}

function isTurnOpen(t: TurnFileGroup, idx: number): boolean {
  const k = turnKey(t)
  if (k in turnOpen) return turnOpen[k]
  return idx === 0
}

function toggleTurn(t: TurnFileGroup, idx: number): void {
  const k = turnKey(t)
  turnOpen[k] = !isTurnOpen(t, idx)
}

function parseStampSec(stamp?: string): number {
  const s = (stamp || '').trim()
  if (!s) return 0
  if (/^\d+(\.\d+)?$/.test(s)) return Number(s)
  const ms = Date.parse(s.replace(' ', 'T'))
  return Number.isFinite(ms) ? ms / 1000 : 0
}

function resolveTurnStreamIndex(t: TurnFileGroup, turnPos: number): number {
  const items = streamState.items
  if (!items.length) return -1

  if (t.messageId > 0) {
    const targetId = String(t.messageId)
    const direct = items.findIndex(item => item.id === targetId || item.id === `msg-${targetId}`)
    if (direct >= 0) return direct
  }

  const userRows = items
    .map((item, idx) => ({ item, idx, ts: parseStampSec(item.stamp) }))
    .filter(x => x.item.kind === 'message' && x.item.className.includes('user'))
  if (!userRows.length) return -1

  if (t.createdAt > 0) {
    let best = -1
    for (const row of userRows) {
      if (row.ts > 0 && row.ts <= t.createdAt + 2) best = row.idx
    }
    if (best >= 0) return best
  }

  /* Fallback when timestamps are absent: match relative position from the latest turn */
  const fallbackPos = userRows.length - 1 - turnPos
  return fallbackPos >= 0 ? userRows[fallbackPos].idx : userRows[0].idx
}

let activeLocateAnim: Animation | null = null

function locateTurn(t: TurnFileGroup, turnPos = 0): void {
  const idx = resolveTurnStreamIndex(t, turnPos)
  if (idx < 0) {
    toast('Turn not in view', 'This message may be collapsed or not yet loaded.', 'warn')
    return
  }
  const el = streamRowEl(idx)
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  activeLocateAnim?.cancel()
  activeLocateAnim = el.animate?.(
    [
      { outline: '2px solid transparent', outlineOffset: '2px', offset: 0 },
      { outline: '2px solid var(--accent)', outlineOffset: '3px', offset: 0.14 },
      { outline: '2px solid var(--accent)', outlineOffset: '5px', opacity: 0.88, offset: 0.36 },
      { outline: '2px solid var(--accent)', outlineOffset: '3px', opacity: 1, offset: 0.56 },
      { outline: '2px solid var(--accent)', outlineOffset: '4px', opacity: 0.9, offset: 0.78 },
      { outline: '2px solid transparent', outlineOffset: '7px', opacity: 1, offset: 1 }
    ],
    { duration: 2400, delay: 280, easing: 'ease-in-out' }
  ) ?? null
}

async function revertTurn(t: TurnFileGroup): Promise<void> {
  if (!t.messageId) return
  await revertToMessage(t.messageId)
  await loadSnapshotList()
}

/* ---- snapshots ----

   The gateway keeps one snapshot record per file a tool touched, so grouping
   them by `snapshot_id` turns them back into the timeline entry the pane shows.
   A record is written by every write / edit / delete / move, which is why the
   entry is named after the tool that caused it. */
interface SnapshotRow {
  id: string
  tool: string
  messageId: number
  files: number
  paths: string[]
  createdAt: number
  reverted: boolean
  /** How many raw rows this entry stands for (only set after grouping). */
  count?: number
}

const snapshots = ref<SnapshotRow[]>([])
const snapshotLoaded = ref(false)
const showAllSnapshots = ref(false)
const SNAPSHOT_PREVIEW = 6

/** Twelve edits inside the same minute are one procedure, not twelve entries.
    Neighbouring rows from the same tool that land within a minute of each other
    collapse into one entry, which is what turns a 29-row wall into a list you
    can read. Reverting a group reverts every path it collected. */
function groupSnapshots(rows: SnapshotRow[]): SnapshotRow[] {
  const out: SnapshotRow[] = []
  for (const row of rows) {
    const last = out[out.length - 1]
    const close =
      last &&
      last.tool === row.tool &&
      !last.reverted &&
      Math.abs((last.createdAt || 0) - (row.createdAt || 0)) <= 60
    if (close) {
      last.count = (last.count ?? 1) + 1
      last.files = Math.max(last.files, row.files)
      last.paths = Array.from(new Set([...last.paths, ...row.paths]))
      last.id = row.id + '+' + last.id
      continue
    }
    out.push({ ...row, paths: [...row.paths], count: 1 })
  }
  return out
}

const groupedSnapshots = computed(() => groupSnapshots(snapshots.value))
/* Chronological left -> right for the Vernier ruler */
const rulerTicks = computed(() => [...groupedSnapshots.value].reverse())
const shownSnap = computed<SnapshotRow | null>(() => {
  const list = groupedSnapshots.value
  if (!list.length) return null
  if (hoverTickId.value) {
    const found = list.find(s => s.id === hoverTickId.value)
    if (found) return found
  }
  if (activeTickId.value) {
    const found = list.find(s => s.id === activeTickId.value)
    if (found) return found
  }
  return list[0]
})

const activeTickPathSet = computed<Set<string> | null>(() => {
  if (!activeTickId.value) return null
  const snap = groupedSnapshots.value.find(s => s.id === activeTickId.value)
  return snap ? new Set(snap.paths) : null
})

function isFileDimmed(path: string): boolean {
  const set = activeTickPathSet.value
  return Boolean(set && !set.has(path))
}

function toggleTick(id: string): void {
  activeTickId.value = activeTickId.value === id ? null : id
}

function updateRulerFade(): void {
  const el = rulerRef.value
  if (!el) {
    canScrollRulerLeft.value = false
    canScrollRulerRight.value = false
    return
  }
  const max = el.scrollWidth - el.clientWidth
  canScrollRulerLeft.value = max > 2 && el.scrollLeft > 2
  canScrollRulerRight.value = max > 2 && el.scrollLeft < max - 2
}

function scrollRulerBy(dx: number): void {
  rulerRef.value?.scrollBy({ left: dx, behavior: 'smooth' })
}

function onRulerWheel(e: WheelEvent): void {
  const el = rulerRef.value
  if (!el || el.scrollWidth <= el.clientWidth) return
  const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY
  if (delta !== 0) {
    e.preventDefault()
    el.scrollLeft += delta
  }
}

function onRulerPointerDown(e: PointerEvent): void {
  if (e.button !== 0 || !rulerRef.value) return
  rulerPointerDown = true
  rulerSuppressClick = false
  rulerDragStartX = e.clientX
  rulerDragStartLeft = rulerRef.value.scrollLeft
}

function onRulerPointerMove(e: PointerEvent): void {
  if (!rulerPointerDown || !rulerRef.value) return
  const dx = e.clientX - rulerDragStartX
  if (!rulerSuppressClick && Math.abs(dx) > 5) {
    rulerSuppressClick = true
    isDraggingRuler.value = true
    try { rulerRef.value.setPointerCapture(e.pointerId) } catch { /* ignore */ }
  }
  if (rulerSuppressClick) {
    rulerRef.value.scrollLeft = rulerDragStartLeft - dx
  }
}

function onRulerPointerUp(): void {
  if (!rulerPointerDown) return
  rulerPointerDown = false
  isDraggingRuler.value = false
  if (rulerSuppressClick) {
    window.setTimeout(() => { rulerSuppressClick = false }, 0)
  }
}

function onTickClick(id: string): void {
  if (rulerSuppressClick) return
  toggleTick(id)
}

function syncRulerObserver(): void {
  rulerObserver?.disconnect()
  rulerObserver = null
  const el = rulerRef.value
  if (!el) {
    updateRulerFade()
    return
  }
  if (typeof ResizeObserver !== 'undefined') {
    rulerObserver = new ResizeObserver(() => updateRulerFade())
    rulerObserver.observe(el)
  }
  updateRulerFade()
}

const filteredChanges = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return files.changes
  return files.changes.filter(f => f.path.toLowerCase().includes(q))
})

const filteredTurns = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return files.turns
  return files.turns
    .map(t => ({ ...t, files: t.files.filter(f => f.path.toLowerCase().includes(q)) }))
    .filter(t => t.files.length > 0)
})

async function loadSnapshotList(): Promise<void> {
  if (!gateway.connected || !sessionState.activeId) return
  try {
    const res = await gateway.request<{ snapshots?: SnapshotRow[] }>('session.snapshots', {
      session_id: sessionState.activeId
    })
    snapshots.value = Array.isArray(res?.snapshots) ? res.snapshots : []
  } catch {
    snapshots.value = []
  }
  snapshotLoaded.value = true
}

function clock(ts: number): string {
  return clockOf(ts) || '—'
}

/** Reverting a snapshot means reverting every file it captured, which is what
    the per-file revert call already does. */
async function revertSnapshot(s: SnapshotRow): Promise<void> {
  for (const path of s.paths) await revertFileChange(path)
  await loadSnapshotList()
}

async function onRewindSnap(s: SnapshotRow): Promise<void> {
  if (s.reverted) return
  await revertSnapshot(s)
  if (activeTickId.value === s.id) activeTickId.value = null
}

function openSearch(): void {
  searchOpen.value = true
  void nextTick(() => searchInputEl.value?.focus())
}

function closeSearch(): void {
  searchOpen.value = false
  searchQuery.value = ''
}

function onGlobalKeydown(e: KeyboardEvent): void {
  if (e.key !== '/' || searchOpen.value) return
  if (!paneEl.value?.classList.contains('on')) return
  const tag = (document.activeElement?.tagName || '').toLowerCase()
  if (tag === 'input' || tag === 'textarea' || (document.activeElement as HTMLElement | null)?.isContentEditable) return
  e.preventDefault()
  openSearch()
}

/* Inline scope (whitelist) helpers delegating directly to wire.ts */
function startEditRoot(idx: number): void {
  editingRoot.value = idx
  rootDraft.value = files.paths[idx]?.path ?? ''
}

function cancelEditRoot(): void {
  editingRoot.value = -1
  rootDraft.value = ''
}

function submitRoot(): void {
  if (editingRoot.value >= 0) {
    const res = updateWhitelistPath(editingRoot.value, rootDraft.value)
    if (!res.ok) {
      toast('Not updated', res.error ?? 'The gateway refused the change.', 'warn')
      return
    }
    cancelEditRoot()
    return
  }
  const res = addWhitelistPath(rootDraft.value)
  if (!res.ok) {
    toast('Not added', res.error ?? 'The gateway refused the change.', 'warn')
    return
  }
  rootDraft.value = ''
}

function removeRoot(path: string): void {
  const res = removeWhitelistPath(path)
  if (!res.ok) {
    toast('Not removed', res.error ?? 'The gateway refused the change.', 'warn')
    return
  }
  if (editingRoot.value >= 0) cancelEditRoot()
}

function purgeRejected(): void {
  dropRejectedPaths()
  toast('Invalid entries cleared', 'The file now holds only the paths that pass validation.', 'ok')
}

onMounted(() => {
  void loadSnapshotList()
  /* The change list is normally pushed by session load and by `file.change`,
     but a pane that mounts before any of those ran sat on "loading…" forever.
     Asking once here also turns a missing gateway into a stated failure. */
  void refreshFileChanges()
  window.addEventListener('keydown', onGlobalKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  rulerObserver?.disconnect()
  rulerObserver = null
})

watch(
  () => [files.changes.length > 0 && rulerTicks.value.length > 0, rulerTicks.value.length] as const,
  ([shown, count], prev) => {
    void nextTick(() => {
      syncRulerObserver()
      const el = rulerRef.value
      if (el && shown && (!prev?.[0] || count > prev[1])) {
        el.scrollLeft = Math.max(0, el.scrollWidth - el.clientWidth)
        updateRulerFade()
      }
    })
  },
  { immediate: true }
)

watch(
  () => sessionState.activeId,
  () => {
    for (const k of Object.keys(turnOpen)) delete turnOpen[k]
    activeTickId.value = null
    hoverTickId.value = null
    void loadSnapshotList()
  }
)

watch(
  () => [files.changes.length, files.totalVersions],
  ([len]) => {
    if (!len) {
      snapshots.value = []
      activeTickId.value = null
      hoverTickId.value = null
      if (searchOpen.value) closeSearch()
      return
    }
    void loadSnapshotList()
  }
)

function stLetter(status: string): string {
  return status === 'add' ? 'A' : status === 'del' ? 'D' : 'M'
}

/** The diff is fetched on first open only: a change list can hold dozens of
    files and the gateway rebuilds each diff from the snapshot records. */
async function toggleDiff(f: FileChange, messageId?: number): Promise<void> {
  if (f.hunks.length) {
    f.open = !f.open
    return
  }
  const raw = await fileDiff(f.path, messageId)
  f.hunks = raw.map<DiffHunk>(h => {
    const lines = Array.isArray(h.lines) ? (h.lines as Array<Record<string, unknown>>) : []
    return {
      header: String(h.header ?? h.hunk ?? ''),
      lines: lines.map(l => ({
        prefix: String(l.prefix ?? l.sign ?? ' '),
        text: String(l.text ?? l.content ?? '')
      }))
    }
  })
  f.open = true
}

async function revertOne(f: FileChange): Promise<void> {
  await revertFileChange(f.path)
}

async function acceptAll(): Promise<void> {
  if (!files.changes.length || accepting.value) return
  accepting.value = true
  try {
    const ok = await acceptFileChanges()
    if (ok) {
      snapshots.value = []
      activeTickId.value = null
      hoverTickId.value = null
      if (searchOpen.value) closeSearch()
    }
  } finally {
    accepting.value = false
  }
}

/* Keep unused helper references cleanly unused-free for vue-tsc */
void showAllSnapshots
void SNAPSHOT_PREVIEW
void stLetter
</script>

<style scoped>
.fp-root.on {
  display: flex;
  flex-direction: column;
  min-height: 100%;
}

/* 1. Editorial Header + Vernier Ruler */
.fp-head {
  padding: 6px 6px 12px;
}

.fp-head-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.fp-title {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.fp-num {
  font-family: var(--font-serif);
  font-size: 26px;
  font-weight: 500;
  line-height: 1;
  letter-spacing: -.03em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.fp-word {
  font-size: 12px;
  color: var(--muted);
}

.fp-delta {
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  display: inline-flex;
  gap: 6px;
}
.fp-delta .a { color: var(--ok); }
.fp-delta .d { color: var(--err); }

.fp-accept {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  color: var(--ink);
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  transition: all .18s var(--ease);
}
.fp-accept:hover:not(:disabled) {
  border-color: var(--ok);
  color: var(--ok);
  background: var(--ok-soft);
}
.fp-accept.arm {
  background: var(--ok);
  border-color: var(--ok);
  color: #fff;
}
.fp-accept:disabled {
  opacity: .32;
  cursor: default;
}

/* Vernier Ruler */
.fp-ruler {
  margin-top: 13px;
}

.fp-ruler-scroller {
  position: relative;
  overflow: hidden;
}

.fp-ruler-track {
  position: relative;
  height: 20px;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
  cursor: grab;
  user-select: none;
  -webkit-overflow-scrolling: touch;
}
.fp-ruler-track.dragging { cursor: grabbing; }
.fp-ruler-track::-webkit-scrollbar { display: none; }

.fp-ruler-scroller.fade-r .fp-ruler-track {
  -webkit-mask-image: linear-gradient(to right, #000 0, #000 calc(100% - 26px), transparent 100%);
  mask-image: linear-gradient(to right, #000 0, #000 calc(100% - 26px), transparent 100%);
}
.fp-ruler-scroller.fade-l .fp-ruler-track {
  -webkit-mask-image: linear-gradient(to right, transparent 0, #000 26px, #000 100%);
  mask-image: linear-gradient(to right, transparent 0, #000 26px, #000 100%);
}
.fp-ruler-scroller.fade-l.fade-r .fp-ruler-track {
  -webkit-mask-image: linear-gradient(to right, transparent 0, #000 26px, #000 calc(100% - 26px), transparent 100%);
  mask-image: linear-gradient(to right, transparent 0, #000 26px, #000 calc(100% - 26px), transparent 100%);
}

.fp-ruler-arrow {
  position: absolute;
  top: 50%;
  transform: translateY(-50%) scale(.92);
  width: 18px;
  height: 18px;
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
.fp-ruler-arrow.left { left: 0; }
.fp-ruler-arrow.right { right: 0; }
.fp-ruler-scroller.fade-l:hover .fp-ruler-arrow.left,
.fp-ruler-scroller.fade-r:hover .fp-ruler-arrow.right {
  opacity: 1;
  pointer-events: auto;
  transform: translateY(-50%) scale(1);
}
.fp-ruler-arrow:hover {
  color: var(--ink);
  border-color: var(--ink-2);
  background: var(--surface-2);
}
.fp-ruler-arrow svg {
  width: 10px;
  height: 10px;
  display: block;
}

.fp-ruler-inner {
  position: relative;
  min-width: 100%;
  width: max-content;
  height: 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 2px;
}

.fp-ruler-line {
  position: absolute;
  left: 0;
  right: 0;
  top: 50%;
  height: 1px;
  background: var(--line-strong);
}

.fp-tick {
  position: relative;
  z-index: 1;
  flex: 0 0 auto;
  width: 20px;
  height: 20px;
  display: grid;
  place-items: center;
}

.fp-tick-mark {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--surface);
  border: 1.5px solid var(--muted);
  transition: transform .18s var(--ease), border-color .18s var(--ease), background .18s var(--ease), box-shadow .18s var(--ease);
}

.fp-tick.now .fp-tick-mark {
  border-color: var(--accent);
  background: var(--accent);
}
.fp-tick:hover .fp-tick-mark {
  transform: scale(1.45);
  border-color: var(--ink);
}
.fp-tick.on .fp-tick-mark {
  width: 7px;
  height: 7px;
  border-color: var(--accent);
  background: var(--accent);
  box-shadow: 0 0 0 4px var(--accent-soft);
}
.fp-tick.reverted .fp-tick-mark {
  opacity: .35;
  border-style: dashed;
}

.fp-ruler-caption {
  margin-top: 4px;
  min-height: 17px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
}

.fp-cap-main {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fp-cap-main b {
  color: var(--ink);
  font-weight: 600;
}
.fp-cap-muted {
  color: var(--faint);
}

.fp-rewind-btn {
  flex: 0 0 auto;
  color: var(--accent);
  font-weight: 600;
}
.fp-rewind-btn:hover { text-decoration: underline; }

.fp-ghost-btn {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  margin-left: 4px;
}
.fp-ghost-btn:hover { color: var(--ink); }

/* 2. Subbar */
.fp-subbar {
  margin: 0 -12px;
  padding: 7px 18px;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 36px;
}

.fp-mode-tabs {
  display: flex;
  gap: 15px;
}

.fp-mode-tab {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  position: relative;
  padding: 2px 0;
  transition: color .16s var(--ease);
}
.fp-mode-tab:hover { color: var(--ink); }
.fp-mode-tab.on {
  color: var(--ink);
  font-weight: 600;
}
.fp-mode-tab.on::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -2px;
  height: 1.5px;
  background: var(--accent);
}

.fp-search-btn {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  display: grid;
  place-items: center;
  color: var(--muted);
}
.fp-search-btn:hover {
  color: var(--ink);
  background: var(--surface-2);
}

.fp-search-inline {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}
.fp-search-inline input {
  flex: 1 1 auto;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink);
}
.fp-search-inline input::placeholder { color: var(--faint); }

/* 3. Open Paper List */
.fp-list {
  margin: 0 -12px;
  padding: 4px 0 10px;
  flex: 1 1 auto;
  min-width: 0;
}

.fp-turn-sep {
  padding: 12px 18px 5px;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  cursor: pointer;
}
.fp-turn-title {
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fp-turn-title b {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
  margin-right: 6px;
  font-weight: 600;
}
.fp-turn-acts {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
}
.fp-turn-act {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--faint);
}
.fp-turn-act:hover { color: var(--accent); }

.fp-item.dim { opacity: .34; }

.fp-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 18px;
  text-align: left;
  transition: background .15s var(--ease);
}
.fp-row:hover,
.fp-item.open > .fp-row {
  background: var(--surface-2);
}

.fp-glyph {
  width: 17px;
  height: 17px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  color: var(--muted);
  transition: color .15s var(--ease);
}
.fp-glyph.add { color: var(--ok); }
.fp-glyph.del { color: var(--err); opacity: .75; }
.fp-row:hover .fp-glyph,
.fp-item.open > .fp-row .fp-glyph { color: var(--ink); }
.fp-row:hover .fp-glyph.add,
.fp-item.open > .fp-row .fp-glyph.add { color: var(--ok); }
.fp-row:hover .fp-glyph.del,
.fp-item.open > .fp-row .fp-glyph.del { color: var(--err); }

.fp-meta {
  flex: 1 1 auto;
  min-width: 0;
}
.fp-name-line {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}
.fp-name {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 500;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fp-item.del .fp-name {
  text-decoration: line-through;
  color: var(--muted);
}
.fp-tag-new {
  font-family: var(--font-serif);
  font-style: italic;
  font-size: 10.5px;
  color: var(--ok);
  flex: 0 0 auto;
}
.fp-dir {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--faint);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 1px;
}

.fp-right {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
}
.fp-nums {
  display: flex;
  gap: 4px;
}
.fp-nums .a { color: var(--ok); }
.fp-nums .d { color: var(--err); }
.fp-ver {
  color: var(--faint);
  font-size: 10px;
}
.fp-rev {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 12px;
  color: var(--muted);
  opacity: 0;
  transition: opacity .14s var(--ease), color .14s var(--ease), background .14s var(--ease);
}
.fp-row:hover .fp-rev,
.fp-item.open > .fp-row .fp-rev { opacity: 1; }
.fp-rev:hover {
  color: var(--accent);
  background: var(--accent-soft-2);
}

.fp-rule {
  height: 1px;
  margin: 0 18px;
  background: var(--line-2);
}

/* Flush Embedded Diff */
.fp-diff {
  min-width: 0;
  background: var(--surface-2);
  padding: 5px 0 9px;
  border-bottom: 1px solid var(--line);
}
.fp-diff-scroll {
  display: block;
  width: 100%;
  overflow-x: auto;
  overflow-y: auto;
  max-height: 230px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.6;
}
.fp-diff-scroll::-webkit-scrollbar { width: 6px; height: 6px; }
.fp-diff-scroll::-webkit-scrollbar-track { background: transparent; }
.fp-diff-scroll::-webkit-scrollbar-thumb { background: var(--line); border-radius: 6px; }
.fp-diff-scroll:hover::-webkit-scrollbar-thumb {
  background: var(--scroll);
}
.fp-diff-scroll::-webkit-scrollbar-thumb:hover {
  background: var(--muted);
}

.fp-dh {
  padding: 2px 18px;
  color: var(--faint);
  font-size: 9.5px;
}
.fp-dl {
  display: flex;
  min-height: 17px;
  padding: 0 18px;
  white-space: pre;
  min-width: max-content;
}
.fp-dl.add { background: var(--ok-soft); }
.fp-dl.del { background: var(--err-soft); }
.fp-dl-sign {
  width: 14px;
  flex: 0 0 14px;
  user-select: none;
  color: var(--faint);
}
.fp-dl.add .fp-dl-sign { color: var(--ok); }
.fp-dl.del .fp-dl-sign { color: var(--err); }
.fp-dl-txt { color: var(--ink-2); }
.fp-dl.add .fp-dl-txt { color: var(--ink); }

.fp-diff-empty {
  padding: 6px 18px;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--faint);
}

/* Empty State */
.fp-empty {
  padding: 44px 24px;
  text-align: center;
}
.fp-empty-ring {
  width: 28px;
  height: 28px;
  margin: 0 auto 12px;
  border-radius: 50%;
  border: 1px dashed var(--line-strong);
}
.fp-empty-title {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 500;
  color: var(--ink);
}
.fp-empty-sub {
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--muted);
}

/* 4. Bottom Margin Seal (Whitelisted Paths) */
.fp-scope {
  margin: auto -12px -12px;
  position: sticky;
  bottom: -12px;
  z-index: 4;
  border-top: 1px solid var(--line);
  background: var(--surface);
}

.fp-scope-bar {
  width: 100%;
  padding: 10px 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  transition: background .15s var(--ease);
}
.fp-scope-bar:hover { background: var(--surface-2); }

.fp-scope-left {
  display: flex;
  align-items: center;
  gap: 8px;
}
.fp-scope-left b {
  color: var(--ink);
  font-weight: 600;
}
.fp-scope-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--ok);
}
.fp-scope-dot.warn { background: var(--accent); }

.fp-scope-sheet {
  padding: 2px 18px 14px;
  border-top: 1px solid var(--line-2);
  background: var(--surface-2);
}

.fp-root-empty {
  padding: 8px 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--faint);
}

.fp-root-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 0;
  border-bottom: 1px solid var(--line-2);
  font-family: var(--font-mono);
  font-size: 10.5px;
}
.fp-root-path {
  color: var(--ink-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.fp-root-acts {
  display: flex;
  gap: 8px;
  flex: 0 0 auto;
}
.fp-root-btn {
  color: var(--faint);
  font-size: 10.5px;
}
.fp-root-btn:hover { color: var(--ink); }
.fp-root-btn.del:hover { color: var(--err); }

.fp-rej-note {
  margin-top: 7px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--accent);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.fp-rej-note span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fp-rej-note button {
  flex: 0 0 auto;
  text-decoration: underline;
}

.fp-root-input {
  margin-top: 9px;
  display: flex;
  align-items: center;
  gap: 8px;
  border-bottom: 1px solid var(--line-strong);
  padding-bottom: 4px;
}
.fp-root-input input {
  flex: 1 1 auto;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--ink);
}
.fp-root-input input::placeholder { color: var(--faint); }
.fp-root-add {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  color: var(--accent);
}
</style>
