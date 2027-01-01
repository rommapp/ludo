// The core's settings in the in-game menu, on a real build.
import test from "node:test";
import assert from "node:assert/strict";

import { auditControls, unannounced } from "./support/a11y.mjs";
import { distIsBuilt, launchBrowser, startServer } from "./support/render-harness.mjs";

let playwright = null;
try {
  playwright = await import("playwright");
} catch {
  console.warn("[ingame-core-settings.render] playwright not installed — skipping");
}
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;
const SHOTS = process.env.LUDO_SHOTS;

const ok = { success: true };
const option = (key, name, values, was, info = "", value = was, normal = was) => ({ key, name, info, was, value, default: normal, values: values.map(([value, label]) => ({ value, label: label ?? value })) });
const onOff = [["disabled"], ["enabled"]];
const sections = () => [
  { name: "", options: [
    option("region", "Console Region", [["auto", "Auto"], ["ntsc", "NTSC"], ["pal", "PAL"]], "auto", "Specify which region the system is from. 'PAL' is 50hz, 'NTSC' is 60hz. Games will run faster or slower than normal if the incorrect region is selected."),
  ] },
  { name: "Video", options: [
    option("aspect", "Preferred Aspect Ratio", [["4:3"], ["uncorrected", "Uncorrected"]], "4:3", "Choose the preferred content aspect ratio."),
    option("overscan", "Crop Overscan", onOff, "enabled", "Remove the borders at the top and bottom of the screen."),
    option("hires", "Hi-Res Blending", [["disabled"], ["merge", "Merge"], ["blur", "Blur"]], "disabled", "Blend adjacent pixels when game switches to hi-res mode."),
  ] },
  { name: "Audio", options: [
    option("interp", "Audio Interpolation", [["gaussian", "Gaussian"], ["none", "None"]], "gaussian", "Apply the specified audio filter."),
    ...[1, 2, 3, 4].map((n) => option(`ch${n}`, `Sound Channel ${n}`, onOff, "enabled")),
  ] },
];

// Waits for the focus to be on one of these; what it says.
const on = async (page, sel) => {
  await page.waitForFunction((q) => document.activeElement?.matches(q), sel, { timeout: 5000 });
  return page.evaluate(() => document.activeElement.innerText);
};

const blurs = (page) => page.evaluate(() => [...document.querySelectorAll(".ig-deep > .ig-blur")].map((e) => getComputedStyle(e).maskImage));

async function menu({ info = {}, set = { success: true, saved: true, start: { rom_id: 1, disc: null, sibling_rom_id: null } }, settings = { ...ok, core: "Snes9x", sections: sections() } }, run) {
  const srv = await startServer({ fixtures: {
    ingame_open: { ...ok, rom_id: 1, name: "Home Alone", platform: "SNES", picture: null, last_saved: null, can_save: true, can_restart: true, core_settings: true, synced: true, port: 55355, discs: [], disc: 0, ...info },
    ingame_states: { ...ok, states: [] }, ingame_running: { running: true }, ingame_pause: ok, ingame_resume: ok, ingame_intro_seen: ok,
    ingame_core_settings: settings, ingame_set_core_settings: set, launch_game: ok,
  } });
  const browser = await launchBrowser(playwright);
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(() => {
      let combo;
      window.__combo = () => !!combo && (combo(), true);
      window.__calls = [];
      window.__rommDesktop = { ingame: {
        onCombo: (cb) => { combo = cb; return () => {}; }, onTick: () => () => {},
        show: () => window.dispatchEvent(new Event("focus")), hide() {}, back() { window.__calls.push(["back"]); },
      } };
      const real = window.fetch;
      window.fetch = (u, o) => {
        const name = /api\/(ingame_set_core_settings|launch_game)/.exec(String(u?.url ?? u))?.[1];
        if (name) window.__calls.push([name, o?.body]);
        return real(u, o);
      };
    });
    await page.goto(`${srv.origin}/romm-sync-library`, { waitUntil: "networkidle" });
    await page.waitForTimeout(500);               // for the page to settle
    await page.waitForFunction(() => window.__combo(), null, { timeout: 10000 });
    await page.locator('[data-ig="continue"]').waitFor({ timeout: 5000 });
    await page.waitForTimeout(900);
    await run({
      page,
      press: async (...keys) => { for (const k of keys) { await page.keyboard.press(k); await page.waitForTimeout(60); } },
      open: async () => { await page.locator('[data-ig="core"]').click(); await on(page, ".cs-r"); },
      hot: () => page.evaluate(() => [document.querySelector(".cs-n")?.closest(".cs") && document.activeElement?.getAttribute("aria-label"), document.querySelector(".cs-on")?.innerText ?? ""]),
      calls: (name) => page.evaluate((n) => window.__calls.filter((c) => c[0] === n).map((c) => c[1] ?? ""), name),
      shot: async (name) => { if (SHOTS) { await page.waitForTimeout(500); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } },
    });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
    await srv.close();
  }
}

// Nothing in the list has moved for a while: how long that takes is up to the computer.
const settled = (page) => page.evaluate(() => new Promise((done) => {
  const at = () => [".cs-hot", ".cs-mark", ".cs-l"].map((q) => JSON.stringify(document.querySelector(q)?.getBoundingClientRect())).join() + document.querySelector(".cs-l").scrollHeight;
  let was = "", frames = 0, since = performance.now();
  const start = since;
  const look = (now) => {
    const is = at();
    if (is !== was) { was = is; frames = 0; since = now; }
    if ((++frames > 20 && now - since > 400) || now - start > 8000) done(); else requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
}));

test("the list is walked, changed and jumped through", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open, hot, shot }) => {
    await shot("0-menu");
    await open();
    assert.deepEqual(await hot(), ["Console Region, Auto", "General"]);
    await settled(page);
    const [all, buttons] = [await page.locator(".cs").boundingBox(), await page.locator('[data-ig="core"]').boundingBox()];
    const gap = buttons.y - all.y - all.height;
    assert.ok(gap > 0 && gap < 40, `the list is ${gap} above the buttons`);
    // The list reaches the top of the screen, where the game has to be blurred too.
    assert.deepEqual(await blurs(page), ["none", "none", "none"]);
    await press("ArrowUp");                       // the first: stays
    assert.equal((await hot())[0], "Console Region, Auto");
    await press("ArrowLeft");                     // wraps
    assert.equal((await hot())[0], "Console Region, PAL");
    await press("ArrowRight", "ArrowDown", "ArrowDown", "ArrowRight");
    assert.deepEqual(await hot(), ["Crop Overscan, Off", "Video"]);
    assert.equal(await page.locator(".cs-r i").count(), 1);
    await shot("1-list");
    await press("e");
    assert.deepEqual(await hot(), ["Audio Interpolation, Gaussian", "Audio"]);
    await press("ArrowDown", "ArrowDown", "ArrowDown", "ArrowDown");
    assert.equal((await hot())[0], "Sound Channel 4, On");
    await settled(page);
    const [row, list] = [await page.locator(".cs-hot").boundingBox(), await page.locator(".cs-l").boundingBox()];
    assert.ok(row.y + row.height <= list.y + list.height * 0.92, `the last row is under the fade: ${JSON.stringify({ row, list })}`);
    await shot("2-end");
    assert.deepEqual(await page.locator(".cs-s").allTextContents(), ["General", "Video", "Audio", "Reset"]);
    await press("q");
    await settled(page);
    // Jumped to, a section is shown from its name on, and marked on the left.
    const [name, top] = [await page.locator(".cs-s").nth(1).boundingBox(), await page.locator(".cs-l").boundingBox()];
    assert.ok(name.y >= top.y && name.y < top.y + 40, `the section's name is at ${name.y - top.y}`);
    const [mark, tab] = [await page.locator(".cs-mark").boundingBox(), await page.locator(".cs-on").boundingBox()];
    assert.ok(Math.abs(mark.y - tab.y) < 1 && Math.abs(mark.height - tab.height) < 1, "the mark is on the section");
    assert.equal((await hot())[0], "Preferred Aspect Ratio, 4:3");
  });
});

test("nothing changed asks nothing", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open, calls }) => {
    await open();
    await press("ArrowRight", "ArrowLeft", "Escape");
    await on(page, '[data-ig="core"]');
    assert.equal(await page.locator(".cs").count(), 0);
    assert.equal(await page.evaluate(() => document.activeElement?.dataset?.ig), "core");
    assert.deepEqual(await blurs(page), ["none", "none", "none"], "it changed while fading out");
    await press("ArrowLeft", "Enter");
    await page.locator(".ig-sec-load").waitFor({ timeout: 5000 });
    assert.ok((await blurs(page)).every((m) => m.includes("gradient")), "Load keeps the top of the game clear");
    assert.deepEqual(await calls("ingame_set_core_settings"), []);
  });
});

const legend = (page) => page.evaluate(() => [...document.querySelectorAll(".desk-legend-group:last-child .desk-legend-label")].map((e) => e.textContent));
const legendIs = (page, want) => page.waitForFunction((w) => [...document.querySelectorAll(".desk-legend-group:last-child .desk-legend-label")].map((e) => e.textContent).join() === w, want.join(), { timeout: 5000 })
  .catch(async () => assert.deepEqual(await legend(page), want));

test("leaving with a change asks, and can discard it", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open, hot, calls }) => {
    await open();
    await legendIs(page, ["Show values", "Back"]);
    await press("ArrowRight");
    await legendIs(page, ["Show values", "Reset to default", "Back"]);
    assert.equal(await page.locator(".cs [role=status]").textContent(), "1 change, not used yet");
    await press("Escape");
    assert.match(await on(page, ".cs-ask .ig-choice"), /Save and restart/);
    assert.deepEqual(await page.locator(".cs-ch p").allTextContents(), ["Console Region NTSC was Auto"]);
    await press("Escape");                        // back to the list, as it was
    await on(page, ".cs-r");
    assert.equal((await hot())[0], "Console Region, NTSC");
    await press("Escape");
    await on(page, ".cs-ask .ig-choice");
    await press("ArrowRight", "ArrowRight", "ArrowRight");  // while the four answers still come in
    assert.match(await on(page, ".cs-ask .ig-choice"), /Discard changes/);
    await press("Enter");
    await on(page, '[data-ig="core"]');
    assert.equal(await page.locator(".cs, .cs-ask").count(), 0);
    await press("Enter");
    await on(page, ".cs-r");
    assert.equal((await hot())[0], "Console Region, Auto");
    assert.deepEqual(await calls("ingame_set_core_settings"), []);
  });
});

test("the values of a setting open over its row", { skip: SKIP }, async () => {
  const many = Array.from({ length: 20 }, (_, n) => [`v${n}`, `Value ${n}`]);
  const list = [option("a", "A", onOff, "enabled"), option("one", "One", [["x"]], "x"), option("many", "Many", many, "v10", "", "v10", "v3")];
  await menu({ settings: { ...ok, core: "Snes9x", sections: [{ name: "", options: list }] } }, async ({ page, press, open, hot, calls, shot }) => {
    await open();
    await press("ArrowDown");
    await legendIs(page, ["Back"]);               // nothing to choose from
    await press("Enter");
    assert.equal(await page.locator(".cs-vals").count(), 0);
    await press("ArrowDown", "Enter");            // while its row is still opening
    assert.equal(await on(page, ".cs-val"), "Value 10");
    await legendIs(page, ["Choose", "Back"]);
    await page.waitForTimeout(500);
    await shot("8-values");
    const inside = async () => {
      const [v, box, all] = [await page.locator(".cs-val-hot").boundingBox(), await page.locator(".cs-vals").boundingBox(), await page.locator(".cs").boundingBox()];
      assert.ok(v.y >= box.y && v.y + v.height <= box.y + box.height, `the value is out of sight: ${JSON.stringify({ v, box })}`);
      assert.ok(box.y >= all.y - 1 && box.y + box.height <= all.y + all.height + 1, `the values leave the list: ${JSON.stringify({ box, all })}`);
    };
    await inside();
    await press("ArrowRight", "ArrowLeft", "e");  // only up and down here
    assert.equal(await on(page, ".cs-val"), "Value 10");
    for (let n = 0; n < 7; n++) await press("ArrowUp");
    assert.match(await on(page, ".cs-val"), /Value 3\s*Default/);
    await inside();
    for (let n = 0; n < 20; n++) await press("ArrowDown");
    assert.equal(await on(page, ".cs-val"), "Value 19");
    await inside();
    await press("Escape");                        // as it was
    await on(page, ".cs-r");
    assert.equal((await hot())[0], "Many, Value 10");
    await page.locator(".cs-vals").waitFor({ state: "detached", timeout: 3000 });
    await press("Enter");
    await on(page, ".cs-val");
    await press("ArrowDown", "Enter");
    await on(page, ".cs-r");
    assert.equal((await hot())[0], "Many, Value 11");
    await page.locator(".cs-vals").waitFor({ state: "detached", timeout: 3000 });
    assert.deepEqual(unannounced(await auditControls(page)), []);
    assert.deepEqual(await calls("ingame_set_core_settings"), []);
  });
});

test("values opened while the rows still move end up over their own", { skip: SKIP }, async () => {
  await menu({}, async ({ page, open }) => {
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await open();
    await settled(page);
    await page.keyboard.press("ArrowDown");       // the row above closes meanwhile
    await page.keyboard.press("Enter");
    await on(page, ".cs-val");
    await settled(page);
    await page.waitForTimeout(400);
    const [row, over] = [await page.locator(".cs-hot").boundingBox(), await page.locator(".cs-vals").boundingBox()];
    assert.ok(over.y - row.y > 5 && over.y - row.y < 18, `the values are ${over.y - row.y} from the top of their row`);
  });
});

test("many changes are listed up to a point", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open, shot }) => {
    await open();
    for (let n = 0; n < 6; n++) await press("ArrowRight", "ArrowDown");
    await press("Escape");
    await on(page, ".cs-ask .ig-choice");
    const lines = await page.locator(".cs-ch p").allTextContents();
    assert.equal(lines.length, 5);
    assert.equal(lines[4], "and 2 more");
    await shot("9-many");
  });
});

test("one setting or all of them go back to default", { skip: SKIP }, async () => {
  const list = [option("region", "Region", [["auto"], ["pal"], ["ntsc"]], "pal", "Where it is from.", "pal", "auto"), option("a", "A", onOff, "enabled", "", "enabled", "disabled"), option("b", "B", onOff, "enabled")];
  await menu({ settings: { ...ok, core: "Snes9x", sections: [{ name: "", options: list }] }, set: ok }, async ({ page, press, open, hot, calls, shot }) => {
    await open();
    await legendIs(page, ["Show values", "Reset to default", "Back"]);
    const about = () => page.evaluate(() => document.activeElement.getAttribute("aria-description"));
    assert.equal(await about(), "Where it is from. Default: auto");
    await settled(page);
    assert.ok((await page.locator(".cs-hot .cs-d").boundingBox()).height > 10, "the default is shown");
    await shot("6-default");
    await press("Space");
    assert.equal((await hot())[0], "Region, auto");
    assert.equal(await about(), "Where it is from.");
    await legendIs(page, ["Show values", "Back"]);
    await press("ArrowDown", "ArrowDown", "ArrowDown");
    assert.equal((await hot())[0], "Reset all to default");
    await legendIs(page, ["Reset", "Back"]);
    await press("ArrowRight");                    // has no value of its own
    assert.equal(await page.locator(".cs-r i").count(), 1);
    await settled(page);
    await shot("7-reset");
    await press("Enter");
    assert.equal(await page.locator(".cs-r i").count(), 2);
    await legendIs(page, ["Back"]);
    await press("Enter");                         // all reset: nothing to do
    assert.equal((await hot())[0], "Reset all to default");
    await press("Escape");
    await on(page, ".cs-ask .ig-choice");
    await page.waitForTimeout(600);               // the four answers are in place
    await press("ArrowRight", "ArrowRight");
    assert.match(await on(page, ".cs-ask .ig-choice"), /Use next time/);
    await press("Enter");
    await on(page, '[data-ig="core"]');
    assert.match((await calls("ingame_set_core_settings"))[0], /"region":"auto","a":"disabled"\}.*"later"/);
  });
});

test("the buttons at the bottom follow a change at once", { skip: SKIP }, async () => {
  await menu({}, async ({ page, open }) => {
    await open();
    await legendIs(page, ["Show values", "Back"]);
    // Auto, NTSC, PAL and Auto again: there is something to reset after the first, until the last.
    // Looked at the moment the setting changed on the page, however long a busy machine took to get there.
    const right = await page.evaluate(async () => {
      const row = document.activeElement, out = [];
      for (const want of [true, true, false, true, true, false]) {
        out.push(await new Promise((done) => {
          const late = setTimeout(() => { seen.disconnect(); done("no change"); }, 5000);
          const seen = new MutationObserver(() => {
            seen.disconnect(); clearTimeout(late);
            done(document.querySelector(".desk-legend").textContent.includes("Reset to default") === want);
          });
          seen.observe(row, { attributes: true, attributeFilter: ["aria-label"] });
          row.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
        }));
      }
      return out;
    });
    assert.deepEqual(right, Array(6).fill(true));
  });
});

test("a row opens without its name moving", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open }) => {
    await open();
    await settled(page);
    const inset = () => page.evaluate(() => [...document.querySelectorAll(".cs-r")].map((r) => Math.round(r.querySelector(".cs-n").getBoundingClientRect().top - r.getBoundingClientRect().top)));
    const all = new Set(await inset());
    await press("ArrowDown");
    for (let i = 0; i < 6; i++) { (await inset()).forEach((x) => all.add(x)); await page.waitForTimeout(40); }
    assert.ok(Math.max(...all) - Math.min(...all) <= 1, `the names are ${[...all]} from the top of their rows`);
  });
});

test("an explanation keeps its width while its row opens and its value changes", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open }) => {
    await open();
    await settled(page);
    const widths = (key) => page.evaluate(() => { const seen = window.__seen = []; const look = () => {
      const row = [...document.querySelectorAll(".cs-r")].find((e) => e.textContent.includes("Preferred Aspect"));
      seen.push(row.querySelector(".cs-n").getBoundingClientRect().width); if (window.__seen === seen) requestAnimationFrame(look);
    }; look(); }).then(async () => {
      await press(key); await page.waitForTimeout(100); await settled(page);
      return page.evaluate(() => { const s = window.__seen; window.__seen = null; return s; });
    });
    const seen = [...await widths("ArrowDown"), ...await widths("ArrowRight")];
    assert.match(await on(page, ".cs-hot"), /Uncorrected/);
    assert.ok(seen.length > 5);
    assert.equal(new Set(seen.map(Math.round)).size, 1, seen.join());
  });
});

test("the mouse opens the values, changes one and asks on the left", { skip: SKIP }, async () => {
  await menu({}, async ({ page, open }) => {
    await open();
    await page.locator(".cs-r").nth(1).click();
    await page.locator(".cs-val").nth(1).hover();
    await page.locator(".cs-val").nth(1).click();
    await page.locator(".cs-vals").waitFor({ state: "detached", timeout: 3000 });
    assert.equal(await page.locator(".cs-r").nth(1).getAttribute("aria-label"), "Preferred Aspect Ratio, Uncorrected");
    assert.equal(await page.locator(".cs-ask").count(), 0);
    await page.locator(".cs-a").click();
    await page.locator(".cs-ask").waitFor({ timeout: 5000 });
  });
});

test("a screen reader is told the section, the setting and its value", { skip: SKIP }, async () => {
  await menu({}, async ({ page, open }) => {
    await open();
    assert.deepEqual(unannounced(await auditControls(page)), []);
    await page.getByRole("group", { name: "Video", exact: true }).getByRole("button", { name: "Crop Overscan, On", exact: true }).waitFor({ timeout: 3000 });
  });
});

test("a screen reader is told what each answer does", { skip: SKIP }, async () => {
  // What is read: the name, and the small line under it as its description.
  const told = (page) => page.evaluate(() => [...document.querySelectorAll(".ig-sec .ig-choice, .ig-sec .ig-card")].map((e) =>
    [e.getAttribute("aria-label"), e.getAttribute("aria-description"), e.querySelector("span:not(.ig-spin)")?.textContent]));
  const all = async (page, n) => {
    const tiles = await told(page);
    assert.equal(tiles.length, n);
    for (const [name, about, seen] of tiles) assert.ok(name && about && about === seen, JSON.stringify([name, about, seen]));
  };
  await menu({}, async ({ page, press }) => {
    assert.match(await page.getByRole("dialog").getAttribute("aria-label"), /^Home Alone, SNES/);
    // With the buttons alone: after a click they go on from under the pointer.
    await press("ArrowRight", "ArrowRight", "Enter");
    await on(page, ".ig-choice");
    await all(page, 1);
    await press("Escape");
    await on(page, '[data-ig="load"]');
    await press("ArrowRight", "ArrowRight", "ArrowRight", "Enter");
    await on(page, ".ig-choice");
    await all(page, 2);
    await press("Escape");
    await on(page, '[data-ig="exit"]');
    await press("ArrowLeft", "ArrowLeft", "Enter");
    await on(page, ".cs-r");
    await press("ArrowRight", "Escape");
    await on(page, ".cs-ask .ig-choice");
    await all(page, 4);
    const ask = page.locator(".cs-ask");
    assert.equal(await ask.getAttribute("aria-label"), "Restart the game to use 1 new setting?");
    assert.equal(await ask.getAttribute("aria-description"), "Console Region, NTSC, was Auto.");
  });
});

test("save and restart starts the same game again", { skip: SKIP }, async () => {
  await menu({}, async ({ page, press, open, calls, shot, hot }) => {
    await open();
    await press("ArrowRight", "Escape");
    assert.match(await on(page, ".cs-ask .ig-choice"), /Save and restart/);
    await on(page, ".ig-hot");
    await shot("3-ask");
    await press("Escape");                        // back to the list, as it was
    await on(page, ".cs-r");
    assert.equal((await hot())[0], "Console Region, NTSC");
    await press("Escape");
    await on(page, ".cs-ask .ig-choice");
    await press("Enter");
    await page.locator(".ig-ui").waitFor({ state: "detached", timeout: 8000 });
    const [set] = await calls("ingame_set_core_settings");
    assert.match(set, /"region":"ntsc"/);
    assert.match(set, /"save"/);
    assert.equal((await calls("launch_game")).length, 1);
    assert.equal((await calls("back")).length > 0, true);
  });
});

test("a game without save states says so, and starts on Use next time", { skip: SKIP }, async () => {
  await menu({ info: { can_save: false }, set: ok }, async ({ page, press, open, calls, shot }) => {
    await shot("4-no-states-menu");
    await open();
    await press("ArrowRight", "Escape");
    assert.match(await on(page, ".cs-ask .ig-choice"), /Use next time/);
    assert.equal(await page.locator(".cs-tiles .ig-choice").count(), 3);
    await shot("5-no-states");
    await press("Enter");
    await on(page, '[data-ig="core"]');
    assert.match((await calls("ingame_set_core_settings"))[0], /"later"/);
    assert.equal(await page.locator(".cs-ask").count(), 0);
    assert.equal((await calls("launch_game")).length, 0);
  });
});

test("putting a waiting change back drops it", { skip: SKIP }, async () => {
  const settings = { ...ok, core: "Snes9x", sections: [{ name: "", options: [option("region", "Region", [["auto"], ["pal"]], "auto", "", "pal")] }] };
  await menu({ settings, set: ok }, async ({ page, press, open, calls }) => {
    await open();
    assert.equal(await page.locator(".cs-c").count(), 0);
    assert.equal(await page.locator(".cs-r i").count(), 1);
    await press("ArrowRight", "Escape");
    await on(page, '[data-ig="core"]');
    assert.equal(await page.locator(".cs").count(), 0);
    assert.match((await calls("ingame_set_core_settings"))[0], /\{\}.*"later"/);
  });
});

test("a save that fails leaves the question open", { skip: SKIP }, async () => {
  await menu({ set: { success: false, saved: false } }, async ({ page, press, open, calls }) => {
    await open();
    await press("ArrowRight", "Escape");
    await on(page, ".cs-ask .ig-choice");
    await press("Enter");
    await page.locator(".desk-toast-urgent").waitFor({ timeout: 5000 });
    assert.equal(await page.locator(".cs-ask").count(), 1);
    assert.equal((await calls("launch_game")).length, 0);
  });
});

test("a core that can't be read says so", { skip: SKIP }, async () => {
  await menu({ settings: { success: false } }, async ({ page }) => {
    await page.locator('[data-ig="core"]').click();
    await page.locator(".desk-toast-urgent").waitFor({ timeout: 5000 });
    assert.equal(await page.locator(".cs").count(), 0);
  });
});

test("no button where there is nothing to change", { skip: SKIP }, async () => {
  await menu({ info: { core_settings: false } }, async ({ page }) => {
    assert.equal(await page.locator('[data-ig="core"]').count(), 0);
  });
});

// Mostly they are there at once, and a spinner for a moment is only a flicker.
for (const [ms, spins] of [[150, false], [1500, true]]) test(`read in ${ms} ms, ${spins ? "it says so" : "nothing spins"}`, { skip: SKIP }, async () => {
  await menu({}, async ({ page }) => {
    await page.route("**/api/ingame_core_settings", async (route) => { await new Promise((r) => setTimeout(r, ms)); await route.fallback(); });
    await page.evaluate(() => {
      window.__spun = false;
      new MutationObserver(() => { window.__spun ||= !!document.querySelector('[data-ig="core"] .ig-spin'); }).observe(document.body, { subtree: true, childList: true });
    });
    await page.locator('[data-ig="core"]').click();
    await on(page, ".cs-r");
    assert.equal(await page.evaluate(() => window.__spun), spins);
    assert.equal(await page.locator('[data-ig="core"] .ig-spin').count(), 0);
  });
});

test("an emulator of its own has emulator settings", { skip: SKIP }, async () => {
  const settings = { ...ok, core: "PCSX2", sections: [{ name: "Graphics", options: [option("scale", "Internal resolution", [["1", "Original (360p)"], ["2", "2x (~720p)"]], "1", "How finely the game is drawn.")] }] };
  await menu({ settings, info: { port: null, emulator: true, can_save: false, can_restart: false } }, async ({ page, press, open }) => {
    await on(page, '[data-ig]');
    assert.match(await page.locator('[data-ig="core"]').innerText(), /Emulator settings/);
    await open();
    assert.match(await page.locator(".cs-h").innerText(), /Emulator settings\s*PCSX2/);
    await press("ArrowRight", "Escape");
    await page.locator(".cs-ask").waitFor();
    assert.match(await page.locator(".cs-ask").innerText(), /can't be saved here/);
  });
});
