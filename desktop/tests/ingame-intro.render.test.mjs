// The screen that says how the in-game menu is opened, between Play and the
// first game that has one.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[ingame-intro.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

describe("how the in-game menu is opened", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  // On the game's page, as a start from its Steam shortcut leaves it.
  async function onPage({ id, buttons = ["l3", "r3"], can_save = true, pad = true, tile = false, viewport }, run) {
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES } });
    const be = { calls: [], seen: false, buttons, launched: 0, asked: 0 };
    const game = { rom_id: 42, name: "Home Alone", platform: "SNES", platform_slug: "snes", is_downloaded: true, has_cover: true, file_name: "a.sfc" };
    const reply = {
      get_game_launch_info: () => ({ success: true, ready: true, known: true, downloaded: true, connected: true, game }),
      ingame_intro: () => { be.asked += 1; return be.seen || !be.buttons.length ? { show: false }
        : { show: true, buttons: be.buttons, can_save, can_restart: can_save }; },
      ingame_intro_seen: () => { be.seen = true; return { success: true }; },
      get_ingame_combo: () => be.buttons,
      set_ingame_combo: (sent) => { be.buttons = [sent].flatMap((x) => x.args ?? x)[0]; return be.buttons; },
      launch_game: () => { be.launched += 1; return { success: true }; },
    };
    const wrapped = { newPage: async (o) => {
      const page = await browser.newPage(viewport ? { ...o, viewport } : o);
      await page.addInitScript(({ pad, tile, id }) => {
        if (id) window.__rommNativePads = () => [id];
        const off = () => () => {};
        if (pad) localStorage.setItem("romm.lastPadFamily", "xbox"); else localStorage.removeItem("romm.lastPadFamily");
        window.__rommDesktop = { ...(window.__rommDesktop || {}),
          takeLaunch: () => (tile ? null : { romId: 42, closeAfter: false }), onLaunch: off,
          ingame: { onCombo: off, onTick: off, show() {}, hide() {}, back() {}, setButtons() {}, capture: off } };
      }, { pad, tile, id });
      await page.route("**/api/*", (route) => {
        const rpc = new URL(route.request().url()).pathname.split("/").pop();
        if (!reply[rpc]) return route.fallback();
        let sent = null;
        try { sent = route.request().postDataJSON(); } catch { /* none */ }
        return route.fulfill({ contentType: "application/json", body: JSON.stringify({ result: reply[rpc](sent) }) });
      });
      return page;
    } };
    let r;
    const until = async (what, get) => {
      for (const end = Date.now() + 15000; ; await r.page.waitForTimeout(80)) {
        if (await get()) return;
        if (Date.now() > end) assert.fail(`never: ${what}\n${(await r.probe()).text.slice(0, 600)}`);
      }
    };
    try {
      r = await openRoute(wrapped, srv.origin, "/romm-sync-library", { waitUntil: "load" });
      if (tile) {
        await r.activateText("Platforms");
        await r.activateText("Test Platform");
        await run({ page: r.page, be, until, play: { click: () => r.activateText("Harness Test Game", { key: "Enter" }) } });
        assert.deepEqual(r.errors, []);
        return;
      }
      await until("the start from Steam", () => be.launched === 1);
      assert.equal(be.asked, 0, "a start from Steam goes straight into the game");
      const button = r.page.locator(".desk-focusable", { hasText: /^Play$/ }).last();
      await button.waitFor({ timeout: 15000 });
      await run({ page: r.page, be, until, play: { click: async () => { await button.focus(); await r.page.keyboard.press("Enter"); } } });
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await srv.close(); }
  }
  const title = (page, text) => page.locator(".ii-says", { hasText: text });

  test("shown before the first game, and never again", () => onPage({}, async ({ page, be, until, play }) => {
    await play.click();
    await title(page, "Hold both sticks in to open the menu").waitFor();
    assert.equal(be.launched, 1, "the game waits");
    assert.deepEqual(await page.locator("[data-lit]").evaluateAll((e) => e.map((x) => x.dataset.lit).sort()), ["l3", "r3"]);
    assert.deepEqual(await page.locator(".ii-face").allTextContents(), ["Continue", "Save", "Load", "Restart", "Exit"]);
    await page.waitForFunction(() => /Start game/.test(document.activeElement?.textContent ?? ""));
    await page.keyboard.press("Enter");
    await until("the game", () => be.launched === 2);
    assert.equal(be.seen, true);
    await page.locator(".ii-says").waitFor({ state: "detached" });
    await play.click();
    await until("the next game", () => be.launched === 3);
    assert.equal(await page.locator(".ii-says").count(), 0);
  }));

  test("Back starts nothing, and it is shown again", () => onPage({}, async ({ page, be, play }) => {
    await play.click();
    await title(page, "Hold both sticks").waitFor();
    await page.keyboard.press("Escape");
    await page.locator(".ii-says").waitFor({ state: "detached" });
    assert.deepEqual([be.launched, be.seen], [1, false]);
    await play.click();
    await title(page, "Hold both sticks").waitFor();
  }));

  // A on a cover starts the game without going through its page.
  test("also when started from its tile", () => onPage({ tile: true }, async ({ page, be, until, play }) => {
    await play.click();
    await title(page, "Hold both sticks").waitFor({ timeout: 8000 });
    assert.equal(be.launched, 0);
    await page.waitForFunction(() => /Start game/.test(document.activeElement?.textContent ?? ""));
    await page.keyboard.press("Enter");
    await until("the game", () => be.launched === 1);
    assert.equal(be.seen, true);
  }));

  // X is at the top of the makers' own pads for Linux, which is what is listened to.
  for (const [kind, id, x, says] of [
    ["xbox", "Xbox Wireless Controller (Vendor: 045e Product: 0b13)", "w", "L1 + X"],
    ["ps5", "DualSense Wireless Controller (Vendor: 054c Product: 0ce6)", "n", "L1 + △"],
    ["ps4", "Sony Interactive Entertainment Wireless Controller (Vendor: 054c Product: 09cc)", "n", "L1 + △"],
    ["switch", "Nintendo Switch Pro Controller (Vendor: 057e Product: 2009)", "n", "L1 + X"],
    ["deck", "Valve Software Steam Controller (Vendor: 28de Product: 1205)", "w", "L1 + X"],
    ["xbox", "Some Gamepad (Vendor: 0810 Product: 0001)", "w", "L1 + X"],
  ]) test(`the controller in use is drawn: ${id.split(" (")[0]}`, () => onPage({ id, buttons: ["l1", "x"] }, async ({ page, play }) => {
    await play.click();
    await title(page, `Hold ${says} to open the menu`).waitFor();
    assert.equal(await page.locator(".ii-pad").getAttribute("data-pad"), kind);
    assert.deepEqual(await page.locator("[data-lit]").evaluateAll((e) => e.map((n) => [n.dataset.lit, n.dataset.b]).sort()), [["l1", "l1"], ["x", x]]);
  }));

  test("other buttons are lit and named, also when changed there", () => onPage({ buttons: ["l1", "r1", "y"] }, async ({ page, be, until, play }) => {
    await play.click();
    await title(page, "Hold L1 + R1 + Y to open the menu").waitFor();
    assert.equal(await page.locator("[data-lit]").count(), 3);
    await page.waitForFunction(() => /Start game/.test(document.activeElement?.textContent ?? ""));
    const at = (re) => page.waitForFunction((s) => new RegExp(s).test(document.activeElement?.textContent ?? ""), re, { timeout: 5000 });
    const keys = async (...all) => { for (const k of all) { await page.keyboard.press(k); await page.waitForTimeout(60); } };
    await keys("ArrowRight");
    await at("^Change buttons$");
    // The gamepad's own way of bringing what has focus into view.
    assert.deepEqual(await page.locator(".ii-root").evaluate((e) => {
      document.activeElement.scrollIntoView({ block: "nearest", inline: "nearest" });
      e.scrollBy(80, 80);
      return [e.scrollLeft, e.scrollTop];
    }), [0, 0], "the screen stays put");
    await keys("Enter");
    await at("^L3");
    await keys("ArrowDown", "Enter");
    await title(page, "Hold Select + Start to open the menu").waitFor();
    assert.deepEqual(be.buttons, ["select", "start"]);
    // Turned off there: said, and the game can still be started.
    await at("^Change buttons$");
    await keys("Enter");
    await at("^L3");
    await keys("ArrowDown", "ArrowDown", "ArrowDown", "Enter");
    await title(page, "The in-game menu is off").waitFor();
    assert.equal(await page.locator("[data-lit]").count(), 0);
    await at("^Change buttons$");
    await keys("ArrowLeft", "Enter");
    await until("the game", () => be.launched === 2);
  }));

  test("only what that game's menu has", () => onPage({ can_save: false }, async ({ page, play }) => {
    await play.click();
    await page.getByText("Pause or exit while you play.").waitFor();
    assert.deepEqual(await page.locator(".ii-face").allTextContents(), ["Continue", "Exit"]);
  }));

  test("not for someone without a controller", () => onPage({ pad: false }, async ({ be, until, play }) => {
    await play.click();
    await until("the game", () => be.launched === 2);
    assert.equal(be.asked, 0);
  }));

  for (const [width, height] of [[854, 534], [1280, 720], [2560, 1080]]) {
    test(`everything fits in ${width}x${height}`, () => onPage({ viewport: { width, height } }, async ({ page, play }) => {
      await play.click();
      await page.locator(".ii-acts").waitFor();
      await page.waitForTimeout(400);
      const out = await page.evaluate(() => {
        const root = document.querySelector(".ii-root").getBoundingClientRect();
        const at = (s) => document.querySelector(s).getBoundingClientRect();
        const boxes = [".ii-game", ".ii-both", ".ii-says", ".ii-does", ".ii-acts"].map((s) => [s, at(s)]);
        return boxes.flatMap(([s, b], i) => [
          ...(b.left < root.left || b.right > root.right || b.bottom > root.bottom || b.top < root.top ? [`${s} is cut off`] : []),
          ...(i && b.top < boxes[i - 1][1].bottom - 1 ? [`${s} lies over ${boxes[i - 1][0]}`] : [])]);
      });
      assert.deepEqual(out, []);
      if (process.env.SHOTS) {
        await page.evaluate(() => document.getAnimations().forEach((a) => { a.pause(); a.currentTime = 3000; }));
        await page.screenshot({ path: `${process.env.SHOTS}/intro-${width}.png` });
      }
    }));
  }
});
