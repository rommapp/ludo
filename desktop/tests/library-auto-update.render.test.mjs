// A change on RomM while Ludo is open: done by itself with automatic updates on,
// offered on a banner with them off.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[library-auto-update.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const changed = { success: true, stale: true, added: 9, removed: 0, platforms: ["Nintendo DS"] };

describe("a library that changed on RomM", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  async function home(check, refresh, run) {
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES,
      get_service_status: { ...POPULATED_FIXTURES.get_service_status, connection: "online", library_ready: true, library_progress: null },
      check_library_stale: check, refresh_from_romm: refresh } });
    const page = await browser.newPage();
    const asked = [];
    page.on("request", (q) => { const m = /api\/(check_library_stale|refresh_from_romm)/.exec(q.url()); if (m) asked.push(m[1]); });
    try {
      await page.goto(`${srv.origin}/romm-sync-library`, { waitUntil: "load" });
      const until = async (name) => { for (let i = 0; i < 100 && !asked.includes(name); i++) await page.waitForTimeout(100); assert.ok(asked.includes(name), `${name} was never asked`); };
      await until("check_library_stale");
      await run({ page, asked, until, banner: page.getByText("still seeing your last sync") });
    } finally { await page.close(); await srv.close(); }
  }

  test("is updated by itself, without a banner", () => home({ ...changed, auto: true }, { success: true, message: "ok" }, async ({ page, asked, until, banner }) => {
    await until("refresh_from_romm");
    await page.waitForTimeout(1500);
    assert.equal(await banner.count(), 0);
    assert.equal(await page.getByText("Library updated").count(), 0, "the backend tells it, once");
    assert.equal(asked.filter((a) => a === "refresh_from_romm").length, 1);
  }));

  // Home, and inside a platform: someone is in the middle of choosing a game.
  for (const where of ["Home", "a platform"]) {
    test(`leaves the selection where it is in ${where}`, () => home({ success: true, stale: false }, { success: true }, async ({ page }) => {
      let release;
      const held = new Promise((done) => { release = done; });
      await page.route(/api\/check_library_stale/, (r) => r.fulfill({ json: { result: { ...changed, auto: true } } }));
      let refreshing = false;
      await page.route(/api\/refresh_from_romm/, async (r) => { refreshing = true; await held; await r.fulfill({ json: { result: { success: true } } }); });
      await page.reload({ waitUntil: "load" });
      for (let i = 0; i < 100 && !refreshing; i++) await page.waitForTimeout(100);
      assert.ok(refreshing, "no update");
      await page.waitForTimeout(800);
      const at = () => page.evaluate(() => { const e = document.activeElement; return [e.getAttribute("aria-label") || e.innerText.slice(0, 60), Math.round(e.getBoundingClientRect().y)].join(" @ "); });
      if (where !== "Home") {
        await page.evaluate(() => [...document.querySelectorAll('[tabindex="0"]')].find((e) => /^Test Platform/.test(e.innerText.trim()))?.focus());
        await page.keyboard.press("Enter");
        await page.waitForTimeout(1200);
      }
      await page.keyboard.press("ArrowDown"); await page.waitForTimeout(600);
      const was = await at();
      assert.doesNotMatch(was, /^ @/, "nothing is selected");
      release();
      await page.waitForTimeout(1500);
      assert.equal(await at(), was);
    }));
  }

  test("is offered when that didn't work", () => home({ ...changed, auto: true }, { success: false, message: "no" }, async ({ until, banner }) => {
    await until("refresh_from_romm");
    await banner.first().waitFor({ timeout: 5000 });
  }));

  test("is only offered with automatic updates off", () => home({ ...changed, auto: false }, { success: true }, async ({ page, asked, banner }) => {
    await banner.first().waitFor({ timeout: 5000 });
    await page.waitForTimeout(500);
    assert.ok(!asked.includes("refresh_from_romm"));
  }));
});
