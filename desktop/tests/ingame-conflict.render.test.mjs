// The in-game menu's page and the save-conflict prompt, on a real build.
import test from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, startServer } from "./support/render-harness.mjs";

let playwright = null;
try {
  playwright = await import("playwright");
} catch {
  console.warn("[ingame-conflict.render] playwright not installed — skipping");
}
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

async function withPage(fixtures, init, run) {
  const srv = await startServer({ fixtures });
  const browser = await launchBrowser(playwright);
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(init);
    await page.goto(`${srv.origin}/romm-sync-library`, { waitUntil: "networkidle" });
    await run(page, srv);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
    await srv.close();
  }
}
const focused = (page) => page.evaluate(() => document.activeElement?.innerText?.trim());
const conflict = (untracked) => ({
  get_save_conflicts: [{
    id: "1:a.srm", prompt: true, untracked, rom_id: 1, game: "Star Wars", file_name: "a.srm",
    local: { updated_at: "2026-07-21T10:26:21Z" },
    server: { updated_at: "2026-09-14T19:12:00Z", device: "steamdeck" },
  }],
});

for (const untracked of [true, false]) {
  test(`the prompt ${untracked ? "admits it can't tell" : "says both changed"}, and starts on the newer save`, { skip: SKIP }, async () => {
    await withPage(conflict(untracked), () => {}, async (page) => {
      await page.getByText("Save conflict").first().waitFor({ timeout: 20000 });
      await page.waitForTimeout(1500);
      const text = await page.evaluate(() => document.body.innerText);
      assert.equal(text.includes("These saves differ"), untracked);
      assert.equal(text.includes("Changed here and on steamdeck"), !untracked);
      assert.match(text, /Jul 21, 2026 · \d+ d ago/);
      assert.equal(await focused(page), "Use steamdeck's");
    });
  });
}

test("a save question waits for the game to end", { skip: SKIP }, async () => {
  const fixtures = { ...conflict(false), game_running: { running: true } };
  await withPage(fixtures, () => {}, async (page) => {
    await page.waitForTimeout(11000);   // past the first look and the next one
    assert.equal(await page.getByText("Save conflict").count(), 0);
    fixtures.game_running.running = false;
    await page.getByText("Save conflict").first().waitFor({ timeout: 35000 });
  });
});

test("a question still open when a game starts makes way, and comes back after it", { skip: SKIP }, async () => {
  const ok = { success: true };
  const fixtures = { ...conflict(false), game_running: { running: false },
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok };
  await withPage(fixtures, () => {
    let combo;
    window.__combo = () => combo();
    window.__asked = [];
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {},
    } };
    const real = window.fetch;
    window.fetch = (u, ...a) => {
      if (/api\/resolve_save_conflict/.test(String(u?.url ?? u))) window.__asked.push(1);
      return real(u, ...a);
    };
  }, async (page) => {
    await page.getByText("Save conflict").first().waitFor({ timeout: 20000 });
    fixtures.game_running.running = true;
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(900);
    assert.equal(await page.getByText("Save conflict").count(), 0);
    assert.equal(await page.evaluate(() => document.activeElement?.dataset?.ig), "continue");
    await page.locator('[data-ig="continue"]').click();
    fixtures.game_running.running = false;
    await page.getByText("Save conflict").first().waitFor({ timeout: 35000 });
    assert.deepEqual(await page.evaluate(() => window.__asked), []);
  });
});

test("notices stay off the in-game menu, but for its own", { skip: SKIP }, async () => {
  const ok = { success: true };
  const state = { slot: 0, time: 1766000000, before_loading: false, other_core: false, picture: "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==" };
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [state] }, ingame_running: { running: true },
    ingame_pause: ok, ingame_resume: ok, ingame_load: { success: false }, ingame_exit: { success: false, message: "" },
    get_service_status: { connection: "connected", library_progress: { loaded: 13500, total: 17067, platform_name: "Commodore C64" } },
  }, () => {
    let combo;
    window.__combo = () => combo();
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {},
    } };
  }, async (page) => {
    const notice = page.locator(".desk-toast").first();
    await notice.waitFor({ timeout: 15000 });
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    assert.ok(await page.locator(".desk-toast").count(), "the notice went by itself");
    assert.equal(await notice.isVisible(), false);
    await page.locator('[data-ig="load"]').click();
    await page.locator(".ig-card").first().click();
    const own = page.locator(".desk-toast-urgent");
    await own.waitFor({ timeout: 5000 });
    assert.ok((await own.boundingBox()).y < 100, "it lies over the buttons");
  });
});

test("an open question goes within seconds of a game starting", { skip: SKIP }, async () => {
  const fixtures = { ...conflict(false), game_running: { running: false } };
  await withPage(fixtures, () => {}, async (page) => {
    await page.getByText("Save conflict").first().waitFor({ timeout: 20000 });
    fixtures.game_running.running = true;
    await page.getByText("Save conflict").first().waitFor({ state: "detached", timeout: 5000 });
  });
});

test("the in-game menu pauses once in front, and un-pauses before it goes", { skip: SKIP }, async () => {
  const ok = { success: true };
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [] }, ingame_running: { running: true },
    ingame_pause: ok, ingame_resume: ok,
  }, () => {
    window.__log = [];
    let combo;
    window.__combo = () => combo();
    const ingame = {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => { window.__log.push("show"); window.dispatchEvent(new Event("focus")); },
      hide: () => window.__log.push("hide"), back: () => window.__log.push("back"),
    };
    window.__rommDesktop = { ingame };
    const real = window.fetch;
    window.fetch = (u, ...a) => {
      const m = /api\/ingame_(pause|resume)/.exec(String(u?.url ?? u));
      if (m) window.__log.push(m[1]);
      return real(u, ...a);
    };
  }, async (page) => {
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(900);
    assert.equal(await page.evaluate(() => document.activeElement?.dataset?.ig), "continue");
    await page.locator('[data-ig="continue"]').click();
    await page.waitForTimeout(900);
    assert.deepEqual(await page.evaluate(() => window.__log), ["show", "pause", "resume", "hide", "resume"]);
    assert.equal(await page.locator('[data-ig="continue"]').count(), 0);
  });
});

test("an emulator without states gets Continue and Exit, and Exit asks first", { skip: SKIP }, async () => {
  const ok = { success: true };
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "Terraria", platform: "Wii U", picture: null, last_saved: null, can_save: false, port: null, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [] }, ingame_running: { running: true },
    ingame_pause: ok, ingame_resume: ok, ingame_exit: ok,
  }, () => {
    let combo;
    window.__combo = () => combo();
    window.__exit = [];
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back: () => window.__exit.push("back"),
    } };
    const real = window.fetch;
    window.fetch = (u, o) => {
      if (/api\/ingame_exit/.test(String(u?.url ?? u))) window.__exit.push(o?.body);
      return real(u, o);
    };
  }, async (page) => {
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(900);
    assert.deepEqual(await page.locator("[data-ig]").evaluateAll((b) => b.map((x) => x.dataset.ig)), ["continue", "exit"]);
    await page.locator('[data-ig="exit"]').click();
    await page.waitForTimeout(500);
    assert.deepEqual(await page.evaluate(() => window.__exit), []);
    assert.match(await focused(page), /^Exit game/);
    // The cover behind it all is wider than the page, which must not scroll.
    assert.equal(await page.evaluate(() => { const r = document.querySelector('.ig-root'); r.scrollLeft = 50; return r.scrollLeft; }), 0);
    // Right above the button it belongs to.
    const [ask, exit] = await Promise.all([".ig-choice", '[data-ig="exit"]'].map((q) => page.locator(q).boundingBox()));
    assert.ok(Math.abs(ask.x + ask.width - exit.x - exit.width) < 2 && ask.y + ask.height <= exit.y);
    await page.locator(".ig-choice").click();
    await page.waitForTimeout(900);
    const [sent, back] = await page.evaluate(() => window.__exit);
    assert.match(String(sent), /false/);
    assert.equal(back, "back");
  });
});

test("PCSX2 has states but no restart, and doesn't promise them elsewhere", { skip: SKIP }, async () => {
  const ok = { success: true };
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "BMX", platform: "PlayStation 2", picture: null, last_saved: null, can_save: true, can_restart: false, synced: false, port: null, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [{ slot: 3, time: 1798000000, before_loading: false, other_core: true, picture: null }] },
    ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok,
  }, () => {
    let combo;
    window.__combo = () => combo();
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {},
    } };
  }, async (page) => {
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(900);
    assert.deepEqual(await page.locator("[data-ig]").evaluateAll((b) => b.map((x) => x.dataset.ig)), ["continue", "save", "load", "exit"]);
    await page.locator('[data-ig="load"]').click();
    await page.getByText("Different version").waitFor({ timeout: 3000 });
    await page.locator('[data-ig="exit"]').click();
    await page.getByText("Continue later on this device").waitFor({ timeout: 3000 });
  });
});

test("the paused picture is as large as the game was on the screen", { skip: SKIP }, async () => {
  const ok = { success: true };
  const svg = (w, h) => `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"/>`)}`;
  const open = async (picture, game_size) => {
    let box;
    await withPage({
      ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture, game_size, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
      ingame_states: { ...ok, states: [] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok,
    }, () => {
      let combo;
      window.__combo = () => combo();
      window.__rommDesktop = { ingame: { onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
        show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {} } };
    }, async (page) => {
      await page.evaluate(() => window.__combo());
      await page.locator("img.ig-game").waitFor({ timeout: 5000 });
      box = await page.evaluate(() => {
        const r = document.querySelector("img.ig-game").getBoundingClientRect(), d = window.devicePixelRatio;
        return { w: Math.round(r.width * d), h: Math.round(r.height * d), W: innerWidth * d, H: innerHeight * d,
          left: Math.round(r.left * d), top: Math.round(r.top * d) };
      });
    });
    return box;
  };
  // Whole multiples: smaller than the screen, and in the middle of it.
  let b = await open(svg(896, 672), [896, 672]);
  assert.deepEqual([b.w, b.h], [896, 672]);
  assert.ok(Math.abs(b.left - (b.W - 896) / 2) <= 1 && Math.abs(b.top - (b.H - 672) / 2) <= 1, JSON.stringify(b));
  // Odd sizes sit where RetroArch puts them, or the game jumps a pixel.
  b = await open(svg(897, 671), [897, 671]);
  assert.deepEqual([b.left, b.top], [Math.floor((b.W - 897) / 2), Math.floor((b.H - 671) / 2)]);
  // The console's bare picture, or the whole screen's: as large as fits.
  for (const size of [[256, 224], null]) {
    b = await open(svg(256, 224), size);
    assert.deepEqual([b.w, b.h], [b.W, b.H]);
  }
});

test("the menu's blur comes and goes with its fade, not all at once", { skip: SKIP }, async () => {
  const ok = { success: true };
  // Thin stripes: a blur of any strength shows in how much they still differ.
  const stripes = "data:image/svg+xml," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="800"><defs><pattern id="p" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill="#fff"/><rect width="8" height="4" fill="#000"/></pattern></defs><rect width="1280" height="800" fill="url(#p)"/></svg>');
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: stripes, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok,
  }, () => {
    let combo;
    window.__combo = () => combo();
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {},
    } };
  }, async (page) => {
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(1200);
    // The menu coming up, stopped at this part of the way.
    const at = async (part) => {
      await page.evaluate(() => {
        for (const a of window.__held ?? []) a.finish();
        document.querySelector(".ig-root").classList.remove("ig-shown");
        // Ended, not waited for: one still running on a slow machine would
        // shorten the next, and halfway would no longer be half.
        for (const a of document.getAnimations()) if (a.effect.target?.closest?.(".ig-back")) a.finish();
      });
      await page.waitForTimeout(300);
      if (part) await page.evaluate((part) => {
        document.querySelector(".ig-root").classList.add("ig-shown");
        window.__held = document.getAnimations().filter((a) => a.effect.target?.closest?.(".ig-back"));
        for (const a of window.__held) { a.pause(); a.currentTime = a.effect.getComputedTiming().endTime * part - 0.01; }
      }, part);
    };
    // Contrast between neighbouring stripes, left of everything and where only
    // the blur itself is at work, not the blurred copy lower down.
    const contrast = async (name) => {
      await page.waitForTimeout(150);
      const png = await page.screenshot({ clip: { x: 4, y: 470, width: 40, height: 16 } });
      if (process.env.LUDO_SHOTS) await page.screenshot({ path: `${process.env.LUDO_SHOTS}/${name}.png` });
      return page.evaluate(async (src) => {
        const img = await createImageBitmap(await (await fetch(src)).blob());
        const c = new OffscreenCanvas(img.width, img.height).getContext("2d");
        c.drawImage(img, 0, 0);
        const v = [...Array(img.height)].map((_, y) => c.getImageData(20, y, 1, 1).data[0]);
        return Math.max(...v) - Math.min(...v);
      }, `data:image/png;base64,${png.toString("base64")}`);
    };
    const seen = [];
    for (const part of [0, 0.25, 0.5, 0.75, 0.95, 1]) { await at(part); seen.push(await contrast(part)); }
    if (process.env.LUDO_SHOTS) console.log(seen);
    const [none, , half, , nearly, full] = seen;
    assert.ok(none > 200 && full < none * 0.2, `sharp without the menu, blurred with it: ${seen}`);
    assert.ok(half > none * 0.1 && half < none * 0.9, `some blur halfway: ${seen}`);
    assert.ok(nearly < full + none * 0.1, `no jump at the end: ${seen}`);
  });
});

test("Y leads to RetroArch's own menu, once the game is back; other emulators have none", { skip: SKIP }, async () => {
  const ok = { success: true };
  for (const own_menu of [true, false]) {
    await withPage({
      ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0, own_menu },
      ingame_states: { ...ok, states: [] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok, ingame_own_menu: ok,
    }, () => {
      let combo;
      window.__combo = () => combo();
      window.__order = [];
      window.__rommDesktop = { ingame: {
        onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
        show: () => window.dispatchEvent(new Event("focus")), hide: () => window.__order.push("hide"), back() {},
      } };
      const real = window.fetch;
      window.fetch = (u, ...a) => {
        const call = /api\/ingame_(resume|own_menu)/.exec(String(u?.url ?? u));
        if (call) window.__order.push(call[1]);
        return real(u, ...a);
      };
    }, async (page) => {
      await page.evaluate(() => window.__combo());
      await page.waitForFunction(() => document.activeElement?.dataset?.ig === "continue", null, { timeout: 5000 });
      assert.equal(await page.getByText("RetroArch menu").count(), own_menu ? 1 : 0);
      await page.keyboard.press("m");
      if (own_menu) await page.locator('[data-ig="continue"]').waitFor({ state: "detached", timeout: 5000 });
      else await page.waitForTimeout(500);
      assert.deepEqual(await page.evaluate(() => window.__order), own_menu ? ["resume", "hide", "resume", "own_menu"] : []);
    });
  }
});

test("a save from an earlier year says which", { skip: SKIP }, async () => {
  const ok = { success: true }, now = new Date();
  const old = new Date(now.getFullYear() - 1, 7, 3, 13, 7), recent = new Date(now.getTime() - 40 * 86400000);
  const state = (slot, d) => ({ slot, time: d.getTime() / 1000, picture: null, other_core: false, before_loading: false });
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: old.getTime() / 1000, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [state(0, recent), state(1, old)] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok,
  }, () => {
    let combo;
    window.__combo = () => combo();
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {},
    } };
  }, async (page) => {
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    const aug = new RegExp(`Aug 3, ${old.getFullYear()}, `);
    assert.match(await page.locator(".ig-sub").innerText(), aug);
    await page.waitForTimeout(600);
    await page.locator('[data-ig="load"]').click();
    await page.locator(".ig-cap").nth(1).waitFor({ timeout: 5000 });
    const [a, b] = await page.locator(".ig-cap").allInnerTexts();
    assert.match(b, aug);
    // Last year's too, for a run early in January.
    assert.equal(/, \d{4}, /.test(a), recent.getFullYear() !== now.getFullYear(), a);
  });
});

test("a section dims the other buttons, and only Back leaves it", { skip: SKIP }, async () => {
  const ok = { success: true };
  await withPage({
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: null, can_save: true, can_restart: true, synced: true, port: 55355, discs: [], disc: 0 },
    ingame_states: { ...ok, states: [{ slot: 0, time: 1, picture: null }] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok,
  }, () => {
    let combo;
    window.__combo = () => combo();
    window.__rommDesktop = { ingame: {
      onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
      show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() {},
    } };
  }, async (page) => {
    await page.evaluate(() => window.__combo());
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(1000);
    const look = (want) => page.waitForFunction((want) => {
      const at = Object.fromEntries([...document.querySelectorAll("[data-ig]")].map((e) => [e.dataset.ig, +getComputedStyle(e).opacity]));
      return JSON.stringify(at) === JSON.stringify(want);
    }, want, { timeout: 5000 });
    const lit = { continue: 1, save: 1, load: 1, restart: 1, exit: 1 }, dim = { continue: 0.4, save: 0.4, load: 0.4, restart: 0.4, exit: 0.4 };
    await look(lit);
    for (const id of ["load", "exit"]) {
      await page.locator(`[data-ig="${id}"]`).focus();
      await page.keyboard.press("Enter");
      await look({ ...dim, [id]: 1 });
      const inside = () => page.evaluate(() => !!document.activeElement?.closest(".ig-sec"));
      // More of each than there are choices: past either end is no way out.
      for (const key of ["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "ArrowRight", "ArrowDown"]) {
        await page.keyboard.press(key);
        await page.waitForTimeout(150);
        assert.ok(await inside(), `${id}: ${key}`);
      }
      await look({ ...dim, [id]: 1 });
      await page.keyboard.press("Escape");
      await look(lit);
      assert.equal(await page.evaluate(() => document.activeElement?.dataset?.ig), id);
      assert.equal(await page.locator(".ig-sec").count(), 0);
    }
  });
});
