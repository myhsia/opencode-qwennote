# opencode-qwennote

Public repository `myhsia/opencode-qwennote`, checked out at `~/GitHub/opencode-qwennote`.  It
owns the QwenNote MCP sync script, its launchd job template and the OpenCode sidebar panel.

## Shared rules

Repo etiquette, Python style, the git/PR workflow and tooling are machine-global: see the
`repo-rules` skill at `~/.config/opencode/skills/repo-rules/SKILL.md`.  This repository is public:
never commit OAuth credentials, tokens, the proxy address or private note content.

## Layout

- `scripts/qwennote-sync.py` — mechanical QwenNote MCP sync; writes Markdown into
  `~/GitHub/Dou_Group/knowledge/notes/`, commits and pushes only `notes/`
- `plugins/qwennote-panel/` — OpenCode V2 server + TUI plugin; server watches
  `~/.cache/opencode/qwennote-sync-refresh` and runs `scripts/qwennote-sync.py sync --wait`;
  TUI renders the combined MCP section (`MCP` header with `last sync … ↻` on the right) and
  dispatches native `mcp.list` when `MCP` or a server row is clicked
- `launchd/com.myhsia.qwennote-sync.plist.in` — LaunchAgent template with `@PYTHON@`, `@REPO@`,
  `@HOME@` placeholders
- `install.sh` — idempotent installer for the plugin registration (qwennote plugin placed first
  in `opencode.json` `plugins` so MCP renders between Context and HPC), `cli.json` built-in MCP
  disable entry, and launchd job
- `.opencode/skills/SKILL.md` — project skill

## Runtime files (outside git)

- `~/.config/qwennote-sync/oauth.json` — read-only OAuth credential (mode 600)
- `~/.config/qwennote-sync/config.json` — `sync_interval_seconds` (default 60, re-read each loop)
- `~/.config/qwennote-sync/state.json`, `sync.lock`, `manual.lock`
- `~/.cache/opencode/qwennote-sync.json` — status snapshot
- `~/Library/Logs/qwennote-sync.log`

## Workflows

```bash
./install.sh
python3 scripts/qwennote-sync.py auth
python3 scripts/qwennote-sync.py sync --dry-run
python3 scripts/qwennote-sync.py sync --full
cd plugins/qwennote-panel && BUN_BE_BUN=1 opencode test.mjs
```

The install script owns the machine registration; the launchd label is
`com.myhsia.qwennote-sync`.  Sync only completed notes (`status = 14`), retries pending summaries
and unavailable transcripts, and commits only `notes/` with the
`Guides-Reviewed: unchanged, because generated QwenNote data only` trailer.

## Git style

See `repo-rules`; commits here use scopes such as `sync`, `panel`, `install` and `docs`.
