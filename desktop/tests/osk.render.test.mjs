// The on-screen keyboard (src/host/osk.ts): for a controller only, and the
// field keeps the focus. And up from the top of the account menu.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer, PAD } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[osk.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;
const OPTIONS = 4, LB = 9;

describe("on-screen keyboard", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  async function ludo(path, run, fixtures = {}) {
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES, ...fixtures } });
    let r;
    try {
      r = await openRoute({ newPage: async (o) => {
        const p = await browser.newPage(o);
        await p.addInitScript(() => { window.__rommNativePads = () => ["Xbox Wireless Controller (Vendor: 045e Product: 0b13)"]; });
        return p;
      } }, srv.origin, path, { waitUntil: "load" });
      const { page } = r;
      const pad = async (...ids) => {
        for (const id of ids) {
          if (typeof id === "string") await page.evaluate((d) => { window.__rommGamepad.direction(d); window.__rommGamepad.direction(null); }, id);
          else await page.evaluate((b) => { window.__rommGamepad.button(b, true); window.__rommGamepad.button(b, false); }, id);
          await page.waitForTimeout(40);
        }
      };
      const at = () => page.locator(".osk-in .osk-at").evaluate((e) => e.querySelector(".osk-on")?.textContent ?? e.dataset.key);
      // Walk to a key the way a thumb would.
      const go = async (want) => {
        const spot = (k) => page.evaluate((w) => {
          const e = [...document.querySelectorAll(".osk-key")].find((x) => (x.querySelector(".osk-on")?.textContent ?? x.dataset.key) === w);
          const q = e.getBoundingClientRect(); return { x: q.x + q.width / 2, y: q.y };
        }, k);
        const to = await spot(want);
        for (let i = 0; i < 20 && await at() !== want; i++) {
          const from = await spot(await at());
          await pad(Math.abs(from.y - to.y) > 5 ? (from.y < to.y ? "down" : "up") : (from.x < to.x ? "right" : "left"));
        }
        assert.equal(await at(), want);
      };
      const type = async (...keys) => { for (const k of keys) { await go(k); await pad(PAD.OK); } };
      const open = () => page.locator(".osk-in").count();
      const focus = () => page.evaluate(() => `${document.activeElement?.tagName}:${document.activeElement?.getAttribute("aria-label") ?? ""}`);
      await run({ r, page, pad, at, go, type, open, focus });
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await srv.close(); }
  }
  const search = async (t) => {
    await t.r.activateText("Search");
    await t.page.waitForTimeout(500);
    await t.page.locator('[aria-label="Search"].desk-focusable').first().focus();
  };
  const value = (t) => t.page.locator("input:visible").first().inputValue();

  test("typing with a controller", () => ludo("/romm-sync-library", async (t) => {
    await search(t);
    await t.pad(PAD.OK);
    assert.equal(await t.open(), 1);
    assert.match(await t.focus(), /^INPUT/, "the field keeps the focus");
    await t.page.waitForTimeout(350);               // keys are found by where they are
    await t.type("z", "e", "l", "d", "s");
    await t.pad(PAD.SECONDARY);
    await t.type("a");
    assert.equal(await value(t), "zelda");
    await t.pad(OPTIONS);
    await t.type("2");
    assert.equal(await value(t), "zelda 2");
    // The caret moves, and letters go in where it is.
    await t.pad(LB, LB, PAD.SECONDARY);
    assert.equal(await value(t), "zeld 2");
    await t.pad(PAD.BUMPER_RIGHT, PAD.BUMPER_RIGHT);
    await t.type("shift", "M", "m");
    assert.equal(await value(t), "zeld 2Mm", "shift is for one letter");
    await t.type("shift", "shift", "A", "B", "shift");
    assert.equal(await value(t), "zeld 2MmAB", "twice, until pressed again");
    // A trigger held is capitals until it is let go, and leaves Shift alone.
    const trigger = (id, down) => t.page.evaluate(([b, d]) => window.__rommGamepad.button(b, d), [id, down]);
    await trigger(7, true);
    await t.type("C", "D");
    await trigger(8, true); await trigger(7, false);
    await t.type("E");
    await trigger(8, false);
    await t.type("f");
    assert.equal(await value(t), "zeld 2MmABCDEf", "held for capitals");
    await t.pad(PAD.SECONDARY, PAD.SECONDARY, PAD.SECONDARY, PAD.SECONDARY);
    // Closed with the trigger down, it opens in lower case again.
    await trigger(7, true); await t.pad(PAD.CANCEL); await trigger(7, false);
    await t.pad(PAD.OK); await t.page.waitForTimeout(400);
    assert.match(await t.at(), /^[a-z]$/);
    await t.type("page", "@", "page");
    assert.match(await t.page.locator(".desk-legend").innerText(), /Done[\s\S]*LT[\s\S]*RT[\s\S]*Shift[\s\S]*Type[\s\S]*Delete[\s\S]*Space[\s\S]*Close/);
    await t.pad(PAD.CANCEL);
    assert.equal(await t.open(), 0);
    assert.equal(await t.focus(), "DIV:Search", "back on the field for the pad");
    assert.equal(new URL(t.page.url()).pathname, "/romm-sync-library", "B went no further");
    await t.page.waitForTimeout(400);
    assert.equal(await t.page.locator(".osk").count(), 0);
    assert.equal(await value(t), "zeld 2MmAB@");
  }));

  test("Done is Enter, and the setup page's fields stay above it", () => ludo("/romm-sync-setup", async (t) => {
    await t.r.activateText("Get started");
    await t.page.locator("input:visible").first().waitFor();
    await t.page.waitForTimeout(600);
    for (const f of await t.page.locator(".wiz-field:visible").all()) {
      await f.focus();
      await t.pad(PAD.OK);
      assert.equal(await t.open(), 1);
      await t.page.waitForTimeout(1300);
      const [field, panel] = [await f.boundingBox(), await t.page.locator(".osk-panel").boundingBox()];
      assert.ok(field.y > 0 && field.y + field.height < panel.y, `${JSON.stringify(field)} above ${panel.y}`);
      await t.type("a");
      await t.pad(PAD.CANCEL);
      await t.page.waitForTimeout(700);
    }
    const enter = t.page.evaluate(() => new Promise((r) => { window.addEventListener("keydown", (e) => r(e.key), { once: true }); setTimeout(() => r("none"), 3000); }));
    await t.page.locator(".wiz-field:visible").first().focus();
    await t.pad(PAD.OK);
    await t.pad(PAD.START);
    assert.equal(await enter, "Enter");
    assert.equal(await t.open(), 0);
  }));

  test("a field in a window: it is raised above the keyboard, and goes back", () => ludo("/romm-sync-library", async (t) => {
    await t.pad("down", PAD.START);
    // The menu takes the focus a moment after it opens; before that, Enter would
    // go to another row.
    await t.page.waitForFunction(() => { const a = document.activeElement; return a !== document.body && !!(a?.matches("[data-menu-row]") || a?.querySelector("[data-menu-row]")); });
    await t.page.getByText("Switch profile").waitFor();
    await t.r.activateText("Switch profile", { settleMs: 1000 });
    await t.page.focus('[data-pid="default"]');
    await t.r.pressPad(PAD.SECONDARY, { settleMs: 800 });
    await t.r.activateText("Rename");
    const field = t.page.locator(".wiz-field:visible").first();
    // A small window, where the field would be behind it.
    await t.page.setViewportSize({ width: 1280, height: 620 });
    // Once it has stopped moving, however long that takes a busy machine.
    const still = async (read) => {
      let was = await read();
      for (let same = 0; same < 4;) {
        await t.page.waitForTimeout(100);
        const now = await read();
        same = now === was ? same + 1 : 0;
        was = now;
      }
      return was;
    };
    const bottom = () => still(async () => { const b = await field.boundingBox(); return Math.round(b.y + b.height); });
    await t.page.waitForFunction(() => window.innerHeight === 620);
    const before = await bottom();
    await field.focus();
    await t.pad(PAD.OK);
    await t.page.waitForTimeout(500);
    const top = await still(async () => (await t.page.locator(".osk-panel").boundingBox()).y);
    assert.ok(before > top, `it would have been covered: ${before} below ${top}`);
    const raised = await bottom();
    assert.ok(raised < top, `${raised} above ${top}`);
    if (process.env.OSK_SHOT) await t.page.screenshot({ path: process.env.OSK_SHOT });
    await t.pad(PAD.CANCEL);
    await t.page.waitForTimeout(500);
    assert.equal(await bottom(), before);
  }, { get_profiles: {
    supported: true, current: "default", ask: false, steam: null, steam_accounts: [],
    profiles: [{ id: "default", name: "tester", custom_name: false, username: "tester", role: "admin", avatar: null, steam: [], signed_in: true, current: true, removable: false }],
  } }));

  test("a held X keeps deleting, until it is let go", () => ludo("/romm-sync-library", async (t) => {
    await search(t);
    await t.pad(PAD.OK);
    await t.page.locator("input:visible").first().fill("a long name to delete");
    await t.page.evaluate(() => window.__rommGamepad.button(3, true));
    await t.page.waitForTimeout(900);
    await t.page.evaluate(() => window.__rommGamepad.button(3, false));
    const left = (await value(t)).length;
    assert.ok(left < 19, `${left} left`);
    await t.page.waitForTimeout(300);
    assert.equal((await value(t)).length, left);
  }));

  test("a real keyboard or a mouse never opens it, and typing closes it", () => ludo("/romm-sync-library", async (t) => {
    await search(t);
    await t.page.keyboard.press("Enter");
    await t.page.waitForTimeout(150);
    assert.match(await t.focus(), /^INPUT/);
    assert.equal(await t.open(), 0, "Enter");
    await t.page.keyboard.type("so");
    await t.page.mouse.move(400, 400); await t.page.mouse.move(640, 102); await t.page.mouse.click(640, 102);
    assert.equal(await t.open(), 0, "a click");
    await t.pad(PAD.OK);
    assert.equal(await t.open(), 1, "A");
    await t.page.keyboard.type("nic");
    assert.equal(await t.open(), 0);
    assert.equal(await value(t), "sonic", "the first letter isn't lost");
    await t.pad(PAD.OK);
    assert.equal(await t.open(), 1);
    await t.page.keyboard.press("Escape");
    assert.equal(await t.open(), 0);
    assert.equal(new URL(t.page.url()).pathname, "/romm-sync-library");
  }));

  test("its keys can be clicked, and a click outside closes it", () => ludo("/romm-sync-library", async (t) => {
    await search(t);
    await t.pad(PAD.OK);
    await t.page.waitForTimeout(350);
    const key = await t.page.locator('[data-key="1-4"]').boundingBox();
    await t.page.mouse.move(600, 300); await t.page.mouse.move(key.x + 20, key.y + 20); await t.page.mouse.down(); await t.page.mouse.up();
    assert.equal(await value(t), "t");
    assert.equal(await t.open(), 1);
    await t.page.mouse.click(200, 300);
    await t.page.waitForTimeout(100);
    assert.equal(await t.open(), 0);
  }));

  test("up from the first row of the account menu is the last, and back", () => ludo("/romm-sync-library", async (t) => {
    await t.pad("down");
    await t.pad(PAD.START);
    await t.page.locator("[data-menu-row]").first().waitFor();
    await t.page.waitForTimeout(300);
    const row = () => t.page.evaluate(() => document.activeElement?.innerText?.trim() ?? "");
    const all = (await t.page.locator("[data-menu-row]").allInnerTexts()).map((s) => s.trim());
    for (let i = 0; i < 3 && await row() !== all[0]; i++) await t.pad("up");
    if (await row() === all[0]) await t.pad("up");
    assert.equal(await row(), all.at(-1));
    await t.pad("down");
    assert.equal(await row(), all[0]);
    await t.page.keyboard.press("ArrowUp");
    assert.equal(await row(), all.at(-1), "the arrow keys too");
    // Held, it stops at the end.
    await t.page.evaluate(() => window.__rommGamepad.direction("up"));
    await t.page.waitForTimeout(400 + 110 * (all.length + 6));
    const held = await row();
    await t.page.evaluate(() => window.__rommGamepad.direction(null));
    assert.equal(held, all[0]);
  }));
});
