---
name: qwennote-sync
description: Use when working on opencode-qwennote — the QwenNote MCP sync script, its launchd loop, the OpenCode sidebar panel, and their installer.
license: MIT
compatibility: opencode
metadata:
  audience: maintainers
  scope: project
---

# QwenNote sync and OpenCode panel

## Repository rules

Repo etiquette, Python style, git/PR workflow and tooling are machine-global: see the
`repo-rules` skill.  This repository is public; never commit credentials, tokens, proxy addresses
or private note content.

## Mechanics

- `scripts/qwennote-sync.py` uses QwenNote MCP over OAuth (`~/.config/qwennote-sync/oauth.json`,
  scope `qwennote:read`) and writes Markdown into the local knowledge repo
  (`~/GitHub/Dou_Group/knowledge/notes/<tag>/`; multi-tag notes duplicated; untagged at `notes/`
  root).  It never uses an LLM.
- Sync only completed notes (`status = 14`); in-progress recordings are skipped.  Missing
  summaries become `summary_status: pending`; refused transcripts become
  `transcript_status: unavailable`; both are retried.
- Status snapshot: `~/.cache/opencode/qwennote-sync.json`; manual refresh marker:
  `~/.cache/opencode/qwennote-sync-refresh`.
- launchd label `com.myhsia.qwennote-sync` keeps `qwennote-sync.py run` alive; interval is
  `sync_interval_seconds` in `~/.config/qwennote-sync/config.json` (default 60).
- `plugins/qwennote-panel/server.ts` watches the refresh marker and runs
  `scripts/qwennote-sync.py sync --wait`; `tui.tsx` renders the combined MCP section and calls
  native `mcp.list` on click.  `install.sh` registers the plugin and launchd job idempotently,
  and adds `"plugins": ["*", "-opencode.sidebar.mcp"]` to `~/.config/opencode/cli.json` so the
  combined MCP header replaces the built-in MCP section.

## Validation

```bash
cd plugins/qwennote-panel && BUN_BE_BUN=1 opencode test.mjs
python3 scripts/qwennote-sync.py sync --dry-run
```
