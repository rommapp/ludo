// The shaders in the in-game menu, on a real build.
import test from "node:test";
import assert from "node:assert/strict";

import { auditControls } from "./support/a11y.mjs";
import { distIsBuilt, launchBrowser, startServer } from "./support/render-harness.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[ingame-shaders.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed" : !distIsBuilt() ? "no build — run `npm run build`" : false;
const SHOTS = process.env.LUDO_SHOTS;

const ok = { success: true };
const pic = (c) => `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"><rect width="40" height="30" fill="${c}"/></svg>`)}`;
const ids = ["off", "tv", "curved", "royale", "handheld", "smooth", "videotape", "royale_full"];

async function menu(run, { use = ok, open = {}, size = null } = {}) {
  const srv = await startServer({ fixtures: {
    ingame_open: { ...ok, rom_id: 1, name: "Nova", platform: "NES", picture: pic("gray"), last_saved: null, can_save: true, can_restart: true, core_settings: true, shaders: true, synced: true, port: 1, discs: [], disc: 0, ...open },
    ingame_states: { ...ok, states: [] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok,
    ingame_shaders: { ...ok, in_use: "off", console: "NES", shaders: ids.map((id) => ({ id, heavy: id === "royale_full" })), pictures: { off: { picture: pic("white"), size: null }, tv: { picture: pic("blue"), size } } },
    ingame_use_shader: use,
  } });
  const browser = await launchBrowser(playwright);
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route(/ingame_show_shader/, async (route) => {
      const id = /"?(off|tv|curved|royale_full|royale|handheld|smooth|videotape)"?/.exec(route.request().postData())[1];
      await page.evaluate((x) => window.__asked.push(x), id);
      if (id === "royale_full") await new Promise((r) => setTimeout(r, 500));
      const body = { success: true, picture: pic(id === "royale_full" ? "red" : "green"), size: null };
      await route.fulfill({ contentType: "application/json", body: JSON.stringify({ result: body }) });
    });
    await page.addInitScript(() => {
      let combo;
      window.__asked = [];
      window.__combo = () => !!combo && (combo(), true);
      window.__rommDesktop = { ingame: { onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
        show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {} } };
    });
    await page.goto(`${srv.origin}/romm-sync-library`, { waitUntil: "networkidle" });
    await page.waitForTimeout(500);
    await page.waitForFunction(() => window.__combo(), null, { timeout: 10000 });
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(700);
    await page.locator('[data-ig="shader"]').click();
    await focusOn(page, "off");
    await run(page);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); await srv.close(); }
}
const focusOn = (page, id) => page.waitForFunction((x) => document.activeElement?.dataset.shader === x, id, { timeout: 5000 });
const behind = (page, src) => page.waitForFunction((x) => [...document.querySelectorAll(".ig-game")].pop()?.getAttribute("src") === x, src, { timeout: 3000 });
const shot = async (page, n) => { if (SHOTS) { await page.waitForTimeout(500); await page.screenshot({ path: `${SHOTS}/${n}.png` }); } };

test("the pictures come by themselves, the slow one when asked", { skip: SKIP }, async () => {
  await menu(async (page) => {
    await page.waitForFunction(() => document.querySelectorAll(".sh-p img").length === 7);
    assert.deepEqual(await page.evaluate(() => window.__asked.filter((x, i, a) => a.indexOf(x) === i)), ["curved", "royale", "handheld", "smooth", "videotape"]);
    await shot(page, "1-row");
    await page.keyboard.press("ArrowRight");
    await focusOn(page, "tv");
    await behind(page, pic("blue"));
    for (const id of ids.slice(2)) { await page.keyboard.press("ArrowRight"); await focusOn(page, id); }
    await behind(page, pic("gray"));       // nothing to show yet
    await shot(page, "2-heavy");
    assert.match(await page.locator(".desk-legend").innerText(), /Preview/);
    await page.keyboard.press("Space");
    await page.getByText("Loading preview").waitFor();
    await shot(page, "3-loading");
    await behind(page, pic("red"));
    await shot(page, "4-heavy-shown");
    assert.doesNotMatch(await page.locator(".desk-legend").innerText(), /Preview/);
    assert.deepEqual(await auditControls(page).then((r) => r.unnamed ?? []), []);
  });
});

test("the row fades at the edges, never over the tile in hand", { skip: SKIP }, async () => {
  await menu(async (page) => {
    // Still, and how far the tile in hand and its neighbour reach.
    const at = async (i) => {
      await page.waitForTimeout(150); await page.evaluate(() => { window.__x = null; });
      await page.waitForFunction(() => { const r = document.querySelector(".sh-r"), was = window.__x; window.__x = r.scrollLeft; return was === r.scrollLeft; }, null, { polling: 120 });
      return page.evaluate((n) => { const b = document.querySelectorAll(".sh-in")[n]?.getBoundingClientRect(); return b && [b.left, b.right]; }, i);
    };
    assert.ok((await at(0))[0] >= 69, "the first is clear of the fade");
    for (const [i, id] of ids.entries()) {
      if (i) { await page.keyboard.press("ArrowRight"); await focusOn(page, id); }
      const [left, right] = await at(i);
      assert.ok(left >= 69 && right <= 1211, `${id} is clear of the fade: ${left} to ${right}`);
      if (i < ids.length - 1) assert.ok((await at(i + 1))[0] < 1211, `what follows ${id} can be seen`);
    }
    await page.keyboard.press("ArrowLeft"); await page.keyboard.press("ArrowLeft"); await page.keyboard.press("ArrowLeft"); await page.keyboard.press("ArrowLeft");
    await focusOn(page, "royale");
    assert.ok((await at(2))[1] > 69, "what comes before can be seen on the way back");
  });
});

test("held, the menu is out of the way", { skip: SKIP }, async () => {
  await menu(async (page) => {
    const clear = () => page.evaluate(() => +getComputedStyle(document.querySelector(".ig-ui")).opacity);
    await page.keyboard.down("m");
    await page.waitForFunction(() => +getComputedStyle(document.querySelector(".ig-ui")).opacity === 0);
    await shot(page, "5-held");
    await page.keyboard.up("m");
    await page.waitForFunction(() => +getComputedStyle(document.querySelector(".ig-ui")).opacity === 1);
    assert.equal(await clear(), 1);
  });
});

test("the chosen one stays behind the menu, and up and down stay in the row", { skip: SKIP }, async () => {
  await menu(async (page) => {
    await page.keyboard.press("ArrowRight");
    await focusOn(page, "tv");
    await page.keyboard.press("ArrowDown");
    await focusOn(page, "tv");
    await page.keyboard.press("Enter");
    await page.locator('[data-shader="tv"][aria-pressed="true"]').waitFor();
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.activeElement?.dataset.ig === "shader");
    await behind(page, pic("blue"));
    assert.equal(await page.locator(".sh").count(), 0);
  });
});

test("one that could not be set is not marked", { skip: SKIP }, async () => {
  await menu(async (page) => {
    await page.keyboard.press("ArrowRight");
    await focusOn(page, "tv");
    await page.keyboard.press("Enter");
    await page.getByText("Couldn't change the shader").waitFor();
    assert.equal(await page.locator('[data-shader="off"]').getAttribute("aria-pressed"), "true");
  }, { use: { success: false } });
});

test("the game stays where Gaming Mode's picture had it", { skip: SKIP }, async () => {
  await menu(async (page) => {
    await page.keyboard.press("ArrowRight");
    await behind(page, pic("blue"));
    const at = await page.evaluate(() => { const r = document.querySelector(".ig-look").getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round); });
    assert.deepEqual(at, [170, 40, 941, 720]);
  }, { open: { game_size: null, picture_size: [1920, 1080] }, size: [1411, 1080] });
});
