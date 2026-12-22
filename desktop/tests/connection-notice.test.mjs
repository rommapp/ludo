// When a lost connection earns a toast (ui/app/connectionNotice.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { connectionNotice, LOST_GRACE_MS, RECHECK_MS } from "../../ui/app/connectionNotice.ts";

// Samples every RECHECK_MS from `from` for `ms`; returns the notices raised.
const run = (step, conn, from, ms, reason = "no_network", busy = false) => {
  const out = [];
  for (let at = from; at <= from + ms; at += RECHECK_MS) {
    const { notice } = step(conn, reason, busy, at);
    if (notice) out.push(notice);
  }
  return out;
};
const connected = () => { const s = connectionNotice(); s("online", null, false, 0); return s; };

test("Wi-Fi rejoining after a wake says nothing, either way", () => {
  const s = connected();
  assert.deepEqual(run(s, "offline_cached", 1000, 20000), []);
  assert.equal(s("connecting", null, false, 22000).notice, null);
  assert.equal(s("online", null, false, 23000).notice, null);
});

test("a real outage is announced once, and so is its end", () => {
  const s = connected();
  assert.deepEqual(run(s, "offline_cached", 1000, LOST_GRACE_MS * 3), ["lost"]);
  assert.equal(s("online", null, false, 300000).notice, "restored");
  assert.equal(s("online", null, false, 301000).notice, null);
});

test("time asleep doesn't count, even on a clock that runs through it", () => {
  const s = connected();
  s("offline_cached", "no_network", false, 1000);
  const wake = 8 * 3600 * 1000;
  assert.deepEqual(run(s, "offline_cached", wake, 20000), []);
  assert.deepEqual(run(s, "offline_cached", wake + 22500, LOST_GRACE_MS), ["lost"]);
});

test("starting up offline, then connecting, says nothing", () => {
  const s = connectionNotice();
  assert.deepEqual(run(s, "disconnected", 0, LOST_GRACE_MS * 2), []);
  assert.equal(s("online", null, false, 200000).notice, null);
});

test("a refused sign-in doesn't wait out the grace", () => {
  assert.deepEqual(run(connected(), "offline_cached", 1000, 5000, "auth_rejected"), ["lost"]);
});

test("an emulator install never announces", () => {
  assert.deepEqual(run(connected(), "offline_cached", 1000, LOST_GRACE_MS * 2, "server_unreachable", true), []);
});
