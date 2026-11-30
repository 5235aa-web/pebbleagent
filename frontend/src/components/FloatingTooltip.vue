<template>
  <Teleport to="body">
    <div
      v-if="visible && text"
      ref="tipEl"
      class="ftip"
      :class="{ 'is-below': below }"
      :style="posStyle"
      role="tooltip"
    >{{ text }}</div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

const visible = ref(false)
const text = ref('')
const below = ref(false)
const x = ref(0)
const y = ref(0)
const tipEl = ref<HTMLElement | null>(null)

let activeTarget: HTMLElement | null = null
let showTimer: number | null = null

const posStyle = computed(() => ({
  left: `${x.value}px`,
  top: `${y.value}px`
}))

function clearTimer() {
  if (showTimer !== null) {
    window.clearTimeout(showTimer)
    showTimer = null
  }
}

function hide() {
  clearTimer()
  activeTarget = null
  visible.value = false
}

function place(target: HTMLElement) {
  const rect = target.getBoundingClientRect()
  const el = tipEl.value
  const margin = 10
  const gap = 8
  const tipW = el ? el.offsetWidth : 120
  const tipH = el ? el.offsetHeight : 24

  let left = rect.left + rect.width / 2 - tipW / 2
  left = Math.max(margin, Math.min(left, window.innerWidth - tipW - margin))

  const canPlaceAbove = rect.top - tipH - gap >= margin
  below.value = !canPlaceAbove
  const top = canPlaceAbove
    ? rect.top - tipH - gap
    : Math.min(rect.bottom + gap, window.innerHeight - tipH - margin)

  x.value = Math.round(left)
  y.value = Math.round(Math.max(margin, top))
}

function showFor(target: HTMLElement) {
  const raw = (target.getAttribute('data-ftip') || '').trim()
  if (!raw) {
    hide()
    return
  }
  activeTarget = target
  text.value = raw
  visible.value = true
  void nextTick(() => {
    if (activeTarget === target && visible.value) place(target)
  })
}

function onPointerOver(ev: MouseEvent) {
  const el = (ev.target as HTMLElement | null)?.closest('[data-ftip]') as HTMLElement | null
  if (!el) {
    if (activeTarget) hide()
    return
  }
  if (el === activeTarget && visible.value) return
  clearTimer()
  activeTarget = el
  showTimer = window.setTimeout(() => {
    showTimer = null
    if (activeTarget === el && document.contains(el)) showFor(el)
  }, 110)
}

function onPointerOut(ev: MouseEvent) {
  if (!activeTarget) return
  const related = ev.relatedTarget as HTMLElement | null
  if (related && activeTarget.contains(related)) return
  const next = related?.closest('[data-ftip]') as HTMLElement | null
  if (next === activeTarget) return
  hide()
}

function onFocusIn(ev: FocusEvent) {
  const el = (ev.target as HTMLElement | null)?.closest('[data-ftip]') as HTMLElement | null
  if (!el) return
  clearTimer()
  showFor(el)
}

function onFocusOut() {
  hide()
}

onMounted(() => {
  document.addEventListener('mouseover', onPointerOver, true)
  document.addEventListener('mouseout', onPointerOut, true)
  document.addEventListener('focusin', onFocusIn, true)
  document.addEventListener('focusout', onFocusOut, true)
  document.addEventListener('pointerdown', hide, true)
  window.addEventListener('scroll', hide, true)
  window.addEventListener('resize', hide)
})

onBeforeUnmount(() => {
  hide()
  document.removeEventListener('mouseover', onPointerOver, true)
  document.removeEventListener('mouseout', onPointerOut, true)
  document.removeEventListener('focusin', onFocusIn, true)
  document.removeEventListener('focusout', onFocusOut, true)
  document.removeEventListener('pointerdown', hide, true)
  window.removeEventListener('scroll', hide, true)
  window.removeEventListener('resize', hide)
})
</script>
