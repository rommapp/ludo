/**
 * Both shells, checked against the one contract they share.
 *
 * This is the test the old arrangement could not have: the UI decided how to
 * behave by looking for `window.__rommDesktop`, so "what does the Deck do here"
 * and "what does the PC do here" were only answerable by running on a Deck and
 * on a PC. Now each shell is an object implementing ui/host/contract.ts, and
 * both can be built and interrogated in the same process with stubs.
 *
 * Run with:  npm test        (from desktop/)
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

let cacheBust = 0;

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "../..");

/**
 * Bundle one shell to a data: URL so it can be imported with stubbed globals.
 * `@decky/ui` is a runtime global on a Deck (window.DFL), never something we
 * bundle, so the Decky shell gets a stub in its place.
 */
async function loadShell(entry, { deckyUi } = {}) {
  const stub = deckyUi
    ? {
        name: "stub-decky",
        setup(b) {
          // On a Deck these are runtime globals Decky Loader supplies, never
          // something we bundle — so they have to be stood in for here.
          b.onResolve({ filter: /^@decky\/(ui|api)$/ }, (a) => ({
            path: a.path.endsWith("/api") ? "api" : "ui",
            namespace: "stub",
          }));
          b.onLoad({ filter: /^ui$/, namespace: "stub" }, () => ({
            // A getter, not a binding: each test installs a fresh stub, and the
            // shell must read whatever is current rather than whatever existed
            // when the module first evaluated.
            contents: `export const Router = {
              get WindowStore() { return globalThis.__stubRouter?.WindowStore; },
            };`,
            loader: "js",
          }));
          b.onLoad({ filter: /^api$/, namespace: "stub" }, () => ({
            contents: `
              export const callable = (m) => async (...a) => {
                (globalThis.__rpcCalls ??= []).push([m, a]);
                const reply = globalThis.__rpcReply?.[m];
                return (typeof reply === "function" ? reply(...a) : reply) ?? null;
              };
              export const toaster = {
                toast: (o) => (globalThis.__toasts ??= []).push(o),
              };
              export const addEventListener = (e, fn) => {
                ((globalThis.__deckyListeners ??= {})[e] ??= new Set()).add(fn);
                return fn;
              };
              export const removeEventListener = (e, fn) => {
                globalThis.__deckyListeners?.[e]?.delete(fn);
              };
              export const routerHook = {
                addRoute: (p, page) => { (globalThis.__routes ??= {})[p] = page; },
                removeRoute: (p) => { delete globalThis.__routes?.[p]; },
              };`,
            loader: "js",
          }));
        },
      }
    : null;
  const out = await build({
    entryPoints: [resolve(REPO, entry)],
    bundle: true,
    format: "esm",
    write: false,
    platform: "neutral",
    plugins: stub ? [stub] : [],
  });
  // Node caches modules by URL, so give each load a distinct one — otherwise
  // every test after the first would silently reuse the first one's stubs.
  const code = out.outputFiles[0].text + `\n//${cacheBust++}`;
  return import("data:text/javascript;base64," + Buffer.from(code).toString("base64"));
}

const DESKTOP = "desktop/src/host/shell.ts";
const DECKY = "decky_plugin/src/host/shell.ts";

// ── The PC shell ────────────────────────────────────────────────────────────

test("desktop: with no preload bridge, it claims nothing it cannot do", async () => {
  globalThis.window = {};
  globalThis.document = {};
  const { host } = await loadShell(DESKTOP);
  assert.equal(host.name, "desktop");
  assert.equal(host.capabilities.exit, false);
  assert.equal(host.capabilities.selfUpdate, false);
  assert.equal(host.capabilities.shortcutTile, false);
  assert.equal(host.app.launchSpec(), null);
  // ...and calling through anyway must not throw. The UI gates on capabilities,
  // but a no-op is the honest fallback, not an exception.
  assert.doesNotThrow(() => host.app.quit());
  assert.doesNotThrow(() => host.app.restart());
});

test("desktop: the bridge turns capabilities on, and calls reach it", async () => {
  const calls = [];
  const spec = { exe: "/opt/Ludo.AppImage", startDir: "/opt", args: "" };
  globalThis.window = {
    __rommDesktop: {
      quit: () => calls.push("quit"),
      restart: () => calls.push("restart"),
      launchSpec: () => spec,
    },
  };
  globalThis.document = {};
  const { host } = await loadShell(DESKTOP);
  assert.equal(host.capabilities.exit, true);
  assert.equal(host.capabilities.selfUpdate, true);
  assert.equal(host.capabilities.shortcutTile, true);
  assert.deepEqual(host.app.launchSpec(), spec);
  host.app.quit();
  host.app.restart();
  assert.deepEqual(calls, ["quit", "restart"]);
});

test("desktop: the on-screen keyboard only opens for a controller", async () => {
  globalThis.window = {};
  globalThis.document = {};
  const { host } = await loadShell(DESKTOP);
  assert.equal(host.keyboard.available, true);
  assert.equal(host.keyboard.isOpen(), false);
  assert.doesNotThrow(() => host.keyboard.show());
  assert.doesNotThrow(() => host.keyboard.hide());
});

test("desktop: toasts are ours to place, and there is one document", async () => {
  const doc = { marker: "the only document" };
  globalThis.window = {};
  globalThis.document = doc;
  const { host } = await loadShell(DESKTOP);
  assert.equal(host.capabilities.toastPlacement, true);
  assert.equal(host.uiDocument(), doc);
});

// ── The Deck shell ──────────────────────────────────────────────────────────

/** Enough of Steam's window store for the shell to talk to. */
function stubSteam({ keyboardOpen = false } = {}) {
  const events = [];
  const bpDocument = { marker: "big picture document", activeElement: null };
  const keyboard = {
    m_bIsInlineVirtualKeyboardOpen: { m_currentValue: keyboardOpen },
    CreateVirtualKeyboardRef: () => ({ ShowVirtualKeyboard: () => events.push("show") }),
    SetVirtualKeyboardDone: () => events.push("done"),
  };
  globalThis.__stubRouter = {
    WindowStore: {
      GamepadUIMainWindowInstance: {
        VirtualKeyboardManager: keyboard,
        BrowserWindow: { document: bpDocument },
      },
    },
  };
  globalThis.window = {};
  globalThis.document = { marker: "shared js context document" };
  return { events, bpDocument, keyboard };
}

test("decky: as a plugin, it owns no process and updates in place", async () => {
  stubSteam();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.name, "decky");
  // Quitting would close Steam, not us.
  assert.equal(host.capabilities.exit, false);
  // Decky Loader swaps the plugin; there is no executable to replace.
  assert.equal(host.capabilities.selfUpdate, false);
  // Steam is right here — tiles go through its live API, not shortcuts.vdf.
  assert.equal(host.capabilities.shortcutTile, false);
  // SteamOS owns toast presentation.
  assert.equal(host.capabilities.toastPlacement, false);
  assert.equal(host.app.launchSpec(), null);
  assert.doesNotThrow(() => host.app.quit());
});

test("decky: the in-game menu is a page over the game, and takes all of itself away", async () => {
  stubSteam();
  const asked = [];
  const win = globalThis.__stubRouter.WindowStore.GamepadUIMainWindowInstance;
  win.m_history = { location: { pathname: "/apprunning" } };
  win.Navigate = (p) => { win.m_history.location.pathname = p; };
  win.CompositionStateStore = {
    AddMinimumCompositionStateRequest: (s) => asked.push(s),
    RemoveMinimumCompositionStateRequest: (s) => asked.splice(asked.indexOf(s), 1),
  };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  let combos = 0;
  const off = host.ingame.onCombo(() => combos++);
  for (const f of globalThis.__deckyListeners.ludo_changed) { f("game"); f("ingame"); }
  assert.equal(combos, 1);
  off();
  const page = () => null;
  host.ingame.present(page);
  await host.ingame.show(1);
  // Below Steam's own path for a running game, or it is drawn opaque.
  const at = win.m_history.location.pathname;
  assert.match(at, /^\/apprunning\/./);
  assert.equal(globalThis.__routes[at], page);
  assert.deepEqual(asked, [2]);
  host.ingame.hide();
  host.ingame.hide();
  assert.equal(win.m_history.location.pathname, "/apprunning");
  assert.deepEqual(asked, []);
  assert.deepEqual(globalThis.__routes, {});
  // The player went elsewhere from Steam's menu: they stay there.
  host.ingame.present(page);
  await host.ingame.show(1);
  win.m_history.location.pathname = "/library/home";
  host.ingame.back();
  assert.equal(win.m_history.location.pathname, "/library/home");
  assert.deepEqual(asked, []);
});

test("decky: the on-screen keyboard is Steam's, and it is reachable", async () => {
  const { events, bpDocument } = stubSteam();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.keyboard.available, true);
  assert.equal(host.keyboard.isOpen(), false);

  // show() only acts on a focused <input>, and defers — matching the on-device
  // behaviour it replaced.
  bpDocument.activeElement = { tagName: "INPUT" };
  host.keyboard.show();
  await new Promise((r) => setTimeout(r, 200));
  assert.deepEqual(events, ["show"]);

  host.keyboard.hide();
  assert.deepEqual(events, ["show", "done"]);
});

test("decky: show() does nothing when focus is not on an input", async () => {
  const { events, bpDocument } = stubSteam();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  bpDocument.activeElement = { tagName: "DIV" };
  host.keyboard.show();
  await new Promise((r) => setTimeout(r, 200));
  assert.deepEqual(events, []);
});

test("decky: an already-open keyboard is not summoned again", async () => {
  const { events, bpDocument } = stubSteam({ keyboardOpen: true });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.keyboard.isOpen(), true);
  bpDocument.activeElement = { tagName: "INPUT" };
  host.keyboard.show();
  await new Promise((r) => setTimeout(r, 200));
  assert.deepEqual(events, []);
});

test("decky: uiDocument is Big Picture's, NOT the plugin context's", async () => {
  const { bpDocument } = stubSteam();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  // The bug this prevents: querying the SharedJSContext document silently
  // returns nothing, because that is not where the UI is rendered.
  assert.equal(host.uiDocument(), bpDocument);
  assert.notEqual(host.uiDocument(), globalThis.document);
});

test("decky: with Steam's globals absent, nothing throws", async () => {
  globalThis.__stubRouter = undefined;
  globalThis.window = {};
  globalThis.document = { marker: "fallback" };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.keyboard.isOpen(), false);
  assert.doesNotThrow(() => host.keyboard.show());
  assert.doesNotThrow(() => host.keyboard.hide());
  assert.equal(host.uiDocument(), globalThis.document);
});

// ── Both ────────────────────────────────────────────────────────────────────

test("both shells expose the same surface", async () => {
  globalThis.window = {};
  globalThis.document = {};
  const desktop = (await loadShell(DESKTOP)).host;
  stubSteam();
  const decky = (await loadShell(DECKY, { deckyUi: true })).host;

  assert.deepEqual(Object.keys(desktop).sort(), Object.keys(decky).sort());
  assert.deepEqual(
    Object.keys(desktop.capabilities).sort(),
    Object.keys(decky.capabilities).sort(),
  );
  for (const shell of [desktop, decky]) {
    for (const fn of ["quit", "restart", "launchSpec"]) {
      assert.equal(typeof shell.app[fn], "function", `${shell.name}.app.${fn}`);
    }
    for (const fn of ["show", "hide", "isOpen"]) {
      assert.equal(typeof shell.keyboard[fn], "function", `${shell.name}.keyboard.${fn}`);
    }
    for (const fn of ["force", "current", "wakeInput"]) {
      assert.equal(typeof shell.focus[fn], "function", `${shell.name}.focus.${fn}`);
    }
    assert.equal(typeof shell.uiDocument, "function");
  }
});

// ── The launcher ────────────────────────────────────────────────────────────
//
// Steam's library-tile machinery only runs on a Deck, so before it was behind
// this seam nothing could exercise it at all. These do not prove the
// undocumented SteamClient calls are right — only a Deck can — but they do
// pin the contract around them: what happens when Steam is absent, that the
// desktop degrades honestly, and that the app can always fall back.

/** Steam's client surface, enough for the launcher to drive. */
function stubSteamClient({ shortcuts = {}, runGameThrows = false } = {}) {
  const calls = [];
  globalThis.window = {
    SteamClient: {
      Apps: {
        RunGame: async (...a) => {
          calls.push(["RunGame", ...a]);
          if (runGameThrows) throw new Error("RunGame unavailable");
        },
        TerminateApp: (...a) => calls.push(["TerminateApp", ...a]),
        SetShortcutName: async () => {},
        SetShortcutLaunchOptions: async () => {},
        RegisterForGameActionStart: (cb) => {
          globalThis.__onGameAction = cb;
          return { unregister: () => calls.push(["unregister:action"]) };
        },
      },
      GameSessions: {
        RegisterForAppLifetimeNotifications: (cb) => {
          globalThis.__onLifetime = cb;
          return { unregister: () => calls.push(["unregister:lifetime"]) };
        },
      },
    },
    collectionStore: {
      deckDesktopApps: { apps: new Map(Object.keys(shortcuts).map((k) => [Number(k), {}])) },
      allAppsCollection: { allApps: [] },
    },
    appStore: {
      GetAppOverviewByAppID: (id) => shortcuts[id],
      m_mapApps: new Map(),
    },
  };
  globalThis.document = {};
  globalThis.__stubRouter = { WindowStore: { GamepadUIMainWindowInstance: {} } };
  return calls;
}

test("desktop: no launcher to drive, and it says so", async () => {
  globalThis.window = {};
  globalThis.document = {};
  const { host } = await loadShell(DESKTOP);
  assert.equal(host.launcher.available, false);
  assert.equal(await host.launcher.hasTile(), false);
  assert.equal(await host.launcher.reconcileTile(), null);
  assert.equal(await host.launcher.ensureTile(true), null);
  // False, so launchGameSmart falls back to launching the emulator directly.
  assert.equal(await host.launcher.launchTile(), false);
  assert.equal(host.launcher.consumeReturnFocus(), false);
  assert.doesNotThrow(() => host.launcher.markRecentlyUsed());
  assert.doesNotThrow(() => host.launcher.start({ openLibrary() {}, isOwnRoute: () => true }));
  assert.doesNotThrow(() => host.launcher.stop());
});

test("desktop: RetroDECK still launches, just not Steam-tracked", async () => {
  globalThis.window = {};
  globalThis.document = {};
  const seen = [];
  globalThis.fetch = async (url, init) => {
    seen.push([url, JSON.parse(init.body)]);
    return { ok: true, json: async () => ({ result: { ok: true } }) };
  };
  const { host } = await loadShell(DESKTOP);
  assert.deepEqual(await host.launcher.launchRetroDeck(), { ok: true });
  assert.deepEqual(seen, [["/api/launch_retrodeck", { args: [] }]]);
  delete globalThis.fetch;
});

test("desktop: a backend failure is reported, not thrown", async () => {
  globalThis.window = {};
  globalThis.document = {};
  globalThis.fetch = async () => { throw new Error("backend down"); };
  const { host } = await loadShell(DESKTOP);
  const r = await host.launcher.launchRetroDeck();
  assert.equal(r.ok, false);
  assert.match(r.reason, /backend down/);
  delete globalThis.fetch;
});

test("decky: with Steam present the launcher is available", async () => {
  stubSteamClient();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.launcher.available, true);
});

test("decky: with Steam absent it degrades instead of throwing", async () => {
  globalThis.window = {};          // no SteamClient at all
  globalThis.document = {};
  globalThis.__stubRouter = undefined;
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.launcher.available, false);
  assert.equal(await host.launcher.hasTile(), false);
  assert.equal(await host.launcher.reconcileTile(), null);
  assert.equal(await host.launcher.ensureTile(true), null);
  assert.equal(await host.launcher.launchTile(), false);
  assert.doesNotThrow(() => host.launcher.start({ openLibrary() {}, isOwnRoute: () => true }));
  assert.doesNotThrow(() => host.launcher.stop());
});

test("decky: launchTile refuses when no tile has been resolved", async () => {
  const calls = stubSteamClient();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  // hasTile() was never called, so there is no appid to launch.
  assert.equal(await host.launcher.launchTile(), false);
  assert.deepEqual(calls.filter((c) => c[0] === "RunGame"), []);
});

test("decky: a resolved tile is launched by its 64-bit gameID", async () => {
  const appid = 1234567890;
  const calls = stubSteamClient({
    shortcuts: { [appid]: { display_name: "RomM", app_type: 1073741824 } },
  });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(await host.launcher.hasTile(), true);
  assert.equal(await host.launcher.launchTile(), true);
  const run = calls.find((c) => c[0] === "RunGame");
  assert.ok(run, "RunGame was called");
  // gameID = (appid << 32) | 0x02000000 — the shortcut tag.
  assert.equal(run[1], ((BigInt(appid) << 32n) | 0x2000000n).toString());
});

test("decky: a failed RunGame reports false so the app can fall back", async () => {
  const appid = 42;
  stubSteamClient({
    shortcuts: { [appid]: { display_name: "RomM", app_type: 1073741824 } },
    runGameThrows: true,
  });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(await host.launcher.hasTile(), true);
  assert.equal(await host.launcher.launchTile(), false);
});

test("decky: stop() releases both registrations and is safe twice", async () => {
  const calls = stubSteamClient();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  host.launcher.start({ openLibrary() {}, isOwnRoute: () => true });
  host.launcher.stop();
  assert.deepEqual(
    calls.filter((c) => String(c[0]).startsWith("unregister")).map((c) => c[0]),
    ["unregister:action", "unregister:lifetime"],
  );
  assert.doesNotThrow(() => host.launcher.stop());
});

test("decky: a bare tile click is terminated and opens the library", async () => {
  const appid = 777;
  const calls = stubSteamClient({
    shortcuts: { [appid]: { display_name: "RomM", app_type: 1073741824 } },
  });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  let opened = 0;
  host.launcher.start({ openLibrary: () => opened++, isOwnRoute: (p) => p.startsWith("/romm-sync") });

  // Steam reports a launch of our tile that we did not initiate.
  globalThis.__onGameAction(6, String(appid));
  await new Promise((r) => setTimeout(r, 20));

  assert.ok(calls.some((c) => c[0] === "TerminateApp"), "the no-op exe is terminated");
  assert.equal(opened, 1, "and the game browser is opened instead");
});

test("decky: our own launch is left alone, and the session end returns focus", async () => {
  const appid = 888;
  const calls = stubSteamClient({
    shortcuts: { [appid]: { display_name: "RomM", app_type: 1073741824 } },
  });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  let opened = 0;
  host.launcher.start({ openLibrary: () => opened++, isOwnRoute: (p) => p.startsWith("/romm-sync") });

  await host.launcher.hasTile();
  await host.launcher.launchTile();               // marks the launch as ours
  globalThis.__onGameAction(6, String(appid));
  await new Promise((r) => setTimeout(r, 20));
  assert.ok(!calls.some((c) => c[0] === "TerminateApp"), "a picked-game launch runs");
  assert.equal(opened, 0, "and does not bounce the user to the library");

  // The emulator exits.
  assert.equal(host.launcher.consumeReturnFocus(), false, "not until the session ends");
  globalThis.__onLifetime({ bRunning: false, unAppID: appid });
  await new Promise((r) => setTimeout(r, 400));
  assert.equal(opened, 1, "the game browser comes back");
  assert.equal(host.launcher.consumeReturnFocus(), true, "and focus is re-seeded");
  assert.equal(host.launcher.consumeReturnFocus(), false, "exactly once");

  host.launcher.stop();
});

for (const late of [false, true]) test(`decky: a game started again isn't covered by the library${late ? ", when Steam reports the old one's end late" : ""}`, async () => {
  const appid = 889;
  stubSteamClient({ shortcuts: { [appid]: { display_name: "RomM", app_type: 1073741824 } } });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  const at = (pathname) => { globalThis.__stubRouter.WindowStore.GamepadUIMainWindowInstance.m_history = { location: { pathname } }; };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const running = (on) => {
    globalThis.window.SteamUIStore = { RunningApps: on ? [{ appid }] : [] };
    globalThis.__onLifetime({ bRunning: on, unAppID: appid });
  };
  let opened = 0;
  host.launcher.start({ openLibrary: () => { opened++; at("/romm-sync-library"); }, isOwnRoute: (p) => p.startsWith("/romm-sync") });
  await host.launcher.hasTile();
  await host.launcher.launchTile();
  running(true);
  at("/library/app/889");
  // As timed on a Deck: 0.9 s from the end of one to the start of the next,
  // which Ludo can have asked for before that end.
  if (late) await host.launcher.launchTile();
  running(false);
  await wait(900);
  assert.equal(opened, 1, "back to the library in between");
  if (!late) await host.launcher.launchTile();
  running(true);
  at("/apprunning");
  await wait(1500);
  assert.equal(opened, 1, "the library was put over the new game");
  assert.equal(host.launcher.sessionRunning(), true, "the new game is the session");
  // And its own end still leads back.
  running(false);
  await wait(400);
  assert.equal(opened, 2, "no way back after the second game");
  host.launcher.stop();
});

// ── A game's own shortcut: platform collection, and a slow launch (#170) ────

/** A Steam with collections, on top of stubSteamClient. The backend's registry
 *  is kept here too, as get_deck_steam_shortcuts would answer it. */
function stubGameShortcuts({ collections = [] } = {}) {
  const apps = {};
  const calls = stubSteamClient({ shortcuts: apps });
  const reg = { shortcuts: {}, removals: {} };
  const store = globalThis.window.collectionStore;
  const make = (id, displayName, list, extra = {}) => {
    const c = {
      id, displayName, bIsDynamic: false, allApps: [...list], ...extra,
      AsDragDropCollection: () => ({
        AddApps: (a) => c.allApps.push(...a),
        RemoveApps: (a) => { c.allApps = c.allApps.filter((x) => !a.some((y) => y.appid === x.appid)); },
      }),
      Save: async () => { if (!store.userCollections.includes(c)) store.userCollections.push(c); },
      Delete: async () => { store.userCollections = store.userCollections.filter((x) => x !== c); },
    };
    return c;
  };
  store.userCollections = collections.map(([id, name, list = [], extra]) => make(id, name, list, extra));
  store.NewUnsavedCollection = (name, _filter, list) => make("uc-new", name, list);
  let next = 5000;
  Object.assign(globalThis.window.SteamClient.Apps, {
    AddShortcut: async () => { const id = next++; apps[id] = { appid: id, display_name: "Game" }; return id; },
    RemoveShortcut: async (id) => { calls.push(["RemoveShortcut", id]); delete apps[id]; },
  });
  const saved = {};
  globalThis.localStorage = { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { saved[k] = String(v); } };
  globalThis.__rpcReply = {
    get_deck_steam_shortcuts: () => ({ success: true, shortcuts: { ...reg.shortcuts }, removals: { ...reg.removals } }),
    record_game_steam_shortcut: (rom, appid) => {
      delete reg.removals[rom];
      if (appid == null) delete reg.shortcuts[rom]; else reg.shortcuts[rom] = appid;
      return { success: true };
    },
    get_game_steam_art: () => ({ name: "Game", platform_name: "Nintendo DS", art: {} }),
    get_session_host_path: () => ({ path: "/x/romm-session-host" }),
  };
  return { calls, reg, apps, names: () => store.userCollections.map((c) => [c.displayName, c.allApps.length]) };
}
const clearGameStubs = () => { delete globalThis.__rpcReply; delete globalThis.localStorage; };

test("decky: a game's shortcut makes its platform's collection, and takes it away again", async () => {
  const s = stubGameShortcuts();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal((await host.launcher.setGameShortcut(7, true)).ok, true);
  assert.deepEqual(s.names(), [["Nintendo DS", 1]]);
  assert.equal((await host.launcher.setGameShortcut(8, true)).ok, true);
  assert.deepEqual(s.names(), [["Nintendo DS", 2]], "the next game joins it");
  await host.launcher.setGameShortcut(7, false);
  assert.deepEqual(s.names(), [["Nintendo DS", 1]]);
  await host.launcher.setGameShortcut(8, false);
  assert.deepEqual(s.names(), [], "ours goes with its last game");
  clearGameStubs();
});

test("decky: the user's own collection is used, and kept when it empties", async () => {
  const s = stubGameShortcuts({ collections: [
    ["uc-a", "nintendo ds", [], { bIsDynamic: true }], ["uc-b", "NINTENDO DS"]] });
  const { host } = await loadShell(DECKY, { deckyUi: true });
  await host.launcher.setGameShortcut(7, true);
  assert.deepEqual(s.names(), [["nintendo ds", 0], ["NINTENDO DS", 1]], "not the one Steam fills itself");
  await host.launcher.setGameShortcut(7, false);
  assert.deepEqual(s.names(), [["nintendo ds", 0], ["NINTENDO DS", 0]]);
  clearGameStubs();
});

test("decky: a Steam whose collections changed still gets the shortcut", async () => {
  const s = stubGameShortcuts();
  globalThis.window.collectionStore.NewUnsavedCollection = () => { throw new Error("gone"); };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.deepEqual(await host.launcher.setGameShortcut(7, true), { ok: true, installed: true });
  assert.equal(await host.launcher.hasGameShortcut(7), true);
  assert.equal(s.reg.shortcuts[7], 5000);
  clearGameStubs();
});

test("decky: adding while a sync reads the registry keeps the shortcut", async () => {
  const s = stubGameShortcuts();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  await host.launcher.hasGameShortcut(7);
  globalThis.__rpcReply.get_deck_steam_shortcuts = async () => {
    const r = { success: true, shortcuts: { ...s.reg.shortcuts }, removals: {} };
    await new Promise((done) => setTimeout(done, 30));
    return r;
  };
  const [, added] = await Promise.all([host.launcher.hasGameShortcut(7), host.launcher.setGameShortcut(7, true)]);
  assert.equal(added.ok, true);
  await host.launcher.setGameShortcut(7, false);
  assert.ok(s.calls.some((c) => c[0] === "RemoveShortcut" && c[1] === 5000), "still known, so Steam's copy goes too");
  clearGameStubs();
});

test("decky: two games added at once share one new collection", async () => {
  const s = stubGameShortcuts();
  const store = globalThis.window.collectionStore;
  const make = store.NewUnsavedCollection;
  store.NewUnsavedCollection = (...a) => {
    const c = make(...a), save = c.Save;
    c.Save = async () => { await new Promise((r) => setTimeout(r, 30)); await save(); };
    return c;
  };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  await Promise.all([host.launcher.setGameShortcut(7, true), host.launcher.setGameShortcut(8, true)]);
  assert.deepEqual(s.names(), [["Nintendo DS", 2]]);
  clearGameStubs();
});

test("decky: a deleted game leaves Steam and its collection", async () => {
  const s = stubGameShortcuts();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  await host.launcher.setGameShortcut(7, true);
  s.reg.removals = { ...s.reg.shortcuts };   // as deleting the game queues it
  s.reg.shortcuts = {};
  assert.equal(await host.launcher.hasGameShortcut(7), false);
  assert.ok(s.calls.some((c) => c[0] === "RemoveShortcut" && c[1] === 5000));
  assert.deepEqual(s.names(), []);
  clearGameStubs();
});

test("decky: a start that first downloads for an hour still runs its own shortcut", async () => {
  const s = stubGameShortcuts();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  await host.launcher.setGameShortcut(7, true);
  let ready;
  host.launcher.start({ openLibrary() {}, isOwnRoute: () => true,
    launchGame: () => new Promise((r) => { ready = r; }) });
  globalThis.__onGameAction(6, "5000");
  await new Promise((r) => setTimeout(r, 20));
  assert.ok(s.calls.some((c) => c[0] === "TerminateApp"));
  const now = Date.now;
  try {
    Date.now = () => now() + 3600 * 1000;
    assert.equal(await host.launcher.launchTile(7), true);
    const run = s.calls.find((c) => c[0] === "RunGame");
    assert.equal(run?.[1], ((5000n << 32n) | 0x2000000n).toString(), "not the Ludo tile");
  } finally { Date.now = now; }
  ready();
  host.launcher.stop();
  clearGameStubs();
});

// ── Gamepad focus ───────────────────────────────────────────────────────────
//
// The one part of the contract where the two shells differ in behaviour and
// not just in API: on a PC the gamepad cursor IS DOM focus, on a Deck it is a
// parallel system with its own trees, its own document, and no DOM events.
// These check that the shared UI's three questions get honest answers from
// both, including in the post-session degraded state the Deck code exists for.

test("desktop: focus is DOM focus, and body means nowhere", async () => {
  const focused = [];
  const body = { tag: "body" };
  const el = { tag: "button", focus: () => focused.push("button") };
  globalThis.window = {};
  globalThis.document = { body, activeElement: null };
  const { host } = await loadShell(DESKTOP);

  assert.equal(host.focus.current(), null, "nothing focused");
  globalThis.document.activeElement = body;
  assert.equal(host.focus.current(), null, "body is the absence of focus, not a target");
  globalThis.document.activeElement = el;
  assert.equal(host.focus.current(), el);

  host.focus.force(el);
  assert.deepEqual(focused, ["button"], "force() is just focus() here");
  // No input pipeline to wake, and an element that cannot take focus is not
  // an error — the UI forces speculatively, on a retry ladder.
  assert.doesNotThrow(() => host.focus.wakeInput());
  assert.doesNotThrow(() => host.focus.force({}));
  assert.doesNotThrow(() => host.focus.force(null));
});

test("decky: focus is read from Big Picture's document, not the plugin's", async () => {
  const { bpDocument } = stubSteam();
  // The plugin context has its own document with its own .gpfocus. Reading
  // that one is the bug this indirection exists to prevent.
  globalThis.document.querySelector = () => ({ tag: "WRONG DOCUMENT" });
  const marked = { tag: "tile" };
  bpDocument.querySelector = (sel) => (sel === ".gpfocus" ? marked : null);
  globalThis.window.FocusNavController = { m_ActiveContext: { m_rootWindow: { document: bpDocument } } };

  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.focus.current(), marked);
});

test("decky: a deactivated context still answers, via the last active one", async () => {
  const { bpDocument } = stubSteam();
  const marked = { tag: "tile" };
  bpDocument.querySelector = (sel) => (sel === ".gpfocus" ? marked : null);
  // Exactly the post-emulator-session state: m_ActiveContext is gone.
  globalThis.window.FocusNavController = {
    m_ActiveContext: undefined,
    m_LastActiveContext: { m_rootWindow: { document: bpDocument } },
  };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.focus.current(), marked, "focus is still findable while healing");
});

test("decky: with no controller at all, focus reports nowhere", async () => {
  stubSteam();
  const { host } = await loadShell(DECKY, { deckyUi: true });
  assert.equal(host.focus.current(), null);
  assert.doesNotThrow(() => host.focus.force({}));
  assert.doesNotThrow(() => host.focus.wakeInput());
});

test("decky: a healthy, OS-focused window takes the cheap path", async () => {
  stubSteam();
  const focused = [];
  const el = { focus: () => focused.push("el") };
  let walked = false;
  globalThis.window.FocusNavController = {
    m_ActiveContext: {
      BIsActive: () => true,
      m_rootWindow: { document: { hasFocus: () => true } },
      get m_rgGamepadNavigationTrees() { walked = true; return []; },
    },
  };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  host.focus.force(el);
  assert.deepEqual(focused, ["el"], "plain focus() already landed it");
  assert.equal(walked, false, "so the nav-tree walk is skipped — it runs on every tab switch");
});

test("decky: post-session, focus is taken through the nav tree and mirrored", async () => {
  const { bpDocument } = stubSteam();
  const el = { focus() { }, contains: () => false };
  const took = [];
  let activated = false;
  const node = { m_element: el, m_rgChildren: [], BTakeFocus: (n) => (took.push(n), true) };
  const tree = { m_ID: "GamepadUI_Full_Root", m_Root: { m_rgChildren: [node] } };
  // The degraded state: context deactivated, window not OS-focused.
  const ctx = {
    BIsActive: () => activated,
    SetActive: (v) => { activated = v; },
    SetActiveNavTree: () => { },
    m_rgGamepadNavigationTrees: [tree],
    m_rootWindow: { document: bpDocument },
  };
  globalThis.window.FocusNavController = { m_ActiveContext: ctx, m_rgAllContexts: [ctx] };

  // The mirror synthesizes the focus events Steam does not emit.
  const fired = [];
  bpDocument.activeElement = { dispatchEvent: (e) => fired.push(e.type) };
  bpDocument.body = {};
  bpDocument.querySelector = () => null;
  bpDocument.defaultView = {
    FocusEvent: class { constructor(type) { this.type = type; } },
    MutationObserver: class { observe() { } disconnect() { } },
  };

  // The mirror arms a long leak-guard timeout and a healing-window interval,
  // both of which would hold this process open. In a browser they are free;
  // here we just record that they were armed.
  const realTimeout = globalThis.setTimeout, realInterval = globalThis.setInterval;
  const armed = [];
  globalThis.setTimeout = (_fn, ms) => (armed.push(["timeout", ms]), 0);
  globalThis.setInterval = (_fn, ms) => (armed.push(["interval", ms]), 0);
  let host;
  try {
    ({ host } = await loadShell(DECKY, { deckyUi: true }));
    host.focus.force(el);
  } finally {
    globalThis.setTimeout = realTimeout;
    globalThis.setInterval = realInterval;
  }
  assert.ok(
    armed.some(([k, ms]) => k === "interval" && ms === 300),
    "the context is re-asserted through Steam's healing window",
  );

  assert.deepEqual(took, [3], "focus was taken through the controller");
  assert.equal(activated, true, "and the dead context was reactivated first");
  assert.deepEqual(fired, ["focusin"], "React is told focus moved, so overlays show");
});

test("decky: wakeInput spends the press Steam would have swallowed", async () => {
  stubSteam();
  const presses = [];
  globalThis.window.FocusNavController = {
    DispatchVirtualButtonClick: (btn, down) => presses.push([btn, down]),
  };
  const { host } = await loadShell(DECKY, { deckyUi: true });
  host.focus.wakeInput();
  assert.deepEqual(presses, [[0, true]], "button 0 is INVALID — deliberately unbound");
});

// ── Change nudges (host.events) ────────────────────────────────────────────

test("decky: backend nudges arrive through Decky's event bridge", async () => {
  stubSteam();
  globalThis.__deckyListeners = {};
  const { host } = await loadShell(DECKY, { deckyUi: true });
  const got = [];
  const off = host.events.subscribe((t) => got.push(t));
  for (const fn of globalThis.__deckyListeners.ludo_changed) fn("conflicts");
  off();
  assert.equal(globalThis.__deckyListeners.ludo_changed.size, 0, "unsubscribe detaches the listener");
  assert.deepEqual(got, ["conflicts"]);
});

test("desktop: nudges come over a long-poll, the first answer being only a baseline", async () => {
  const replies = [
    { seq: 7, topics: ["notifications"] },  // backlog from before we connected
    { seq: 9, topics: ["connection", "session"] },
    { seq: 0, topics: [], reset: true },     // backend restarted under us
  ];
  const asked = [];
  const realFetch = globalThis.fetch;
  let release;
  const done = new Promise((r) => (release = r));
  globalThis.fetch = async (url) => {
    asked.push(String(url));
    const next = replies.shift();
    if (!next) { release(); return new Promise(() => { }); }  // hold, as the server would
    return { ok: true, json: async () => next };
  };
  try {
    const { host } = await loadShell(DESKTOP);
    const got = [];
    const off = host.events.subscribe((t) => got.push(t));
    await done;
    off();
    assert.deepEqual(got, ["connection", "session", "*"],
      "backlog skipped, topics delivered, a reset asks for a full resync");
    assert.ok(asked[0].endsWith("/api/_events?after=0"));
    assert.ok(asked[1].endsWith("after=7") && asked[2].endsWith("after=9"),
      "each poll resumes after the last seq it saw");
  } finally {
    globalThis.fetch = realFetch;
  }
});
