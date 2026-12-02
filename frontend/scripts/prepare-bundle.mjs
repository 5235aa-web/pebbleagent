#!/usr/bin/env node
import { spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const frontend = path.resolve(here, '..')
const repoRoot = path.resolve(frontend, '..')
const cliManifest = path.join(repoRoot, 'cli', 'Cargo.toml')
const isWin = process.platform === 'win32'

function run(command, argv, cwd) {
  const bin = isWin && command === 'npm' ? 'npm.cmd' : command
  const res = spawnSync(bin, argv, {
    cwd,
    stdio: 'inherit',
    shell: isWin && command === 'npm',
  })
  if (res.error) throw res.error
  if (res.status !== 0) {
    process.exit(res.status ?? 1)
  }
}

run('npm', ['run', 'build'], frontend)
run('cargo', ['build', '--release', '--manifest-path', cliManifest], repoRoot)

const binName = isWin ? 'pebble.exe' : 'pebble'
const builtCli = path.join(repoRoot, 'cli', 'target', 'release', binName)
if (!existsSync(builtCli)) {
  console.error(`Expected CLI binary missing: ${builtCli}`)
  process.exit(1)
}

const binariesDir = path.join(frontend, 'src-tauri', 'binaries')
mkdirSync(binariesDir, { recursive: true })
copyFileSync(builtCli, path.join(binariesDir, binName))
console.log(`[prepare-bundle] Copied ${binName} -> ${binariesDir}`)
