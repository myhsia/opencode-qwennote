import assert from "node:assert/strict"
import { formatAge, formatClock, lastSyncLabel, mcpStatusLabel, panelPaths, shortError, summarize } from "./shared.mjs"

const now = Date.UTC(2026, 11, 31, 3, 0, 0)
const status = {
  running: false,
  ok: true,
  lastSuccessAt: now - 23_000,
  notes: 51,
  pendingSummaries: 0,
  unavailableTranscripts: 1,
  intervalSeconds: 60,
}

assert.equal(formatAge(23_000), "23s ago")
assert.equal(formatAge(61_000), "1m ago")
assert.equal(formatAge(3_600_000), "1h ago")
assert.equal(lastSyncLabel(null, now), "not synced yet")
assert.equal(lastSyncLabel({ running: true }, now), "syncing…")
assert.equal(lastSyncLabel(status, now), "last sync 23s ago")
assert.equal(lastSyncLabel({ lastSuccessAt: null }, now), "never synced")
assert.match(summarize(status), /51 notes/)
assert.match(summarize(status), /1 no transcript/)
assert.doesNotMatch(summarize(status), /every|synced/)
assert.equal(shortError("one\ntwo"), "one")
assert.equal(shortError(""), "")
assert.equal(shortError("x".repeat(100)).length, 80)
assert.equal(mcpStatusLabel("connected"), "Connected")
assert.equal(mcpStatusLabel("needs_auth"), "Sign in")
assert.equal(mcpStatusLabel("other"), "other")
assert.deepEqual(panelPaths("/h"), {
  status: "/h/.cache/opencode/qwennote-sync.json",
  refresh: "/h/.cache/opencode/qwennote-sync-refresh",
})
assert.ok(formatClock(now).length > 0)

console.log("all pass")
