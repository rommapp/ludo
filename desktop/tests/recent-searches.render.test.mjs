// Searches are remembered once they led to a game, and offered while the field
// is empty (ui/app/recentSearches.tsx). And downloads that get a Steam shortcut
// by themselves (startSteamAutoAdd in ui/app/steamShortcut.ts).
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer, PAD } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[recent-searches.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const GAME = { rom_id: 42, name: "Harness Test Game", platform: "Test Platform", platform_slug: "test", is_downloaded: true, has_cover: false };

describe("recent searches and downloads added to Steam", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  async function ludo({ path = "/romm-sync-library", replies = {}, recent = null }, run) {
    const asked = [];
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES, search_games: { success: true, games: [GAME] } } });
    const wrapped = { newPage: async (o) => {
      const page = await browser.newPage(o);
      await page.addInitScript((list) => {
        if (list && !localStorage.getItem("romm:recent-searches")) localStorage.setItem("romm:recent-searches", JSON.stringify(list));
        window.__rommDesktop = { ...(window.__rommDesktop || {}), launchSpec: () => ({ exe: "/ludo", startDir: "/", args: "" }) };
      }, recent);
      await page.route("**/api/*", (route) => {
        const rpc = new URL(route.request().url()).pathname.split("/").pop();
        if (!replies[rpc]) return route.fallback();
        const body = route.request().postData();
        asked.push([rpc, body]);
        return route.fulfill({ contentType: "application/json", body: JSON.stringify({ result: replies[rpc](body) }) });
      });
      return page;
    } };
    let r;
    try {
      r = await openRoute(wrapped, srv.origin, path, { waitUntil: "load" });
      const until = async (what, get) => {
        for (const end = Date.now() + 15000; ; await r.page.waitForTimeout(100)) {
          if (await get()) return;
          if (Date.now() > end) assert.fail(`never: ${what}\n${(await r.probe()).text.slice(0, 600)}`);
        }
      };
      const kept = () => r.page.evaluate(() => JSON.parse(localStorage.getItem("romm:recent-searches") || "[]"));
      const focus = () => r.page.evaluate(() => document.activeElement?.getAttribute("aria-label") || document.activeElement?.innerText || "");
      await run({ r, asked, until, kept, focus, input: () => r.page.locator("input:visible").first() });
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await srv.close(); }
  }

  test("only a search that led to a game is remembered", () => ludo({}, async (t) => {
    await t.r.activateText("Search");
    assert.ok(!/recent searches/i.test((await t.r.probe()).text), "nothing to show yet");
    await t.input().fill("har");
    await t.until("results", async () => (await t.r.page.locator(".romm-gt-wrap:visible").count()) === 1);
    assert.deepEqual(await t.kept(), []);
    await t.input().fill("Harness");
    await t.r.page.waitForTimeout(600);
    await t.r.page.locator(".romm-gt-wrap:visible").first().focus();
    await t.r.pressPad(PAD.SECONDARY, { settleMs: 1000 });
    assert.deepEqual(await t.kept(), ["Harness"]);
  }));

  test("a search with results is remembered on Enter, when cleared and when left", () => ludo({}, async (t) => {
    await t.r.activateText("Search");
    const found = () => t.until("results", async () => (await t.r.page.locator(".romm-gt-wrap:visible").count()) === 1);
    const type = async (s) => { await t.input().fill(s); await found(); await t.r.page.waitForTimeout(600); };
    await type("zelda");
    await t.input().press("Enter");
    await t.until("Enter keeps it", async () => (await t.kept()).join() === "zelda");
    // Deleted letter by letter: the whole word is kept, not what is left of it.
    await type("mario");
    await type("mar");
    assert.deepEqual(await t.kept(), ["zelda"]);
    await t.input().fill("");
    await t.until("clearing keeps it", async () => (await t.kept()).join() === "mario,zelda");
    await type("metroid");
    await t.r.page.getByText("Home", { exact: true }).first().click();
    await t.until("leaving keeps it", async () => (await t.kept()).join() === "metroid,mario,zelda");
  }));

  test("a search that finds nothing is not remembered", () => ludo({ replies: {
    search_games: () => ({ success: true, games: [] }),
  } }, async (t) => {
    await t.r.activateText("Search");
    await t.input().fill("qwxz");
    await t.r.page.waitForTimeout(700);
    await t.input().press("Enter");
    await t.input().fill("");
    await t.r.page.waitForTimeout(300);
    assert.deepEqual(await t.kept(), []);
  }));

  test("games in memory are shown before RomM answers, and stay when it leaves them out", async () => {
    const other = { ...GAME, rom_id: 7, name: "Another Harness" };
    await ludo({ replies: { search_games_local: () => ({ success: true, games: [GAME] }) } }, async (t) => {
      let answer;
      const gate = new Promise((r) => { answer = r; });
      await t.r.page.route("**/api/search_games", async (route) => { await gate; await route.fulfill({ json: { result: { success: true, games: [other] } } }); });
      const names = () => t.r.page.locator(".romm-gt-wrap:visible").evaluateAll((l) => l.map((e) => (/Another/.test(e.innerText + e.innerHTML) ? "other" : "local")).join());
      await t.r.activateText("Search");
      await t.input().fill("harness");
      await t.until("the local one", async () => (await names()) === "local");
      answer();
      await t.until("both, by name", async () => (await names()) === "other,local");
    });
  });

  test("one is searched again, removed, and all are cleared", () => ludo({ recent: ["zelda", "mario", "metroid"] }, async (t) => {
    await t.r.activateText("Search");
    await t.until("the list", async () => (await t.r.probe()).text.includes("metroid"));
    const press = async (key, want) => {
      await t.r.page.keyboard.press(key);
      await t.until(`${key} to ${want}`, async () => (await t.focus()).trim() === want);
    };
    await t.until("the field has the focus", async () => /Search/.test(await t.focus()));
    await press("ArrowDown", "zelda");
    await press("ArrowDown", "mario");
    await press("ArrowUp", "zelda");
    await press("ArrowUp", "Clear");
    await press("ArrowDown", "zelda");
    await t.r.page.locator('[aria-label="Remove mario from recent searches"]').focus();
    await t.r.page.keyboard.press("Enter");
    await t.until("it is gone", async () => (await t.kept()).join() === "zelda,metroid");
    await t.until("the next has the focus", async () => (await t.focus()) === "Remove metroid from recent searches");
    await press("ArrowLeft", "metroid");
    await t.r.page.keyboard.press("Enter");
    await t.until("it is searched", async () => (await t.input().inputValue()) === "metroid"
      && (await t.r.page.locator(".romm-gt-wrap:visible").count()) === 1);
    await t.until("the field has the focus", async () => /Search/.test(await t.focus()));
    await t.input().fill("");
    await t.until("the list is back", async () => /recent searches/i.test((await t.r.probe()).text));
    await t.r.page.locator(".desk-focusable:visible", { hasText: /^Clear$/ }).focus();
    await t.r.page.keyboard.press("Enter");
    await t.until("nothing is left", async () => (await t.kept()).length === 0
      && !/recent searches/i.test((await t.r.probe()).text));
    await t.until("the field has the focus again", async () => /Search/.test(await t.focus()));
  }));

  test("a download the backend reports is added to Steam, once", async () => {
    let left = [42, 43];
    await ludo({ replies: {
      get_pending_steam_adds: () => left,
      set_game_steam_shortcut: (body) => ({ success: !body.includes("43") }),
      finish_steam_add: (body) => { left = left.filter((id) => !body.includes(String(id))); return true; },
    } }, async (t) => {
      await t.until("the first is added", () => !left.includes(42));
      const adds = () => t.asked.filter(([rpc]) => rpc === "set_game_steam_shortcut");
      await t.until("the second is tried", () => adds().some(([, b]) => b.includes("43")));
      assert.match(adds()[0][1], /42.*true.*\/ludo/);
      assert.deepEqual(left, [43], "one that failed stays for later");
    });
  });

  test("the switch is in Settings, off, and tells the backend", async () => {
    let on = false;
    await ludo({ path: "/romm-sync-settings", replies: {
      get_steam_tile_status: () => ({ available: true, installed: true }),
      get_steam_auto_add: () => on,
      set_steam_auto_add: (body) => { on = body.includes("true"); return on; },
    } }, async (t) => {
      const row = t.r.page.locator('[role="switch"]', { hasText: "Add games you download" });
      await t.until("the row", async () => (await row.count()) === 1);
      assert.equal(await row.getAttribute("aria-checked"), "false");
      await row.focus();
      await t.r.page.keyboard.press("Enter");
      await t.until("it is on", async () => on && (await row.getAttribute("aria-checked")) === "true");
    });
  });
});
