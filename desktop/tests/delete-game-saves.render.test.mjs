// Deleting a game says its saves go too, and asks when they aren't confirmed on
// RomM: from the game page, its menu and a tile.
import test, { describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES as P } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[delete-game-saves.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed" : !distIsBuilt() ? "no build — run `npm run build`" : false;
const SHOTS = process.env.LUDO_SHOTS;

const game = { rom_id: 42, name: "Starfall", platform: "Super Nintendo", platform_slug: "snes", is_downloaded: true, has_cover: false };
const platform = { key: "Super Nintendo", label: "Super Nintendo", count: 1, downloaded: 1 };
const fixtures = { ...P,
  get_library_groups: { success: true, mode: "platform", groups: [platform] },
  get_library_games: { success: true, games: [game] },
  get_home_data: { success: true, continue_playing: [], recently_added: [game], collections: [], platforms: [platform] },
  get_game_detail: { ...P.get_game_detail, ...game } };
const NOTE = "Also deletes its saves on this device. Synced saves stay on RomM.";

describe("deleting a game with saves", { skip: SKIP }, () => {
  async function on({ saves = 1, ask = "" }, run) {
    const srv = await startServer({ fixtures });
    const browser = await launchBrowser(playwright);
    const calls = [];
    let r;
    try {
      r = await openRoute(browser, srv.origin, "/romm-sync-library");
      const json = (route, result) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ result }) });
      await r.page.route("**/api/count_local_saves", (route) => json(route, saves));
      await r.page.route("**/api/delete_game", (route) => {
        const args = JSON.parse(route.request().postData() || "{}");
        const list = (Array.isArray(args) ? args : args.args ?? []).filter((a) => a != null);
        calls.push(list);
        return json(route, ask && list.length < 2 ? { success: false, ask } : { success: true });
      });
      await r.page.getByText("Super Nintendo").first().click();
      await r.page.locator(".desk-focusable").filter({ hasText: "Starfall" }).last().waitFor();
      await run(r.page, calls, r);
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await browser.close(); await srv.close(); }
  }
  const open = async (page) => {
    await page.getByText("Starfall").last().click();
    await page.getByRole("button", { name: "Delete", exact: true }).waitFor();
    await page.waitForTimeout(600);  // the page keeps putting focus on Play at first
  };
  const arm = async (page) => {
    await open(page);
    await page.getByRole("button", { name: "Delete", exact: true }).click();
    await page.getByText("Confirm delete").first().waitFor();
  };
  const until = async (what, fn) => {
    for (let i = 0; i < 50; i++) { if (await fn()) return; await new Promise((r) => setTimeout(r, 100)); }
    assert.fail(`waited for: ${what}`);
  };
  const shot = async (page, n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png` }); };
  const DIALOG = "Ludo couldn't sync the latest saves of Starfall. If you delete them here, they are lost.";

  test("saves on RomM: no question", () => on({}, async (page, calls) => {
    await arm(page);
    await page.getByText(NOTE).waitFor();
    await page.getByText("Confirm delete").first().click();
    await until("the game is gone", () => page.getByRole("button", { name: "Download" }).count());
    assert.deepEqual(calls, [[42]]);
  }));

  test("no saves, nothing said about them", () => on({ saves: 0 }, async (page) => {
    await arm(page);
    await page.waitForTimeout(400);
    assert.equal(await page.getByText(NOTE).count(), 0);
  }));

  // With the controller, so what A picks is what the dialog selected itself.
  test("keeping them is the first choice", () => on({ ask: "unsynced" }, async (page, calls, r) => {
    await open(page);
    const bin = page.getByRole("button", { name: "Delete", exact: true });
    await bin.evaluate((e) => e.focus());
    await r.pressPad(1);
    await page.getByText(NOTE).waitFor();
    await page.getByRole("button", { name: "Confirm delete" }).evaluate((e) => e.focus());
    await r.pressPad(1);
    await page.getByText(DIALOG).waitFor();
    await page.waitForTimeout(400);
    await shot(page, "delete-unsynced");
    await r.pressPad(1);
    await until("told", () => calls.length === 2);
    assert.deepEqual(calls, [[42], [42, "keep"]]);
    await until("the game is gone", () => page.getByRole("button", { name: "Download" }).count());
  }));

  test("deleting both", () => on({ ask: "unsynced" }, async (page, calls) => {
    await arm(page);
    await page.getByText("Confirm delete").first().click();
    await page.getByText("Delete game and saves").click();
    await until("told", () => calls.length === 2);
    assert.deepEqual(calls[1], [42, "delete"]);
  }));

  for (const how of ["Cancel", "Escape"]) test(`${how} deletes nothing`, () => on({ ask: "unknown" }, async (page, calls) => {
    await arm(page);
    await page.getByText("Confirm delete").first().click();
    await page.getByText("Ludo can't check that the saves of Starfall are on RomM. Any that aren't are lost if you delete them here.").waitFor();
    await page.waitForTimeout(300);
    await shot(page, "delete-unknown");
    if (how === "Cancel") await page.getByText("Cancel", { exact: true }).last().click();
    else await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Delete", exact: true }).waitFor();
    assert.ok(await page.getByText("Play", { exact: true }).count());
    assert.deepEqual(calls, [[42]]);
  }));

  test("the game menu", () => on({ ask: "unsynced" }, async (page, calls, r) => {
    await open(page);
    await r.pressPad(4);  // Y
    const row = page.locator(".desk-modal, [role=dialog], .romm-modal-collapse").locator(".desk-focusable", { hasText: /^\s*(Delete|Confirm delete)\s*$/ }).last();
    await row.waitFor();
    await row.evaluate((e) => e.focus());
    await r.pressPad(1);
    await page.getByText(NOTE).waitFor();
    await r.pressPad(1);
    await page.getByText(DIALOG).waitFor();
    assert.deepEqual(calls, [[42]]);
  }));

  test("a tile", () => on({ ask: "unsynced" }, async (page, calls) => {
    await page.locator(".desk-focusable").filter({ hasText: "Starfall" }).last().hover();
    const bin = page.locator(".romm-gt-btn").last();
    await bin.click();
    await page.getByText("Press again to delete Starfall and its saves on this device. Synced saves stay on RomM.").waitFor();
    await bin.click();
    await page.getByText(DIALOG).waitFor();
    await page.getByText("Delete game, keep saves").click();
    await until("told", () => calls.length === 2);
    assert.deepEqual(calls[1], [42, "keep"]);
  }));
});
