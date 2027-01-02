// Desktop button-hint bar — the equivalent of Steam's fixed bottom legend on
// the Deck. Steam renders that bar natively from each Focusable's
// on*ActionDescription / actionDescriptionMap props; this shell has no such chrome,
// so we rebuild it here. The gamepad layer (gamepad.ts) aggregates the current
// target's labels via computeLegend() and tells us when to refresh.
//
// Glyph art is Kenney's CC0 "Input Prompts" pack, inlined as SVG by glyphs.tsx
// (part of the bundle — nothing is fetched at runtime). Which set is drawn
// follows whoever is actually driving: the keyboard/mouse set in mouse mode, and
// the connected pad's own set (Xbox / PlayStation / Switch / neutral) once the
// pad takes over. See inputMode() for why that is not the same as "a pad is
// plugged in".
import { useOsk } from "./osk-view";
import { t, useLocale } from "../../../ui/app/i18n";
import { Fragment, useEffect, useState } from "react";
import {
  computeLegend,
  currentLegendTarget,
  onLegendChange,
  onControllerFamilyChange,
  controllerFamily,
  padConnected,
  rememberedPadFamily,
  lastInputKind,
  type Legend,
} from "./gamepad";
import { Glyph, type GlyphSet } from "./glyphs";

// Semantic slot -> the physical button that slot maps to, per glyph set. The
// slots are the actions (ok/cancel/secondary/options); the values are what the
// user is actually looking at. Switch swaps A/B and X/Y against the standard
// layout, so its face buttons intentionally differ from the button index.
// `cap`: a key the icon pack has no art for, drawn as a text keycap instead.
// `or`: an alternative to the binding before it (drawn "a / b"), not a chord.
type Binding = { name: string; title: string; cap?: string; or?: boolean };
const GAMEPAD_SLOTS: Record<Exclude<GlyphSet, "kbm">, Record<string, Binding>> = {
  neutral: {
    ok: { name: "a", title: "A" }, cancel: { name: "b", title: "B" },
    secondary: { name: "x", title: "X" }, options: { name: "y", title: "Y" },
    select: { name: "view", title: "View" }, start: { name: "menu", title: "Menu" },
    navigate: { name: "dpad", title: "D-pad" },
  },
  xbox: {
    ok: { name: "a", title: "A" }, cancel: { name: "b", title: "B" },
    secondary: { name: "x", title: "X" }, options: { name: "y", title: "Y" },
    select: { name: "view", title: "View" }, start: { name: "menu", title: "Menu" },
    navigate: { name: "dpad", title: "D-pad" },
  },
  ps: {
    ok: { name: "a", title: "Cross" }, cancel: { name: "b", title: "Circle" },
    secondary: { name: "x", title: "Square" }, options: { name: "y", title: "Triangle" },
    select: { name: "view", title: "Create" }, start: { name: "menu", title: "Options" },
    navigate: { name: "dpad", title: "D-pad" },
  },
  switch: {
    // Nintendo's physical A/B and X/Y sit mirrored, so the standard "bottom face
    // button = confirm" is the one printed B, and "right = cancel" is A.
    ok: { name: "b", title: "B" }, cancel: { name: "a", title: "A" },
    secondary: { name: "y", title: "Y" }, options: { name: "x", title: "X" },
    select: { name: "view", title: "Minus" }, start: { name: "menu", title: "Plus" },
    navigate: { name: "dpad", title: "D-pad" },
  },
};

// Either trigger, for the on-screen keyboard. Drawn as text: the icon pack has none.
const trigger = (l: string, r: string): Binding[] =>
  [{ name: l, title: l, cap: l }, { name: r, title: r, cap: r, or: true }];
const TRIGGERS: Record<Exclude<GlyphSet, "kbm">, Binding[]> = {
  neutral: trigger("L2", "R2"), xbox: trigger("LT", "RT"), ps: trigger("L2", "R2"), switch: trigger("ZL", "ZR"),
};

// Keyboard/mouse bindings, matching what Focusable actually listens for in
// ui.tsx. Slots with no desktop equivalent (select/start are pad-only system
// buttons) are absent, and the legend simply omits them rather than showing a
// hint nothing can trigger.
const KBM_SLOTS: Record<string, Binding[]> = {
  navigate: [{ name: "arrows", title: "Arrow keys" }],
  ok: [{ name: "enter", title: "Enter" }],
  cancel: [{ name: "escape", title: "Escape" }],
  secondary: [{ name: "mouseRight", title: "Right click" }, { name: "space", title: "Space", cap: "Space", or: true }],
  options: [{ name: "m", title: "M", cap: "M" }],
};

// One hint: the glyph(s) for a slot plus what the action does. Renders nothing
// when the active set has no binding for the slot (e.g. select/start on
// keyboard+mouse) — a label with no button attached would be noise.
function Hint({ set, slot, label }: { set: GlyphSet; slot: string; label?: string }) {
  if (!label) return null;
  const binds = set === "kbm" ? KBM_SLOTS[slot] : slot === "triggers" ? TRIGGERS[set] : [GAMEPAD_SLOTS[set][slot]];
  if (!binds || binds.some((b) => !b)) return null;
  return (
    <span className="desk-legend-hint">
      {/* Multi-glyph slots are chords, e.g. Shift+Enter. */}
      <span className="desk-legend-chord">
        {binds.map((b, i) => (
          <Fragment key={i}>
            {b.or && <span className="desk-legend-or">/</span>}
            {b.cap
              ? <span className="desk-keycap" role="img" aria-label={b.title}>{b.cap}</span>
              : <Glyph set={set} name={b.name} title={b.title} />}
          </Fragment>
        ))}
      </span>
      <span className="desk-legend-label">{label}</span>
    </span>
  );
}

// The legend follows whichever device the user last touched, in both directions:
// pick up the pad and it shows ABXY, reach for the keyboard and it shows
// Enter/Esc. Before anything has been touched it leans on the pad, because a
// launch with a controller attached should already be showing pad glyphs.
function pickSet(): GlyphSet {
  // Follow the device actually in use, so switching hands swaps the glyphs.
  if (lastInputKind() === "kbm") return "kbm";
  // Either the pad is driving, or nothing has been touched yet (null) — at
  // launch, with a pad attached, we want its glyphs up before the first press.
  if (padConnected()) return controllerFamily();
  // No pad visible and nothing touched yet. On Linux the sysfs scan already
  // settled this, so we only get here on platforms that can't enumerate: fall
  // back to the pad this user played with last session.
  if (lastInputKind() == null) {
    const remembered = rememberedPadFamily();
    if (remembered) return remembered;
  }
  return "kbm";
}

export function FooterLegend() {
  useLocale(); // re-render the fixed labels on a language switch
  const [legend, setLegend] = useState<Legend>({});
  const [set, setSet] = useState<GlyphSet>(() => pickSet());

  // The on-screen keyboard has the pad: its own buttons.
  const typing = useOsk().open && lastInputKind() !== "kbm";

  useEffect(() => {
    let last = "";
    const recompute = () => {
      const l = computeLegend(currentLegendTarget());
      // Cheap identity check so we don't re-render on every mouse micro-move.
      const key = JSON.stringify(l);
      if (key !== last) { last = key; setLegend(l); }
    };
    const resync = () => setSet(pickSet());
    recompute();
    resync();
    const offL = onLegendChange(recompute);
    const offF = onControllerFamilyChange(resync);
    // Safety net: labels can change on the SAME focused element (e.g. a two-step
    // delete confirm) without any focus/hover event to trigger recompute.
    const iv = window.setInterval(recompute, 500);
    return () => { offL(); offF(); window.clearInterval(iv); };
  }, []);

  // Left cluster: system buttons. Right cluster: face-button actions.
  const shown: Legend = typing ? { start: t("osk.done"), ok: t("osk.type"), secondary: t("osk.delete"), options: t("osk.space"), cancel: t("osk.close") } : legend;
  return (
    <div className="desk-legend">
      <div className="desk-legend-group">
        <Hint set={set} slot="navigate" label={t("footer.navigate")} />
        <Hint set={set} slot="select" label={shown.select} />
        <Hint set={set} slot="start" label={shown.start} />
        {typing && <Hint set={set} slot="triggers" label={t("osk.shift")} />}
      </div>
      <div className="desk-legend-group">
        <Hint set={set} slot="ok" label={shown.ok} />
        <Hint set={set} slot="secondary" label={shown.secondary} />
        <Hint set={set} slot="options" label={shown.options} />
        <Hint set={set} slot="cancel" label={shown.cancel} />
      </div>
    </div>
  );
}

// The pad button for an action, drawn inline beside an on-screen control so
// the control doubles as its own legend (a "Sections" button that shows Ⓐ).
// Follows the legend's device choice: the connected pad's own glyph while a pad
// is driving, nothing at all on keyboard and mouse, where the control is simply
// clicked.
export function ButtonGlyph({ slot }: { slot: "ok" | "cancel" | "secondary" | "options" | "start" | "select" }) {
  const [set, setSet] = useState<GlyphSet>(() => pickSet());
  useEffect(() => {
    const resync = () => setSet(pickSet());
    resync();
    const off = onControllerFamilyChange(resync);
    return () => { off(); };
  }, []);
  if (set === "kbm") return null;
  const b = GAMEPAD_SLOTS[set][slot];
  return b ? <Glyph set={set} name={b.name} title={b.title} /> : null;
}

// Whether the bumper hints (L1/R1) should name their keyboard keys instead:
// Q/E stand in for the bumpers (see BUMPER_KEYS in gamepad.ts), so while the
// keyboard is driving, a hint saying "L1" points at a button nobody is holding.
export function useKeyboardBumpers(): boolean {
  const [kbm, setKbm] = useState(() => pickSet() === "kbm");
  useEffect(() => {
    const resync = () => setKbm(pickSet() === "kbm");
    resync();
    const off = onControllerFamilyChange(resync);
    return () => { off(); };
  }, []);
  return kbm;
}
