# OpenCode QwenNote panel

Adds a **QwenNote** section to the OpenCode session sidebar:

```text
QwenNote                      last sync 23s ago ↻
  51 notes · 1 no transcript · every 60s · synced 11:42
```

- `server.ts` runs once inside the OpenCode background service.  It watches
  `~/.cache/opencode/qwennote-sync-refresh`; when the TUI writes that file it
  runs `~/.config/opencode/scripts/qwennote-sync.py sync --wait`, which waits
  for the sync lock so a manual click is not swallowed by the launchd loop.
- `tui.tsx` adds a `sidebar.content` slot and the palette command
  **QwenNote: sync now**.  Clicking `↻` is equivalent to that command.
- `~/.cache/opencode/qwennote-sync.json` is written by the sync script after
  every run (success or failure): `running`, `lastSuccessAt`, `ok`, `error`,
  `notes`, `pendingSummaries`, `unavailableTranscripts`, `intervalSeconds`.
- Installation: this directory is listed in `~/.config/opencode/opencode.json`
  under `plugins`.
