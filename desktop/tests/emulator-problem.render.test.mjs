// shadPS4's launcher is here with no usable version picked: the game page, the
// tile and Settings ▸ Emulators say what to do, until it is done.
import test, { describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES as P } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[emulator-problem.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed" : !distIsBuilt() ? "no build — run `npm run build`" : false;
const SHOTS = process.env.LUDO_SHOTS;

const SAYS = "shadPS4 0.15 is too old. Open shadPS4 and pick 0.16 or newer.";
const shad = { key: "shadps4", name: "shadPS4", installed: false, executable: "", platforms: ["ps4"], active: true, installable: "PlayStation 4",
  problem: "english", problem_key: "engine.ps4TooOld", problem_vars: { version: "0.15" } };
const status = (s) => ({ ...P.get_emulator_status, standalone: [P.get_emulator_status.standalone[1], s] });
const game = { rom_id: 42, name: "Starfall", platform: "PlayStation 4", platform_slug: "ps4", is_downloaded: true, has_cover: false };
const platform = { key: "PlayStation 4", label: "PlayStation 4", count: 1, downloaded: 1 };
const fixtures = { ...P, get_emulator_status: status(shad),
  get_library_groups: { success: true, mode: "platform", groups: [platform] },
  get_library_games: { success: true, games: [game] },
  get_home_data: { success: true, continue_playing: [], recently_added: [game], collections: [], platforms: [platform] },
  get_game_detail: { ...P.get_game_detail, ...game } };

describe("an emulator the player has to put right", { skip: SKIP }, () => {
  async function at(path, run) {
    const srv = await startServer({ fixtures });
    const browser = await launchBrowser(playwright);
    let r;
    try {
      r = await openRoute(browser, srv.origin, path);
      await run(r.page);
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await browser.close(); await srv.close(); }
  }
  const shot = async (page, n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png` }); };
  const fix = (page) => page.route("**/api/get_emulator_status", (route) => route.fulfill({ contentType: "application/json",
    body: JSON.stringify({ result: status({ ...shad, installed: true, executable: "/x/Shadps4-sdl.AppImage", installable: "", problem: undefined }) }) }));

  test("the game page, until a good version is picked", () => at("/romm-sync-library", async (page) => {
    await page.getByText("PlayStation 4").first().click();
    await page.getByText("Starfall").last().click();
    const play = page.locator(".desk-focusable").filter({ hasText: /^\s*Play\s*$/ }).first();
    await play.waitFor({ timeout: 5000 });
    await play.evaluate((e) => e.focus());
    await page.getByText(SAYS).waitFor({ timeout: 5000 });
    await shot(page, "problem-game");
    await fix(page);
    await page.getByText(SAYS).waitFor({ state: "detached", timeout: 9000 });
  }));

  test("Settings ▸ Emulators", () => at("/romm-sync-emulators", async (page) => {
    await page.getByText(SAYS).waitFor({ timeout: 5000 });
    await page.getByText(SAYS).scrollIntoViewIfNeeded();
    await shot(page, "problem-emulators");
    await fix(page);
    await page.getByText(SAYS).waitFor({ state: "detached", timeout: 9000 });
  }));
});
