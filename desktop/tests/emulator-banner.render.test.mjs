// The Home banner when neither RetroDECK nor RetroArch is installed: it must
// not say "No emulator installed" to someone who has Cemu or PCSX2.
//
// Needs `npm run build` first.
import test, { after, before, describe } from "node:test";
import assert from "node:assert/strict";

import { distIsBuilt, launchBrowser, openRoute, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try {
  playwright = await import("playwright");
} catch {
  console.warn("[emulator-banner.render] playwright not installed — skipping");
}
const SKIP = !playwright ? "playwright is not installed"
  : !distIsBuilt() ? "no build — run `npm run build`" : false;

const emu = (key, name) => ({ key, name, installed: true, executable: key, platforms: [] });

const CASES = [
  ["no emulator at all", [], true, "No emulator installed", "RetroDECK is needed to play games."],
  ["one other emulator", [emu("cemu", "Cemu"), { ...emu("eden", "Eden"), installed: false }], true,
    "Most games need RetroDECK", "Cemu is ready for its own games. Install RetroDECK to play the rest."],
  ["two other emulators", [emu("cemu", "Cemu"), emu("pcsx2", "PCSX2")], true,
    "Most games need RetroDECK", "Cemu and PCSX2 are ready for their own games. Install RetroDECK to play the rest."],
  ["Ludo can't install RetroDECK here", [emu("cemu", "Cemu")], false,
    "Most games need RetroDECK", "RetroDECK is needed to play games."],
];

describe("Home's emulator banner", { skip: SKIP }, () => {
  let browser;
  before(async () => { browser = await launchBrowser(playwright); });
  after(async () => { await browser?.close(); });

  for (const [name, standalone, available, title, body] of CASES) {
    test(name, async () => {
      const srv = await startServer({ fixtures: {
        ...POPULATED_FIXTURES,
        get_emulator_status: {
          ...POPULATED_FIXTURES.get_emulator_status,
          installed: false, kind: "none", executable: null, core_count: 0, standalone,
          emulator_install: { available, reason: "", name: "RetroDECK" },
        },
      } });
      const r = await openRoute(browser, srv.origin, "/romm-sync-library");
      try {
        await r.page.getByText(title, { exact: true }).waitFor({ timeout: 5000 });
        assert.ok((await r.probe()).text.includes(body), `banner does not say: ${body}`);
      } finally {
        await r.close();
        await srv.close();
      }
    });
  }
});
