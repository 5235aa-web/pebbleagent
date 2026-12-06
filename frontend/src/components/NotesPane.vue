<template>
  <div ref="paneEl" class="dr-pane notes-pane" data-pane="notes" data-live="1">
    <!-- 01. Quick Notes -->
    <section class="nt-sec">
      <div class="nt-head">
        <div class="nt-title">
          <span class="nt-num">01</span>
          <span class="nt-name">quick notes</span>
        </div>
        <span class="nt-scope">click → composer{{ notes.quick.length ? ` · ${notes.quick.length}` : '' }}</span>
      </div>

      <div v-if="notes.quick.length" class="nt-qlist">
        <div
          v-for="(n, i) in notes.quick"
          :key="i"
          class="nt-qrow"
          :class="{ flash: flashIdx === i }"
          role="button"
          tabindex="0"
          @click="inject(n.text, i)"
          @keydown.enter.prevent="inject(n.text, i)"
          @keydown.space.prevent="inject(n.text, i)"
        >
          <div class="nt-qtext">{{ n.text }}</div>
          <span class="nt-qins">{{ flashIdx === i ? '✓' : '↳' }}</span>
          <button
            type="button"
            class="nt-qdel"
            aria-label="Remove note"
            @click.stop="removeQuickNote(i)"
          >
            <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>
      </div>

      <div class="nt-qnew">
        <textarea
          rows="2"
          v-model="draft"
          placeholder="Write a note for this session…"
          @keydown.meta.enter.prevent="save"
          @keydown.ctrl.enter.prevent="save"
        ></textarea>
        <div class="nt-qnew-foot">
          <button
            type="button"
            class="nt-pill-save"
            :class="{ ready: Boolean(draft.trim()) }"
            @click="save"
          >Save</button>
        </div>
      </div>
    </section>

    <!-- 02. User Note -->
    <section class="nt-sec">
      <div class="nt-head">
        <div class="nt-title">
          <span class="nt-num">02</span>
          <span class="nt-name">user note</span>
        </div>
        <div class="nt-head-right">
          <span v-if="userSavedFlash" class="nt-saved">Saved ✓</span>
          <button
            v-else-if="userDirty"
            type="button"
            class="nt-action-link accent"
            @mousedown.prevent="commitUserEdit(true)"
          >Save</button>
          <span class="nt-scope">sent every turn</span>
        </div>
      </div>

      <div class="nt-margin" :class="{ active: Boolean(userDraft.trim()) }">
        <textarea
          id="userNoteEditor"
          ref="userNoteEl"
          class="nt-live-ta nt-user-ta"
          rows="1"
          :value="userDraft"
          placeholder="No user note yet…"
          @focus="onUserFocus"
          @input="onUserInput"
          @blur="onUserBlur"
          @keydown.meta.enter.prevent="commitUserEdit(true)"
          @keydown.ctrl.enter.prevent="commitUserEdit(true)"
          @keydown.esc.prevent="cancelUserEdit"
        ></textarea>
      </div>
    </section>

    <!-- 03. Personal Notebook -->
    <section class="nt-sec nt-sec-last">
      <div class="nt-head">
        <div class="nt-title">
          <span class="nt-num">03</span>
          <span class="nt-name">personal notebook</span>
        </div>
        <button type="button" class="nt-action-link" @click="addThought" aria-label="Add thought">+ add thought</button>
      </div>

      <div v-if="notes.notebook.length" class="nt-rail">
        <article
          v-for="e in notes.notebook"
          :key="e.id"
          class="nt-entry"
        >
          <div class="nt-emeta">
            <time class="nt-etime">{{ e.time }}</time>
            <div class="nt-etools" :class="{ visible: isEntryDirty(e) || savedEntryId === e.id }">
              <span v-if="savedEntryId === e.id" class="nt-saved">Saved ✓</span>
              <button
                v-else-if="isEntryDirty(e)"
                type="button"
                class="nt-action-link accent"
                @mousedown.prevent="commitEntry(e.id, true)"
              >Save</button>
              <button
                type="button"
                class="nt-ic del"
                aria-label="Delete entry"
                @mousedown.prevent="removeEntry(e.id)"
              >
                <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4">
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </svg>
              </button>
            </div>
          </div>

          <textarea
            :ref="el => setEntryRef(e.id, el)"
            class="nt-live-ta"
            rows="1"
            :value="entryDraft(e)"
            placeholder="Write a thought…"
            @focus="focusedEntryId = e.id"
            @input="onEntryInput(e.id, $event)"
            @blur="onEntryBlur(e.id)"
            @keydown.meta.enter.prevent="commitEntry(e.id, true)"
            @keydown.ctrl.enter.prevent="commitEntry(e.id, true)"
            @keydown.esc.prevent="cancelEntry(e.id)"
          ></textarea>
        </article>
      </div>
      <div v-else class="nt-empty">
        no entries · thoughts kept here stay on this machine and are never sent to a model
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch, type ComponentPublicInstance } from 'vue'
import { notes, type NotebookEntry } from '../data/panels'
import {
  addNotebookEntry,
  addQuickNote,
  appendToComposer,
  removeNotebookEntry,
  removeQuickNote,
  saveNotebookEntry,
  saveUsernote
} from '../data/wire'

const draft = ref('')
const flashIdx = ref(-1)
let flashTimer: number | null = null

const paneEl = ref<HTMLElement | null>(null)
let resizeObserver: ResizeObserver | null = null

/* ---- user note (always inline, auto-height, saves on blur / Ctrl+Enter) ---- */
const userNoteEl = ref<HTMLTextAreaElement | null>(null)
const userDraft = ref(notes.usernote)
const userFocused = ref(false)
const userSavedFlash = ref(false)
let userSavedTimer: number | null = null
const userDirty = computed(() => userDraft.value.trim() !== notes.usernote)

/* ---- personal notebook (always inline, auto-height, saves on blur / Ctrl+Enter) ---- */
const entryDrafts = reactive<Record<string, string>>({})
const entryRefs = new Map<string, HTMLTextAreaElement>()
const focusedEntryId = ref('')
const savedEntryId = ref('')
let entrySavedTimer: number | null = null

function resizeEl(el: HTMLTextAreaElement | null): void {
  if (!el || el.clientWidth === 0) return
  const scroller = el.closest('.dr-content') as HTMLElement | null
  const prevTop = scroller ? scroller.scrollTop : 0
  el.style.height = 'auto'
  el.style.height = `${Math.max(el.scrollHeight, 20)}px`
  if (scroller && scroller.scrollTop !== prevTop) scroller.scrollTop = prevTop
}

function resizeAll(): void {
  resizeEl(userNoteEl.value)
  for (const el of entryRefs.values()) resizeEl(el)
}

function setEntryRef(id: string, raw: Element | ComponentPublicInstance | null): void {
  const el = raw instanceof HTMLTextAreaElement ? raw : null
  if (el) {
    entryRefs.set(id, el)
    void nextTick(() => resizeEl(el))
  } else {
    entryRefs.delete(id)
  }
}

watch(
  () => notes.usernote,
  val => {
    if (!userFocused.value) {
      userDraft.value = val
      void nextTick(() => resizeEl(userNoteEl.value))
    }
  }
)

watch(
  () => notes.notebook.map(e => `${e.id}\0${e.text}`),
  () => {
    const alive = new Set<string>()
    for (const e of notes.notebook) {
      alive.add(e.id)
      if (focusedEntryId.value !== e.id) {
        entryDrafts[e.id] = e.text
      }
    }
    for (const id of Object.keys(entryDrafts)) {
      if (!alive.has(id)) delete entryDrafts[id]
    }
    void nextTick(resizeAll)
  },
  { immediate: true }
)

onMounted(() => {
  void nextTick(resizeAll)
  if (paneEl.value && typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => resizeAll())
    resizeObserver.observe(paneEl.value)
  }
})

/** A note is a fragment, not a message: clicking one drops it into the composer
    and the reader decides when it is ready to send. */
function inject(text: string, idx: number): void {
  appendToComposer(text)
  flashIdx.value = idx
  if (flashTimer !== null) window.clearTimeout(flashTimer)
  flashTimer = window.setTimeout(() => {
    if (flashIdx.value === idx) flashIdx.value = -1
    flashTimer = null
  }, 600)
}

function save(): void {
  const body = draft.value.trim()
  if (!body) return
  addQuickNote(body)
  draft.value = ''
}

function flashUserSaved(): void {
  userSavedFlash.value = true
  if (userSavedTimer !== null) window.clearTimeout(userSavedTimer)
  userSavedTimer = window.setTimeout(() => {
    userSavedFlash.value = false
    userSavedTimer = null
  }, 1500)
}

function onUserFocus(): void {
  userFocused.value = true
}

function onUserInput(ev: Event): void {
  const el = ev.target as HTMLTextAreaElement
  userDraft.value = el.value
  resizeEl(el)
}

function commitUserEdit(blurAfter = false): void {
  const next = userDraft.value.trim()
  if (next !== notes.usernote) {
    saveUsernote(next)
    userDraft.value = next
    flashUserSaved()
    void nextTick(() => resizeEl(userNoteEl.value))
  } else {
    userDraft.value = notes.usernote
  }
  if (blurAfter) userNoteEl.value?.blur()
}

function onUserBlur(): void {
  userFocused.value = false
  commitUserEdit(false)
}

function cancelUserEdit(): void {
  userDraft.value = notes.usernote
  void nextTick(() => resizeEl(userNoteEl.value))
  userNoteEl.value?.blur()
}

/* ---- personal notebook ---- */

function entryDraft(e: NotebookEntry): string {
  return e.id in entryDrafts ? entryDrafts[e.id] : e.text
}

function isEntryDirty(e: NotebookEntry): boolean {
  const cur = entryDraft(e).trim()
  return cur !== e.text.trim()
}

function flashEntrySaved(id: string): void {
  savedEntryId.value = id
  if (entrySavedTimer !== null) window.clearTimeout(entrySavedTimer)
  entrySavedTimer = window.setTimeout(() => {
    if (savedEntryId.value === id) savedEntryId.value = ''
    entrySavedTimer = null
  }, 1500)
}

function addThought(): void {
  const id = addNotebookEntry()
  entryDrafts[id] = ''
  focusedEntryId.value = id
  void nextTick(() => {
    const el = entryRefs.get(id)
    if (!el) return
    resizeEl(el)
    el.focus()
  })
}

function onEntryInput(id: string, ev: Event): void {
  const el = ev.target as HTMLTextAreaElement
  entryDrafts[id] = el.value
  resizeEl(el)
}

function commitEntry(id: string, blurAfter = false): void {
  const entry = notes.notebook.find(e => e.id === id)
  if (!entry) return
  const raw = id in entryDrafts ? entryDrafts[id] : entry.text
  const trimmed = raw.trim()
  if (!trimmed) {
    if (focusedEntryId.value === id) focusedEntryId.value = ''
    delete entryDrafts[id]
    saveNotebookEntry(id, '')
    return
  }
  if (trimmed !== entry.text.trim()) {
    saveNotebookEntry(id, trimmed)
    entryDrafts[id] = trimmed
    flashEntrySaved(id)
    void nextTick(() => resizeEl(entryRefs.get(id) ?? null))
  } else {
    entryDrafts[id] = entry.text
  }
  if (blurAfter) entryRefs.get(id)?.blur()
}

function onEntryBlur(id: string): void {
  if (focusedEntryId.value === id) focusedEntryId.value = ''
  commitEntry(id, false)
}

function cancelEntry(id: string): void {
  const entry = notes.notebook.find(e => e.id === id)
  if (!entry) return
  if (!entry.text.trim()) {
    if (focusedEntryId.value === id) focusedEntryId.value = ''
    delete entryDrafts[id]
    removeNotebookEntry(id)
    return
  }
  entryDrafts[id] = entry.text
  void nextTick(() => resizeEl(entryRefs.get(id) ?? null))
  entryRefs.get(id)?.blur()
}

function removeEntry(id: string): void {
  if (focusedEntryId.value === id) focusedEntryId.value = ''
  if (savedEntryId.value === id) savedEntryId.value = ''
  delete entryDrafts[id]
  removeNotebookEntry(id)
}

onBeforeUnmount(() => {
  if (userDirty.value) saveUsernote(userDraft.value.trim())
  for (const e of [...notes.notebook]) {
    if (isEntryDirty(e)) saveNotebookEntry(e.id, entryDraft(e))
  }
  if (resizeObserver) {
    resizeObserver.disconnect()
    resizeObserver = null
  }
  if (flashTimer !== null) window.clearTimeout(flashTimer)
  if (userSavedTimer !== null) window.clearTimeout(userSavedTimer)
  if (entrySavedTimer !== null) window.clearTimeout(entrySavedTimer)
})
</script>

<style scoped>
/* Full-bleed open-paper layout inside .dr-content (12px padding) */
.notes-pane.on {
  display: flex;
  flex-direction: column;
  margin: -12px;
  min-height: calc(100% + 24px);
}

.nt-sec {
  padding: 15px 18px;
  border-bottom: 1px solid var(--line);
}
.nt-sec-last {
  border-bottom: none;
  flex: 1 0 auto;
}

.nt-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.nt-title {
  display: inline-flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}

.nt-head-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.nt-num {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--accent);
  font-weight: 600;
  letter-spacing: .04em;
}

.nt-name {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--muted);
}

.nt-scope {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--faint);
  flex: none;
}

.nt-action-link {
  background: none;
  border: 0;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  padding: 2px 7px;
  border-radius: 4px;
  cursor: pointer;
  transition: color .15s var(--ease), background .15s var(--ease);
}
.nt-action-link:hover {
  color: var(--ink);
  background: var(--surface-2);
}
.nt-action-link.accent {
  color: var(--accent);
  font-weight: 600;
}
.nt-action-link.accent:hover {
  background: var(--accent-soft-2);
}

.nt-saved {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--ok);
}

/* ============================================================
   01. QUICK NOTES
   ============================================================ */
.nt-qlist {
  border-top: 1px solid var(--line);
}

.nt-qrow {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 4px;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  transition: background .14s var(--ease), padding-left .16s var(--ease);
}
.nt-qrow::before {
  content: "";
  position: absolute;
  left: 0;
  top: 5px;
  bottom: 5px;
  width: 2px;
  border-radius: 2px;
  background: var(--accent);
  opacity: 0;
  transform: scaleY(.5);
  transition: opacity .15s var(--ease), transform .16s var(--ease);
}
.nt-qrow:hover {
  background: var(--surface-2);
  padding-left: 8px;
}
.nt-qrow:hover::before {
  opacity: 1;
  transform: scaleY(1);
}
.nt-qrow.flash {
  background: var(--ok-soft);
}
.nt-qrow:focus-visible {
  outline: none;
  background: var(--accent-soft-2);
}

.nt-qtext {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--ink);
  word-break: break-word;
}

.nt-qins {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--accent);
  opacity: 0;
  line-height: 1.75;
  transition: opacity .14s var(--ease);
  flex: none;
}
.nt-qrow:hover .nt-qins { opacity: .85; }
.nt-qrow.flash .nt-qins { opacity: 1; color: var(--ok); }

.nt-qdel {
  width: 18px;
  height: 18px;
  margin-top: 1px;
  background: none;
  border: 0;
  border-radius: 4px;
  display: inline-grid;
  place-items: center;
  color: var(--faint);
  opacity: 0;
  flex: none;
  cursor: pointer;
  transition: opacity .14s var(--ease), color .14s var(--ease), background .14s var(--ease);
}
.nt-qrow:hover .nt-qdel { opacity: 1; }
.nt-qdel:hover {
  color: var(--err);
  background: var(--err-soft);
}

.nt-qnew {
  margin-top: 9px;
  padding-bottom: 6px;
  border-bottom: 1px dashed var(--line-strong);
  transition: border-color .16s var(--ease);
}
.nt-qnew:focus-within {
  border-bottom-style: solid;
  border-bottom-color: var(--accent);
}
.nt-qnew textarea {
  width: 100%;
  background: none;
  border: 0;
  padding: 0;
  outline: none;
  resize: none;
  font: inherit;
  font-size: 12px;
  line-height: 1.55;
  color: var(--ink);
}
.nt-qnew textarea::placeholder {
  color: var(--faint);
}
.nt-qnew-foot {
  margin-top: 4px;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  min-height: 20px;
}

.nt-pill-save {
  border: 0;
  font-family: var(--font-sans);
  font-size: 10.5px;
  font-weight: 500;
  padding: 2.5px 11px;
  border-radius: 999px;
  background: var(--ink);
  color: var(--surface);
  opacity: .28;
  cursor: pointer;
  transition: opacity .15s var(--ease), background .15s var(--ease), color .15s var(--ease);
}
.nt-pill-save.ready {
  opacity: 1;
  background: var(--accent);
  color: var(--accent-ink);
}
.nt-pill-save.ready:hover { filter: brightness(1.06); }

/* ============================================================
   02. USER NOTE — Book Margin Rule
   ============================================================ */
.nt-margin {
  padding-left: 12px;
  border-left: 2px solid var(--line-strong);
  transition: border-color .2s var(--ease);
}
.nt-margin.active {
  border-left-color: color-mix(in srgb, var(--accent) 40%, transparent);
}
.nt-margin:focus-within {
  border-left-color: var(--accent);
}

.nt-live-ta {
  display: block;
  width: 100%;
  box-sizing: border-box;
  background: none;
  border: 0;
  padding: 0;
  margin: 0;
  outline: none;
  resize: none;
  overflow: hidden;
  font: inherit;
  font-size: 12px;
  line-height: 1.65;
  color: var(--ink);
  word-break: break-word;
}
.nt-live-ta::placeholder {
  color: var(--faint);
  font-style: italic;
}

.nt-user-ta {
  color: var(--ink-2);
}
.nt-user-ta:focus {
  color: var(--ink);
}

/* ============================================================
   03. PERSONAL NOTEBOOK — Ink Timeline
   ============================================================ */
.nt-rail {
  position: relative;
  padding-left: 15px;
}
.nt-rail::before {
  content: "";
  position: absolute;
  left: 3px;
  top: 7px;
  bottom: 7px;
  width: 1px;
  background: var(--line-strong);
}

.nt-entry {
  position: relative;
  padding: 0 0 12px;
}
.nt-entry + .nt-entry {
  padding-top: 11px;
  border-top: 1px solid var(--line);
}
.nt-entry:last-child { padding-bottom: 2px; }

.nt-entry::before {
  content: "";
  position: absolute;
  left: -14.5px;
  top: 6px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--surface);
  border: 1.5px solid var(--muted);
  transition: border-color .16s var(--ease), background .16s var(--ease), transform .16s var(--ease);
}
.nt-entry + .nt-entry::before { top: 17px; }
.nt-entry:hover::before,
.nt-entry:focus-within::before {
  border-color: var(--accent);
  background: var(--accent);
  transform: scale(1.15);
}

.nt-emeta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 18px;
  margin-bottom: 2px;
}

.nt-etime {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--faint);
  font-variant-numeric: tabular-nums;
}

.nt-etools {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  opacity: 0;
  transition: opacity .15s var(--ease);
}
.nt-entry:hover .nt-etools,
.nt-entry:focus-within .nt-etools,
.nt-etools.visible { opacity: 1; }

.nt-ic {
  width: 20px;
  height: 20px;
  background: none;
  border: 0;
  border-radius: 4px;
  display: inline-grid;
  place-items: center;
  color: var(--muted);
  cursor: pointer;
  transition: color .14s var(--ease), background .14s var(--ease);
}
.nt-ic:hover {
  color: var(--ink);
  background: var(--surface-2);
}
.nt-ic.del:hover {
  color: var(--err);
  background: var(--err-soft);
}

.nt-empty {
  padding: 6px 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.55;
  color: var(--faint);
  font-style: italic;
}
</style>
