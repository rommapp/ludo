// Leaving the plugin pops past every entry of ours (ui/app/histExit.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { emptyShadow, exitDelta, record } from "../../ui/app/histExit.ts";

const own = (p) => p.startsWith("/romm-sync");
const LIB = "/romm-sync-library", TILE = "/library/app/2465498943", RUN = "/apprunning", HOME = "/library/home";
let n = 0;
const push = (s, path) => record(s, "PUSH", `k${++n}`, path);
const replace = (s, path) => record(s, "REPLACE", `k${++n}`, path);
const popTo = (s, i) => record(s, "POP", s.entries[i].key, s.entries[i].path);

test("the record follows pushes, replaces and pops by key", () => {
  let s = push(push(emptyShadow(), HOME), TILE);
  assert.equal(s.index, 1);
  s = popTo(s, 0);
  assert.equal(s.index, 0, "a pop moves to the entry it names");
  s = push(s, LIB);
  assert.deepEqual(s.entries.map((e) => e.path), [HOME, LIB], "a push drops the forward entries");
  s = replace(s, TILE);
  assert.deepEqual(s.entries.map((e) => e.path), [HOME, TILE]);
  s = record(s, "POP", "never-seen", "/steam/older");
  assert.equal(s.index, 0);
  assert.equal(s.entries[0].path, "/steam/older", "an unknown pop lands below everything recorded");
});

test("the run that reopened Ludo: one B leaves to the first tile page", () => {
  // The tile pressed (Ludo opened from its page), the game run, Steam back on
  // the tile's page when it ended, Ludo opened again; B at the root.
  let s = push(push(emptyShadow(), HOME), TILE);
  s = push(s, LIB);
  s = push(s, RUN);
  s = replace(s, TILE);
  s = push(s, LIB);
  assert.equal(exitDelta(s, own), 3, "past our entry, the repeated tile page and our first entry");
  assert.equal(s.entries[s.index - 3].path, TILE);
});

test("a running-game entry left in the stack is skipped like ours", () => {
  let s = push(push(emptyShadow(), HOME), TILE);
  s = push(s, LIB); s = push(s, RUN); s = push(s, LIB);
  assert.equal(exitDelta(s, own), 3, "down to the tile page under the game");
});

test("opened from Steam's Home: one pop", () => {
  const s = push(push(emptyShadow(), HOME), LIB);
  assert.equal(exitDelta(s, own), 1);
});

test("nothing recorded, or only our own entries: one pop per entry known", () => {
  assert.equal(exitDelta(emptyShadow(), own), 1);
  const s = push(push(emptyShadow(), LIB), "/romm-sync-settings");
  assert.equal(exitDelta(s, own), 2, "the Steam page below the record is unknown, so leave every entry of ours");
});

test("a different Steam page under ours is kept", () => {
  let s = push(push(emptyShadow(), HOME), TILE);
  s = push(s, LIB); s = push(s, "/library/app/999"); s = push(s, LIB);
  assert.equal(exitDelta(s, own), 1, "another game's page is where the user came from");
});

test("the run as recorded on the device: Home, tile, library, tile, app running, library", () => {
  // debug.log, 2026-12-04: "popping 4; recorded 6/6: /library/home > /library/app/… >
  // /romm-sync-library > /library/app/… > /apprunning > */romm-sync-library".
  let s = push(push(emptyShadow(), HOME), TILE);
  s = push(s, LIB); s = push(s, TILE); s = push(s, RUN); s = push(s, LIB);
  assert.equal(exitDelta(s, own), 4, "to the first tile page; Steam's next B is Home");
  assert.equal(s.entries[s.index - 4].path, TILE);
});
