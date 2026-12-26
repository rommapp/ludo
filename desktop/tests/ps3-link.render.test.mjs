// Joining the PS3 folders of RetroArch and RPCS3 (ui/app/ps3Link.tsx): asked
// before a launch when both hold something. A yes asks which of two saves that
// differ to use, sends that and starts the game; B at either question does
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

const conflict = (id) => ({ id: `home/1/savedata/${id}`, name: "Jak and Daxter", own: 1700000000, core: 1800000000 });
const ask = (...ids) => ({ success: false, ps3_link: { conflicts: ids.map(conflict) } });

describe("PS3 shared folder", { skip: SKIP }, () => {
  async function onQuestion(run, question = ask("save-1")) {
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
        return reply(route, answers.length ? { success: true } : question);
      });
      await r.page.route("**/api/answer_ps3_link", (route) => {
        answers.push(route.request().postDataJSON().args);
        return reply(route, { success: true });
      });
      await r.page.locator('.desk-focusable[aria-label="Play"]').press("Enter");
      await r.page.getByText("Share PS3 files?").waitFor();
      if (process.env.LUDO_SCREENSHOT) await r.page.screenshot({ path: process.env.LUDO_SCREENSHOT });
      await r.page.waitForTimeout(300);
      await run({ r, answers, launches });
      assert.deepEqual(r.errors, []);
    } finally { await r?.close(); await browser.close(); await srv.close(); }
  }

  const share = async (r) => {
    await r.page.getByRole("button", { name: "Share", exact: true }).press("Enter");
    await r.page.getByText("Jak and Daxter").waitFor();
    await r.page.waitForTimeout(400);
  };

  test("a save that differs is asked about, then the game starts", () => onQuestion(
    async ({ r, answers, launches }) => {
      await share(r);
      if (process.env.LUDO_SCREENSHOT) await r.page.screenshot({ path: `${process.env.LUDO_SCREENSHOT}.save.png` });
      assert.deepEqual(answers, [], "nothing is done before the save is picked");
      await r.page.getByText("Use RPCS3's").click();
      await r.page.waitForTimeout(600);
      assert.deepEqual(answers, [[true, { "home/1/savedata/save-1": "own" }]]);
      assert.deepEqual(launches, [0, 1], "launched again once answered");
    }));

  test("two saves of one game are told apart, and asked about in turn", () => onQuestion(
    async ({ r, answers, launches }) => {
      await share(r);
      for (const [folder, pick] of [["save-1", "Use RetroArch's"], ["save-2", "Use RPCS3's"]]) {
        await r.page.getByText(`Jak and Daxter (${folder})`).waitFor();
        assert.equal(await r.page.getByRole("dialog").count(), 1);
        await r.page.waitForTimeout(400);
        await r.page.getByText(pick).click();
      }
      await r.page.waitForTimeout(600);
      assert.deepEqual(answers, [[true, { "home/1/savedata/save-1": "core", "home/1/savedata/save-2": "own" }]]);
      assert.deepEqual(launches, [0, 1]);
    }, ask("save-1", "save-2")));

  test("B on a save leaves everything as it is", () => onQuestion(
    async ({ r, answers, launches }) => {
      await share(r);
      await r.pressPad(PAD.CANCEL, { settleMs: 500 });
      assert.equal(await r.page.getByRole("dialog").count(), 0);
      assert.deepEqual([answers, launches], [[], [0]]);
    }));

  test("B leaves the folders alone and starts nothing", () => onQuestion(
    async ({ r, answers, launches }) => {
      await r.pressPad(PAD.CANCEL, { settleMs: 500 });
      assert.equal(await r.page.getByRole("dialog").count(), 0);
      assert.deepEqual([answers, launches], [[], [0]]);
    }));
});
