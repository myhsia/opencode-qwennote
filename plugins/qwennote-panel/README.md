# OpenCode MCP + QwenNote panel

Replaces the built-in sidebar MCP section (`opencode.sidebar.mcp` is disabled in the local
untracked `cli.json`) with a combined section whose header carries the QwenNote sync status:

```text
MCP                      last sync 23s ago ↻
  • qwennote  Connected
  51 notes · 1 no transcript
```

- Clicking `MCP` or a server row dispatches OpenCode's native `mcp.list` command.  That opens the
  native **MCP servers** dialog; selecting a server shows the native detail dialog with
  disconnect/connect/retry/sign-in and error details intact.
- `server.ts` runs once inside the OpenCode background service.  It watches
  `~/.cache/opencode/qwennote-sync-refresh`; when the TUI writes that file it
  runs `scripts/qwennote-sync.py sync --wait` from this repository, which
  waits for the sync lock so a manual click is not swallowed by the launchd
  loop.
- `tui.tsx` appends to the `sidebar.content` slot (after OpenCode's native Context section)
  and adds the palette command **QwenNote: sync now**.  Clicking `↻` is equivalent to that
  command.
- `~/.cache/opencode/qwennote-sync.json` is written by the sync script after
  every run (success or failure): `running`, `lastSuccessAt`, `ok`, `error`,
  `notes`, `pendingSummaries`, `unavailableTranscripts`, `intervalSeconds`.
- Installation: run `./install.sh` from the repository root.  It registers this
  directory in `~/.config/opencode/opencode.json` under `plugins`, adds
  `"plugins": ["*", "-opencode.sidebar.mcp"]` to `~/.config/opencode/cli.json`
  (so the combined MCP header is rendered here instead of the native MCP
  section), and installs the launchd job.