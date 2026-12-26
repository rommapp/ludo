// Settings ▸ Emulators ▸ Updates: one row per emulator, the cores folded into
// one, and a button for everything.
//
// Needs `npm run build` first, like routes.render.test.mjs.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { PAD, distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { console.warn("[emulator-updates.render] playwright not installed — skipping"); }
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const base = POPULATED_FIXTURES.emulator_updates;

describe("Emulator updates", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  async function onPage(state, run, { answer = { success: true }, more = {} } = {}) {
    const srv = await startServer({ fixtures: { ...POPULATED_FIXTURES, emulator_updates: state, ...more } });
    const r = await openRoute(browser, srv.origin, "/romm-sync-emulators");
    r.page.setDefaultTimeout(5000);
    const picks = [];
    await r.page.route("**/api/update_emulators", (route) => {
      picks.push(route.request().postDataJSON().args[0]);
      return route.fulfill({ contentType: "application/json",
        body: JSON.stringify({ result: answer }) });
    });
    try {
      await run(r, picks);
      assert.deepEqual(r.errors, []);
    } finally { await r.close(); await srv.close(); }
  }
  const sent = async (calls, wanted) => {
    for (const end = Date.now() + 5000; calls.length < wanted.length && Date.now() < end;) {
      await new Promise((go) => { setTimeout(go, 50); });
    }
    assert.deepEqual(calls, wanted);
  };
  const row = (r, text) => r.page.locator(".desk-focusable").filter({ hasText: text }).last();

  test("update all, one emulator, or one core", () => onPage(base, async (r, picks) => {
    let { text } = await r.probe();
    assert.ok(text.includes("1.0 → 1.1"), text.slice(0, 400));
    assert.ok(!text.includes("snes9x"), "the cores are not folded");
    await r.page.getByText("Update all (3)").click();
    await row(r, "1.0 → 1.1").click();
    await row(r, "2 RetroArch cores").click();
    await row(r, "snes9x").click();
    await row(r, "Update all the cores").click();
    await sent(picks, [["flatpak:x", "core:snes9x", "core:mgba"], ["flatpak:x"],
      ["core:snes9x"], ["core:snes9x", "core:mgba"]]);
  }));

  test("a run shows how far it is and takes no other", () => onPage({
    ...base, run: { ...base.run, active: true, id: "flatpak:x", name: "Emulator X", percent: 42,
      bytes_done: 42e6, bytes_total: 100e6, position: 1, count: 3 },
  }, async (r, picks) => {
    const { text } = await r.probe();
    assert.ok(text.includes("Updating 1 of 3") && text.includes("Downloading 42%"), text.slice(0, 400));
    await row(r, "42%").click();
    await r.settle(300);
    assert.deepEqual(picks, []);
  }));

  test("a run says when it installs, and when a game holds it", async () => {
    const run = { ...base.run, active: true, id: "flatpak:x", name: "Emulator X", position: 1, count: 1,
      bytes_done: 100e6, bytes_total: 100e6 };
    for (const [more, said] of [[{}, "Installing"], [{ waiting: true }, "On hold until you close the game"]]) {
      await onPage({ ...base, run: { ...run, ...more } }, async (r) => {
        const { text } = await r.probe();
        assert.ok(text.includes(said), text.slice(0, 400));
      });
    }
  });

  const failure = (id, group, name) => ({ id, group, name, why: "space",
    message: "in English", message_key: "emuUpdates.noSpace" });
  test("a failure says why and can be tried again", () => onPage({
    ...base, run: { ...base.run, failed: [failure("flatpak:x", "apps", "Emulator X")] },
  }, async (r, picks) => {
    await row(r, "1.0 → 1.1").filter({ hasText: "Not enough free space on the disk" }).click();
    await sent(picks, [["flatpak:x"]]);
  }));

  test("cores that failed are told while folded", () => onPage({
    ...base, run: { ...base.run, failed: [failure("core:mgba", "cores", "mgba"), failure("core:snes9x", "cores", "snes9x")] },
  }, async (r) => {
    await row(r, "2 updates failed").click();
    await row(r, "Could not update · Not enough free space on the disk").waitFor();
  }));

  test("one for the desktop only says so and is not started", () => onPage({
    ...base, items: base.items.map((i) => ({ ...i, desktop_only: i.id === "flatpak:x" })),
  }, async (r, picks) => {
    await row(r, "Update it in Desktop Mode (Discover)").click();
    await r.settle(300);
    await r.page.getByText("Update all (2)").click();
    await sent(picks, [["core:snes9x", "core:mgba"]]);
  }));

  for (const [reason, said] of [["playing", "Close the game or emulator first."],
    ["elsewhere", "already running in the other Ludo"]]) {
    test(`refused: ${reason}`, () => onPage(base, async (r) => {
      await row(r, "1.0 → 1.1").click();
      await r.page.getByText(said).first().waitFor();
    }, { answer: { success: false, reason } }));
  }

  test("save states are warned about when there is something to update", async () => {
    await onPage(base, async (r) => { await r.page.getByText("Save inside your games first").waitFor(); });
    await onPage({ ...base, items: [] }, async (r) => {
      await r.page.getByText("Everything is up to date").waitFor();
      assert.ok(!(await r.probe()).text.includes("Save inside your games first"));
    });
  });

  test("back to the older version, or delete it", () => onPage(base, async (r, picks) => {
    const calls = [];
    for (const rpc of ["rollback_emulator", "forget_previous_version"]) {
      await r.page.route(`**/api/${rpc}`, (route) => {
        calls.push([rpc, route.request().postDataJSON().args[0]]);
        return route.fulfill({ contentType: "application/json", body: JSON.stringify({ result: { success: true } }) });
      });
    }
    await row(r, "Older version: v2.9.251").filter({ hasText: "Crashed since its update" }).click();
    await r.page.getByText("Your saves and settings stay").waitFor();
    await r.page.getByText("Go back to v2.9.251").click();
    await row(r, "fceumm").click();
    await r.page.getByText("Delete the older version (").click();
    assert.equal(calls.length, 1, "deleted at the first press");
    await r.page.getByText("Confirm delete").click();
    await sent(calls, [["rollback_emulator", "standalone:pcsx2"], ["forget_previous_version", "core:fceumm"]]);
    assert.deepEqual(picks, []);
  }));

  test("Ryujinx's settings are warned about; a delete refused is told", () => onPage({ ...base, previous: [
    { ...base.previous[0], id: "standalone:ryujinx", name: "Ryujinx" }] }, async (r) => {
    await r.page.route("**/api/forget_previous_version", (route) => route.fulfill({
      contentType: "application/json", body: JSON.stringify({ result: { success: false } }) }));
    await row(r, "Older version: v2.9.251").click();
    await r.page.getByText("Ryujinx may return to the settings").waitFor();
    await r.page.getByText("Delete the older version (").click();
    await r.page.getByText("Confirm delete").click();
    await r.page.getByText("already running in the other Ludo").waitFor();
  }));

  test("the pad reaches it and picks", () => onPage(base, async (r) => {
    const calls = [];
    await r.page.route("**/api/rollback_emulator", (route) => {
      calls.push(route.request().postDataJSON().args[0]);
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ result: { success: true } }) });
    });
    for (let i = 0; i < 12 && !(await focused(r)).includes("v2.9.251"); i++) {
      await r.page.keyboard.press("ArrowDown");
      await r.page.waitForTimeout(350);
    }
    await r.pressPad(PAD.OK, { settleMs: 600 });
    assert.ok((await r.probe()).text.includes("Go back to v2.9.251"));
    await r.pressPad(PAD.OK, { settleMs: 300 });
    await sent(calls, ["standalone:pcsx2"]);
  }));

  test("going back shows how far it is, and why it failed", async () => {
    const run = { ...base.run, back: true, id: "standalone:pcsx2", name: "PCSX2", position: 1, count: 1 };
    await onPage({ ...base, run: { ...run, active: true, percent: 42 } }, async (r) => {
      await r.page.getByText("Going back…").waitFor();
      await row(r, "PCSX2").filter({ hasText: "42%" }).waitFor();
    });
    await onPage({ ...base, run: { ...run, failed: [failure("standalone:pcsx2", "standalone", "PCSX2")] } }, async (r) => {
      await row(r, "PCSX2").filter({ hasText: "Not enough free space on the disk" }).waitFor();
    });
  });

  test("a version the user left is not in Update all", () => onPage({
    ...base, items: base.items.map((i) => ({ ...i, held: i.id !== "core:mgba" })),
  }, async (r, picks) => {
    await r.page.getByText("Update all (1)").click();
    await row(r, "You went back from this version").click();
    await sent(picks, [["core:mgba"], ["flatpak:x"]]);
  }));

  test("nothing to go back to: no section", () => onPage({ ...base, previous: [] }, async (r) => {
    assert.ok(!(await r.probe()).text.includes("Go back to an older version"));
  }));

  test("a narrow window keeps the Back button whole", () => onPage(base, async (r) => {
    await r.page.setViewportSize({ width: 420, height: 800 });
    const box = await r.page.getByRole("button", { name: "Back" }).first().boundingBox();
    assert.ok(box.width >= 40, JSON.stringify(box));
  }));

  test("a source that did not answer is told", () => onPage({ ...base, failed_groups: ["apps"] }, async (r) => {
    await r.page.getByText("Could not check everything").waitFor();
  }));

  test("no emulator: nothing said to be up to date", () => onPage({ ...base, items: [] }, async (r) => {
    await r.page.getByText("Installed", { exact: false }).first().waitFor();
    await r.settle(500);
    assert.ok(!(await r.probe()).text.includes("Everything is up to date"));
  }, { more: { get_emulator_status: { success: true, installed: false, kind: "none", standalone: [] } } }));

  test("RetroDECK says it still has to be opened once", () => onPage({
    ...base, items: [{ id: "flatpak:net.retrodeck.retrodeck", group: "apps", name: "RetroDECK",
      current: "0.10.9b", latest: "0.10.10b", size: 26e8, open_after: true }],
  }, async (r) => {
    const { text } = await r.probe();
    assert.ok(text.includes("0.10.9b → 0.10.10b · 2.4 GB"), text.slice(0, 400));
    assert.ok(text.includes("Open RetroDECK once afterwards to finish"));
  }));

  // A backend that installs: `now` is what it answers, changed as it goes.
  const live = async (r) => {
    const live = { now: base };
    await r.page.route("**/api/emulator_updates", (route) => route.fulfill({
      contentType: "application/json", body: JSON.stringify({ result: live.now }) }));
    return live;
  };
  const focused = (r) => r.page.evaluate(() => {
    const e = document.activeElement;
    return e?.closest(".desk-app") ? (e.innerText || e.getAttribute("aria-label") || "").trim() : "";
  });

  for (const [what, arrive] of [["Update all", null], ["Emulator X", "Emulator X"]]) {
    test(`the pad starts "${what}" and is not lost when the rows go`, () => onPage(base, async (r, picks) => {
      const backend = await live(r);
      const dir = async (key) => { await r.page.keyboard.press(key); await r.page.waitForTimeout(350); };
      if (arrive) for (let i = 0; i < 4 && !(await focused(r)).includes(arrive); i++) await dir("ArrowDown");
      else for (let i = 0; i < 4 && !(await focused(r)).includes(what); i++) await dir(i % 2 ? "ArrowRight" : "ArrowUp");
      assert.ok((await focused(r)).includes(what), `on "${await focused(r)}"`);
      backend.now = { ...base, run: { ...base.run, active: true, id: "flatpak:x", name: "Emulator X",
        percent: 5, bytes_done: 3e6, bytes_total: 60e6, position: 1, count: 1 } };
      await r.pressPad(PAD.OK, { settleMs: 900 });
      assert.equal(picks.length, 1);
      // Its row is gone: the pad stays at that place, not up on Back.
      backend.now = { ...base, items: base.items.slice(1) };
      await r.page.getByText("Update all (2)").waitFor();
      await r.settle(400);
      if (arrive) assert.ok((await focused(r)).includes("RetroArch cores"), `on "${await focused(r)}"`);
      backend.now = { ...base, items: [] };
      for (let i = 0; i < 6 && !(await focused(r)).includes("Check for Updates"); i++) await dir("ArrowDown");
      await r.pressPad(PAD.OK, { settleMs: 300 });
      await r.page.getByText("Everything is up to date").waitFor();
      await r.settle(400);
      await dir("ArrowDown");
      assert.notEqual(await focused(r), "", "nothing holds the focus");
      const before = await focused(r);
      await dir("ArrowDown");
      assert.notEqual(await focused(r), before, "the pad no longer moves");
    }));
  }

  test("touch: a tap updates, opens the cores and flips the daily check", async () => {
    const srv = await startServer({ fixtures: POPULATED_FIXTURES });
    const context = await browser.newContext({ hasTouch: true, viewport: { width: 1280, height: 800 } });
    const r = await openRoute(context, srv.origin, "/romm-sync-emulators");
    r.page.setDefaultTimeout(5000);
    const calls = [];
    for (const rpc of ["update_emulators", "set_emulator_update_check"]) {
      await r.page.route(`**/api/${rpc}`, (route) => {
        calls.push(route.request().postDataJSON().args[0]);
        return route.fulfill({ contentType: "application/json", body: JSON.stringify({ result: { success: true } }) });
      });
    }
    try {
      await r.page.getByText("Update all (3)").tap();
      await row(r, "1.0 → 1.1").tap();
      await row(r, "2 RetroArch cores").tap();
      await row(r, "mgba").tap();
      await row(r, "Check every day").tap();
      await sent(calls, [["flatpak:x", "core:snes9x", "core:mgba"], ["flatpak:x"], ["core:mgba"], false]);
      assert.deepEqual(r.errors, []);
    } finally { await context.close(); await srv.close(); }
  });

  test("nothing to update", () => onPage({ ...base, items: [] }, async (r) => {
    const { text } = await r.probe();
    assert.ok(text.includes("Everything is up to date"), text.slice(0, 400));
    assert.ok(!text.includes("Update all"));
  }));
});
