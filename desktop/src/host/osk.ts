/**
 * The on-screen keyboard's logic; osk-view.tsx draws it.
 *
 * It opens for a text field activated with a controller. DOM focus stays in
 * the field the whole time: the highlighted key is only state here, and the
 * pad's presses come to this file first (see `capture` in gamepad.ts).
 *
 * Free of React and of anything that runs at import, so shell.ts can use it.
 */
import { GamepadButtonId as B } from "./gamepad-buttons";

export type OskKey = { id: string; w: number; char?: string; act?: "shift" | "page" | "space" | "delete" | "done" };
type Dir = "up" | "down" | "left" | "right";

const LETTERS = ["1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm,.-"];
// With the letters page, every character a password can hold on a US keyboard.
const SYMBOLS = ["1234567890", "@#%&*_+=/\\", ":;!?\"()[]$", "<>{}|~^`€£"];
// The last row's widths, in keys; the gaps they span are added by the view.
const LAST: OskKey[] = [
  { id: "shift", w: 1.5, act: "shift" }, { id: "page", w: 1.5, act: "page" }, { id: "space", w: 4, act: "space" },
  { id: "delete", w: 1.5, act: "delete" }, { id: "done", w: 1.5, act: "done" },
];

export const pageRows = (symbols: boolean): string[] => (symbols ? SYMBOLS : LETTERS);

export type OskState = {
  open: boolean; row: number; col: number; symbols: boolean;
  /** 1 for the next letter only, 2 until pressed again. */
  shift: 0 | 1 | 2;
  /** L2 or R2 is down: capitals until it is let go, whatever Shift says. */
  held: boolean;
  /** The key pressed last and how many presses there were, to animate it. */
  hit: string; hits: number;
  field: HTMLInputElement | HTMLTextAreaElement | null;
};

let state: OskState = { open: false, row: 1, col: 0, symbols: false, shift: 0, held: false, hit: "", hits: 0, field: null };
const subs = new Set<() => void>();
export const oskState = () => state;
export const oskCapitals = (s = state) => s.held || s.shift > 0;
export function onOsk(cb: () => void) { subs.add(cb); return () => { subs.delete(cb); }; }
function set(p: Partial<OskState>) { state = { ...state, ...p }; subs.forEach((f) => f()); }

// Where the pad last moved sideways: up and down aim for it, so crossing the
// wide Space key doesn't lose the column.
let wantX = 0.5;
export const rowKeys = (row: number, symbols = state.symbols): OskKey[] =>
  row === 4 ? LAST : [...pageRows(symbols)[row]].map((char, i) => ({ id: `${row}-${i}`, w: 1, char }));
function spans(row: number) {
  let x = 0;
  return rowKeys(row).map((k) => { const from = x; x += k.w; return { from, to: x, mid: from + k.w / 2 }; });
}

export function oskMove(dir: Dir, repeat = false) {
  let { row, col } = state;
  if (dir === "left" || dir === "right") {
    const n = rowKeys(row).length;
    const to = col + (dir === "left" ? -1 : 1);
    // Held, it stops at the edge; a fresh press goes round.
    if (repeat && (to < 0 || to >= n)) return false;
    col = (to + n) % n;
    wantX = spans(row)[col].mid;
  } else {
    const to = row + (dir === "up" ? -1 : 1);
    if (repeat && (to < 0 || to > 4)) return false;
    row = (to + 5) % 5;
    const s = spans(row);
    col = s.findIndex((k) => wantX >= k.from && wantX < k.to);
    if (col < 0) col = s.length - 1;
  }
  set({ row, col });
  return true;
}

/** The mouse is on a key. */
export function oskPoint(row: number, col: number) {
  if (state.row === row && state.col === col) return;
  wantX = spans(row)[col].mid;
  set({ row, col });
}

function write(el: HTMLInputElement | HTMLTextAreaElement, value: string, caret: number) {
  if (el.maxLength >= 0 && value.length > el.maxLength) return;
  // React tracks the value through the element's own setter, so go round it.
  const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const atEnd = caret >= value.length;
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  // The field may have reshaped it (a pairing code gets its dash).
  const at = atEnd ? el.value.length : caret;
  try { el.setSelectionRange(at, at); } catch { /* a type without a caret */ }
  if (atEnd) el.scrollLeft = el.scrollWidth;
}

function selection(el: HTMLInputElement | HTMLTextAreaElement): [number, number] {
  let a: number | null = null, b: number | null = null;
  try { a = el.selectionStart; b = el.selectionEnd; } catch { /* a type without a caret */ }
  const end = el.value.length;
  return [a ?? end, b ?? end];
}

export function oskType(text: string) {
  const el = state.field;
  if (!el) return;
  const [a, b] = selection(el);
  write(el, el.value.slice(0, a) + text + el.value.slice(b), a + text.length);
}

export function oskDelete() {
  const el = state.field;
  if (!el) return;
  const [a, b] = selection(el);
  const from = a === b ? Math.max(0, a - 1) : a;
  if (from !== b) write(el, el.value.slice(0, from) + el.value.slice(b), from);
}

function caret(by: number) {
  const el = state.field;
  if (!el) return;
  const at = Math.min(el.value.length, Math.max(0, selection(el)[0] + by));
  try { el.setSelectionRange(at, at); } catch { /* a type without a caret */ }
}

const hit = (id: string) => set({ hit: id, hits: state.hits + 1 });

export function oskPress(key: OskKey) {
  hit(key.id);
  if (key.char) {
    oskType(oskCapitals() ? key.char.toUpperCase() : key.char);
    if (state.shift === 1) set({ shift: 0 });
  } else if (key.act === "space") oskType(" ");
  else if (key.act === "delete") oskDelete();
  else if (key.act === "shift") set({ shift: ((state.shift + 1) % 3) as 0 | 1 | 2 });
  else if (key.act === "page") set({ symbols: !state.symbols, shift: 0 });
  else if (key.act === "done") done();
}

/** Done is Enter: a field that submits on it (setup, a new name) does so. */
function done() {
  const el = state.field;
  hideOsk();
  el?.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
}

// ── What the pad does while it is open ──────────────────────────────────────

let deleting: any = null;
// Both triggers can be down; capitals last until the second one is up.
const triggers = new Set<number>();
export const isTrigger = (id: number) => id === B.TRIGGER_LEFT || id === B.TRIGGER_RIGHT;
function stopDeleting() { clearTimeout(deleting); deleting = null; }

export const padCapture = {
  /** Whether the pad's presses belong to the keyboard. */
  active(): boolean {
    if (state.open && !(state.field && document.contains(state.field))) close();
    return state.open;
  },
  /** Returns whether the highlight moved, for the tick. */
  direction: oskMove,
  button(id: number, pressed: boolean) {
    if (isTrigger(id)) {
      if (pressed) triggers.add(id); else triggers.delete(id);
      if (state.open) set({ held: triggers.size > 0 });
      return;
    }
    if (!pressed) { if (id === B.SECONDARY) stopDeleting(); return; }
    if (id === B.OK) oskPress(rowKeys(state.row)[state.col]);
    else if (id === B.CANCEL) hideOsk();
    else if (id === B.START) { hit("done"); done(); }
    else if (id === B.OPTIONS) { hit("space"); oskType(" "); }
    else if (id === B.BUMPER_LEFT) caret(-1);
    else if (id === B.BUMPER_RIGHT) caret(1);
    else if (id === B.SECONDARY) {
      stopDeleting();
      hit("delete"); oskDelete();
      const again = () => { oskDelete(); deleting = setTimeout(again, 70); };
      deleting = setTimeout(again, 420);
    }
  },
};

// ── Opening and closing ─────────────────────────────────────────────────────

// gamepad.ts says who is driving. A real keyboard or a mouse never opens it.
let padDriving: () => boolean = () => false;
export function setPadDriving(f: () => boolean) { padDriving = f; }

const isField = (el: Element | null): el is HTMLInputElement | HTMLTextAreaElement =>
  !!el && (el.tagName === "TEXTAREA" || (el.tagName === "INPUT"
    && !/^(checkbox|radio|range|button|submit|file|color)$/.test((el as HTMLInputElement).type)));

/** Open it for the field with the focus, if a controller is being used. */
export function showOsk() {
  if (typeof document === "undefined" || !padDriving()) return;
  const el = document.activeElement;
  if (!isField(el) || el.readOnly || el.disabled || (state.open && state.field === el)) return;
  if (!state.open) listen(true);
  // Start on a letter in the middle, like a hand would.
  wantX = 4.5;
  set({ open: true, field: el, row: 2, col: 4, symbols: false, shift: 0, held: false, hit: "" });
}

function close() {
  if (!state.open) return;
  stopDeleting();
  triggers.clear();
  listen(false);
  set({ open: false });
}

/** Close it and leave the highlight on the field, ready for the pad. */
export function hideOsk() {
  if (!state.open) return;
  const el = state.field;
  close();
  if (el && document.activeElement === el) {
    (el.closest('.desk-focusable[tabindex="0"]') as HTMLElement | null)?.focus({ preventScroll: true });
  }
}

// A real key: whoever pressed it has a keyboard. It is not stopped, so the
// first letter already lands in the field. Escape only closes this.
function onKey(e: KeyboardEvent) {
  if (!e.isTrusted || /^(Shift|Control|Alt|Meta|AltGraph|CapsLock)$/.test(e.key)) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopImmediatePropagation(); hideOsk(); return; }
  close();
}
// Focus went elsewhere: a click outside, or the page moved on.
function onFocusOut(e: FocusEvent) {
  if (e.target !== state.field) return;
  setTimeout(() => { if (state.open && document.activeElement !== state.field) close(); }, 0);
}
function listen(on: boolean) {
  const f = on ? "addEventListener" : "removeEventListener";
  window[f]("keydown", onKey as any, true);
  document[f]("focusout", onFocusOut as any, true);
}
