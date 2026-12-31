// What is asked of KWin, against a stand-in busctl and workspace.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import vm from "node:vm";
const kwin = createRequire(import.meta.url)("../electron/kwin.cjs");

// The script as KWin would get it.
async function sent(run) {
  const dir = mkdtempSync(path.join(tmpdir(), "kwin-test-"));
  const old = process.env.PATH;
  writeFileSync(path.join(dir, "busctl"), `#!/bin/sh
echo "$@" >> ${dir}/calls
case "$*" in *loadScript*) for a; do case "$a" in *.js) cat "$a" > ${dir}/code;; esac; done; echo "i 7";; esac
`);
  chmodSync(path.join(dir, "busctl"), 0o755);
  process.env.PATH = `${dir}:${old}`;
  try {
    await run();
    return { calls: readFileSync(path.join(dir, "calls"), "utf8"), code: readFileSync(path.join(dir, "code"), "utf8") };
  } finally { process.env.PATH = old; rmSync(dir, { recursive: true, force: true }); }
}
function desk(code, over = []) {
  const w = (pid, more) => ({ pid, normalWindow: true, minimized: false, opacity: 1, keepAbove: false, ...more });
  const ludo = w(10), game = w(20, { fullScreen: over.length > 0 }), other = w(30), small = w(40, { minimized: true }), dock = w(50, { normalWindow: false });
  const timers = [], raised = [];
  const workspace = {
    stackingOrder: [other, game, ...over.map((o) => w(60, o)), small, dock, ludo],
    get activeWindow() { return raised.at(-1) ?? null; },
    set activeWindow(it) { raised.push(it); },
  };
  vm.runInNewContext(code, { workspace, QTimer: function () {
    this.timeout = { connect: (f) => timers.push(f) }; this.start = () => {};
  } });
  return { ludo, game, raised, workspace, later: () => timers.forEach((f) => f()) };
}

test("Ludo comes to the front, and the game under it gets its place back", { skip: process.platform === "win32" }, async () => {
  let { calls, code } = await sent(() => kwin.front(10));
  assert.match(calls, /\/Scripting org.kde.kwin.Scripting start/);
  assert.doesNotMatch(calls, /Script\d/, "a number can be another script's");
  let d = desk(code);
  assert.equal(d.workspace.activeWindow, d.ludo);
  assert.ok(d.ludo.opacity < 1 && d.ludo.opacity > 0.999, "the game shows through");

  ({ code } = await sent(() => kwin.under(10)));
  d = desk(code);
  assert.equal(d.workspace.activeWindow, d.game);
  assert.ok(d.game.opacity < 0.1 && d.ludo.keepAbove);
  d.later();
  assert.deepEqual([d.game.opacity, d.ludo.opacity, d.ludo.keepAbove], [1, 1, false]);

  assert.deepEqual(d.raised, [d.game], "nothing else is moved");

  // An emulator's question over its game: both return, the question on top.
  d = desk(code, [{}]);
  assert.deepEqual(d.raised.map((w) => w.pid), [20, 60]);
  d.later();
  assert.ok(d.raised.every((w) => w.opacity === 1));

  ({ code } = await sent(() => kwin.alone(10)));
  d = desk(code); assert.equal(d.workspace.activeWindow, d.ludo); assert.equal(d.ludo.opacity, 1);
});

test("only KDE is asked", () => {
  assert.equal(kwin.isKde({ XDG_CURRENT_DESKTOP: "KDE" }), true);
  assert.equal(kwin.isKde({ XDG_CURRENT_DESKTOP: "ubuntu:GNOME" }), false);
  assert.equal(kwin.isKde({}), false);
});
