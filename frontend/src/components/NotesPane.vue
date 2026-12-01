<template>
  <div class="dr-pane notes-pane" data-pane="notes" data-live="1">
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
          <span class="nt-scope">sent every turn</span>
          <button
            v-if="!editing"
            type="button"
            class="nt-action-link"
            @click="startUserEdit"
          >Edit</button>
        </div>
      </div>

      <div class="nt-margin" :class="{ active: Boolean(notes.usernote), editing }">
        <div
          v-if="!editing"
          class="nt-user-text"
          :class="{ empty: !notes.usernote }"
          @click="startUserEdit"
        >{{ notes.usernote || 'No user note yet.' }}</div>
        <template v-else>
          <textarea
            id="userNoteEditor"
            class="nt-inline-ta"
            rows="4"
            v-model="usernoteDraft"
            placeholder="Standing instruction prepended to every turn…"
            @keydown.meta.enter.prevent="commitUserEdit"
            @keydown.ctrl.enter.prevent="commitUserEdit"
            @keydown.esc.prevent="cancelUserEdit"
          ></textarea>
          <div class="nt-edit-bar">
            <button type="button" class="nt-btn-ghost" @click="cancelUserEdit">Cancel</button>
            <button type="button" class="nt-btn-primary" @click="commitUserEdit">Save</button>
          </div>
        </template>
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
          :class="{ editing: editingId === e.id }"
        >
          <div class="nt-emeta">
            <time class="nt-etime">{{ e.time }}</time>
            <div v-if="editingId !== e.id" class="nt-etools">
              <button type="button" class="nt-ic" @click="startEdit(e)" aria-label="Edit entry">
                <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M12 20h9" />
                  <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4z" />
                </svg>
              </button>
              <button type="button" class="nt-ic del" @click="removeNotebookEntry(e.id)" aria-label="Delete entry">
                <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4">
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </svg>
              </button>
            </div>
          </div>

          <p v-if="editingId !== e.id" class="nt-etext">{{ e.text }}</p>
          <template v-else>
            <textarea
              id="pnbEditor"
              class="nt-inline-ta"
              rows="4"
              v-model="editDraft"
              placeholder="Write it down while it is still fresh…"
              @keydown.meta.enter.prevent="commitEdit"
              @keydown.ctrl.enter.prevent="commitEdit"
              @keydown.esc.prevent="cancelEdit"
            ></textarea>
            <div class="nt-edit-bar">
              <button type="button" class="nt-btn-ghost" @click="cancelEdit">Cancel</button>
              <button type="button" class="nt-btn-primary" @click="commitEdit">Save</button>
            </div>
          </template>
        </article>
      </div>
      <div v-else class="nt-empty">
        no entries · thoughts kept here stay on this machine and are never sent to a model
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue'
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
const editing = ref(false)
const usernoteDraft = ref('')

const editingId = ref('')
const editDraft = ref('')
const flashIdx = ref(-1)
let flashTimer: number | null = null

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

function startUserEdit(): void {
  usernoteDraft.value = notes.usernote
  editing.value = true
  void nextTick(() => {
    const ta = document.getElementById('userNoteEditor') as HTMLTextAreaElement | null
    if (!ta) return
    ta.focus()
    ta.setSelectionRange(ta.value.length, ta.value.length)
  })
}

function commitUserEdit(): void {
  saveUsernote(usernoteDraft.value.trim())
  editing.value = false
}

function cancelUserEdit(): void {
  editing.value = false
}

/* ---- personal notebook ---- */

function focusEditor(): void {
  void nextTick(() => {
    const ta = document.getElementById('pnbEditor') as HTMLTextAreaElement | null
    if (!ta) return
    ta.focus()
    ta.setSelectionRange(ta.value.length, ta.value.length)
  })
}

function addThought(): void {
  editingId.value = addNotebookEntry()
  editDraft.value = ''
  focusEditor()
}

function startEdit(entry: NotebookEntry): void {
  editingId.value = entry.id
  editDraft.value = entry.text
  focusEditor()
}

function commitEdit(): void {
  const id = editingId.value
  if (!id) return
  saveNotebookEntry(id, editDraft.value)
  editingId.value = ''
  editDraft.value = ''
}

function cancelEdit(): void {
  const id = editingId.value
  if (!id) return
  const entry = notes.notebook.find(e => e.id === id)
  if (entry && !entry.text) removeNotebookEntry(id)
  editingId.value = ''
  editDraft.value = ''
}

onBeforeUnmount(() => {
  if (flashTimer !== null) window.clearTimeout(flashTimer)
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
.nt-margin.editing {
  border-left-color: var(--accent);
}

.nt-user-text {
  font-size: 12px;
  line-height: 1.65;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
  cursor: text;
}
.nt-user-text.empty {
  color: var(--faint);
  font-style: italic;
}

.nt-inline-ta {
  width: 100%;
  background: none;
  border: 0;
  padding: 2px 0;
  outline: none;
  resize: none;
  font: inherit;
  font-size: 12px;
  line-height: 1.65;
  color: var(--ink);
}
.nt-inline-ta::placeholder { color: var(--faint); }

.nt-edit-bar {
  margin-top: 7px;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

.nt-btn-ghost {
  background: none;
  border: 0;
  font-family: var(--font-sans);
  font-size: 10.5px;
  color: var(--muted);
  padding: 3px 9px;
  border-radius: 999px;
  cursor: pointer;
}
.nt-btn-ghost:hover {
  color: var(--ink);
  background: var(--surface-2);
}

.nt-btn-primary {
  border: 0;
  font-family: var(--font-sans);
  font-size: 10.5px;
  font-weight: 500;
  padding: 3.5px 12px;
  border-radius: 999px;
  background: var(--accent);
  color: var(--accent-ink);
  cursor: pointer;
}
.nt-btn-primary:hover { filter: brightness(1.06); }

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
.nt-entry.editing::before {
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
  gap: 2px;
  opacity: 0;
  transition: opacity .15s var(--ease);
}
.nt-entry:hover .nt-etools { opacity: 1; }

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

.nt-etext {
  margin: 0;
  font-size: 12px;
  line-height: 1.65;
  color: var(--ink);
  white-space: pre-wrap;
  word-break: break-word;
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
