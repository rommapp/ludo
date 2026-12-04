// The version picker's order and opening choice (ui/app/versionOrder.ts).
import { test } from "node:test";
import assert from "node:assert/strict";
import { openingVersion, regionRank, regionRanks, sortByRank } from "../../ui/app/versionOrder.ts";

const ranks = regionRanks(["USA", "World", "Europe", "Japan", "France", "Germany"]);
const MAIN = 1, J = 2, F = 3, G = 4;
const region = { [MAIN]: "Europe", [J]: "Japan", [F]: "France", [G]: "Germany" };
const rank = (id) => regionRank(region[id] || "", ranks);

test("regions rank by Settings ▸ Region order, case-insensitively", () => {
  assert.equal(regionRank("japan", ranks), 3);
  assert.equal(regionRank("USA, Europe", ranks), 0, "a multi-region file takes its best region");
  assert.ok(regionRank("Korea", ranks) > regionRank("Germany", ranks), "unknown regions go last");
  assert.ok(regionRank("", ranks) > regionRank("Germany", ranks), "no region goes last");
});

test("siblings sort by region order, ties keep RomM's order", () => {
  assert.deepEqual(sortByRank([G, F, J], rank), [J, F, G]);
  const same = [{ id: "a", r: "Europe" }, { id: "b", r: "Europe" }];
  assert.deepEqual(sortByRank(same, (v) => regionRank(v.r, ranks)).map((v) => v.id), ["a", "b"]);
});

test("opens on the version last played, while it is still here", () => {
  assert.equal(openingVersion(MAIN, [MAIN, G], G, rank), G);
  assert.equal(openingVersion(MAIN, [MAIN], G, rank), MAIN, "a deleted last version is ignored");
});

test("otherwise on the main version when it is here or nothing is", () => {
  assert.equal(openingVersion(MAIN, [], 0, rank), MAIN);
  assert.equal(openingVersion(MAIN, [G, MAIN], 0, rank), MAIN);
});

test("otherwise on the best-ranked version that is here", () => {
  assert.equal(openingVersion(MAIN, [G, F], 0, rank), F);
  assert.equal(openingVersion(MAIN, [G, J, F], 0, rank), J);
});

// A preferred language (Settings ▸ Region order) comes before the region order.
import { speaks, versionRank } from "../../ui/app/versionOrder.ts";

test("a version speaks a language through its tags or a one-language region", () => {
  assert.ok(speaks("fr", ["en", "fr", "de"], "Europe"));
  assert.ok(speaks("fr", [], "France"), "(France) alone is French");
  assert.ok(speaks("fr", [], "USA, Canada"), "a multi-region file speaks any of its regions' languages");
  assert.ok(!speaks("fr", ["en", "de"], "Europe"));
  assert.ok(!speaks("fr", [], "USA"), "no tag and no French region: unknown, not French");
  assert.ok(!speaks("", ["fr"], "France"), "no preference, nothing to speak");
});

test("versions that speak the preferred language rank first, then the region order", () => {
  const fr = (region, langs = []) => versionRank(region, langs, ranks, "fr");
  assert.ok(fr("Europe", ["en", "fr", "de"]) < fr("USA"), "Europe (En,Fr,De) beats USA, first in the region order");
  assert.ok(fr("Europe", ["en", "fr"]) < fr("France"), "two French versions: the region order decides (Europe before France here)");
  assert.ok(fr("USA") < fr("Japan"), "the others keep the region order");
  assert.equal(versionRank("Japan", [], ranks, ""), regionRank("Japan", ranks), "no preference: the region order alone");
});

// What a game's versions say about the preferred language, for the chip and
// the grids' filter.
import { gameLanguage, languageName } from "../../ui/app/versionOrder.ts";

test("a game speaks the language when any version does", () => {
  assert.equal(gameLanguage("fr", { languages: ["en"], regions: ["USA"], all_languages: ["en", "fr"] }), "yes", "the backend's union");
  assert.equal(gameLanguage("fr", { languages: ["French"], regions: ["Europe"] }), "yes", "RomM's names");
  assert.equal(gameLanguage("fr", { regions: ["France"] }), "yes", "a one-language region");
  assert.equal(gameLanguage("fr", { file_name: "G (USA).sfc", sibling_roms: [{ fs_name_no_ext: "G (Europe) (En,Fr)" }] }), "yes", "a sibling's filename tag");
});

test("a game that names other languages is 'no'; one that says nothing is 'unknown'", () => {
  assert.equal(gameLanguage("fr", { languages: ["en", "de"], regions: ["Europe"] }), "no");
  assert.equal(gameLanguage("fr", { regions: ["USA"] }), "no", "USA alone is an English release");
  assert.equal(gameLanguage("fr", { regions: ["Europe"] }), "unknown", "Europe implies no language");
  assert.equal(gameLanguage("fr", { file_name: "G (World).sfc" }), "unknown");
  assert.equal(gameLanguage("fr", {}), "unknown");
  assert.equal(gameLanguage("", { languages: ["fr"] }), "unknown", "no preference, nothing to ask");
});

test("a language's shown name", () => {
  assert.equal(languageName("fr"), "French");
  assert.equal(languageName("xx"), "xx");
});
