import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";

import { callable } from "./host/services";
import { seedFocus, startGamepad } from "./host/gamepad";
import { ModalHost, ToastHost } from "./host/overlays";
import { FooterLegend } from "./host/footer";
import { OnScreenKeyboard } from "./host/osk-view";
import { Navigation, matchRoute, useRoutePath, useRouteRegistry } from "./host/router";
import { startSound } from "./host/sound";
import { startProfiler } from "./host/profiler";
// Bundled UI font: outside Steam there is no Motiva Sans, and the system
// fallback differs per desktop (Adwaita Sans, Noto, Segoe UI…).
import "@fontsource-variable/inter";
import "./host/host.css";

// Ludo itself: ui/app/index.tsx, shared byte-identically with the Decky build.
// It asks for its shell through the `@ludo/host` specifier, which
// vite.config.ts points at this shell's adapter (src/host/); the Decky build
// points the same specifier at its own. Both satisfy ui/host/contract.ts.
import { startApp } from "@ludo/app";
import { useLocale } from "../../ui/app/i18n";

// Where the desktop app lands. The library browser is the real full-window
// home; the setup wizard is where an unconfigured install begins. (There is no
// counterpart to the Deck's Quick Access panel to fall back on — that surface
// belongs to the plugin now, and this shell never sees it.)
const LIBRARY_ROUTE = "/romm-sync-library";
const SETUP_ROUTE = "/romm-sync-setup";

const getConfig = callable<[], { configured?: boolean }>("get_config");

// Read the controller and drive focus/navigation. Safe to start once at module
// load — it polls via requestAnimationFrame and no-ops until a pad reports in.
startGamepad();

// Deck UI sounds. Started before startApp() below so __ludoSoundBase is set by
// the time the app's own playSteamSound resolves a URL.
startSound();
startProfiler();

// window.__ludo scripting API (src/host/debug.ts): only under the dev server or
// a shell started with LUDO_DEBUG_PORT. A separate chunk, never loaded otherwise.
if ((import.meta as any).env?.DEV || (window as any).__ludoDebugFlag) {
  import("./host/debug").then((m) => m.installDebug());
}

// Register Ludo's routes and start its backend watches. Must happen before the
// first render so the router already has them. Nothing tears this down: the app
// lives as long as the window does, unlike a plugin Decky can unload.
startApp();

function App() {
  useRouteRegistry(); // re-render when routes are added or removed
  // The voice a screen reader picks follows the page's language.
  const locale = useLocale();
  useEffect(() => { document.documentElement.lang = locale; }, [locale]);
  const path = useRoutePath();
  const route = matchRoute(path);

  // Land controller focus on the new page after a navigation. Deferred past the
  // plugin's useAutoFocus ladder (retries out to 320ms) so pages that self-focus
  // win first; seedFocus() no-ops in mouse mode and won't steal from an
  // already-focused control, so this only rescues pages that set no focus of
  // their own (e.g. Settings), which would otherwise come up with nothing
  // selected for a gamepad user.
  useEffect(() => {
    const t = setTimeout(seedFocus, 360);
    return () => clearTimeout(t);
  }, [path]);

  // No matching route (initial "/" load, or a bare path) → pick the landing
  // page from config and go there directly. We must NOT trampoline through the
  // library route while unconfigured: LibraryRootPage bounces an unconfigured
  // install back with NavigateBack(), which lands on "/" again → this effect
  // re-fires → flicker loop between library and setup. Resolving the
  // destination here (setup when unconfigured, library otherwise) means the
  // library page only ever mounts when it will actually stay.
  useEffect(() => {
    if (route) return;
    let cancelled = false;
    (async () => {
      let dest = LIBRARY_ROUTE;
      try {
        const c = await getConfig();
        if (!c?.configured) dest = SETUP_ROUTE;
      } catch {
        dest = SETUP_ROUTE; // backend unreachable → send to setup, not a blank
      }
      // Replace, not push: the bare "/" boot entry must not linger under the
      // landing page, or B at the library root pops to "/" and remounts.
      if (!cancelled) Navigation.NavigateReplace(dest);
    })();
    return () => { cancelled = true; };
  }, [route, path]);

  return (
    <div className="desk-app">
      {route ? route.component() : null}
      <ModalHost />
      <ToastHost />
      <OnScreenKeyboard />
      <FooterLegend />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
