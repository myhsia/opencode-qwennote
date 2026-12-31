// TUI half of the QwenNote/MCP sidebar panel.
//
// The built-in MCP section is disabled in cli.json, so this plugin renders
// the MCP header and server rows itself and puts the QwenNote sync status on
// the right of the same header: "MCP   last sync 23s ago ↻".  It reads the
// status snapshot ~/.cache/opencode/qwennote-sync.json every second.

import { Plugin, usePlugin } from "@opencode/plugin/tui"
import { For, Show, createMemo, createSignal, onCleanup } from "solid-js"
import { readFileSync } from "node:fs"
import { mkdir, writeFile } from "node:fs/promises"
import { homedir } from "node:os"
import { dirname } from "node:path"
import { lastSyncLabel, mcpStatusLabel, panelPaths, shortError, summarize } from "./shared.mjs"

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

type McpServerView = {
  name?: string
  status?: { status?: string; error?: string; message?: string }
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

    function QwenNotePanel(props: { sessionID: string }) {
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

      const servers = createMemo(() => {
        const session = ctx.data.session.get(props.sessionID)
        const location = session?.location ?? ctx.location
        return (ctx.data.location.mcp.server.list(location) ?? []) as McpServerView[]
      })

      const serverColor = (state: string | undefined) => {
        if (state === "connected") return theme.text.feedback.success.base
        if (state === "failed") return theme.text.feedback.error.base
        if (state === "needs_auth") return theme.text.feedback.warning.base
        return theme.text.muted
      }

      const showServer = (server: McpServerView) => {
        const state = server.status?.status
        const detail = server.status?.error ?? server.status?.message ?? ""
        void ctx.ui.dialog.alert({
          title: `MCP server — ${server.name ?? "unknown"}`,
          message: `${mcpStatusLabel(state)}${detail ? `\n${detail}` : ""}`,
        })
      }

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
              <b>MCP</b>
            </text>
            <box flexGrow={1} />
            <text fg={labelColor()} onMouseUp={() => void touchRefresh()}>
              {label()}
            </text>
            <text fg={theme.text.muted} onMouseUp={() => void touchRefresh()}>
              ↻
            </text>
          </box>
          <For each={servers()}>
            {(server) => (
              <box
                flexDirection="row"
                gap={1}
                minWidth={0}
                onMouseUp={() => showServer(server)}
              >
                <text fg={serverColor(server.status?.status)}>•</text>
                <text
                  fg={theme.text.base}
                  wrapMode="none"
                  truncate
                  flexGrow={1}
                  flexShrink={1}
                  minWidth={0}
                >
                  <b>{server.name}</b>
                </text>
                <text
                  fg={
                    server.status?.status === "failed"
                      ? theme.text.feedback.error.base
                      : theme.text.muted
                  }
                  wrapMode="none"
                  flexShrink={0}
                >
                  {mcpStatusLabel(server.status?.status)}
                </text>
              </box>
            )}
          </For>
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
      prepend: "sidebar.content",
      render: (input) => <QwenNotePanel sessionID={input.sessionID} />,
    })
  },
})
