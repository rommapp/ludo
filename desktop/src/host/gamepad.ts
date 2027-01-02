// Gamepad → focus/navigation layer.
//
// On the Steam Deck, Steam reads the controller, moves focus between Focusable
// elements, and dispatches button events (onButtonDown/onCancelButton/…) into
// the focused subtree. The desktop app reproduces that here.
//
// Input does NOT come from the W3C Gamepad API: WebKitGTK's mapping for
// Xbox-compatible pads over Bluetooth is broken (d-pad and triggers collapse
// onto stick axes, indistinguishable). Instead the native shell reads the
// controller with libmanette (correct, named events) and calls the injection
// API this module installs on `window.__rommGamepad`:
//
//   • direction("up"|"down"|"left"|"right"|null) → spatial focus move + repeat
//   • button(id, pressed) → onButtonDown/onButtonUp routed up the Focusable
//     tree; A(OK) also activates (clicks) the focused control on release.
//
// Focusable (ui.tsx) registers its button handlers here so we can route to the
// focused subtree; focus *targets* are found by DOM query so native buttons and
// inputs participate too.

import { isTrigger, padCapture, setPadDriving, showOsk } from "./osk";
import { t } from "../../../ui/app/i18n";
import { profileSpan } from "./profiler";
import { GamepadButtonId } from "./gamepad-buttons";
import { playSound } from "./sound";
import { consumeRootBackNoop } from "./router";
import type { HostPad } from "../../../ui/host/contract";

// ── Focusable registry (button-event routing) ───────────────────────────────

export type FocusHandlers = {
  onButtonDown?: (e: any) => void;
  onButtonUp?: (e: any) => void;
  onCancelButton?: (e: any) => void;
  onSecondaryButton?: (e: any) => void;
  onOptionsButton?: (e: any) => void;
  onMenuButton?: (e: any) => void;
};

const registry = new Map<HTMLElement, FocusHandlers>();

export function registerFocusable(el: HTMLElement, handlers: FocusHandlers) {
  registry.set(el, handlers);
  // Discard Map.delete's boolean: callers return this straight out of a
  // useEffect, and React's cleanup type admits only void.
  return () => { registry.delete(el); };
}

// ── Action-description legend (the desktop equivalent of Steam's bottom
//    button-hint bar) ────────────────────────────────────────────────────────
//
// Every Focusable in index.tsx already declares what its buttons do via
// on*ActionDescription / actionDescriptionMap props. ui.tsx registers those here
// (as a live getter, so changing labels don't churn the map); the footer bar
// walks from the current target up the ancestor chain and shows, per button, the
// nearest ancestor that defines a label — exactly how Steam builds the Deck
// legend.

export type ActionDescs = {
  ok?: string;         // A / cross
  secondary?: string;  // X / square
  options?: string;    // Y / triangle
  activatable?: boolean; // has onActivate/onClick → A defaults to t("footer.select")
  canCancel?: boolean;   // has onCancelButton → B shows "Back"
  cancel?: string;     // B / circle, when the page names it (e.g. "Cancel")
  select?: string;     // View / Select cluster
  start?: string;      // Menu / Start cluster
};

export type Legend = {
  ok?: string; cancel?: string; secondary?: string;
  options?: string; select?: string; start?: string;
};

const actionRegistry = new Map<HTMLElement, () => ActionDescs>();

export function registerActions(el: HTMLElement, get: () => ActionDescs) {
  actionRegistry.set(el, get);
  return () => actionRegistry.delete(el);
}

// Aggregate the legend for a target by walking up its Focusable ancestors,
// taking the first ancestor that supplies each slot.
export function computeLegend(target: HTMLElement | null): Legend {
  const out: Legend = {};
  let anyActivatable = false, okHidden = false;
  let node: HTMLElement | null = target;
  while (node) {
    const get = actionRegistry.get(node);
    if (get) {
      const d = get();
      // null, not just left out: pressing it does nothing right now.
      if (out.ok == null && d.ok === null) okHidden = true;
      if (!okHidden && out.ok == null && d.ok) out.ok = d.ok;
      if (out.secondary == null && d.secondary) out.secondary = d.secondary;
      if (out.options == null && d.options) out.options = d.options;
      if (out.cancel == null && (d.cancel || d.canCancel)) out.cancel = d.cancel || t("common.back");
      if (out.select == null && d.select) out.select = d.select;
      if (out.start == null && d.start) out.start = d.start;
      if (d.activatable) anyActivatable = true;
    }
    node = node.parentElement;
  }
  if (!okHidden && out.ok == null && anyActivatable) out.ok = t("footer.select");
  return out;
}

// Subscribers (the footer) are pinged whenever the current target may have
// changed — gamepad focus moves, mouse hover moves, focus lost.
const legendSubs = new Set<() => void>();
export function onLegendChange(cb: () => void) {
  legendSubs.add(cb);
  return () => legendSubs.delete(cb);
}
export function notifyLegend() { legendSubs.forEach((f) => f()); }

// `hovered` is only updated by pointer movement, so a page opening under a
// still cursor (a game's detail page over the cover that was clicked) left it
// on the covered element, and the legend described a tile no longer on screen.
// The control at the pointer now wins; null when there is none.
function underPointer(): HTMLElement | null {
  if (Number.isNaN(lastPointerX)) return hovered;
  const at = document.elementFromPoint(lastPointerX, lastPointerY) as HTMLElement | null;
  if (hovered && at && hovered.contains(at)) return hovered;
  return at ? (at.closest(FOCUS_SELECTOR) as HTMLElement | null) : null;
}

// The element the legend should describe: whatever the pointer is over in mouse
// mode, else the gamepad-focused element.
export function currentLegendTarget(): HTMLElement | null {
  if (mouseMode && hovered && document.contains(hovered)) {
    const at = underPointer();
    if (at) return at;
  }
  // Fall back to the focused element even in mouse mode. This is what the app
  // looks like at startup: mouseMode defaults to true because no input has
  // happened yet, while the library grid has already auto-focused its first
  // cover. Without the fallback that cover is visibly selected but the legend is
  // blank until the first d-pad/arrow press flips mouseMode off — the bar looked
  // broken for the whole first interaction.
  //
  // It doesn't leak a stale legend once the mouse really is driving: the
  // transition into mouse mode blurs the active element (see enterMouseMode), so
  // moving the pointer off every control leaves activeElement at <body> and the
  // legend clears exactly as before.
  const a = document.activeElement as HTMLElement | null;
  return a && a !== document.body && document.contains(a) ? a : null;
}

// ── Controller family (drives which glyph set the footer draws) ──────────────
export type ControllerFamily = "xbox" | "ps" | "switch" | "neutral";
let _family: ControllerFamily = "neutral";
const familySubs = new Set<() => void>();
export function onControllerFamilyChange(cb: () => void) {
  familySubs.add(cb);
  return () => familySubs.delete(cb);
}
export function controllerFamily(): ControllerFamily { return _family; }

// Whether ANY pad is currently connected, tracked separately from the family
// because an unrecognised pad is still a pad: it reports family "neutral", which
// is indistinguishable from "no pad at all" if you only look at the family.
let _padConnected = false;
export function padConnected(): boolean { return _padConnected; }

// ── Remembered pad (first-frame glyphs) ──────────────────────────────────────
//
// Chromium refuses to reveal a gamepad until the user presses something on it —
// an anti-fingerprinting rule, so getGamepads() returns nothing at load even
// with a pad plugged in and powered on. That means padConnected() is false for
// the whole first interaction and the legend opens on keyboard glyphs, which is
// wrong for anyone who plays on a pad.
//
// There is no way to ask the page "is a pad attached"; the only honest source is
// last session. So we persist the family and use it as the OPENING GUESS, then
// let reality overrule it the moment any real input arrives. A guess that's
// occasionally stale for one keystroke beats being wrong every single launch.
const PAD_MEMORY_KEY = "romm.lastPadFamily";

function rememberPad(fam: ControllerFamily) {
  try { localStorage.setItem(PAD_MEMORY_KEY, fam); } catch { /* private mode */ }
}

export function rememberedPadFamily(): ControllerFamily | null {
  try {
    const v = localStorage.getItem(PAD_MEMORY_KEY);
    return v === "xbox" || v === "ps" || v === "switch" || v === "neutral"
      ? v
      : null;
  } catch { return null; }
}

// Which kind of device the user last actually touched — the legend follows this,
// so picking up the pad or reaching for the keyboard swaps the glyphs either way.
//
// null means "nothing touched yet", which is NOT the same as "keyboard": at
// launch we want pad glyphs already showing if a pad is attached (that's the
// whole point of the sysfs scan), so null is treated as pad-leaning by pickSet.
export type InputKind = "kbm" | "gamepad";
let _lastInput: InputKind | null = null;
export function lastInputKind(): InputKind | null { return _lastInput; }
function noteInput(kind: InputKind) {
  if (_lastInput === kind) return;
  _lastInput = kind;
  familySubs.forEach((f) => f());
}
function noteKbmInput() { noteInput("kbm"); }

function detectFamily(id: string): ControllerFamily {
  const s = id.toLowerCase();
  // Vendor IDs are the most reliable signal; fall back to product-name keywords.
  if (/vendor:\s*054c|sony|dualshock|dualsense|playstation|\bps[345]\b/.test(s)) return "ps";
  // 28de is Valve: a Steam Deck's built-in pad, or any pad remapped through Steam
  // Input, which presents an Xbox-layout virtual controller. Either way ABXY sit
  // where the Xbox glyphs say they do.
  if (/vendor:\s*28de|valve|steam ?deck|steam controller/.test(s)) return "xbox";
  // "X-Box" and "X Box" are how a lot of third-party pads name themselves on
  // Linux (the ubiquitous 0079 "Generic X-Box pad", 360 clones), so match the
  // hyphenated spellings too or they fall through to the neutral set.
  if (/vendor:\s*045e|x[- ]?box|microsoft|xinput/.test(s)) return "xbox";
  if (/vendor:\s*057e|nintendo|switch|joy-con|joycon|pro controller/.test(s)) return "switch";
  return "neutral";
}

/** The controller to draw, for the one in use or else the last one seen. */
export function padToDraw(): HostPad | undefined {
  let id = "";
  try { for (const p of navigator.getGamepads?.() ?? []) if (p?.connected) { id = p.id || ""; break; } } catch { /* no gamepad API */ }
  id ||= (window as any).__rommNativePads?.()?.[0] ?? "";
  return drawingOf(id, id ? detectFamily(id) : rememberedPadFamily());
}

/** The menu listens for key codes, and only an Xbox pad's X and Y are on the
 *  sides those codes are named after: Linux has X at the top for the others. */
export function drawingOf(id: string, family: ControllerFamily | null): HostPad | undefined {
  const s = id.toLowerCase();
  if (/vendor:\s*28de product:\s*1205|steam ?deck/.test(s)) return { kind: "deck", faces: "sewn" };
  if (family === "switch") return { kind: "switch", faces: "senw" };
  if (family === "ps") {
    const older = s && !/dualsense|ps5|product:\s*(0ce6|0df2)/.test(s);
    return { kind: older ? "ps4" : "ps5", faces: "senw" };
  }
  return family ? { kind: "xbox", faces: "sewn" } : undefined;
}

function refreshFamily() {
  let fam: ControllerFamily = "neutral";
  let connected = false;
  try {
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    for (const p of pads) {
      if (p && p.connected) { fam = detectFamily(p.id || ""); connected = true; break; }
    }
  } catch { /* no gamepad API */ }
  // Chromium reports nothing until a pad is pressed, so before that fall back to
  // the shell's sysfs scan (preload.cjs → electron/native-pads.cjs), which sees
  // pads that are merely plugged in. Only a fallback: once the Gamepad API does
  // report, it wins, because it reflects the pad actually delivering input.
  if (!connected) {
    const native = (window as any).__rommNativePads?.();
    // null means "this platform can't tell" — distinct from an empty list, which
    // is a real "nothing attached". Only a non-empty list is evidence.
    if (native && native.length) {
      fam = detectFamily(native[0] || "");
      connected = true;
    }
  }
  if (fam !== _family || connected !== _padConnected) {
    _family = fam;
    _padConnected = connected;
    // Only remember a pad we actually saw — a disconnect must not erase which
    // pad this user plays with, or the next launch is back to keyboard glyphs.
    if (connected) rememberPad(fam);
    familySubs.forEach((f) => f());
  }
}

function synthEvent(button: number, isRepeat: boolean) {
  let stopped = false;
  return {
    detail: { button, is_repeat: isRepeat },
    stopPropagation() { stopped = true; },
    preventDefault() {},
    get _stopped() { return stopped; },
  };
}

// Walk from the focused element up the DOM, invoking each registered ancestor's
// onButtonDown (Steam lets a parent Focusable observe every press in its tree).
// The dedicated callback (onCancelButton/…) fires on the nearest ancestor that
// defines it. Stops if a handler calls stopPropagation().
// Returns whether anything claimed the press (a dedicated callback ran, or a
// handler stopped propagation) — the back sound depends on it.
function routeButton(
  kind: "down" | "up",
  button: number,
  isRepeat: boolean,
  dedicated?: keyof FocusHandlers,
  from?: HTMLElement | null,
) {
  const start = from ?? (document.activeElement as HTMLElement) ?? document.body;
  const e = synthEvent(button, isRepeat);
  let dedicatedFired = false;
  let node: HTMLElement | null = start;
  while (node) {
    const h = registry.get(node);
    if (h) {
      if (kind === "down") h.onButtonDown?.(e);
      else h.onButtonUp?.(e);
      if (dedicated && !dedicatedFired && h[dedicated]) {
        (h[dedicated] as (e: any) => void)(e);
        dedicatedFired = true;
      }
      if ((e as any)._stopped) return true;
    }
    node = node.parentElement;
  }
  return dedicatedFired;
}

// ── Focus targets (spatial navigation) ──────────────────────────────────────

const FOCUS_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");

function isVisible(el: HTMLElement) {
  // "Rendered", not "on-screen". offsetParent===null catches display:none (so
  // the inactive, still-mounted home/platforms/collections panels are excluded),
  // and width/height>0 catches collapsed nodes. We deliberately do NOT require
  // the element to intersect the viewport: gamepad nav has no free-scroll wheel,
  // so a target still below the fold (a lower Home section) or off to the side
  // in a long horizontal row must stay reachable — move() navigates to it by
  // geometry and focusAndReveal() scrolls it into view. Gating on viewport
  // intersection is what dead-ended a Down move at the last on-screen row.
  if (el.offsetParent === null && getComputedStyle(el).position !== "fixed") {
    return false;
  }
  // Inside an inert subtree the browser refuses focus(), so a move that picked
  // it went nowhere: the account menu's faded panel, kept mounted under the
  // profile picker, dead-ended Left/Right between the profile cards.
  if (el.closest("[inert]")) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

// When a modal/context menu is open, trap focus inside the topmost one.
function focusRoot(): ParentNode {
  const overlays = document.querySelectorAll(".desk-modal, .desk-context-menu");
  return overlays.length ? overlays[overlays.length - 1] : document;
}

// Seed controller focus into an overlay's first target. On the Deck, ModalRoot
// hands gamepad focus to the modal it opens; this shell has no Steam nav
// controller, so without this the pad's origin (document.activeElement) stays on
// the background control that opened the overlay — directional moves then compute
// from OUTSIDE the overlay and A-button routing walks the wrong subtree, leaving
// settings menus and start modals uncontrollable. Exported so ModalRoot/
// showContextMenu can seed on mount for an immediate highlight; move()/button()
// call the guard below as a net in case focus later escapes the overlay.
export function focusFirstIn(root: ParentNode): boolean {
  // Never in mouse mode: a pointer user has no focus highlight to keep alive, so
  // seeding one just makes a control light up (and the view scroll to it) on its
  // own, as if a controller were driving. Reported as elements focusing
  // themselves when only the mouse is in use. The pad/keyboard flips out of mouse
  // mode before it needs a target, and move()/button() re-seed then.
  if (mouseMode) return false;
  const all = (Array.from(root.querySelectorAll(FOCUS_SELECTOR)) as HTMLElement[])
    .filter(isVisible)
    // Don't land on the modal's ✕ close button — start on real content.
    .filter((el) => !el.classList.contains("desk-modal-close"));
  const inner = innermost(all);
  const targets = dedupe(inner.map(fieldFootprint));
  const first = targets[0];
  if (!first) return false;
  // Leave focus alone if it's already on a real leaf target inside `root` — the
  // caller (a page/modal with its own autoFocus, or a re-assert tick) shouldn't
  // yank focus off a control the user is already on. Only act when focus sits on
  // nothing, the body, or a WRAPPER that merely encloses the targets (e.g. a
  // modal panel that grabbed autoFocus), which is the state that needs seeding.
  const active = document.activeElement as HTMLElement | null;
  if (active && active !== document.body && targets.includes(fieldFootprint(active))) {
    return true;
  }
  focusAndReveal(first, false, false);
  return true;
}

// Seed controller focus onto the current page/overlay's first target — used
// after a navigation so a gamepad user lands on a control by default. On the
// Deck, Steam's useAutoFocus does this; this shell honours useAutoFocus too, but
// pages without it (e.g. Settings) would otherwise come up with nothing
// selected. No-op in mouse mode (a mouse user needs no forced highlight), and
// focusFirstIn() leaves an already-focused control alone, so pages that DO
// self-focus (the library grid) are untouched.
export function seedFocus(): void {
  if (mouseMode) return;
  // If focus grabbed a WRAPPER that encloses targets (a page/panel with
  // autoFocus, e.g. SettingsPage's outer Focusable), seed within it so we land
  // on its first control rather than the global top nav that sits above it.
  const a = document.activeElement as HTMLElement | null;
  const root =
    a && a !== document.body && document.contains(a) && a.querySelector(FOCUS_SELECTOR)
      ? a
      : focusRoot();
  focusFirstIn(root);
}

// ── Focus restore after a transient blur ────────────────────────────────────
//
// A control that dims while it's working (opacity < 1 is this shell's "disabled"
// convention — see Focusable in ui.tsx) loses its tabindex for the duration, and
// the browser blurs it to <body>. Without this, the reseed below treated that as
// a page swap and seeded the page's FIRST target — so pressing "Check for
// Updates" in Settings threw the highlight up to the Back button in the header,
// and the same went for any button that goes busy (wizard Finish, Log out…).
//
// Instead: remember the element focus fell off, and for a short grace period
// prefer restoring focus to it once it's tabbable again over seeding somewhere
// new. If it never comes back (really removed, or still disabled when the grace
// runs out), we fall through to the normal reseed.
const STRAND_GRACE_MS = 5000;
let strandedFrom: HTMLElement | null = null;
let strandedUntil = 0;

// True if focus was restored to the stranded element (or it's still worth
// waiting for it, in which case focus is deliberately left alone for now).
function restoreFocus(): "restored" | "waiting" | "gone" {
  const el = strandedFrom;
  if (!el || !document.contains(el) || Date.now() > strandedUntil) {
    strandedFrom = null;
    return "gone";
  }
  if (isVisible(el) && el.matches(FOCUS_SELECTOR)) {
    strandedFrom = null;
    focusAndReveal(el, false, false);
    return "restored";
  }
  // Still mounted but not focusable yet — the busy control hasn't re-enabled.
  return "waiting";
}

// Whether focus currently sits on a real, visible, tabbable control (as opposed
// to <body>, a detached node, or a non-tabbable wrapper). Used to decide when a
// page/view swap has stranded the controller and needs a re-seed.
function focusIsUseful(): boolean {
  const a = document.activeElement as HTMLElement | null;
  if (!a || a === document.body || !document.contains(a)) return false;
  // A deliberate holding spot (data-focus-hold): the app parked focus there
  // while the content it's waiting for mounts, and will move it on itself.
  // Not a nav target, but not stranded either — reseeding would yank focus
  // somewhere else just before the app places it.
  if (a.hasAttribute("data-focus-hold")) return isVisible(a);
  return a.matches(FOCUS_SELECTOR) && isVisible(a);
}

// If an overlay is open but focus escaped it, pull focus to the overlay's first
// target so both directional nav and button routing operate inside the overlay.
function ensureFocusInOverlay(): boolean {
  const root = focusRoot();
  if (root === document) return false;
  const active = document.activeElement as HTMLElement | null;
  if (active && (root as HTMLElement).contains(active)) return false;
  return focusFirstIn(root);
}

function focusTargets(): HTMLElement[] {
  const root = focusRoot();
  const all = (Array.from(root.querySelectorAll(FOCUS_SELECTOR)) as HTMLElement[])
    .filter(isVisible);
  // Collapse nested focusables to a single stop. The plugin wraps controls in a
  // Focusable (which this shell makes tabbable), so a text field is BOTH the
  // wrapper div and the inner <input> — two landing spots for one field, which
  // is what made a field take two presses (and drop into edit mode on the
  // second). Keep only the innermost interactive element: if a candidate
  // contains another candidate, drop the outer one. Button routing still works
  // because routeButton() walks DOM ancestors from the focused element up.
  const inner = innermost(all);
  // Represent a wizard field by its full-width `.wiz-field` wrapper rather than
  // the inner <input>: the pair-code input is deliberately narrow-and-centered
  // (so its caret lands on the slots), which would otherwise give spatial nav a
  // tiny footprint that fails to line up with the off-centre footer buttons.
  // Using the wrapper's row-wide box makes vertical moves between fields and the
  // footer behave. Activation still works — OK clicks the wrapper Focusable,
  // whose onActivate focuses the inner input for typing.
  return dedupe(inner.map(fieldFootprint));
}

// The element spatial-nav should treat as `el`'s footprint: its enclosing
// wizard field wrapper if it sits in one, else the element itself.
function fieldFootprint(el: HTMLElement): HTMLElement {
  return (el.closest(".wiz-field") as HTMLElement | null) ?? el;
}

// Drop every candidate that encloses another candidate. Walks each element's
// ancestors once (O(n·depth)) — the pairwise el.contains(o) check this replaces
// was O(n²) and cost ~200k contains() calls per D-pad press on a full library.
function innermost(all: HTMLElement[]): HTMLElement[] {
  const set = new Set(all);
  const outer = new Set<HTMLElement>();
  for (const el of all) {
    for (let p = el.parentElement; p; p = p.parentElement) {
      if (set.has(p)) {
        if (outer.has(p)) break; // its ancestors are already marked
        outer.add(p);
      }
    }
  }
  return all.filter((el) => !outer.has(el));
}

function dedupe(els: HTMLElement[]): HTMLElement[] {
  const seen = new Set<HTMLElement>();
  const out: HTMLElement[] = [];
  for (const el of els) if (!seen.has(el)) { seen.add(el); out.push(el); }
  return out;
}

// Focus a target AND scroll it into view. On the Deck, Steam's nav controller
// scrolls the focused element into the viewport; a raw .focus() here only nudges
// the single nearest scrollable ancestor (and not at all for off-screen tiles in
// some WebKit cases), so gamepad moves would light up an element that stays
// clipped — no vertical scroll down a long grid, no horizontal scroll along a
// card row. scrollIntoView with block/inline 'nearest' walks EVERY scrollable
// ancestor, so both axes track the focus; it honours the page's
// scroll-padding-top (120px) so the item never hides under the sticky top bar.
// preventScroll on focus() stops the browser's own jump from fighting our scroll.
//
// `horizontal` (a Left/Right move) uses inline:'center' so the focused cover —
// scaled up with a glow that overflows its box — stays fully visible with room at
// a card row's far ends (inline:'nearest' would scroll it flush to the edge and
// clip the glow), giving the row a console-style "cursor centred, row slides under
// it" feel. A vertical move keeps inline:'nearest' instead: centring on Up/Down
// would also re-centre the LANDED row horizontally, so rows visibly slid sideways
// every time you moved between them — read as flicker/jitter. block:'nearest'
// keeps page scroll minimal and honours the 120px scroll-padding-top so nothing
// hides under the sticky top bar.
function focusAndReveal(el: HTMLElement, horizontal = false, smooth = true) {
  try { el.focus({ preventScroll: true } as any); }
  catch { el.focus(); }
  // A Left/Right inside a card row centres the tile with our own animator, not
  // scrollIntoView's smooth scroll: a fresh press mid-animation restarted the
  // native scroll from wherever it had got to, with a new ease-in, so tapping
  // Right quickly made the row stutter back and forth under the cursor.
  const row = horizontal ? rowScroller(el) : null;
  if (row) { revealInRow(row, el, smooth); return; }
  // Up/Down gets the same treatment, for the same reason: fast taps restarted
  // the native smooth scroll mid-flight, and block:'nearest' was judged against
  // the half-scrolled position, so the page bounced up and down under the
  // cursor. Our animator decides "nearest" against where the scroll is HEADED.
  if (!horizontal) {
    const sc = scrollParentOf(el) ?? (document.scrollingElement as HTMLElement | null);
    if (sc) {
      revealVertical(sc, el, smooth);
      // Keep a card row's horizontal 'nearest' behaviour on vertical moves.
      const r = rowScroller(el);
      if (r) revealInRowNearest(r, el);
      return;
    }
  }
  try {
    el.scrollIntoView({
      block: "nearest",
      inline: horizontal ? "center" : "nearest",
      behavior: smooth ? "smooth" : "auto",
    });
  } catch {
    try { el.scrollIntoView(); } catch { /* ignore */ }
  }
}

// The nearest ancestor that actually scrolls horizontally (a Home card row).
function rowScroller(el: HTMLElement): HTMLElement | null {
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    const ox = getComputedStyle(p).overflowX;
    if ((ox === "auto" || ox === "scroll") && p.scrollWidth > p.clientWidth + 1) return p;
  }
  return null;
}

// Per-row animation state: where the row is heading and the frame driving it.
// Retargeting mid-flight only moves `target`; the running frame keeps easing
// from the row's current position, so rapid presses glide instead of
// restarting.
const _rowAnims = new WeakMap<HTMLElement, SpringAnim>();

function revealInRow(row: HTMLElement, el: HTMLElement, smooth: boolean) {
  const rr = row.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  // Tile position in the row's content — independent of any in-flight scroll.
  const left = r.left - rr.left + row.scrollLeft;
  const max = row.scrollWidth - row.clientWidth;
  const target = Math.max(0, Math.min(max, left + r.width / 2 - row.clientWidth / 2));
  const cur = _rowAnims.get(row);
  if (!smooth) {
    if (cur) { cancelAnimationFrame(cur.raf); cur.end(); }
    _rowAnims.delete(row);
    row.scrollLeft = target;
    return;
  }
  if (cur) { cur.target = target; return; }
  springScroll(_rowAnims, row, "scrollLeft", target);
}

// A critically-damped spring driving one scroll axis. Unlike an exponential
// ease, retargeting mid-flight keeps the current VELOCITY, so a new press
// carries the motion on smoothly instead of kicking it (felt as a stutter on
// every press). Position is tracked as a float: scrollTop/Left round to device
// pixels at the 1.8x zoom, and reading them back each frame lost sub-pixel
// progress and made the glide judder.
type SpringAnim = { target: number; raf: number; last: number; pos: number; vel: number; end: () => void };
const SPRING_OMEGA = 22; // rad/s — settles in ~250ms

function springScroll(map: WeakMap<HTMLElement, SpringAnim>, el: HTMLElement,
                      prop: "scrollTop" | "scrollLeft", target: number) {
  const anim: SpringAnim = { target, raf: 0, last: performance.now(), pos: el[prop], vel: 0,
    end: profileSpan(prop === "scrollTop" ? "scroll-v" : "scroll-row") };
  map.set(el, anim);
  const end = anim.end;
  const frame = (now: number) => {
    if (map.get(el) !== anim) { end(); return; }
    // Someone else (wheel, touch) moved it: hand control back.
    if (Math.abs(el[prop] - anim.pos) > 2) { map.delete(el); end(); return; }
    const dt = Math.min(0.064, (now - anim.last) / 1000);
    anim.last = now;
    const x = anim.pos - anim.target;
    const k = SPRING_OMEGA, e = Math.exp(-k * dt);
    // Exact critically-damped step: frame-rate independent.
    const c = anim.vel + k * x;
    anim.pos = anim.target + (x + c * dt) * e;
    anim.vel = (c - k * (x + c * dt)) * e;
    if (Math.abs(anim.pos - anim.target) < 0.5 && Math.abs(anim.vel) < 5) {
      el[prop] = anim.target;
      map.delete(el);
      end();
      return;
    }
    el[prop] = anim.pos;
    anim.raf = requestAnimationFrame(frame);
  };
  anim.raf = requestAnimationFrame(frame);
}

// Vertical counterpart of revealInRow with block:'nearest' semantics and the
// container's scroll-padding honoured (120px top for the sticky bar). The
// visibility test runs against the in-flight TARGET, not the current position,
// so a burst of presses accumulates into one glide instead of oscillating.
const _vAnims = new WeakMap<HTMLElement, SpringAnim>();

// Nothing focusable sits above `el` in its scroller.
function isTopmost(sc: HTMLElement, el: HTMLElement, r: DOMRect): boolean {
  for (const o of sc.querySelectorAll<HTMLElement>(FOCUS_SELECTOR)) {
    if (o === el || el.contains(o) || o.contains(el) || !isVisible(o)) continue;
    if (o.getBoundingClientRect().bottom <= r.top + 1) return false;
  }
  return true;
}

function revealVertical(sc: HTMLElement, el: HTMLElement, smooth: boolean) {
  const isPage = sc === document.scrollingElement;
  const cs = getComputedStyle(sc);
  const padTop = parseFloat(cs.scrollPaddingTop) || 0;
  const padBot = parseFloat(cs.scrollPaddingBottom) || 0;
  const viewTop = isPage ? 0 : sc.getBoundingClientRect().top;
  const viewH = isPage ? window.innerHeight : sc.clientHeight;
  const r = el.getBoundingClientRect();
  // Element position in the scroller's content — independent of in-flight scroll.
  const top = r.top - viewTop + sc.scrollTop;
  const bottom = top + r.height;
  const max = sc.scrollHeight - sc.clientHeight;
  const cur = _vAnims.get(sc);
  const base = cur ? cur.target : sc.scrollTop;
  let target = base;
  if (top - padTop < base) target = top - padTop;
  else if (bottom + padBot > base + viewH) {
    // Taller than the view: align its top rather than its bottom.
    target = Math.min(top - padTop, bottom + padBot - viewH);
  }
  // Back on the topmost control: show the page as it opened, from the very
  // top, rather than stopping as soon as the control is in view.
  if (target < base && isTopmost(sc, el, r)) target = 0;
  target = Math.max(0, Math.min(max, target));
  if (!smooth) {
    if (cur) { cancelAnimationFrame(cur.raf); cur.end(); }
    _vAnims.delete(sc);
    sc.scrollTop = target;
    return;
  }
  if (cur) { cur.target = target; return; }
  if (Math.abs(target - sc.scrollTop) < 0.5) return;
  springScroll(_vAnims, sc, "scrollTop", target);
}

// inline:'nearest' inside a card row, instant (a vertical move must not slide
// the landed row sideways more than needed — see focusAndReveal).
function revealInRowNearest(row: HTMLElement, el: HTMLElement) {
  const rr = row.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  if (r.left < rr.left) row.scrollLeft += r.left - rr.left;
  else if (r.right > rr.right) row.scrollLeft += r.right - rr.right;
}

// focusAndReveal with the Deck's navigation tick. Used by move()'s landing
// paths only — seeding and focus restoration go through focusAndReveal
// directly, because neither is a move the user made and Steam is silent for
// both. No-ops when the element is already focused, so a dead-end press (a move
// that lands back on itself) doesn't click.
function moveFocus(el: HTMLElement, horizontal = false, smooth = true) {
  if (el !== document.activeElement) playSound("navigate");
  focusAndReveal(el, horizontal, smooth);
}

// Where to enter a container: the target closest to the middle of the screen.
//
// Not the first in DOM order — that is the top nav, so entering a scrolled grid
// threw the highlight out of the content entirely. Not the first ON screen
// either, for the same reason. The user is looking at the middle of the
// viewport, so the least surprising place to appear is the nearest target to it.
function preferOnScreen(els: HTMLElement[]): HTMLElement {
  const h = window.innerHeight || 0;
  const w = window.innerWidth || 0;
  const cx = w / 2, cy = h / 2;
  let best = els[0];
  let bestD = Infinity;
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.bottom <= 0 || r.top >= h || r.right <= 0 || r.left >= w) continue;
    const dx = r.left + r.width / 2 - cx;
    const dy = r.top + r.height / 2 - cy;
    const d = dx * dx + dy * dy;
    if (d < bestD) { bestD = d; best = el; }
  }
  return best;
}

function center(el: HTMLElement) {
  const r = el.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

// Pick the nearest focus target in `dir` from the currently focused element.
// Score favours alignment on the travel axis (cross-axis offset weighted
// heavier than same-axis distance), the usual spatial-nav heuristic.
// The content element focus left when an Up entered the top bar — restored when
// Down comes back out, so you return to the same cover.
let _preNavFocus: HTMLElement | null = null;
// Same idea for a content element that an Up landed on (the library-changed
// banner above the first row): Down returns to the element Up came from, not
// whichever target the geometry scores best from the banner's wide box.
let _upReturn: { at: HTMLElement; from: HTMLElement } | null = null;

function move(dir: "up" | "down" | "left" | "right", smooth = true) {
  // Publish the travel axis so the plugin's letter-glimpse (index.tsx's
  // _tileFocusScrub, fired from the resulting onFocus) can tell a vertical grid
  // fly-through from ordinary horizontal row browsing — only the former should
  // raise the Big-Picture letter overlay.
  (window as any).__rommNavH = dir === "left" || dir === "right";

  const targets = focusTargets();
  if (!targets.length) return;

  // An overlay is open but focus never entered it (nothing seeded it, or focus
  // drifted back out): land on its first target rather than navigating from a
  // background control outside the overlay. The press that enters the overlay
  // just seeds the highlight, matching move()'s no-origin behaviour below.
  if (ensureFocusInOverlay()) return;

  // Seed at the first target only when there's no usable origin at all. An
  // element can be focused yet absent from `targets`: focusTargets() collapses
  // nested focusables to the innermost, but the plugin's fields auto-focus the
  // OUTER wrapper (e.g. useAutoFocus on a Focusable). Teleporting to targets[0]
  // in that case sent the first D-pad press to the top of the step instead of
  // the neighbour below. Navigate from the focused element's own geometry
  // instead — its rect is the field's rect, so directional nav is correct.
  // Use the field footprint as the origin too, so a move that starts from a
  // narrow inner input (e.g. mid-typing in the pair-code field) still navigates
  // by the field's full row box.
  const rawActive = document.activeElement as HTMLElement | null;
  const active = rawActive ? fieldFootprint(rawActive) : null;
  if (!active || active === document.body) {
    moveFocus(targets[0], false, smooth);
    return;
  }
  // Focus sits on a WRAPPER that encloses targets rather than on a target itself
  // — e.g. a modal panel with autoFocus (index.tsx focuses the inner Focusable,
  // not a leaf row), or a page root that useAutoFocus aimed at. Those candidates
  // are skipped by the descendant guard in the scan below, and the wrapper's own
  // rect is meaningless as an origin: a page-root wrapper spans the WHOLE
  // scrollable document, so its centre sits far below the viewport and an Up
  // move scored from it lands on the bottom-most tile on the page. That is the
  // "up jumps to the last cover" bug, and the reason the other directions felt
  // dead: every press was being scored from the same phantom centre.
  //
  // This used to require EVERY target to be inside the wrapper, which the page
  // root fails — the sticky top bar sits outside it — so the common case fell
  // through to the geometric scan. Any contained target is enough to prove this
  // is a container rather than a leaf.
  const inside = targets.filter((t) => t !== active && active.contains(t));
  if (inside.length) {
    // Enter at the first contained target the user can actually see, not the
    // first in the document: seeding at targets[0] on a scrolled grid threw the
    // highlight back to the top of the page.
    moveFocus(preferOnScreen(inside), false, smooth);
    return;
  }

  // Coming back DOWN out of the top bar returns to the cover you came UP from —
  // Steam remembers the bar's "preferred child" (the origin), and we mirror it so
  // Down doesn't dump you on the grid's first tile. Only when that cover is still
  // in the DOM and visible (same page); otherwise fall through to normal nav
  // (e.g. you switched tabs, so the old cover is gone/hidden).
  if (dir === "down" && inStickyTopBar(active) && _preNavFocus &&
      document.contains(_preNavFocus) && isVisible(_preNavFocus)) {
    moveFocus(_preNavFocus, false, smooth);
    return;
  }

  if (dir === "down" && _upReturn && _upReturn.at === active &&
      document.contains(_upReturn.from) && isVisible(_upReturn.from)) {
    const back = _upReturn.from;
    _upReturn = null;
    moveFocus(back, false, smooth);
    return;
  }

  const from = center(active);
  const ar = active.getBoundingClientRect();
  const horizontal = dir === "left" || dir === "right";
  const sign = dir === "down" || dir === "right" ? 1 : -1;

  let best: HTMLElement | null = null;
  let bestScore = Infinity;
  for (const t of targets) {
    // Skip the origin and any target sharing its subtree (the field's own inner
    // input sits at the same spot — don't let it swallow the move).
    if (t === active || t.contains(active) || active.contains(t)) continue;
    const r = t.getBoundingClientRect();
    const c = center(t);
    const along = horizontal ? c.x - from.x : c.y - from.y;
    const cross = horizontal ? c.y - from.y : c.x - from.x;
    if (Math.sign(along) !== sign || along === 0) continue; // wrong direction
    // Strongly prefer targets whose cross-axis extent overlaps the active
    // element's: a Left/Right move should land on something in the same row,
    // not a control that's merely nearer diagonally (e.g. from the footer's
    // Next, Left must reach Back — not jump up to the centered field above it).
    // Misaligned targets are still eligible as a fallback (large penalty) so
    // navigation never dead-ends.
    const overlap = horizontal
      ? Math.min(ar.bottom, r.bottom) - Math.max(ar.top, r.top)
      : Math.min(ar.right, r.right) - Math.max(ar.left, r.left);
    const penalty = overlap > 0 ? 0 : 1e6;
    // A horizontal move must stay within the focused element's row. Card rows
    // (Home) let you scroll off-screen tiles into view, so Left/Right needs to
    // reach same-row tiles that are currently clipped — but it must NEVER fall
    // back to a vertically-offset control in another row. Allowing that (the
    // penalty fallback) made a Left/Right at a row's edge jump to a neighbouring
    // row, which both swapped rows unpredictably and stranded you so the row
    // could never scroll back to its start. Requiring cross-overlap here keeps
    // off-screen same-row tiles eligible (they share the row's vertical extent)
    // while excluding other rows entirely. Vertical moves keep the fallback so
    // differently-x-aligned sections below the fold stay reachable.
    if (horizontal && penalty) continue;
    // Reject targets that are more to the SIDE than in the travel direction and
    // don't overlap the cross-axis: they're beside the origin, not ahead of it.
    // Without this, Up from the top ROM-directory field jumped to that row's
    // Browse button — rendered a few px higher (align-items:flex-end) with
    // nothing genuinely above — instead of doing nothing. Right still reaches
    // Browse (it cross-overlaps the field's row, so penalty is 0).
    // A target wholly above/below is genuinely ahead however far to the side:
    // Up from Play time's calendar arrow has to reach the header's Back, off to
    // the left, as Up from Settings' first row does. It still scores last.
    const wholly = dir === "up" ? r.bottom <= ar.top + 1 : dir === "down" ? r.top >= ar.bottom - 1 : false;
    if (penalty && Math.abs(along) < Math.abs(cross) && !wholly) continue;
    // Weight the travel axis above the cross axis so the NEAREST row/column
    // wins among aligned candidates — not a control that's further along but
    // better column-aligned. On the Folders step the footer's Next sits in the
    // same column as the Browse buttons, so an Up from Next must reach the
    // Device-name field just above it, not leapfrog up the Browse column.
    // Deprioritize the sticky top bar on an Up move so ANY real content row
    // above wins first — an Up must never leapfrog intervening rows straight
    // into the bar just because a tab is better column-aligned. Larger than the
    // misalignment penalty (1e6) so even an off-column row still beats the bar;
    // the bar is chosen only when nothing else sits above.
    const barPenalty = dir === "up" && inStickyTopBar(t) ? 1e9 : 0;
    const score = Math.abs(along) * 3 + Math.abs(cross) + penalty + barPenalty;
    if (score < bestScore) { bestScore = score; best = t; }
  }
  // Never LEAPFROG a row. The scoring above adds a flat 1e6 penalty to targets
  // that don't overlap the origin on the cross axis, which is right for
  // Left/Right but too blunt vertically: a narrow, differently-aligned control
  // directly above (Settings ▸ Notifications' left-aligned "Overlay position"
  // segment) loses to any full-width row further up (▸ Steam's "Add to Steam
  // library"), because only the full-width row overlaps the origin's x. Moving
  // Up off the right-aligned Stable/Beta pill therefore skipped a whole section.
  //
  // So: after scoring, if any eligible target lies entirely BETWEEN the origin
  // and the winner, the move overshot — land on the nearest such row instead
  // (closest column within it). Vertical only; horizontal moves already require
  // cross-overlap and can't overshoot this way.
  if (best && !horizontal) {
    const br = best.getBoundingClientRect();
    let bridge: HTMLElement | null = null;
    let bridgeScore = Infinity;
    for (const t of targets) {
      if (t === best || t === active || t.contains(active) || active.contains(t)) continue;
      const r = t.getBoundingClientRect();
      // Strictly between the origin's leading edge and the winner's box.
      const between = dir === "up"
        ? r.bottom <= ar.top + 1 && r.top >= br.bottom - 1
        : r.top >= ar.bottom - 1 && r.bottom <= br.top + 1;
      if (!between) continue;
      const c = center(t);
      // Nearest row first, then nearest column within it — same shape as the
      // main score, minus the alignment penalty that caused the overshoot.
      const s = Math.abs(c.y - from.y) * 3 + Math.abs(c.x - from.x);
      if (s < bridgeScore) { bridgeScore = s; bridge = t; }
    }
    if (bridge) best = bridge;
  }

  // Entering a container that asks for its FIRST child (Steam's
  // navEntryPreferPosition = NavEntryPositionPreferences.FIRST, carried as
  // data-nav-entry="0") lands there, whichever child is geometrically nearest:
  // the game page's action row always takes focus on Play, not on Delete just
  // because the tab item you came from sat under it.
  // Nothing ahead by geometry (an item far right of the action row, which sits
  // over on the left): a container that declared an entry point in that
  // direction is still a destination — the nearest one wins.
  if (!best && !horizontal) {
    let near = Infinity;
    document.querySelectorAll<HTMLElement>('[data-nav-entry="0"]').forEach((box) => {
      if (box.contains(active) || !isVisible(box)) return;
      const r = box.getBoundingClientRect();
      const gap = dir === "up" ? ar.top - r.bottom : r.top - ar.bottom;
      const first = targets.find((t) => box.contains(t));
      if (gap >= -1 && gap < near && first) { near = gap; best = first; }
    });
  }
  if (best) {
    const box = best.closest('[data-nav-entry="0"]');
    if (box && !box.contains(active)) {
      const first = targets.find((t) => box.contains(t));
      if (first) best = first;
    }
  }

  // Entering a segmented control (Stable/Beta, the notification-corner picker)
  // from above or below lands on its CURRENT value, not on whichever pill is
  // nearest in column — the control represents one setting, so Left/Right should
  // adjust from where it actually sits. Vertical only, and skipped when the move
  // starts inside the same control (walking along it is untouched).
  if (best && !horizontal) {
    const opt = best.querySelector("[data-seg-opt]");
    const group = opt ? best.parentElement : null;
    if (group && !group.contains(active)) {
      const on = group.querySelector("[data-seg-on]");
      const target = on?.closest<HTMLElement>(".desk-focusable");
      if (target && targets.includes(target)) best = target;
    }
  }

  // Entering the wizard footer from above: land on the primary button directly
  // rather than on Back. index.tsx's footer auto-advances focus from Back to the
  // primary (a Deck focus-repair path), which on desktop shows as a Back→Next
  // flicker. Jump straight to the primary so there's no flash. Scoped to Down
  // (you only ever enter a footer by moving down onto it) and to a footer-shaped
  // container (a horizontal, space-between Focusable), so the top nav bar and
  // in-footer left/right moves are untouched.
  if (best && dir === "down") {
    const primary = footerPrimary(best, active);
    if (primary) best = primary;
  }

  // Entering the sticky top bar on an Up move, matched to the Deck in two steps.
  // First "reachable only at scroll top": the bar is pinned above the first
  // content row, so an Up from that row would reach it "before" the page has
  // scrolled up to show its top — so an Up that would enter the bar first scrolls
  // the page fully to the top; only once already there does a further Up hand
  // focus to the bar. Then, when focus does enter the bar, ALWAYS land inside the
  // nav tabs pill (the column-nearest tab) rather than the side clusters
  // (RetroDECK button / user pill) — on the Deck an Up into the nav always lands
  // on a nav tab. Skipped when the origin is itself in the bar (Left/Right along
  // the bar is untouched).
  // The trigger is: an Up move with no real content row above (best is null, or
  // spatial nav could only reach the bar). Note `best` can be null even from the
  // very first cover — the centered tabs sit up-and-to-the-side, so the
  // side-target guard rejects them; handling the null case is what makes Up from
  // the first cover work. When there IS a content row above, best is that row and
  // this is skipped (normal nav). Skipped too when the origin is already in the
  // bar (Left/Right along the bar is untouched).
  if (dir === "up" && !inStickyTopBar(active) && (!best || inStickyTopBar(best))) {
    const tab = navPillTarget(active);
    if (tab) {
      const sc = scrollParentOf(active);
      if (sc && sc.scrollTop > STICKY_TOP_EPS) {
        sc.scrollTo({ top: 0, behavior: smooth ? "smooth" : "auto" });
        return;
      }
      // Remember the cover we're leaving so a later Down returns to it.
      _preNavFocus = active;
      moveFocus(tab, false, smooth);
      return;
    }
  }

  if (best) {
    _upReturn = dir === "up" && !inStickyTopBar(best) ? { at: best, from: active } : null;
    moveFocus(best, horizontal, smooth);
  }
}

// A sticky/fixed bar counts as "pinned to the top" when its box sits within this
// many px of the viewport top (the nav bar is ~58px tall).
const STICKY_TOP_MAX = 80;
// Treat the page as at-top within this slack so a hair of residual scroll still
// lets the bar take focus on the next Up.
const STICKY_TOP_EPS = 4;
// A top BAR is short; anything taller is a full-screen fixed layer (a modal /
// menu uses position:fixed inset:0) and must NOT count as the top bar — else
// every control inside a modal reads as "in the top bar" and the Up/Down nav
// guards fire against the background.
const STICKY_BAR_MAX_H = 160;

// True when `el` sits inside a position:sticky/fixed element pinned to the TOP of
// the page — the nav bar or a page header. These render above the first content
// row, so an Up from that row would otherwise jump straight into them. Excludes
// full-screen fixed overlays (modals) via the height cap.
function inStickyTopBar(el: HTMLElement): boolean {
  for (let node: HTMLElement | null = el; node; node = node.parentElement) {
    const pos = getComputedStyle(node).position;
    if (pos !== "sticky" && pos !== "fixed") continue;
    const r = node.getBoundingClientRect();
    if (r.top <= STICKY_TOP_MAX && r.height > 0 && r.height <= STICKY_BAR_MAX_H) {
      return true;
    }
  }
  return false;
}

// The nav tabs pill lives inside the sticky top bar, marked `.desk-topnav` by
// index.tsx. Return the FIRST focusable tab in the pill — an Up into the nav
// always lands there, regardless of which tile you came up from, matching the
// Deck. null if there's no pill.
function navPillTarget(inBar: HTMLElement): HTMLElement | null {
  let bar: HTMLElement | null = inBar;
  for (; bar; bar = bar.parentElement) {
    const pos = getComputedStyle(bar).position;
    if (pos === "sticky" || pos === "fixed") break;
  }
  const pill = (bar ?? document).querySelector(".desk-topnav") as HTMLElement | null;
  if (!pill) return null;
  const tabs = (Array.from(pill.querySelectorAll(FOCUS_SELECTOR)) as HTMLElement[])
    .filter(isVisible);
  if (!tabs.length) return null;
  // Land on the first tab that ISN'T the current page's (active) tab — matching
  // the Deck (on Home, Up lands on Platforms). Fall back to the first tab.
  return tabs.find((t) => !t.classList.contains("desk-navtab-active")) ?? tabs[0];
}

// Nearest vertically-scrollable ancestor of `el`, or null (the page scroll host).
function scrollParentOf(el: HTMLElement): HTMLElement | null {
  for (let node: HTMLElement | null = el.parentElement; node; node = node.parentElement) {
    const oy = getComputedStyle(node).overflowY;
    if ((oy === "auto" || oy === "scroll") && node.scrollHeight > node.clientHeight) {
      return node;
    }
  }
  return null;
}

// If `target` sits inside a footer-like row (horizontal Focusable using
// space-between) that the origin is NOT already inside, return that footer's
// last focus target (its primary button); otherwise null.
function footerPrimary(target: HTMLElement, origin: HTMLElement): HTMLElement | null {
  for (let node = target.parentElement; node; node = node.parentElement) {
    if (!node.classList.contains("desk-focusable")) continue;
    const cs = getComputedStyle(node);
    if (cs.display !== "flex" || cs.justifyContent !== "space-between" ||
        cs.flexDirection.startsWith("column")) continue;
    if (node.contains(origin)) return null; // already inside — don't hijack
    const inside = (Array.from(node.querySelectorAll(FOCUS_SELECTOR)) as HTMLElement[])
      .filter(isVisible);
    const last = inside[inside.length - 1];
    return last && last !== target ? last : null;
  }
  return null;
}

// ── Injection API (driven by the native libmanette bridge) ───────────────────

const REPEAT_DELAY = 400;
const REPEAT_INTERVAL = 110;

type DirName = "up" | "down" | "left" | "right";

const DIR_BUTTON: Record<DirName, number> = {
  up: GamepadButtonId.DIR_UP, down: GamepadButtonId.DIR_DOWN,
  left: GamepadButtonId.DIR_LEFT, right: GamepadButtonId.DIR_RIGHT,
};

// One d-pad step (or held-repeat tick). Steam reports d-pad presses to
// onButtonDown as DIR_* buttons before it navigates, and a Focusable that
// wants the d-pad for itself — a scrolling reader — claims the press by
// stopping propagation. Mirror that, so the shared UI behaves the same in both
// shells; anything that does not claim it gets the spatial move as before.
function step(dir: DirName, smooth: boolean, isRepeat: boolean) {
  if (routeButton("down", DIR_BUTTON[dir], isRepeat)) return;
  move(dir, smooth);
}

function dedicatedFor(btn: number): keyof FocusHandlers | undefined {
  if (btn === GamepadButtonId.CANCEL) return "onCancelButton";
  if (btn === GamepadButtonId.SECONDARY) return "onSecondaryButton";
  if (btn === GamepadButtonId.OPTIONS) return "onOptionsButton";
  if (btn === GamepadButtonId.START) return "onMenuButton";
  return undefined;
}

declare global {
  interface Window {
    __rommGamepad?: {
      direction: (dir: DirName | null) => void;
      button: (id: number, pressed: boolean) => void;
      inUse: () => void;
      drawing: () => HostPad | undefined;
    };
  }
}

// Input-mode arbitration. On desktop the mouse pointer sits still over the
// window, so when the controller changes pages, elements render UNDER the
// stationary cursor and WebKit fires mouseenter — lighting up whatever the
// pointer happens to overlap (e.g. the Device-name field) with a hover
// highlight the gamepad never set and can't clear. While the controller is
// driving, disable pointer hit-testing (which suppresses hover/mouseenter but
// NOT the programmatic .focus()/.click() this layer uses) and hide the cursor;
// restore both the instant the real mouse moves.
let mouseMode = true;
// True while the pointer is the active input. Exported so the widget kit can skip
// its own focus grabs (a Focusable's autoFocus, restoring a modal's opener) for
// the same reason focusFirstIn does: with a mouse there's nothing to highlight.
export function inMouseMode(): boolean { return mouseMode; }

// Where the pad carries on when it takes over with nothing focused or hovered:
// what opened a window that was closed while the mouse was in use. Without it
// the next press started at the top of the page.
let resumeAt: HTMLElement | null = null;
export function resumePadAt(el: HTMLElement) { resumeAt = el; }

// The pad is in use though its presses go elsewhere (choosing the in-game
// menu's buttons).
function padInUse() { enterGamepadMode(); ensureFocusInOverlay(); }

// ── Input mode (drives WHICH glyph set the footer draws) ─────────────────────
//
// Separate from controllerFamily(): the family says which pad is plugged in, the
// mode says who is actually driving right now. A user with a pad connected but a
// hand on the mouse needs to be told "click"/"Esc", not "press A" — so the
// footer picks the keyboard/mouse glyph set whenever we're in mouse mode, and
// the pad's own set the instant the pad takes over.


// Elements currently carrying Steam's gpfocus markers (see startGamepad). Kept as
// a list so a focus change removes exactly what the previous one added.
let _marked: HTMLElement[] = [];
function clearFocusMarkers() {
  for (const el of _marked) {
    el.classList.remove("gpfocus");
    el.classList.remove("gpfocuswithin");
  }
  _marked = [];
}
// Tag the focused leaf with `gpfocus` and it + every ancestor with
// `gpfocuswithin`, matching what Steam does on the Deck so the plugin's
// marker-based focus CSS lights up.
//
// Diffed against the previous chain, not cleared and re-added: the shared
// ancestors run all the way up to #root, and toggling a class there makes
// Chromium re-match descendant rules (`.x.gpfocuswithin .romm-gt-cover`) for the
// whole ~7k-element tree — a 25–45ms style recalc on every D-pad press, which
// was the hitch in every scroll glide. Only the nodes that actually leave or
// join the chain are touched now.
function markGamepadFocus(leaf: HTMLElement | null) {
  if (!leaf || leaf === document.body) { clearFocusMarkers(); return; }
  const marked: HTMLElement[] = [];
  for (let n: HTMLElement | null = leaf; n && n !== document.body; n = n.parentElement) {
    marked.push(n);
  }
  const keep = new Set(marked);
  for (const el of _marked) if (!keep.has(el)) el.classList.remove("gpfocuswithin");
  const prevLeaf = _marked[0];
  if (prevLeaf && prevLeaf !== leaf) prevLeaf.classList.remove("gpfocus");
  // Guarded: per the DOM spec classList.add rewrites the class attribute even
  // when the token is already there, which still fires mutations up the chain.
  for (const n of marked) if (!n.classList.contains("gpfocuswithin")) n.classList.add("gpfocuswithin");
  if (!leaf.classList.contains("gpfocus")) leaf.classList.add("gpfocus");
  _marked = marked;
}
// The focus target currently under the mouse pointer (updated only on real
// pointer movement). When the controller takes over, gamepad nav seeds from this
// so mouse and pad are complementary: hover a cover with the mouse, then a D-pad
// press continues from THAT cover (and A activates it) instead of resuming from
// wherever focus happened to sit before.
let hovered: HTMLElement | null = null;
// `src` says which device is driving. Focus handling and pointer suppression are
// identical for both — a keyboard user needs the highlight and the hidden cursor
// just as much as a pad user — but only a real pad press should flip the legend
// to ABXY.
function enterGamepadMode(src: "gamepad" | "keyboard" = "gamepad") {
  noteInput(src === "gamepad" ? "gamepad" : "kbm");
  // Continue from the hovered element even if we're already in gamepad mode:
  // moving the mouse (enterMouseMode) then pressing the pad must always hand off
  // from the pointer, and mouseMode may already be false from an earlier press.
  // Consume the hover hand-off exactly once: seed focus from it, then clear it so
  // subsequent presses navigate from the moved focus, not snap back to the cover
  // the pointer last sat on. A new pointer move re-arms it.
  if (hovered && document.contains(hovered) && isVisible(hovered)) {
    try { hovered.focus({ preventScroll: true } as any); }
    catch { hovered.focus(); }
  }
  else if (resumeAt && document.activeElement === document.body
      && !document.querySelector(".desk-modal-scrim") && document.contains(resumeAt) && isVisible(resumeAt)) {
    resumeAt.focus({ preventScroll: true });
  }
  resumeAt = null;
  hovered = null;
  if (!mouseMode) {
    // Already in gamepad mode (e.g. a repeat press): the focusin fired while
    // mouseMode was still true, or focus didn't change, so re-assert the marker.
    markGamepadFocus(document.activeElement as HTMLElement);
    return;
  }
  mouseMode = false;
  document.documentElement.style.cursor = "none";
  if (document.body) document.body.style.pointerEvents = "none";
  // The hovered.focus() above fired focusin while mouseMode was still true, so it
  // wasn't marked — mark the now-focused element for the gamepad highlight.
  markGamepadFocus(document.activeElement as HTMLElement);
}
function isEditable(el: HTMLElement) {
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" ||
    el.isContentEditable;
}
let lastPointerX = NaN;
let lastPointerY = NaN;
// Movement below this is noise, not intent — see enterMouseMode.
const POINTER_NOISE_PX = 3;
function enterMouseMode(e?: Event) {
  // Scrolling content under a physically-stationary pointer makes WebKit
  // synthesize a mousemove (new element slides under the cursor). After a D-pad
  // press our smooth scrollIntoView does exactly that, so ~0.5s later a phantom
  // mousemove would hand control back to the mouse even though the user never
  // touched it. Real motion changes the pointer coordinates; a scroll-induced one
  // repeats the last position — ignore those so only genuine movement re-arms the
  // mouse. (Non-mousemove callers, e.g. an explicit switch, pass no event.)
  const me = e as MouseEvent | undefined;
  if (me && me.type === "mousemove") {
    // A few pixels of slack rather than exact equality: a scroll under a
    // stationary cursor usually repeats the position exactly, but a smooth
    // scroll that lands mid-pixel can report a coordinate one off, and one
    // pixel is not somebody reaching for the mouse.
    if (Math.abs(me.clientX - lastPointerX) < POINTER_NOISE_PX
        && Math.abs(me.clientY - lastPointerY) < POINTER_NOISE_PX) return;
    // Whether we've ever seen a pointer position before this event.
    const hadPrevious = !Number.isNaN(lastPointerX);
    lastPointerX = me.clientX;
    lastPointerY = me.clientY;
    // Only a move from a KNOWN previous position proves the user is on the
    // mouse. The very first mousemove proves nothing: opening the window under a
    // stationary cursor makes Chromium synthesise one, and counting it handed
    // the legend to the keyboard/mouse set at launch even with a pad attached.
    // Real mouse use always produces a second, differing position.
    //
    // So the first one is RECORDED AND DROPPED — it must not take over from the
    // pad either, which is what it used to do. The coordinate guard above only
    // catches a scroll-synthesised move once a real position is on file; with
    // none (a window nobody has moved the mouse in yet — exactly the case when a
    // controller is connected after launch and driven straight away), the very
    // first D-pad press smooth-scrolled the grid, the scroll slid a new element
    // under the stationary cursor, Chromium synthesised a mousemove, and this
    // function treated it as the user grabbing the mouse: mouse mode on, the
    // focused tile blurred, `hovered` re-armed to whatever sat under the
    // pointer. The highlight moved and then snapped back to the tile the cursor
    // was over, about half a second later — i.e. as the button came up.
    if (!hadPrevious) return;
    noteKbmInput();
  }
  // Record what the pointer is over so a later gamepad press can resume from it.
  const t = e && (e.target as HTMLElement | null);
  const prevHovered = hovered;
  hovered = t ? (t.closest(FOCUS_SELECTOR) as HTMLElement | null) : hovered;
  // Update the footer legend as the pointer moves between focusable controls.
  if (hovered !== prevHovered) notifyLegend();
  if (mouseMode) return;
  mouseMode = true;
  document.documentElement.style.cursor = "";
  if (document.body) document.body.style.pointerEvents = "";
  // Clear the gamepad selection so its focus highlight (tile scale/glow/border,
  // driven by the Focusable's focus state) doesn't linger under the mouse's own
  // hover highlight — two selections at once. Blur the focused element on the
  // switch to mouse. Skip editable fields so moving the mouse mid-typing doesn't
  // kick the caret out of a text box.
  const active = document.activeElement as HTMLElement | null;
  if (active && active !== document.body && !isEditable(active)) active.blur();
  // Drop the gamepad focus markers so the pointer's own :hover highlight is the
  // only selection shown once the mouse takes over.
  clearFocusMarkers();
}

export function startGamepad() {
  setPadDriving(() => lastInputKind() === "gamepad");
  window.addEventListener("mousemove", enterMouseMode, true);

  // Mirror Steam's gpfocus markers. On the Deck, Steam tags the gamepad-focused
  // Focusable AND its ancestors with `gpfocuswithin` (the leaf also with
  // `gpfocus`), and the plugin's focus CSS (.romm-row.gpfocuswithin,
  // .romm-*-wrap.gpfocuswithin, …) is built entirely on those markers. The kit
  // uses plain DOM focus, so without this rows/covers/tiles never highlight under
  // the controller. Only in gamepad mode: mouse hover has its own :hover rules,
  // and a lingering marker after the pointer takes over would double-highlight.
  window.addEventListener("focusin", (e) => {
    notifyLegend();
    if (mouseMode) return;
    markGamepadFocus(e.target as HTMLElement);
  }, true);
  // Focus leaving to nowhere (blur → body, no new target) clears the markers; a
  // real move fires a fresh focusin that re-marks.
  window.addEventListener("focusout", (e) => {
    if ((e as FocusEvent).relatedTarget == null) {
      // Remember what we fell off, and for how long we're willing to wait for it
      // to come back (see restoreFocus below).
      const from = e.target as HTMLElement | null;
      if (from && from !== document.body) {
        strandedFrom = from;
        strandedUntil = Date.now() + STRAND_GRACE_MS;
      }
      clearFocusMarkers(); notifyLegend();
    }
  }, true);

  // Keep the footer's glyph set in sync with the connected controller.
  refreshFamily();
  window.addEventListener("gamepadconnected", refreshFamily);
  window.addEventListener("gamepaddisconnected", () => { refreshFamily(); notifyLegend(); });
  // Neither event is trustworthy on its own: gamepadconnected doesn't fire until
  // the pad is pressed, and gamepaddisconnected is unreliable on unplug. The
  // sysfs scan behind refreshFamily sees both immediately, so poll it — a few
  // small file reads every couple of seconds, and refreshFamily only notifies
  // subscribers when something actually changed.
  setInterval(refreshFamily, 2000);

  // Re-seed focus when a page/view swap strands the controller. index.tsx swaps
  // the in-library views (Settings/Stats/Cores/Downloads) by toggling `display`
  // rather than navigating, which blurs the focused grid tile to <body>; those
  // views set no focus of their own (unlike the grid's useAutoFocus), so the pad
  // is left with nothing selected. Watch the tree and, once mutations settle,
  // seed the current page's first target — but ONLY when focus has actually
  // fallen to <body> in gamepad mode, so normal navigation (focus on a live
  // control) and mouse use are never disturbed.
  // A control that merely went busy (dimmed → lost its tabindex) is NOT a page
  // swap: restoreFocus puts the highlight back on it when it re-enables, and
  // while we're still waiting for that we leave focus alone rather than seeding
  // the page's first target. The re-enable itself mutates the tree, so it wakes
  // this observer again — no polling needed; the grace period is only there to
  // stop us waiting forever on a control that never comes back.
  let reseedTimer: any = null;
  const reseedIfStranded = () => {
    if (mouseMode || focusIsUseful()) return;
    const state = restoreFocus();
    if (state === "restored") return;
    if (state === "waiting") {
      // Re-check when the grace period lapses, so a control that never
      // re-enables still ends with a normal reseed instead of no focus at all.
      clearTimeout(reseedTimer);
      reseedTimer = setTimeout(reseedIfStranded, Math.max(120, strandedUntil - Date.now()));
      return;
    }
    seedFocus();
  };
  // The focusIsUseful() check lives in the timer, not here: it measures layout
  // (getBoundingClientRect/getComputedStyle), and running it on every mutation
  // forced a synchronous layout each time React re-rendered a tile mid-scroll —
  // a visible hitch on every D-pad press. Debouncing first means one check once
  // the tree settles, which is all the reseed ever needed.
  const observer = new MutationObserver(() => {
    if (mouseMode) return;
    clearTimeout(reseedTimer);
    reseedTimer = setTimeout(reseedIfStranded, 120);
  });
  if (document.body) observer.observe(document.body, { childList: true, subtree: true });

  let curDir: DirName | null = null;
  let delayTimer: any = null;
  let repeatTimer: any = null;
  // Whether the OK press matching the next OK release was seen here — see the
  // release branch of button().
  let okPressSeen = false;
  let okPressTarget: Element | null = null;
  // The focused element at the moment the window went to the background, so it
  // can be restored when we come back (see the focus listener below).
  let focusBeforeBlur: HTMLElement | null = null;

  // `src` defaults to "gamepad" because the pad drives this through the public
  // window.__rommGamepad API; the keyboard path passes "keyboard".
  function direction(dir: DirName | null, src: "gamepad" | "keyboard" = "gamepad") {
    if (dir === curDir) return;
    // The on-screen keyboard has the pad: the focus stays in its field.
    const typing = () => src === "gamepad" && padCapture.active();
    if (dir && typing()) noteInput("gamepad");
    else if (dir) enterGamepadMode(src);
    const go = (d: DirName, repeat: boolean) => {
      if (!typing()) step(d, true, repeat);
      else if (padCapture.direction(d, repeat)) playSound("navigate");
    };
    curDir = dir;
    clearTimeout(delayTimer);
    clearInterval(repeatTimer);
    delayTimer = repeatTimer = null;
    if (dir) {
      // Held-repeat steps animate too: the spring animator (springScroll)
      // retargets without losing velocity, so a ~110ms repeat becomes one
      // continuous glide rather than the oscillation native smooth scroll gave.
      //
      // Fast Left/Right taps animate too. They used to jump instantly (within
      // 140ms of each other): native smooth scrollIntoView restarted mid-flight
      // and the focused cover shimmered at 1.8x zoom. Card rows now glide on the
      // spring, which sets scrollLeft per frame with no compositor-side scroll
      // animation to interrupt, so that hazard is gone.
      go(dir, false);
      delayTimer = setTimeout(() => {
        repeatTimer = setInterval(() => go(dir, true), REPEAT_INTERVAL);
      }, REPEAT_DELAY);
    }
  }

  // Presses the on-screen keyboard took, whose releases are nobody else's.
  const typed = new Set<number>();
  function button(id: number, pressed: boolean) {
    if (pressed && padCapture.active()) {
      noteInput("gamepad");
      typed.add(id);
      if (!isTrigger(id)) playSound(id === GamepadButtonId.CANCEL ? "back" : "activate");
      padCapture.button(id, true);
      return;
    }
    if (!pressed && typed.delete(id)) { padCapture.button(id, false); return; }
    if (pressed) { enterGamepadMode(); ensureFocusInOverlay(); }
    if (pressed) {
      // Sound the face buttons Steam sounds on the Deck. OK is played here on
      // PRESS even though activation happens on release: the click feedback has
      // to be immediate, and sound.ts's dedupe absorbs the synthetic .click()
      // that follows.
      if (id === GamepadButtonId.OK) { playSound("activate"); okPressSeen = true; okPressTarget = document.activeElement; }
      const claimed = routeButton("down", id, false,
        id === GamepadButtonId.OK ? undefined : dedicatedFor(id));
      // B only sounds when it actually took the user somewhere. It can't be
      // played on press like OK: the root Focusable claims B everywhere (it
      // exits the plugin on the Deck), so the only way to tell a real back from
      // a press with nothing behind it is to look at what the handler did —
      // and a back click on a page that stays put reads as a phantom.
      if (id === GamepadButtonId.CANCEL &&
          claimed && !consumeRootBackNoop()) playSound("back");
    } else {
      routeButton("up", id, false);
      if (id === GamepadButtonId.OK) {
        // Tap-activate on release (tile onActivate; native button click) — but
        // only for a press this layer actually saw. A release on its own is not
        // a tap: it can be the tail of a press that belonged to something else
        // (a game we just quit, an alt-tabbed window), and activating on it
        // fires whatever happens to hold focus here.
        // Nor when focus moved while A was down: a hold that opened a picker
        // puts focus on its first option, and the release would pick it.
        const tap = okPressSeen && document.activeElement === okPressTarget;
        okPressSeen = false;
        okPressTarget = null;
        if (tap) {
          (document.activeElement as HTMLElement | null)?.click();
          // On a text field, or on what put the focus in one.
          showOsk();
        }
      }
    }
  }

  // ── Keyboard arrows → the same spatial nav the d-pad drives ────────────────
  //
  // Without this the arrow keys fall through to Chromium, which SCROLLS the page
  // and leaves focus where it was: the view slides but nothing gets selected, and
  // the focused control drifts off-screen. Routing them through direction() gives
  // the keyboard the d-pad's exact behaviour — spatial move, hold-to-repeat,
  // scroll-into-view, the horizontal coalescing — because it is literally the
  // same code path, not a parallel implementation that can drift from it.
  const ARROWS: Record<string, DirName> = {
    ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
  };
  const BUMPER_KEYS: Record<string, number> = {
    q: GamepadButtonId.BUMPER_LEFT, Q: GamepadButtonId.BUMPER_LEFT,
    e: GamepadButtonId.BUMPER_RIGHT, E: GamepadButtonId.BUMPER_RIGHT,
  };
  // Arrows currently held, newest last. A held set (rather than a single value)
  // is what makes roll-over work: press Left, then Right without releasing Left,
  // and releasing Left must leave Right still repeating instead of stopping dead.
  const heldArrows: DirName[] = [];

  function releaseArrow(dir: DirName | null) {
    if (dir) {
      const i = heldArrows.lastIndexOf(dir);
      if (i >= 0) heldArrows.splice(i, 1);
    } else {
      heldArrows.length = 0;
    }
    direction(heldArrows.length ? heldArrows[heldArrows.length - 1] : null, "keyboard");
  }

  // Where a keyboard cancel should start walking. Escape is advertised in the
  // footer legend whenever the LEGEND's target has a cancel handler, and that
  // target is not always the focused element: in mouse mode enterMouseMode()
  // blurs everything, so activeElement is <body> and a walk from there finds no
  // handler at all — the legend said "Esc → Back" and the key did nothing.
  // Fall back the same way the legend picks its target, then to the open modal
  // (a modal with bHideCloseIcon has no other way out), then to the page's
  // outermost cancel handler, which is the "go back" one.
  // An open modal owns Escape outright: focus or the last hover can still be
  // on the page BEHIND it (the row the mouse clicked to open it), and a walk
  // from there reached the page's go-back and navigated under the modal.
  function cancelStart(): HTMLElement {
    const modals = document.querySelectorAll<HTMLElement>(".desk-modal");
    const modal = modals[modals.length - 1];
    const a = document.activeElement as HTMLElement | null;
    const inside = (el: HTMLElement) => !modal || modal.contains(el);
    if (a && a !== document.body && document.contains(a) && inside(a)) return a;
    if (hovered && document.contains(hovered) && inside(hovered)) return hovered;
    if (modal) return modal;
    for (const [el, h] of registry) {
      if (h.onCancelButton && document.contains(el) && isVisible(el)) return el;
    }
    return document.body;
  }

  window.addEventListener("keydown", (e) => {
    // Any keypress at all (not just the arrows) retires the remembered-pad
    // guess — someone typing in a search box is on the keyboard.
    noteKbmInput();
    // Escape is the keyboard's B: route it through the SAME dispatch the pad
    // uses, so anything that answers B answers Escape. Claiming the event (only
    // when a handler actually ran) also stops it reaching ui.tsx's per-Focusable
    // Escape handling, which would otherwise fire the same cancel twice.
    if (e.key === "Escape" && !e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey) {
      const claimed = routeButton(
        "down", GamepadButtonId.CANCEL, false, "onCancelButton", cancelStart());
      if (claimed) {
        e.preventDefault();
        e.stopPropagation();
        if (!consumeRootBackNoop()) playSound("back");
      }
      return;
    }
    // Q/E are the keyboard's L1/R1 (tab and section cycling). Text fields
    // keep the letters; a held key doesn't auto-cycle, as a bumper doesn't.
    const bumper = BUMPER_KEYS[e.key];
    if (bumper !== undefined) {
      const t = e.target as HTMLElement | null;
      if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || (t && isEditable(t))) return;
      e.preventDefault();
      if (e.repeat) return;
      enterGamepadMode("keyboard");
      ensureFocusInOverlay();
      routeButton("down", bumper, false, undefined, cancelStart());
      return;
    }
    const dir = ARROWS[e.key];
    if (!dir) return;
    // Leave browser/OS shortcuts (and text selection) alone.
    if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    // Inside a text field the arrows belong to the caret, not to navigation —
    // except Up/Down in a one-line input, which have no caret job there and
    // are the only way a keyboard user can leave the field.
    const t = e.target as HTMLElement | null;
    if (t && isEditable(t) && !(t.tagName === "INPUT" && (dir === "up" || dir === "down"))) return;
    // The whole point: stop Chromium scrolling the page out from under us.
    e.preventDefault();
    // Auto-repeat keydowns still need the preventDefault above, but direction()
    // no-ops on an unchanged dir — the hold repeat is driven by its own timer at
    // the pad's cadence, so held arrows feel identical to a held d-pad rather
    // than following the OS key-repeat rate.
    if (e.repeat) return;
    if (!heldArrows.includes(dir)) heldArrows.push(dir);
    // Take over from the mouse, but as the KEYBOARD: same focus handling and
    // pointer suppression as a pad, while the footer keeps showing Enter/Esc.
    enterGamepadMode("keyboard");
    ensureFocusInOverlay();
    direction(dir, "keyboard");
  }, true);

  window.addEventListener("keyup", (e) => {
    const bumper = BUMPER_KEYS[e.key];
    if (bumper !== undefined) {
      const t = e.target as HTMLElement | null;
      if (!(t && isEditable(t))) routeButton("up", bumper, false, undefined, cancelStart());
      return;
    }
    const dir = ARROWS[e.key];
    if (dir) releaseArrow(dir);
  }, true);

  // A key held while the window loses focus never delivers its keyup, which
  // would leave the repeat timer running forever. Drop everything on blur.
  // Losing focus also disowns any OK press in flight: preload releases held
  // buttons when the window goes to the background, and that synthetic release
  // must not activate the control under the cursor — at launch time that is the
  // tile the user just pressed, i.e. the game they are already starting.
  window.addEventListener("blur", () => {
    releaseArrow(null);
    okPressSeen = false;
    // Remember where the highlight was, so coming back from a game restores it.
    const a = document.activeElement as HTMLElement | null;
    focusBeforeBlur = a && a !== document.body ? a : null;
  });

  // Coming back from a game (or an alt-tab), put the highlight back on the tile
  // the user launched from. Chromium keeps activeElement across a window blur,
  // but nothing re-asserts it, and the app's focus ring follows :focus — so the
  // library came back looking like nothing was selected.
  //
  // This used to happen by accident: the held A that quit RetroArch was replayed
  // as a fresh press, and the press branch of button() calls enterGamepadMode()
  // + ensureFocusInOverlay(). That same replay also relaunched the game, so the
  // replay is gone — and the focus restore it was quietly providing has to be
  // done deliberately.
  window.addEventListener("focus", () => {
    if (mouseMode) return;
    const el = focusBeforeBlur;
    focusBeforeBlur = null;
    // A re-render while we were away can replace the node; fall back to the
    // normal stranded-focus recovery rather than focusing a detached element.
    if (el && document.contains(el) && isVisible(el)) focusAndReveal(el, false, false);
    else if (!focusIsUseful()) reseedIfStranded();
  });

  window.__rommGamepad = { direction, button, inUse: padInUse, drawing: padToDraw };
}
