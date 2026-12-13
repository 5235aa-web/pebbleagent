#!/usr/bin/env node
/* Subagent model binding store: defaults, wire hydration, custom provider mapping, reset to inherit.

   Run: node --experimental-transform-types --import ./tests/ts-register.mjs \
          tests/test_subagent_model_store.mjs      (exit 0 = pass)
*/
import assert from 'node:assert/strict'
import {
  applySubagentModelsFromWire,
  defaultSubagentModels,
  llm
} from '../frontend/src/data/panels.ts'

let passed = 0
const failures = []

function check(label, fn) {
  try {
    fn()
    passed++
    console.log(`[PASS] ${label}`)
  } catch (err) {
    failures.push(`${label}: ${err.message.split('\n')[0]}`)
    console.log(`[FAIL] ${label}: ${err.message.split('\n')[0]}`)
  } finally {
    applySubagentModelsFromWire(defaultSubagentModels())
  }
}

check('initial llm.subagentModels defaults to inherit', () => {
  assert.equal(llm.subagentModels.explore.mode, 'inherit')
  assert.equal(llm.subagentModels.explore.model, '')
  assert.equal(llm.subagentModels.explore.ready, true)
  assert.equal(llm.subagentModels.code_review.mode, 'inherit')
  assert.equal(llm.subagentModels.code_review.model, '')
})

check('applySubagentModelsFromWire hydrates custom bindings and unready flags', () => {
  applySubagentModelsFromWire({
    explore: {
      mode: 'custom',
      model: 'deepseek-chat',
      providerId: 'prov-fast',
      providerName: 'FastVendor',
      ready: true
    },
    code_review: {
      mode: 'custom',
      model: 'stale-model',
      providerId: 'prov-dead',
      providerName: 'OldVendor',
      ready: false
    }
  })

  assert.equal(llm.subagentModels.explore.mode, 'custom')
  assert.equal(llm.subagentModels.explore.model, 'deepseek-chat')
  assert.equal(llm.subagentModels.explore.providerId, 'prov-fast')
  assert.equal(llm.subagentModels.explore.providerName, 'FastVendor')
  assert.equal(llm.subagentModels.explore.ready, true)

  assert.equal(llm.subagentModels.code_review.mode, 'custom')
  assert.equal(llm.subagentModels.code_review.model, 'stale-model')
  assert.equal(llm.subagentModels.code_review.ready, false)
})

check('applySubagentModelsFromWire normalizes empty/invalid custom entry back to inherit', () => {
  applySubagentModelsFromWire({
    explore: { mode: 'custom', model: '   ', providerId: 'p1', ready: false },
    code_review: { mode: 'inherit', model: 'leftover', providerId: 'p2' }
  })

  assert.equal(llm.subagentModels.explore.mode, 'inherit')
  assert.equal(llm.subagentModels.explore.model, '')
  assert.equal(llm.subagentModels.explore.providerId, '')
  assert.equal(llm.subagentModels.code_review.mode, 'inherit')
  assert.equal(llm.subagentModels.code_review.model, '')
})

console.log(`\nRESULT: PASS=${passed} FAIL=${failures.length}`)
if (failures.length) process.exit(1)
