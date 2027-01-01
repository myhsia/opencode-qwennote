// Server half of the QwenNote sidebar panel.
//
// Watches ~/.cache/opencode/qwennote-sync-refresh; when the TUI writes it,
// runs the one-shot sync script (waiting for the lock so a manual click is
// never swallowed by the launchd loop).  The sync script itself writes the
// status snapshot the TUI reads.

import { Plugin } from "@opencode/plugin"
import { execFile } from "node:child_process"
import { access, stat } from "node:fs/promises"
import { homedir } from "node:os"
import { fileURLToPath } from "node:url"
import { promisify } from "node:util"
import { panelPaths } from "./shared.mjs"

const exec = promisify(execFile)
const home = homedir()
const paths = panelPaths(home)
const script = fileURLToPath(new URL("../../scripts/qwennote-sync.py", import.meta.url))

let generation = 0
let stopped = true
let busy = false
let pending = false
let python = "/opt/homebrew/bin/python3"

async function exists(path: string): Promise<boolean> {
  try {
    await access(path)
    return true
  } catch {
    return false
  }
}

async function mtime(path: string): Promise<number> {
  try {
    return (await stat(path)).mtimeMs
  } catch {
    return 0
  }
}

function firstLine(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error)
  return text.split("\n").map((line) => line.trim()).filter(Boolean)[0] ?? "error"
}

async function runManual(): Promise<void> {
  if (busy) {
    pending = true
    return
  }
  busy = true
  try {
    await exec(python, [script, "sync", "--wait"], {
      timeout: 300_000,
      maxBuffer: 16 * 1024 * 1024,
      encoding: "utf8",
    })
  } catch (error) {
    console.log(`[qwennote-panel] manual sync failed: ${firstLine(error)}`)
  } finally {
    busy = false
    if (pending) {
      pending = false
      void runManual()
    }
  }
}

export default Plugin.define({
  id: "qwennote.panel",
  async setup() {
    generation += 1
    const myGeneration = generation
    stopped = false
    pending = false
    if (!(await exists(python))) python = "python3"
    let lastRefresh = await mtime(paths.refresh)
    const timer = setInterval(async () => {
      if (stopped || generation !== myGeneration) return
      const next = await mtime(paths.refresh)
      if (next && next !== lastRefresh) {
        lastRefresh = next
        void runManual()
      }
    }, 1000)
    return () => {
      if (generation !== myGeneration) return
      stopped = true
      clearInterval(timer)
    }
  },
})
