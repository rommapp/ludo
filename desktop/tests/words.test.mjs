// Which platform a standalone emulator plays (ui/app/words.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { hasWord } from "../../ui/app/words.ts";

test("a platform token matches as a whole word", () => {
  assert.ok(hasWord("playstation 3 ps3", "ps3"));
  assert.ok(hasWord("sony - playstation 3", "playstation 3"));
  assert.ok(hasWord("cps3 ps3", "ps3"), "a later match counts");
});

test("not inside another platform's name", () => {
  assert.ok(!hasWord("cp system iii cps3", "ps3"));
  assert.ok(!hasWord("cp system ii cps2", "ps2"));
  assert.ok(!hasWord("playstation 30", "playstation 3"));
  assert.ok(!hasWord("", "ps3"));
});
