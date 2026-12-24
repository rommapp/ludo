// Joining the PS3 folders of RetroArch and RPCS3 (ui/app/ps3Link.tsx): asked
// before a launch when both hold something. With a controller: the save to go
// on with can be changed, a yes sends it and starts the game, and B does
// neither.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer, PAD } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[ps3-link.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const ASK = { success: false, ps3_link: { conflicts: [
  { id: "save-1", name: "Jak and Daxter", own: 1700000000, core: 1800000000 },
] } };

describe("PS3 shared folder", { skip: SKIP }, () => {
  async function onQuestion(run) {
    const srv = await startServer({ fixtures: POPULATED_FIXTURES });
    const browser = await launchBrowser(playwright);
    let r;
    try {
      r = await openRoute(browser, srv.origin, "/romm-sync-library");
      r.page.setDefaultTimeout(5000);
      await r.activateText("Platforms");
      await r.activateText("Test Platform");
      await r.activateText("Harness Test Game", { key: "Shift+Enter" });
      const answers = [], launches = [];
      const reply = (route, result) => route.fulfill({
        contentType: "application/json", body: JSON.stringify({ result }) });
      await r.page.route("**/api/launch_game", (route) => {
        launches.push(answers.length);
        return reply(route, answers.length ? { success: true } : ASK);
      });
      await r.page.route("**/api/answer_ps3_link", (route) => {
        answers.push(route.request().postDataJSON().args);
        return reply(route, { success: true });
      });
      await r.page.locator('.desk-focusable[aria-label="Play"]').press("Enter");
      await r.page.getByText("One folder for both PS3 emulators").waitFor();
      if (process.env.LUDO_SCREENSHOT) await r.page.screenshot({ path: process.env.LUDO_SCREENSHOT });
      await r.page.waitForTimeout(300);
      const focused = () => r.page.evaluate(() => document.activeElement?.innerText?.trim());
      await run({ r, answers, launches, focused });
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await browser.close(); await srv.close(); }
  }

  test("the newer save is offered, the other can be picked, then the game starts", () => onQuestion(
    async ({ r, answers, launches, focused }) => {
      await r.page.getByRole("button", { name: "Jak and Daxter · RetroArch" }).press("Enter");
      await r.page.waitForTimeout(200);
      assert.match(await focused(), /^Jak and Daxter · RPCS3/);
      await r.page.keyboard.press("ArrowDown");
      await r.page.waitForTimeout(200);
      assert.equal(await focused(), "Share one folder");
      await r.page.keyboard.press("Enter");
      await r.page.waitForTimeout(600);
      assert.deepEqual(answers, [[true, { "save-1": "own" }]]);
      assert.deepEqual(launches, [0, 1], "launched again once answered");
    }));

  test("B leaves the folders alone and starts nothing", () => onQuestion(
    async ({ r, answers, launches }) => {
      await r.pressPad(PAD.CANCEL, { settleMs: 500 });
      assert.equal(await r.page.getByRole("dialog").count(), 0);
      assert.deepEqual([answers, launches], [[], [0]]);
    }));
});
