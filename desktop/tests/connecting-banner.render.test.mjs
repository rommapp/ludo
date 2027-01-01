// "Connecting to RomM…" on Home: every start connects, so with a library on
// screen it is only said when it takes long.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[connecting-banner.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

describe("the connecting banner", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  async function home(over, run) {
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES,
      get_service_status: { ...POPULATED_FIXTURES.get_service_status, status: "running", connection: "connecting", library_progress: null, ...over } } });
    let r;
    try {
      r = await openRoute(browser, srv.origin, "/romm-sync-library", { waitUntil: "load" });
      await run(r.page, r.page.getByText("Connecting to RomM…"));
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await srv.close(); }
  }

  test("only once it takes long", () => home({ snapshot_fetched_at: "2026-12-28T15:16:23+00:00" }, async (page, banner) => {
    await page.waitForTimeout(1500);
    assert.equal(await banner.count(), 0, "not on an ordinary start");
    await banner.first().waitFor({ timeout: 8000 });
  }));

  test("at once with no library yet", () => home({ snapshot_fetched_at: null }, async (page, banner) => {
    await banner.first().waitFor({ timeout: 3000 });
  }));
});
