// Settings ▸ Emulators: choosing Eden or Ryujinx for Switch games (rommapp/ludo#124).
// The row is there only with both installed; its menu opens with a row focused
// for a controller, and picking the other one asks the backend for it.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer, PAD } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[switch-emulator.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const status = (active, installed) => ({
  ...POPULATED_FIXTURES.get_emulator_status,
  standalone: ["eden", "ryujinx"].map((key) => ({
    key, name: key === "eden" ? "Eden" : "Ryujinx", installed: installed.includes(key),
    executable: `/home/t/AppImages/${key}.AppImage`, active: key === active,
    platforms: key === active ? ["switch"] : [],
  })),
});

describe("Switch emulator choice", { skip: SKIP }, () => {
  async function onPage(emulators, run) {
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES, get_emulator_status: emulators } });
    const browser = await launchBrowser(playwright);
    let r;
    try {
      r = await openRoute(browser, srv.origin, "/romm-sync-emulators");
      await run(r);
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await browser.close(); await srv.close(); }
  }

  test("one installed: nothing to choose", () => onPage(status("ryujinx", ["ryujinx"]), async (r) => {
    const { text } = await r.probe();
    assert.ok(text.includes("Ryujinx"), text.slice(0, 300));
    assert.ok(!text.includes("Play Switch games with"), "a choice of one");
  }));

  test("both installed: a controller can change it", () => onPage(status("eden", ["eden", "ryujinx"]), async (r) => {
    const picks = [];
    await r.page.route("**/api/set_switch_emulator", (route) => {
      picks.push(route.request().postDataJSON().args);
      return route.fulfill({ contentType: "application/json",
        body: JSON.stringify({ result: { success: true, status: "ok", copied: 2 } }) });
    });
    await r.page.evaluate(() => [...document.querySelectorAll(".desk-focusable[tabindex='0']")]
      .find((e) => e.innerText.startsWith("Play Switch games with")).focus());
    await r.pressPad(PAD.OK, { settleMs: 500 });
    const focused = () => r.page.evaluate(() => document.activeElement?.innerText?.trim());
    assert.equal(await focused(), "Eden", "the menu opened with no row focused");
    await r.page.keyboard.press("ArrowDown");
    await r.page.waitForTimeout(200);
    assert.equal(await focused(), "Ryujinx");
    await r.pressPad(PAD.OK, { settleMs: 500 });
    assert.deepEqual(picks, [["ryujinx"]]);
    assert.match((await r.probe()).text, /Switch games now open in Ryujinx/);
  }));
});
