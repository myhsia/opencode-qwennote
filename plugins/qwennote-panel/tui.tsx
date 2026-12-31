// TUI half of the QwenNote footer panel.
//
// Leaves OpenCode's native MCP section untouched and adds a compact
// QwenNote status row in sidebar.footer.  It reads the status snapshot
// ~/.cache/opencode/qwennote-sync.json every second; clicking ↻ (or the
// palette command "QwenNote: sync now") writes the refresh file watched by
// server.ts.

import { Plugin, usePlugin } from "@opencode/plugin/tui"
import { Show, createSignal, onCleanup } from "solid-js"
import { readFileSync } from "node:fs"
import { mkdir, writeFile } from "node:fs/promises"
import { homedir } from "node:os"
import { dirname } from "node:path"
import { lastSyncLabel, panelPaths, shortError, summarize } from "./shared.mjs"

const paths = panelPaths(homedir())

type SyncStatus = {
  updatedAt?: number
  running?: boolean
  ok?: boolean | null
  error?: string | null
  lastSuccessAt?: number | null
  notes?: number
  pendingSummaries?: number
  unavailableTranscripts?: number
  intervalSeconds?: number
}

function readStatus(): SyncStatus | null {
  try {
    const value = JSON.parse(readFileSync(paths.status, "utf8"))
    return value && typeof value === "object" ? value : null
  } catch {
    return null
  }
}

async function touchRefresh(): Promise<void> {
  await mkdir(dirname(paths.refresh), { recursive: true })
  await writeFile(paths.refresh, String(Date.now()) + "\n")
}

export default Plugin.define({
  id: "qwennote.panel.tui",
  setup(context) {
    context.keymap.layer(() => ({
      mode: "global",
      commands: [
        {
          id: "qwennote.sync.now",
          title: "QwenNote: sync now",
          group: "QwenNote",
          palette: true,
          run: async () => {
            await touchRefresh()
            context.ui.toast.show({ message: "QwenNote sync requested", variant: "info" })
          },
        },
      ],
    }))

    function QwenNotePanel() {
      const ctx = usePlugin()
      const theme = ctx.theme
      const [status, setStatus] = createSignal<SyncStatus | null>(readStatus())
      const [clock, setClock] = createSignal(Date.now())

      const timer = setInterval(() => {
        setClock(Date.now())
        const next = readStatus()
        if (JSON.stringify(next) !== JSON.stringify(status())) setStatus(next)
      }, 1000)
      onCleanup(() => clearInterval(timer))

      const label = () => lastSyncLabel(status(), clock())
      const detail = () => summarize(status())
      const labelColor = () => {
        const current = status()
        if (current?.running) return theme.text.feedback.warning.base
        if (current?.ok === false) return theme.text.feedback.error.base
        return theme.text.muted
      }

      return (
        <box flexDirection="column" gap={0} flexShrink={0}>
          <box flexDirection="row" gap={1}>
            <text fg={theme.text.base}>
              <b>QwenNote</b>
            </text>
            <box flexGrow={1} />
            <text fg={labelColor()} onMouseUp={() => void touchRefresh()}>
              {label()}
            </text>
            <text fg={theme.text.muted} onMouseUp={() => void touchRefresh()}>
              ↻
            </text>
          </box>
          <Show when={status()}>
            <box paddingLeft={2}>
              <text fg={theme.text.muted}>{detail()}</text>
            </box>
          </Show>
          <Show when={status()?.ok === false && status()?.error}>
            <box paddingLeft={2}>
              <text fg={theme.text.feedback.error.base}>{shortError(status()?.error)}</text>
            </box>
          </Show>
        </box>
      )
    }

    return context.ui.slot({
      append: "sidebar.footer",
      render: () => <QwenNotePanel />,
    })
  },
})
