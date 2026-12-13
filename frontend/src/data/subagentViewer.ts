import { reactive } from 'vue'
import { streamState } from './stream'

export type SubagentStatus = 'running' | 'completed' | 'failed' | 'cancelled'

export interface SubagentStep {
  id: string
  kind: 'thinking' | 'text' | 'tool'
  content?: string
  toolCallId?: string
  toolName?: string
  toolStatus?: SubagentStatus
  input?: string
  output?: string
  durationMs?: number
  iteration?: number
}

export interface SubagentRun {
  subagentId: string
  parentToolCallId: string
  agent: string
  task: string
  model: string
  status: SubagentStatus
  startedAt: number
  durationS?: number
  iterations: number
  inputTokens: number
  outputTokens: number
  summary: string
  steps: SubagentStep[]
}

export const subagentState = reactive({
  open: false,
  activeRunId: null as string | null,
  runs: [] as SubagentRun[],
  stoppingRunIds: {} as Record<string, boolean>
})

export function setSubagentStopping(subagentId: string, stopping: boolean): void {
  if (!subagentId) return
  if (stopping) {
    subagentState.stoppingRunIds[subagentId] = true
  } else {
    delete subagentState.stoppingRunIds[subagentId]
  }
}

export function clearSubagentStopping(subagentId: string): void {
  if (!subagentId) return
  delete subagentState.stoppingRunIds[subagentId]
}

let stepSeq = 0
function nextStepId(): string {
  stepSeq += 1
  return `sa-step-${stepSeq}`
}

function normalizeStatus(raw: unknown, fallback: SubagentStatus = 'running'): SubagentStatus {
  const s = String(raw || '').toLowerCase()
  if (s === 'completed' || s === 'failed' || s === 'cancelled' || s === 'running') {
    return s
  }
  return fallback
}

export function findSubagentRun(idOrParentToolId: string): SubagentRun | undefined {
  if (!idOrParentToolId) return undefined
  return subagentState.runs.find(
    r => r.subagentId === idOrParentToolId || (r.parentToolCallId && r.parentToolCallId === idOrParentToolId)
  )
}

export function selectSubagentRun(runId: string): void {
  if (!runId) return
  const found = findSubagentRun(runId)
  if (found) subagentState.activeRunId = found.subagentId
}

export function removeSubagentRun(subagentId: string): boolean {
  if (!subagentId) return false
  const idx = subagentState.runs.findIndex(r => r.subagentId === subagentId)
  if (idx < 0) return false
  subagentState.runs.splice(idx, 1)
  delete subagentState.stoppingRunIds[subagentId]
  if (subagentState.activeRunId === subagentId) {
    const next = subagentState.runs[Math.min(idx, subagentState.runs.length - 1)]
    subagentState.activeRunId = next ? next.subagentId : null
  }
  return true
}

export function openSubagentViewer(runIdOrParentToolId?: string): void {
  if (runIdOrParentToolId) {
    const match = findSubagentRun(runIdOrParentToolId)
    if (match) subagentState.activeRunId = match.subagentId
  } else if (!subagentState.activeRunId && subagentState.runs.length > 0) {
    subagentState.activeRunId = subagentState.runs[subagentState.runs.length - 1].subagentId
  }
  subagentState.open = true
}

export function closeSubagentViewer(): void {
  subagentState.open = false
}

export function toggleSubagentViewer(): void {
  if (subagentState.open) {
    closeSubagentViewer()
  } else {
    openSubagentViewer()
  }
}

export function resetSubagentState(): void {
  subagentState.open = false
  subagentState.activeRunId = null
  subagentState.runs.splice(0, subagentState.runs.length)
  for (const key of Object.keys(subagentState.stoppingRunIds)) {
    delete subagentState.stoppingRunIds[key]
  }
}

export function activeSubagentRun(): SubagentRun | undefined {
  if (subagentState.activeRunId) {
    const hit = subagentState.runs.find(r => r.subagentId === subagentState.activeRunId)
    if (hit) return hit
  }
  return subagentState.runs[subagentState.runs.length - 1]
}

export function runningSubagentCount(): number {
  let count = 0
  for (const r of subagentState.runs) {
    if (r.status === 'running') count += 1
  }
  return count
}

function ensureRun(p: Record<string, unknown>): SubagentRun {
  const subagentId = String(p.subagent_id ?? '')
  let run = subagentState.runs.find(r => r.subagentId === subagentId)
  if (!run) {
    run = {
      subagentId,
      parentToolCallId: String(p.parent_tool_call_id ?? ''),
      agent: String(p.agent ?? 'explore'),
      task: String(p.task ?? ''),
      model: String(p.model ?? ''),
      status: normalizeStatus(p.status, 'running'),
      startedAt: Date.now(),
      iterations: 0,
      inputTokens: 0,
      outputTokens: 0,
      summary: '',
      steps: []
    }
    subagentState.runs.push(run)
    subagentState.activeRunId = subagentId
  } else {
    if (!run.parentToolCallId && p.parent_tool_call_id) {
      run.parentToolCallId = String(p.parent_tool_call_id)
    }
    if (!run.task && p.task) run.task = String(p.task)
    if (!run.model && p.model) run.model = String(p.model)
  }
  return run
}

export function onSubagentEvent(p: Record<string, unknown>): void {
  const evSid = String(p.session_id ?? '')
  if (evSid && streamState.sessionId && evSid !== streamState.sessionId) return

  const subagentId = String(p.subagent_id ?? '')
  if (!subagentId) return

  const run = ensureRun(p)
  const stepType = String(p.step_type ?? '')
  const iteration = Number(p.iteration ?? 0) || undefined

  if (stepType === 'start') {
    run.status = 'running'
    if (p.task) run.task = String(p.task)
    if (p.model) run.model = String(p.model)
    return
  }

  if (stepType === 'thinking' || stepType === 'text') {
    const chunk = String(p.content ?? '')
    if (!chunk) return
    const last = run.steps[run.steps.length - 1]
    if (last && last.kind === stepType && last.iteration === iteration) {
      last.content = (last.content || '') + chunk
    } else {
      run.steps.push({
        id: nextStepId(),
        kind: stepType,
        content: chunk,
        iteration
      })
    }
    if (iteration && iteration > run.iterations) run.iterations = iteration
    return
  }

  if (stepType === 'tool') {
    const tcId = String(p.tool_call_id ?? '')
    const toolStatus = normalizeStatus(p.tool_status, 'running')
    const existing = tcId
      ? run.steps.find(s => s.kind === 'tool' && s.toolCallId === tcId)
      : undefined
    if (existing) {
      existing.toolStatus = toolStatus
      if (p.input !== undefined && String(p.input)) existing.input = String(p.input)
      if (p.output !== undefined && String(p.output)) existing.output = String(p.output)
      if (p.duration !== undefined) existing.durationMs = Number(p.duration) || existing.durationMs
    } else {
      run.steps.push({
        id: nextStepId(),
        kind: 'tool',
        toolCallId: tcId,
        toolName: String(p.tool_name ?? 'tool'),
        toolStatus,
        input: p.input ? String(p.input) : '',
        output: p.output ? String(p.output) : '',
        durationMs: Number(p.duration ?? 0) || 0,
        iteration
      })
    }
    if (iteration && iteration > run.iterations) run.iterations = iteration
    return
  }

  if (stepType === 'complete') {
    run.status = normalizeStatus(p.status, 'completed')
    clearSubagentStopping(run.subagentId)
    if (run.status === 'cancelled') {
      for (const s of run.steps) {
        if (s.kind === 'tool' && s.toolStatus === 'running') {
          s.toolStatus = 'cancelled'
        }
      }
    }
    if (p.summary !== undefined) run.summary = String(p.summary ?? '')
    if (p.iterations !== undefined) run.iterations = Number(p.iterations) || run.iterations
    if (p.duration !== undefined) run.durationS = Number(p.duration)
    if (p.input_tokens !== undefined) run.inputTokens = Number(p.input_tokens) || 0
    if (p.output_tokens !== undefined) run.outputTokens = Number(p.output_tokens) || 0
  }
}

export function loadSubagentHistory(rawRuns: Array<Record<string, unknown>>): void {
  if (!Array.isArray(rawRuns)) return
  const existingById = new Map(subagentState.runs.map(r => [r.subagentId, r]))
  const merged: SubagentRun[] = []

  for (const item of rawRuns) {
    const id = String(item.subagent_id ?? '')
    if (!id) continue
    const live = existingById.get(id)
    if (live) {
      merged.push(live)
      existingById.delete(id)
      continue
    }
    const rawSteps = Array.isArray(item.steps) ? (item.steps as Array<Record<string, unknown>>) : []
    const steps: SubagentStep[] = rawSteps.map(s => {
      const kind = s.kind === 'thinking' || s.kind === 'tool' ? s.kind : 'text'
      if (kind === 'tool') {
        return {
          id: nextStepId(),
          kind: 'tool',
          toolCallId: String(s.tool_call_id ?? ''),
          toolName: String(s.tool_name ?? 'tool'),
          toolStatus: normalizeStatus(s.tool_status, 'completed'),
          input: s.input ? String(s.input) : '',
          output: s.output ? String(s.output) : '',
          durationMs: Number(s.duration ?? 0) || 0,
          iteration: Number(s.iteration ?? 0) || undefined
        }
      }
      return {
        id: nextStepId(),
        kind,
        content: String(s.content ?? ''),
        iteration: Number(s.iteration ?? 0) || undefined
      }
    })
    merged.push({
      subagentId: id,
      parentToolCallId: String(item.parent_tool_call_id ?? ''),
      agent: String(item.agent ?? 'explore'),
      task: String(item.task ?? ''),
      model: String(item.model ?? ''),
      status: normalizeStatus(item.status, 'completed'),
      startedAt: (Number(item.timestamp ?? 0) || 0) * 1000 || Date.now(),
      durationS: item.duration_s !== undefined ? Number(item.duration_s) : undefined,
      iterations: Number(item.iterations ?? 0) || 0,
      inputTokens: Number(item.input_tokens ?? 0) || 0,
      outputTokens: Number(item.output_tokens ?? 0) || 0,
      summary: String(item.summary ?? ''),
      steps
    })
  }

  for (const leftover of existingById.values()) {
    merged.push(leftover)
  }

  subagentState.runs.splice(0, subagentState.runs.length, ...merged)
  if (!subagentState.activeRunId && subagentState.runs.length > 0) {
    subagentState.activeRunId = subagentState.runs[subagentState.runs.length - 1].subagentId
  }
}
