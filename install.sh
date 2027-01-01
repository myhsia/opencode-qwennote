#!/usr/bin/env bash
# Install the QwenNote sync script, OpenCode sidebar panel and launchd job.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOME_DIR="${HOME}"
CONFIG_DIR="${HOME_DIR}/.config/qwennote-sync"
OPENCODE_DIR="${HOME_DIR}/.config/opencode"
PLUGIN_DIR="${REPO_DIR}/plugins/qwennote-panel"
SCRIPT="${REPO_DIR}/scripts/qwennote-sync.py"
PLIST_LABEL="com.myhsia.qwennote-sync"
PLIST_TEMPLATE="${REPO_DIR}/launchd/${PLIST_LABEL}.plist.in"
PLIST_DEST="${HOME_DIR}/Library/LaunchAgents/${PLIST_LABEL}.plist"

if [[ -x /opt/homebrew/bin/python3 ]]; then
  PYTHON_BIN="/opt/homebrew/bin/python3"
else
  PYTHON_BIN="$(command -v python3 || true)"
fi
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "error: python3 is required" >&2
  exit 1
fi

chmod +x "${REPO_DIR}/install.sh" "${SCRIPT}"
mkdir -p "${CONFIG_DIR}" "${OPENCODE_DIR}" "${HOME_DIR}/Library/LaunchAgents"
chmod 700 "${CONFIG_DIR}"

if [[ ! -f "${CONFIG_DIR}/config.json" ]]; then
  printf '{\n  "sync_interval_seconds": 60\n}\n' > "${CONFIG_DIR}/config.json"
  chmod 600 "${CONFIG_DIR}/config.json"
fi

# Register the local plugin in the global OpenCode config without reformatting
# unrelated hand-written sections when possible.
"${PYTHON_BIN}" - "${OPENCODE_DIR}/opencode.json" "${PLUGIN_DIR}" <<'PY'
import json
import re
import sys
from pathlib import Path

config_path = Path(sys.argv[1])
plugin = sys.argv[2]
if config_path.exists():
    text = config_path.read_text(encoding="utf-8")
    data = json.loads(text)
else:
    text = '{\n  "$schema": "https://opencode.ai/config.json"\n}\n'
    data = {}
plugins = data.get("plugins")
if not isinstance(plugins, list):
    new_text = re.sub(
        r"\{" ,
        '{\n  "plugins": [\n    ' + json.dumps(plugin) + "\n  ],",
        text,
        count = 1,
    )
else:
    desired = [plugin] + [item for item in plugins if item != plugin]
    if desired == plugins:
        sys.exit(0)
    match = re.search(r'"plugins"\s*:\s*\[', text)
    start = match.end()
    end = text.find("]", start)
    block = text[start:end]
    indent_match = re.search(r'\n([ \t]+)"', block)
    indent = indent_match.group(1) if indent_match else "    "
    close_match = re.search(r'\n([ \t]*)$', block)
    closing = close_match.group(1) if close_match else "  "
    entries = "".join(
        "\n" + indent + json.dumps(item) + ("," if index < len(desired) - 1 else "")
        for index, item in enumerate(desired)
    )
    new_text = text[:start] + entries + "\n" + closing + text[end:]
json.loads(new_text)
config_path.write_text(new_text, encoding="utf-8")
PY

# The combined MCP panel replaces the built-in MCP sidebar section; disable the
# built-in TUI plugin while preserving the rest of the user's CLI settings.
"${PYTHON_BIN}" - "${OPENCODE_DIR}/cli.json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = {}
if path.exists():
    data = json.loads(path.read_text(encoding="utf-8"))
plugins = data.get("plugins")
if not isinstance(plugins, list):
    plugins = []
wanted = ["*", "-opencode.sidebar.mcp"]
changed = False
if "*" not in plugins:
    plugins.insert(0, "*")
    changed = True
if "-opencode.sidebar.mcp" not in plugins:
    plugins.append("-opencode.sidebar.mcp")
    changed = True
if changed or not path.exists():
    data["plugins"] = plugins
    path.write_text(json.dumps(data, ensure_ascii = False, indent = 2) + "\n", encoding="utf-8")
PY

TEMPLATE_BODY="$(cat "${PLIST_TEMPLATE}")"
RENDERED="${TEMPLATE_BODY//@PYTHON@/${PYTHON_BIN}}"
RENDERED="${RENDERED//@REPO@/${REPO_DIR}}"
RENDERED="${RENDERED//@HOME@/${HOME_DIR}}"
UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}/${PLIST_LABEL}" 2>/dev/null || true
rm -f "${PLIST_DEST}"
printf '%s\n' "${RENDERED}" > "${PLIST_DEST}"
chmod 644 "${PLIST_DEST}"
launchctl bootstrap "gui/${UID_NUM}" "${PLIST_DEST}"

if command -v opencode >/dev/null 2>&1; then
  opencode reload >/dev/null 2>&1 || true
fi

echo "Installed QwenNote sync from ${REPO_DIR}"
echo "  plugin:     ${PLUGIN_DIR}"
echo "  launchd:    ${PLIST_DEST}"
echo "  config:     ${CONFIG_DIR}/config.json"
if [[ ! -f "${CONFIG_DIR}/oauth.json" ]]; then
  echo "Authorize QwenNote first:"
  echo "  ${PYTHON_BIN} ${SCRIPT} auth"
fi
