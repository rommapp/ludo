// Every control says what it is to a screen reader (#131).
//
// The app is built from divs, so nothing here is free: a control without a
// role is skipped by a screen reader, and one without a name is read as just
// "button". This walks the screens and asks Chromium what it would announce.
//
// Needs `npm run build` first: this drives dist/.
import test, { before, after, describe } from "node:test";
import assert from "node:assert/strict";

import { PAD, distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";
import { auditControls, unannounced } from "./support/a11y.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[a11y.render] playwright not installed — skipping render tests"); }
const SKIP = !playwright ? "playwright is not installed" : !distIsBuilt() ? "no build — run `npm run build`" : false;

const PAGES = ["setup", "settings", "stats", "cores", "emulators", "bios", "platforms", "regions", "downloads", "library"];

describe("screen reader", { skip: SKIP }, () => {
  let server, browser;
  before(async () => {
    server = await startServer({ fixtures: POPULATED_FIXTURES });
    browser = await launchBrowser(playwright);
  });
  after(async () => { await browser?.close(); await server?.close(); });

  const announced = async (r, where) => {
    const controls = await auditControls(r.page);
    assert.ok(controls.length, `${where} has controls`);
    assert.deepEqual(unannounced(controls), [], `${where}: controls with no role or no name`);
    return controls;
  };

  for (const page of PAGES) {
    test(`every control on ${page} is announced`, async () => {
      const r = await openRoute(browser, server.origin, `/romm-sync-${page}`);
      try { await announced(r, page); } finally { await r.close(); }
    });
  }

  test("a settings switch says on or off, and follows a press", async () => {
    const r = await openRoute(browser, server.origin, "/romm-sync-settings");
    try {
      const find = async () => (await auditControls(r.page)).find((c) => c.name.startsWith("Show notifications"));
      const was = await find();
      assert.equal(was.role, "switch");
      await r.page.getByRole("switch", { name: /^Show notifications/ }).click();
      await r.page.waitForTimeout(300);
      assert.notEqual((await find()).states.checked, was.states.checked);
    } finally { await r.close(); }
  });

  test("the library and game pages say which tab is selected", async () => {
    const r = await openRoute(browser, server.origin, "/romm-sync-library");
    const selected = (controls) => controls.filter((c) => c.role === "tab" && c.states.selected).map((c) => c.name);
    try {
      assert.deepEqual(selected(await announced(r, "library")), ["Home"]);
      await r.activateText("Search");
      assert.deepEqual(selected(await announced(r, "search")), ["Search"]);
      await r.activateText("Platforms");
      assert.deepEqual(selected(await announced(r, "platforms tab")), ["Platforms"]);
      await r.activateText("Test Platform");
      const grid = await announced(r, "platform grid");
      assert.ok(grid.some((c) => c.name === "Harness Test Game, Downloaded"), "a tile says its name and that it is downloaded");
      await r.activateText("Harness Test Game", { key: "Shift+Enter" });
      const first = selected(await announced(r, "game page"));
      assert.equal(first.length, 1);
      await r.pressPad(PAD.BUMPER_RIGHT);
      const next = selected(await announced(r, "game page, next tab"));
      assert.equal(next.length, 1);
      assert.notDeepEqual(next, first);
    } finally { await r.close(); }
  });
});
