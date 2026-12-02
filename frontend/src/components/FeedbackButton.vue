<template>
  <div ref="wrapRef" class="fb-wrap">
    <button
      ref="btnRef"
      type="button"
      class="icon-btn tip"
      :class="{ on: open }"
      :data-tip="open ? undefined : 'Issues & feedback'"
      aria-label="Issues & feedback"
      :aria-expanded="open"
      @click="toggle"
    >
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
        <line x1="12" y1="8.5" x2="12" y2="12.5" />
        <circle cx="12" cy="15.5" r="0.7" fill="currentColor" stroke="none" />
      </svg>
    </button>

    <!-- Teleported out of .orbital so backdrop-filter blurs the workspace behind it -->
    <Teleport to="body">
      <div
        ref="popRef"
        class="fb-pop"
        :class="{ open }"
        :style="popStyle"
        role="dialog"
        aria-label="Issues and feedback"
      >
        <div class="fb-head">
          <span class="fb-title">Issues &amp; Feedback</span>
        </div>
        <p class="fb-desc">
          Open the GitHub create-issue page in your default browser to report a bug or share a suggestion?
        </p>
        <div class="fb-actions">
          <button type="button" class="btn btn-ghost btn-sm" @click="open = false">Cancel</button>
          <button type="button" class="btn btn-primary btn-sm" @click="confirmOpen">Open GitHub</button>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { openExternalUrl } from '../data/wire'

const GITHUB_ISSUE_URL = 'https://github.com/5235aa-web/pebbleagent/issues/new'

const open = ref(false)
const wrapRef = ref<HTMLElement | null>(null)
const btnRef = ref<HTMLElement | null>(null)
const popRef = ref<HTMLElement | null>(null)
const popStyle = ref<{ top: string; right: string }>({ top: '56px', right: '16px' })

function updatePosition(): void {
  const el = btnRef.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  popStyle.value = {
    top: `${Math.round(rect.bottom + 10)}px`,
    right: `${Math.max(12, Math.round(window.innerWidth - rect.right))}px`
  }
}

function toggle(): void {
  if (!open.value) updatePosition()
  open.value = !open.value
}

function onDocClick(e: MouseEvent): void {
  if (!open.value) return
  const target = e.target as Node | null
  if (!target) return
  if (wrapRef.value?.contains(target) || popRef.value?.contains(target)) return
  open.value = false
}

function onDocKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && open.value) open.value = false
}

function onResize(): void {
  if (open.value) updatePosition()
}

async function confirmOpen(): Promise<void> {
  open.value = false
  await openExternalUrl(GITHUB_ISSUE_URL)
}

function onExternalOpen(): void {
  /* Defer past the current click bubble (e.g. CommandPalette item click) so
     onDocClick does not immediately dismiss the popover on the same event. */
  window.setTimeout(() => {
    updatePosition()
    open.value = true
  }, 0)
}

onMounted(() => {
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onDocKeydown)
  window.addEventListener('resize', onResize)
  window.addEventListener('pebble:open-feedback', onExternalOpen)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onDocKeydown)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('pebble:open-feedback', onExternalOpen)
})
</script>

<style scoped>
.fb-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}

.fb-pop {
  position: fixed;
  width: 272px;
  padding: 13px 14px;
  border-radius: var(--r-md);
  background: var(--glass);
  backdrop-filter: blur(22px) saturate(1.4);
  -webkit-backdrop-filter: blur(22px) saturate(1.4);
  border: 1px solid var(--line);
  box-shadow: var(--shadow-pop);
  opacity: 0;
  transform: translateY(-6px) scale(.97);
  transform-origin: top right;
  pointer-events: none;
  transition: opacity .2s var(--ease), transform .24s var(--ease-spring);
  z-index: 255;
}

.fb-pop.open {
  opacity: 1;
  transform: translateY(0) scale(1);
  pointer-events: auto;
}

.fb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 7px;
}

.fb-title {
  font-size: 12px;
  font-weight: 650;
  color: var(--ink);
}

.fb-desc {
  margin: 0 0 12px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--muted);
}

.fb-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}
</style>
