// The Updates & DLC section on a PS3 game's Files tab (ui/app/ps3AddOns.tsx):
// a version installed without Ludo is replaced only after a yes, and an update
// that is on RomM says what it downloads.
//
// Needs `npm run build` first, like routes.render.test.mjs. Set
// LUDO_SCREENSHOT=<file.png> to keep a picture of the section.
import test, { describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer, PAD } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[ps3-addons.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const STATE = {
  kind: "base", title_id: "BCES00569", why_not: "", min_version: "v0.0.40-19401",
  installed: { version: "02.16", update: "02.16", dlc: [], managed: false },
  updates: [{ version: "02.15", file_name: "a.pkg" }, { version: "02.16", file_name: "b.pkg" }],
  dlc: [{ id: "CAR", file_name: "Car Pack.pkg", enabled: false, no_licence: false },
    { id: "LOST", file_name: "Lost Pack.pkg", enabled: false, no_licence: true }],
  server_updates: [{ version: "02.17", key: "update/c.pkg", file_name: "c.pkg", count: 1, size: 5000000 }],
  server_dlc: [{ key: "dlc/Track", file_name: "Track Pack", size: 100000 }],
  problems: [{ file_name: "zero.pkg", why: "empty-on-romm" }],
};
// Every reply that lists the test game, with the platform changed to the PS3.
const asPs3 = JSON.parse(JSON.stringify(POPULATED_FIXTURES), (k, v) => (k === "platform_slug" ? "ps3" : v));

describe("PS3 updates & DLC", { skip: SKIP }, () => {
  async function onFiles(state, run) {
    const srv = await startServer({ fixtures: { ...asPs3, ps3_add_ons: state, ps3_add_ons_progress: {} } });
    const browser = await launchBrowser(playwright);
    let r;
    try {
      r = await openRoute(browser, srv.origin, "/romm-sync-library");
      r.page.setDefaultTimeout(5000);
      const asked = [];
      await r.page.route("**/api/set_ps3_add_ons", (route) => {
        const args = route.request().postDataJSON().args;
        asked.push(args);
        const result = args[3] ? { status: "ok" } : { status: "foreign", version: "02.16" };
        return route.fulfill({ contentType: "application/json", body: JSON.stringify({ result }) });
      });
      await r.activateText("Platforms");
      await r.activateText("Test Platform");
      await r.activateText("Harness Test Game", { key: "Shift+Enter" });
      await r.pressPad(PAD.BUMPER_RIGHT);
      // A picker that opens takes the focus for its first row, late on a slow
      // machine: Enter only once the focus has stayed on the row asked for.
      const press = async (text) => {
        const row = r.page.locator(".desk-focusable[tabindex='0']", { hasText: text }).last();
        const stays = async () => {
          await row.focus();
          await r.page.waitForTimeout(300);
          return row.evaluate((el) => el === document.activeElement);
        };
        for (let i = 0; !(await stays()); i += 1) assert.ok(i < 20, `the focus never stayed on "${text}"`);
        await r.page.keyboard.press("Enter");
        await r.page.waitForTimeout(350);
      };
      await run({ r, asked, press, text: async () => (await r.probe()).text });
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await browser.close(); await srv.close(); }
  }
  // What a press leads to can take a slow machine a while.
  const until = async (get, ok) => {
    let now = await get();
    for (const end = Date.now() + 15000; !ok(now) && Date.now() < end; now = await get()) {
      await new Promise((go) => { setTimeout(go, 100); });
    }
    assert.ok(ok(now), `not there in time: ${JSON.stringify(now).slice(-900)}`);
    return now;
  };
  const has = (...wanted) => (now) => wanted.every((w) => now.includes(w));
  const shot = (r, name) => process.env.LUDO_SCREENSHOT
    && r.page.screenshot({ path: process.env.LUDO_SCREENSHOT.replace(/(\.png)?$/, `-${name}.png`) });

  test("DLC are ticked together, and a version put there by hand is asked about", () => onFiles(STATE,
    async ({ r, asked, press, text }) => {
      await until(text, has("Version 02.16 · installed outside Ludo · 1 more on RomM",
        "0 of 2 installed · 1 more on RomM"));
      await shot(r, "section");
      await press("0 of 2 installed");
      await press("All DLC");
      await shot(r, "dlc");
      await press("Install this selection");
      await until(() => asked, (a) => a.length > 0);
      assert.deepEqual(asked, [[asked[0]?.[0], "02.16", ["CAR", "dlc/Track"], false]],
        "one without its licence is not in 'all'");
      await until(text, has("Version 02.16 was installed outside Ludo"));
      await press("Replace it");
      await until(() => asked, (a) => a.length > 1);
      assert.deepEqual(asked[1].slice(1), ["02.16", ["CAR", "dlc/Track"], true]);
    }));

  test("the update list says what RomM would send", () => onFiles(STATE,
    async ({ r, asked, press, text }) => {
      await press("Version 02.16 · installed");
      await until(text, (now) => /Version 02\.17 · 1 file to download, [\d.]+ MB/.test(now));
      await shot(r, "update");
      await press("Original version");
      await until(() => asked, (a) => a.length > 0);
      assert.deepEqual(asked[0].slice(1), ["", [], false]);
    }));

  // Each kind of change on its own row, and in its own words.
  for (const { what, open, pick, row, other, says, after } of [
    { what: "dlc", open: "0 of 1 installed", pick: ["All DLC", "Install this selection"],
      row: "DLC Installing… 40%", other: "Update Version 02.16", says: "1 DLC installed",
      after: { version: "02.16", update: "02.16", dlc: ["CAR"], managed: true } },
    { what: "update", open: "Version 02.16", pick: ["Version 02.15"],
      row: "Update Installing… 40%", other: "DLC 0 of 1 installed", says: "Version 02.15",
      after: { version: "02.15", update: "02.15", dlc: [], managed: true } },
  ]) {
    const before = { ...STATE, server_updates: [], server_dlc: [], problems: [], dlc: [STATE.dlc[0]],
      installed: { version: "02.16", update: "02.16", dlc: [], managed: true } };
    test(`${what}: progress and result are its own`, () => onFiles(before, async ({ r, press, text }) => {
      const reply = (result) => ({ contentType: "application/json", body: JSON.stringify({ result }) });
      let done = false, finish;
      const finished = new Promise((go) => { finish = go; });
      await r.page.route("**/api/ps3_add_ons_progress", (route) => route.fulfill(reply(
        done ? {} : { state: "installing", percent: 40, file_name: "", what })));
      await r.page.route("**/api/ps3_add_ons", (route) => route.fulfill(reply(!done ? before
        : { ...before, installed: after, dlc: [{ ...STATE.dlc[0], enabled: after.dlc.length > 0 }] })));
      await r.page.route("**/api/set_ps3_add_ons", async (route) => {
        await finished;
        done = true;
        await route.fulfill(reply({ status: "ok" }));
      });
      await press(open);
      for (const p of pick) await press(p);
      await until(text, has(row, other));
      finish();
      await until(() => r.page.evaluate(() => document.body.innerText),
        has(what === "dlc" ? "DLC changed in RPCS3" : "Installed in RPCS3", says));
    }));
  }

  test("a DLC whose package was deleted is shown, and says why nothing changes", () => onFiles({
    ...STATE, dlc: [{ id: "EP-GONE", file_name: "EP-GONE", enabled: true, no_licence: false, gone: true }],
    installed: { version: "02.16", update: "02.16", dlc: ["EP-GONE"], managed: true },
  }, async ({ r, press, text }) => {
    await r.page.route("**/api/set_ps3_add_ons", (route) => route.fulfill({ contentType: "application/json",
      body: JSON.stringify({ result: { status: "gone", file_name: "EP-GONE" } }) }));
    await press("Version 02.16");
    await press("Version 02.15");
    await until(() => r.page.evaluate(() => document.body.innerText), has("no longer on this device"));
    await press("1 of 1 installed");
    await until(text, has("EP-GONE · package deleted"));
  }));

  test("without RPCS3 it says so and offers nothing", () => onFiles({ ...STATE, why_not: "none", installed: null },
    async ({ asked, press, text }) => {
      await press("Original version");
      await until(text, has("Install RPCS3 on this device first"));
      assert.deepEqual(asked, []);
    }));
});
