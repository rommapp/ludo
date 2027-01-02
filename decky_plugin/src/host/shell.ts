/**
 * This shell's answers to Ludo's host contract: Steam's on-screen keyboard, the
 * application-lifetime controls we deliberately don't have as a plugin, and
 * what a Deck can do that a PC can't (and vice versa).
 *
 * Deliberately free of the widget kit, so it can be exercised on its own with
 * stubbed Steam globals — see desktop/tests/host-shell.test.mjs, which checks
 * both shells against the same contract.
 */
import { Router } from "@decky/ui";
import { addEventListener, removeEventListener, routerHook } from "@decky/api";
import { launcher } from "./launcher";
import { focus } from "./focus";
import type {
  HostApp,
  HostCapabilities,
  HostEvents,
  HostInGame,
  HostPad,
  HostKeyboard,
  HostShell,
  LaunchSpec,
} from "./contract";

// Plugin code runs in Decky's SharedJSContext, so the keyboard manager and the
// document gamepad focus lives in both hang off the Big Picture window instance
// rather than off our own `window`. Reaching them is inherently Deck-shaped,
// which is exactly why it belongs here and not in the shared UI.
function vkm(): any {
  try {
    const win: any = (Router as any)?.WindowStore?.GamepadUIMainWindowInstance;
    return win?.VirtualKeyboardManager;
  } catch {
    return undefined;
  }
}

function gamepadUIDocument(): any {
  try {
    const win: any = (Router as any)?.WindowStore?.GamepadUIMainWindowInstance;
    return win?.BrowserWindow?.document;
  } catch {
    return undefined;
  }
}

// ── Steam's on-screen keyboard ──────────────────────────────────────────────
//
const keyboard: HostKeyboard = {
  available: true,

  /**
   * Summon the keyboard for an input that already has DOM focus.
   *
   * Normally DialogInput shows it by itself on focus. In the degraded
   * post-session state the focus context is inactive and the show is
   * suppressed even though the input has registered itself as the keyboard's
   * target, so we re-register and show it through the manager's own recovery
   * hook. gamescope never returns OS focus to the Steam window after a game
   * session (`document.hasFocus()` stays false), so `input.focus()` moves
   * activeElement WITHOUT firing a DOM focus event — DialogInput's own listener
   * never runs and nothing appears. Verified live on-device.
   */
  show(): void {
    setTimeout(() => {
      try {
        const manager = vkm();
        const doc = gamepadUIDocument();
        const input: any = doc?.activeElement;
        if (!manager || !input || input.tagName !== "INPUT") return;
        if (manager.m_bIsInlineVirtualKeyboardOpen?.m_currentValue) return;
        const ref = manager.CreateVirtualKeyboardRef?.({
          BIsElementValidForInput: () => doc.activeElement === input,
        });
        ref?.ShowVirtualKeyboard?.();
      } catch {
        /* ignore */
      }
    }, 150);
  },

  /**
   * Close it programmatically — used when Enter/R2 submits a wizard field, so
   * the keyboard doesn't linger over the next step. Method names verified
   * on-device: SetVirtualKeyboardDone is the "user finished" path,
   * SetVirtualKeyboardHidden the plain hide.
   */
  hide(): void {
    try {
      const manager = vkm();
      if (!manager) return;
      if (typeof manager.SetVirtualKeyboardDone === "function") manager.SetVirtualKeyboardDone();
      else manager.SetVirtualKeyboardHidden?.();
    } catch {
      /* ignore */
    }
  },

  isOpen(): boolean {
    try {
      return !!vkm()?.m_bIsInlineVirtualKeyboardOpen?.m_currentValue;
    } catch {
      return false;
    }
  },
};

// ── Application lifetime ────────────────────────────────────────────────────
//
// We are a plugin inside someone else's application: quitting and relaunching
// are not ours to do, and Decky Loader reloads updated plugins in place.
const app: HostApp = {
  quit() {},
  restart() {},
  reloadBackend() {},
  launchSpec(): LaunchSpec | null {
    return null;
  },
};

const capabilities: HostCapabilities = {
  // Decky Loader unpacks the new plugin and reloads it; no restart, no
  // executable to swap.
  selfUpdate: false,
  exit: false,
  // Steam is right here: tiles go through SteamClient's live API, not
  // shortcuts.vdf.
  shortcutTile: false,
  // SteamOS owns toast presentation.
  toastPlacement: false,
  rowScroll: false,
};

// Backend nudges arrive over Decky's own event bridge (decky.emit in main.py).
const events: HostEvents = {
  subscribe(fn) {
    const l = addEventListener<[string]>("ludo_changed", (topic) => fn(String(topic)));
    return () => removeEventListener("ludo_changed", l);
  },
};

// ── The in-game menu ────────────────────────────────────────────────────────
//
// Steam draws its pages opaque, with the game gone from the screen, except for
// the ones below the path it is on while a game runs; and it composes even
// those over the game only while someone asks for "overlay". With both, the
// page has the controller and the game gets none of it. Seen on SteamOS 3.9.
const RUNNING = "/apprunning";
const MENU = `${RUNNING}/ludo-menu`;
const OVERLAY = 2;            // Steam's composition states: 3 is opaque
const WHO = "ludo-ingame";

let _over = false;

function steamWindow(): any {
  try { return (Router as any)?.WindowStore?.GamepadUIMainWindowInstance; } catch { return undefined; }
}

function leaveGame(): void {
  const win = steamWindow();
  if (_over) {
    _over = false;
    try { win?.CompositionStateStore?.RemoveMinimumCompositionStateRequest?.(OVERLAY, WHO); } catch { /* Steam is going */ }
  }
  // Only from the menu itself: anywhere else, someone went there on purpose.
  try { if (win?.m_history?.location?.pathname === MENU) win.Navigate(RUNNING, true); } catch { /* same */ }
  try { routerHook.removeRoute(MENU); } catch { /* not there */ }
}

// Steam's button codes (Decky's GamepadButton) by the names the setting has.
const BUTTON_NAMES: Record<number, string> = {
  1: "a", 2: "b", 3: "x", 4: "y", 5: "l1", 6: "r1", 7: "l2", 8: "r2",
  13: "select", 14: "start", 15: "l3", 16: "r3",
};

// Steam's controller types, by what they are drawn as. Steam gives the game an
// Xbox pad whatever is held; a Switch one goes by its letters by default.
function drawn(type: number): HostPad {
  if (type === 4) return { kind: "deck", faces: "sewn" };
  if (type === 45 || type === 48) return { kind: "ps5", faces: "sewn" };
  if (type === 33 || type === 34) return { kind: "ps4", faces: "sewn" };
  if ((type >= 38 && type <= 42) || type === 44) return { kind: "switch", faces: "esnw" };
  return { kind: "xbox", faces: "sewn" };
}

/** The controller held: one that was connected, before the Deck's own. */
function pad(): Promise<HostPad | undefined> {
  return new Promise((resolve) => {
    let reg: any, done = false;
    const end = (found?: HostPad) => {
      if (done) return;
      done = true;
      clearTimeout(late);
      resolve(found);
      setTimeout(() => { try { reg?.unregister?.(); } catch { /* gone */ } }, 0);
    };
    const late = setTimeout(end, 400);
    const held = (list: any) => {
      const types = (Array.isArray(list) ? list : []).map((c: any) => Number(c?.eControllerType)).filter((n: number) => n > 0 && n < 400);
      if (types.length) end(drawn(types.find((n: number) => n !== 4) ?? 4));
    };
    try {
      const input = (window as any).SteamClient.Input;
      if (input.RegisterForControllerListChanges) reg = input.RegisterForControllerListChanges(held);
      // Steam dropped that one in December 2026, and keeps a list of its own.
      else { held((window as any).ControllerStore?.GetControllers?.()); end(); }
    } catch { end(); }
  });
}

const ingame: HostInGame = {
  pad,
  buttonName: (button) => BUTTON_NAMES[button],
  onCombo(cb) {
    const l = addEventListener<[string]>("ludo_changed", (topic) => { if (topic === "ingame") cb(); });
    return () => removeEventListener("ludo_changed", l);
  },
  present(page) {
    routerHook.addRoute(MENU, page, { exact: true });
  },
  show() {
    const win = steamWindow();
    if (!win) return;
    if (!_over) {
      _over = true;
      win.CompositionStateStore?.AddMinimumCompositionStateRequest?.(OVERLAY, WHO);
    }
    win.Navigate(MENU, true);
    return new Promise((r) => setTimeout(r, 250));
  },
  hide: leaveGame,
  // The launcher already brings Ludo back when a game's window goes.
  onTick: () => () => {},
  back: leaveGame,
};

export const host: HostShell = {
  name: "decky",
  capabilities,
  keyboard,
  app,
  launcher,
  focus,
  events,
  ingame,
  uiDocument: () => gamepadUIDocument() ?? document,
};
