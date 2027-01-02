// The on-screen keyboard's look and motion. What it does is in osk.ts.
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { FaBackspace, FaArrowUp } from "react-icons/fa";
import { t, useLocale } from "../../../ui/app/i18n";
import { onOsk, oskCapitals, oskPoint, oskPress, oskState, pageRows, rowKeys, type OskKey } from "./osk";
import "./osk.css";

const KEY = 60, GAP = 8, ROW = 46;
const width = (k: OskKey) => k.w * KEY + (k.w - 1) * GAP;
const left = (row: number, col: number) =>
  rowKeys(row).slice(0, col).reduce((x, k) => x + width(k) + GAP, 0);
const CLOSE_MS = 190;

export function useOsk() { return useSyncExternalStore(onOsk, oskState); }

/** A field inside a window would sit behind the keyboard: raise the window. */
function useLift(open: boolean, field: HTMLElement | null, height: number) {
  useLayoutEffect(() => {
    if (!open || !field?.closest(".desk-modal-scrim")) return;
    let box: HTMLElement | null = field;
    while (box && getComputedStyle(box).position !== "fixed") box = box.parentElement;
    if (!box) return;
    const el = box;
    const over = field.getBoundingClientRect().bottom + 28 - (window.innerHeight - 40 - height);
    if (over <= 0) return;
    // Its contents, not the dimmed backdrop, which has to keep covering the page.
    const parts = [...el.children].filter((c) => c.contains(field)) as HTMLElement[];
    parts.forEach((p) => { p.style.transition = "translate .25s cubic-bezier(.22,1,.36,1)"; p.style.translate = `0 ${-Math.round(over)}px`; });
    return () => parts.forEach((p) => { p.style.translate = "0 0"; });
  }, [open, field, height]);
}

export function OnScreenKeyboard() {
  useLocale();
  const s = useOsk();
  // Stays for its way out.
  const [there, setThere] = useState(s.open);
  useEffect(() => {
    if (s.open) { setThere(true); return; }
    const id = setTimeout(() => setThere(false), CLOSE_MS + 40);
    return () => clearTimeout(id);
  }, [s.open]);
  const panel = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(0);
  useLayoutEffect(() => { if (panel.current) setHeight(panel.current.offsetHeight); }, [there, s.open]);
  useLift(s.open && height > 0, s.field, height);

  // The pressed key gives a little: the highlight when it is on that key, the
  // key itself when a shortcut pressed it.
  const keys = useRef<HTMLDivElement>(null);
  const calm = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  useEffect(() => {
    if (!s.hits || !s.hit || calm()) return;
    const on = rowKeys(s.row)[s.col]?.id === s.hit;
    const give = [{ transform: "scale(1)" }, { transform: "scale(.9)", offset: 0.35 }, { transform: "scale(1)" }];
    const key = keys.current?.querySelector(`[data-key="${s.hit}"]`);
    const how = { duration: 150, easing: "ease-out" };
    if (on) {
      // Not the key as a whole: its letter would go under the highlight.
      key?.querySelectorAll(".osk-l").forEach((l) => l.animate(give, how));
      keys.current?.querySelector(".osk-cur i")?.animate(give, how);
    } else {
      key?.animate([{ transform: "scale(1)", background: "rgba(255,255,255,.07)" },
        { transform: "scale(.92)", background: "rgba(255,255,255,.3)", offset: 0.35 }, { transform: "scale(1)", background: "rgba(255,255,255,.07)" }], how);
    }
  }, [s.hits]);

  if (!s.open && !there) return null;
  const at = rowKeys(s.row)[s.col];
  const caps = oskCapitals(s);
  const label = (k: OskKey) => k.act === "shift" ? <><FaArrowUp size={12} />{t("osk.shift")}{s.shift === 2 && <u />}</>
    : k.act === "page" ? (s.symbols ? "abc" : "#+=")
    : k.act === "space" ? t("osk.space") : k.act === "delete" ? <><FaBackspace size={15} />{t("osk.delete")}</> : t("osk.done");
  return (
    <div className={`osk ${s.open ? "osk-in" : "osk-out"}`} aria-hidden
      // The field keeps the focus, whatever is clicked here.
      onMouseDown={(e) => e.preventDefault()}>
      <div className="osk-panel" ref={panel}>
        <div className="osk-keys" ref={keys} style={{ width: 10 * KEY + 9 * GAP, height: 5 * ROW + 4 * GAP }}>
          {[0, 1, 2, 3, 4].map((row) => rowKeys(row).map((k, col) => (
            <div key={k.id} data-key={k.id}
              className={`osk-key${row === 0 ? " osk-num" : ""}${k.act ? " osk-act" : ""}${k.act === "shift" && caps ? " osk-lit" : ""}${at?.id === k.id ? " osk-at" : ""}`}
              style={{ left: left(row, col), top: row * (ROW + GAP), width: width(k), height: ROW }}
              onMouseMove={() => oskPoint(row, col)}
              onClick={() => oskPress(k)}>
              {k.act ? <span className="osk-l">{label(k)}</span>
                // All three are there, and fade into each other in place.
                : [[pageRows(false)[row][col], !s.symbols && !caps], [pageRows(false)[row][col].toUpperCase(), !s.symbols && caps],
                    [pageRows(true)[row][col], s.symbols]].map(([c, on], i) => (
                  <span key={i} className={`osk-l osk-c${on ? " osk-on" : ""}`}>{c}</span>))}
            </div>
          )))}
          {at && <div className="osk-cur" style={{ transform: `translate(${left(s.row, s.col)}px, ${s.row * (ROW + GAP)}px)`, width: width(at), height: ROW }}><i /></div>}
        </div>
      </div>
    </div>
  );
}
