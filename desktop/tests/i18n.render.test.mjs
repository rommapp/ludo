// The interface follows the language: a French browser reads Settings in
// French, an English one in English, and a pinned choice wins over the
// browser's (ui/app/i18n.ts). Runs against the built desktop shell like the
// other render tests.
import test, { before, after } from "node:test";
import assert from "node:assert/strict";
import { distIsBuilt, launchBrowser, startServer } from "./support/render-harness.mjs";
import { POPULATED_FIXTURES } from "./support/fixtures.mjs";

let playwright = null;
try { playwright = await import("playwright"); } catch { /* no browser here */ }
const SKIP = !playwright || !distIsBuilt();

let srv, browser;
before(async () => {
  if (SKIP) return;
  srv = await startServer({ fixtures: POPULATED_FIXTURES });
  browser = await launchBrowser(playwright);
});
after(async () => { await browser?.close(); await srv?.close(); });

async function settingsText(locale, pinned = null) {
  const ctx = await browser.newContext({ locale, viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  if (pinned) {
    await page.goto(srv.origin + "/", { waitUntil: "networkidle" });
    await page.evaluate((v) => localStorage.setItem("romm:locale", v), pinned);
  }
  await page.goto(srv.origin + "/romm-sync-settings", { waitUntil: "networkidle" });
  await page.waitForTimeout(800);
  const text = await page.evaluate(() => document.body.innerText);
  await ctx.close();
  return text;
}

test("an English browser reads Settings in English", { skip: SKIP }, async () => {
  const text = await settingsText("en-US");
  assert.match(text, /Refetch library/);
  assert.doesNotMatch(text, /Relire la bibliothèque/);
});

test("a French browser reads Settings in French", { skip: SKIP }, async () => {
  const text = await settingsText("fr-FR");
  assert.match(text, /Relire la bibliothèque/);
  assert.match(text, /Réglages/);
  assert.doesNotMatch(text, /Refetch library/);
});

test("a language pinned in Settings wins over the browser's", { skip: SKIP }, async () => {
  const text = await settingsText("en-US", "fr");
  assert.match(text, /Relire la bibliothèque/);
});
