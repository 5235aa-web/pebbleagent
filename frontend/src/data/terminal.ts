import { reactive } from 'vue'
import { streamState } from './stream'
import type { ToolCallView } from './render'

const TERMINAL_TOOL_RE = /^(powershell|execute_code|execute_shell|bash|shell|run_command|terminal)$/i

export function isTerminalToolName(name: string): boolean {
  return TERMINAL_TOOL_RE.test((name || '').trim())
}

export interface ParsedTerminalCommand {
  command: string
  summary: string
  language: string
}

/** Extracts the executable command/script and a clean single-line summary from tool arguments. */
export function parseTerminalCommand(name: string, input?: string, arg?: string): ParsedTerminalCommand {
  const fallbackLang = name.toLowerCase() === 'powershell' ? 'powershell' : name.toLowerCase()
  const raw = (input || arg || '').trim()
  let command = raw
  let language = fallbackLang

  if (raw.startsWith('{')) {
    try {
      const parsed = JSON.parse(raw) as Record<string, unknown>
      if (typeof parsed.command === 'string' && parsed.command.trim()) {
        command = parsed.command
      } else if (typeof parsed.code === 'string' && parsed.code.trim()) {
        command = parsed.code
      } else if (typeof parsed.cmd === 'string' && parsed.cmd.trim()) {
        command = parsed.cmd
      }
      if (typeof parsed.language === 'string' && parsed.language.trim()) {
        language = parsed.language.trim()
      }
    } catch {
      // Half-streamed JSON: try extracting partial "command" or "code" string.
      const m = /"(?:command|code|cmd)"\s*:\s*"((?:\\.|[^"\\])*)/.exec(raw)
      if (m) {
        command = m[1]
          .replace(/\\n/g, '\n')
          .replace(/\\t/g, '\t')
          .replace(/\\"/g, '"')
          .replace(/\\\\/g, '\\')
      }
    }
  }

  const firstLine = command
    .split(/\r?\n/)
    .map(l => l.trim())
    .find(Boolean) || command.trim() || '(command)'
  const summary = firstLine

  return { command, summary, language }
}

export interface TerminalEntryRef {
  toolId: string
  blockId: string
  call: ToolCallView
}

export const terminalState = reactive({
  open: false,
  activeToolId: null as string | null,
  stoppingIds: {} as Record<string, boolean>,
  liveOutput: {} as Record<string, string>,
  startedAt: {} as Record<string, number>
})

export function resolveToolKey(blockId: string, call: ToolCallView): string {
  return call.id || blockId
}

export function openTerminalDrawer(toolId: string): void {
  terminalState.activeToolId = toolId
  terminalState.open = true
}

export function toggleTerminalDrawer(toolId: string): void {
  if (terminalState.open && terminalState.activeToolId === toolId) {
    terminalState.open = false
    return
  }
  terminalState.activeToolId = toolId
  terminalState.open = true
}

export function closeTerminalDrawer(): void {
  terminalState.open = false
}

export function noteTerminalStart(toolId: string): void {
  if (!toolId) return
  if (!terminalState.startedAt[toolId]) {
    terminalState.startedAt[toolId] = Date.now()
  }
  if (terminalState.liveOutput[toolId] === undefined) {
    terminalState.liveOutput[toolId] = ''
  }
  delete terminalState.stoppingIds[toolId]
}

const MAX_LIVE_CHARS = 120_000

export function appendTerminalOutput(toolId: string, chunk: string): void {
  if (!toolId || !chunk) return
  const prev = terminalState.liveOutput[toolId] || ''
  let next = prev + chunk
  if (next.length > MAX_LIVE_CHARS) {
    next = '...(earlier output truncated)...\n' + next.slice(next.length - MAX_LIVE_CHARS)
  }
  terminalState.liveOutput[toolId] = next
}

export function clearTerminalStopping(toolId: string): void {
  if (!toolId) return
  delete terminalState.stoppingIds[toolId]
}

export function setTerminalStopping(toolId: string, stopping: boolean): void {
  if (!toolId) return
  if (stopping) terminalState.stoppingIds[toolId] = true
  else delete terminalState.stoppingIds[toolId]
}

export function resetTerminalState(): void {
  terminalState.open = false
  terminalState.activeToolId = null
  for (const k of Object.keys(terminalState.stoppingIds)) delete terminalState.stoppingIds[k]
  for (const k of Object.keys(terminalState.liveOutput)) delete terminalState.liveOutput[k]
  for (const k of Object.keys(terminalState.startedAt)) delete terminalState.startedAt[k]
}

/** Collects all terminal tool blocks currently present in the transcript in arrival order. */
export function listTerminalEntries(): TerminalEntryRef[] {
  const out: TerminalEntryRef[] = []
  for (const item of streamState.items) {
    if (!item.blocks) continue
    for (const b of item.blocks) {
      if (b.kind === 'tool' && isTerminalToolName(b.call.name)) {
        out.push({
          toolId: resolveToolKey(b.id, b.call),
          blockId: b.id,
          call: b.call
        })
      }
    }
  }
  return out
}

export function findTerminalEntry(toolId: string | null): TerminalEntryRef | null {
  if (!toolId) return null
  const entries = listTerminalEntries()
  return entries.find(e => e.toolId === toolId || e.blockId === toolId) || null
}
