export function panelPaths(home) {
  return {
    status: `${home}/.cache/opencode/qwennote-sync.json`,
    refresh: `${home}/.cache/opencode/qwennote-sync-refresh`,
  }
}

export function formatAge(milliseconds) {
  const seconds = Math.max(0, Math.round(milliseconds / 1000))
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.floor(hours / 24)}d ago`
}

export function formatClock(milliseconds) {
  if (!milliseconds) return "—"
  return new Date(milliseconds).toTimeString().slice(0, 5)
}

export function lastSyncLabel(status, now = Date.now()) {
  if (!status) return "not synced yet"
  if (status.running) return "syncing…"
  if (!status.lastSuccessAt) return "never synced"
  return `last sync ${formatAge(Math.max(0, now - status.lastSuccessAt))}`
}

export function summarize(status) {
  if (!status) return "no status file yet"
  const parts = []
  if (typeof status.notes === "number") parts.push(`${status.notes} notes`)
  if (status.pendingSummaries > 0) parts.push(`${status.pendingSummaries} summary pending`)
  if (status.unavailableTranscripts > 0) parts.push(`${status.unavailableTranscripts} no transcript`)
  if (typeof status.intervalSeconds === "number") parts.push(`every ${status.intervalSeconds}s`)
  if (status.lastSuccessAt) parts.push(`synced ${formatClock(status.lastSuccessAt)}`)
  return parts.join(" · ")
}

export function shortError(error) {
  if (!error) return ""
  const line = String(error).split("\n").map((part) => part.trim()).filter(Boolean)[0] ?? ""
  return line.length > 80 ? `${line.slice(0, 79)}…` : line
}

export function mcpStatusLabel(status) {
  switch (status) {
    case "connected":
      return "Connected"
    case "pending":
      return "Connecting"
    case "failed":
      return "Error"
    case "disabled":
      return "Disabled"
    case "needs_auth":
      return "Sign in"
    default:
      return String(status ?? "Unknown")
  }
}
