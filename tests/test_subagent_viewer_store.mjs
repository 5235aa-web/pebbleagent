#!/usr/bin/env node
/* Subagent viewer reactive store: event streaming, chunk merging, session isolation, history hydration.

   Run: node --experimental-transform-types --import ./tests/ts-register.mjs \
          tests/test_subagent_viewer_store.mjs      (exit 0 = pass)
*/
import assert from 'node:assert/strict'
import { groupMessageSegments } from '../frontend/src/data/blocks.ts'
import { streamState } from '../frontend/src/data/stream.ts'
import {
  subagentState,
  onSubagentEvent,
  loadSubagentHistory,
  openSubagentViewer,
  closeSubagentViewer,
  toggleSubagentViewer,
  findSubagentRun,
  runningSubagentCount,
  resetSubagentState,
  removeSubagentRun,
  setSubagentStopping,
  clearSubagentStopping
} from '../frontend/src/data/subagentViewer.ts'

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
    resetSubagentState()
    streamState.sessionId = null
  }
}

check('initial subagentState is closed and empty', () => {
  assert.equal(subagentState.open, false)
  assert.equal(subagentState.activeRunId, null)
  assert.deepEqual(subagentState.runs, [])
  assert.equal(runningSubagentCount(), 0)
})

check('onSubagentEvent tracks start, merged chunks, tool upsert, and complete', () => {
  streamState.sessionId = 's1'
  onSubagentEvent({
    session_id: 's1',
    subagent_id: 'explore_a',
    parent_tool_call_id: 'tc_parent_1',
    agent: 'explore',
    task: 'Find auth flow',
    model: 'fast-model',
    step_type: 'start',
    status: 'running'
  })
  assert.equal(runningSubagentCount(), 1)

  onSubagentEvent({ session_id: 's1', subagent_id: 'explore_a', step_type: 'thinking', content: 'Step ', iteration: 1 })
  onSubagentEvent({ session_id: 's1', subagent_id: 'explore_a', step_type: 'thinking', content: 'one', iteration: 1 })
  onSubagentEvent({
    session_id: 's1', subagent_id: 'explore_a', step_type: 'tool',
    tool_call_id: 't1', tool_name: 'grep', tool_status: 'running', input: '{"pattern":"auth"}', iteration: 1
  })
  onSubagentEvent({
    session_id: 's1', subagent_id: 'explore_a', step_type: 'tool',
    tool_call_id: 't1', tool_name: 'grep', tool_status: 'completed', output: 'auth.py', duration: 42, iteration: 1
  })
  onSubagentEvent({ session_id: 's1', subagent_id: 'explore_a', step_type: 'text', content: 'Found in auth.py', iteration: 2 })
  onSubagentEvent({
    session_id: 's1', subagent_id: 'explore_a', step_type: 'complete', status: 'completed',
    summary: 'Found in auth.py', iterations: 2, duration: 1.25, input_tokens: 100, output_tokens: 20
  })

  assert.equal(runningSubagentCount(), 0)
  const run = findSubagentRun('tc_parent_1')
  assert.ok(run)
  assert.equal(run.subagentId, 'explore_a')
  assert.equal(run.status, 'completed')
  assert.equal(run.steps.length, 3)
  assert.equal(run.steps[0].kind, 'thinking')
  assert.equal(run.steps[0].content, 'Step one')
  assert.equal(run.steps[1].kind, 'tool')
  assert.equal(run.steps[1].toolStatus, 'completed')
  assert.equal(run.steps[1].output, 'auth.py')
  assert.equal(run.steps[2].kind, 'text')
})

check('onSubagentEvent ignores events belonging to another session', () => {
  streamState.sessionId = 's1'
  onSubagentEvent({
    session_id: 's2',
    subagent_id: 'explore_other',
    step_type: 'start',
    status: 'running'
  })
  assert.equal(subagentState.runs.length, 0)
})

check('openSubagentViewer selects matching run by parentToolCallId and toggles cleanly', () => {
  streamState.sessionId = 's1'
  onSubagentEvent({ session_id: 's1', subagent_id: 'r1', parent_tool_call_id: 'pt1', step_type: 'start', status: 'running' })
  onSubagentEvent({ session_id: 's1', subagent_id: 'r2', parent_tool_call_id: 'pt2', step_type: 'start', status: 'running' })
  openSubagentViewer('pt1')
  assert.equal(subagentState.open, true)
  assert.equal(subagentState.activeRunId, 'r1')
  toggleSubagentViewer()
  assert.equal(subagentState.open, false)
  closeSubagentViewer()
  assert.equal(subagentState.open, false)
})

check('loadSubagentHistory hydrates stored runs without overwriting live running run', () => {
  streamState.sessionId = 's1'
  onSubagentEvent({ session_id: 's1', subagent_id: 'live_1', step_type: 'start', status: 'running', task: 'Live task' })
  loadSubagentHistory([
    {
      subagent_id: 'old_1',
      parent_tool_call_id: 'pt_old',
      agent: 'code_review',
      task: 'Old review',
      status: 'completed',
      summary: 'APPROVE',
      steps: [{ kind: 'tool', tool_call_id: 'x1', tool_name: 'git_diff', tool_status: 'completed', output: 'diff' }],
      timestamp: 100
    },
    {
      subagent_id: 'live_1',
      status: 'completed',
      summary: 'stale'
    }
  ])
  assert.equal(subagentState.runs.length, 2)
  assert.equal(subagentState.runs[0].subagentId, 'old_1')
  assert.equal(subagentState.runs[0].steps[0].toolName, 'git_diff')
  assert.equal(subagentState.runs[1].status, 'running')
})

check('groupMessageSegments extracts subagent tool calls into standalone subagent segments', () => {
  const segs = groupMessageSegments([
    { kind: 'thinking', id: 'th1', text: 'Need to locate files' },
    {
      kind: 'tool',
      id: 'tl1',
      call: { id: 'c_sub', name: 'subagent', arg: '{"agent":"explore","task":"Check auth"}', status: 'running' }
    },
    { kind: 'raw', id: 'rw1', paras: ['Done.'], caret: false }
  ], true)
  assert.equal(segs.length, 3)
  assert.equal(segs[0].kind, 'process')
  assert.equal(segs[1].kind, 'subagent')
  assert.equal(segs[2].kind, 'prose')
})

check('stopping state clears on complete and marks running inner tools cancelled', () => {
  streamState.sessionId = 's1'
  onSubagentEvent({
    session_id: 's1',
    subagent_id: 'explore_stop',
    parent_tool_call_id: 'tc_stop_1',
    agent: 'explore',
    task: 'Scan files',
    step_type: 'start',
    status: 'running'
  })
  onSubagentEvent({
    session_id: 's1',
    subagent_id: 'explore_stop',
    step_type: 'tool',
    tool_call_id: 'inner_1',
    tool_name: 'read_file',
    tool_status: 'running',
    iteration: 1
  })
  setSubagentStopping('explore_stop', true)
  assert.equal(subagentState.stoppingRunIds.explore_stop, true)

  onSubagentEvent({
    session_id: 's1',
    subagent_id: 'explore_stop',
    step_type: 'complete',
    status: 'cancelled',
    summary: 'Subagent manually cancelled by user.'
  })
  assert.equal(subagentState.stoppingRunIds.explore_stop, undefined)
  assert.equal(subagentState.runs[0].status, 'cancelled')
  assert.equal(subagentState.runs[0].steps[0].toolStatus, 'cancelled')

  setSubagentStopping('explore_stop', true)
  clearSubagentStopping('explore_stop')
  assert.equal(subagentState.stoppingRunIds.explore_stop, undefined)
})

check('removeSubagentRun removes tab and updates activeRunId cleanly', () => {
  streamState.sessionId = 's1'
  onSubagentEvent({ session_id: 's1', subagent_id: 'r1', agent: 'explore', step_type: 'start', status: 'completed' })
  onSubagentEvent({ session_id: 's1', subagent_id: 'r2', agent: 'explore', step_type: 'start', status: 'completed' })
  onSubagentEvent({ session_id: 's1', subagent_id: 'r3', agent: 'code_review', step_type: 'start', status: 'completed' })
  assert.equal(subagentState.activeRunId, 'r3')

  assert.equal(removeSubagentRun('r3'), true)
  assert.equal(subagentState.runs.length, 2)
  assert.equal(subagentState.activeRunId, 'r2')

  assert.equal(removeSubagentRun('r1'), true)
  assert.equal(subagentState.activeRunId, 'r2')

  assert.equal(removeSubagentRun('r2'), true)
  assert.equal(subagentState.runs.length, 0)
  assert.equal(subagentState.activeRunId, null)
  assert.equal(removeSubagentRun('missing'), false)
})

console.log(`\nRESULT: PASS=${passed} FAIL=${failures.length}`)
if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}
