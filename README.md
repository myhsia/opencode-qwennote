# opencode-qwennote

Sync QwenNote (通义听悟 / 听记) meeting notes into a local Markdown knowledge repository and
expose the sync status in the OpenCode session sidebar.  The sync is mechanical: it copies the
title, tags, keywords, AI summary, action items and transcript without running a model over them.

## Requirements

- macOS with `python3` (standard library only) for the sync script and launchd job
- OpenCode V2 with the QwenNote MCP server configured for `auth`
- a local checkout of the notes repository (default `~/GitHub/Dou_Group/knowledge`)

## Install

```bash
git clone https://github.com/myhsia/opencode-qwennote.git ~/GitHub/opencode-qwennote
cd ~/GitHub/opencode-qwennote
./install.sh
python3 scripts/qwennote-sync.py auth
```

`install.sh`:

- creates `~/.config/qwennote-sync/config.json` with `sync_interval_seconds: 60` if missing
- registers `plugins/qwennote-panel` first in `~/.config/opencode/opencode.json` `plugins` (so the
  MCP panel renders after Context and before HPC)
- adds `"plugins": ["*", "-opencode.sidebar.mcp"]` to `~/.config/opencode/cli.json` so the
  combined MCP + sync-status panel replaces the built-in MCP sidebar section
- renders `launchd/com.myhsia.qwennote-sync.plist.in` into
  `~/Library/LaunchAgents/com.myhsia.qwennote-sync.plist` and bootstraps it
- runs `opencode reload` if available

The launchd job keeps `scripts/qwennote-sync.py run` alive and sleeps `sync_interval_seconds`
(re-read from `config.json` after every sync; default 60).

## Layout

- `scripts/qwennote-sync.py` — OAuth flow, MCP sync, Markdown writer, git commit/push, status file
- `plugins/qwennote-panel/` — OpenCode V2 server + TUI plugin (`sidebar.content`, palette command
  **QwenNote: sync now**, clickable `↻`); clicking `MCP` or a server row dispatches OpenCode's
  native `mcp.list` dialog
- `launchd/com.myhsia.qwennote-sync.plist.in` — LaunchAgent template (`@PYTHON@`, `@REPO@`, `@HOME@`)
- `install.sh` — idempotent installer

Runtime files outside the repository:

- `~/.config/qwennote-sync/oauth.json` — read-only OAuth client credential (mode 600)
- `~/.config/qwennote-sync/config.json` — user config (`sync_interval_seconds`)
- `~/.config/qwennote-sync/state.json`, `sync.lock`, `manual.lock`
- `~/.cache/opencode/qwennote-sync.json` — status snapshot read by the sidebar panel
- `~/.cache/opencode/qwennote-sync-refresh` — manual sync request marker
- `~/Library/Logs/qwennote-sync.log` — launchd log

Never commit credentials, tokens, or the proxy address.

## Synced notes

The target repository is `Path.home() / "GitHub" / "Dou_Group" / "knowledge"` by default.  Notes
are written under `notes/<tag>/` (a note with several tags is duplicated into each tag folder;
untagged notes live directly in `notes/`).  Only completed notes (`status = 14`) are synced; an
in-progress recording is skipped.  A missing summary is marked `summary_status: pending` and
retried; a transcript QwenNote refuses with "plan does not cover" is written with
`transcript_status: unavailable` and retried daily.  Changes under `notes/` are committed as
`sync(qwennote): …` and pushed through the proxy in `~/.config/opencode/proxy` when present.

## Tests

```bash
cd plugins/qwennote-panel
BUN_BE_BUN=1 opencode test.mjs
```
