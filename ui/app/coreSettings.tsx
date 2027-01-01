// The settings of the running game's core, as a list in the in-game menu.
// Left and right change the one with the focus; the sections on the left follow
// it, and L1/R1 jump between them. A opens the values of the one with the focus.
// Nothing is used before the question that leaving with a change asks.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Focusable, GamepadButton } from "@ludo/host";
import { FaCheck } from "react-icons/fa";
import type { CoreSetting, CoreSettings } from "./rpc";
import { t } from "./i18n";
import { Bumper } from "./kit";

const ON = ['enabled', 'enable', 'on', 'true'], OFF = ['disabled', 'disable', 'off', 'false'];

/** What the core calls a value; its bare on and off, as RetroArch shows them. */
export function shown(o: CoreSetting, value: string): string {
  const label = o.values.find((v) => v.value === value)?.label ?? value;
  const low = label.toLowerCase();
  return ON.includes(low) ? t('ingame.coreOn') : OFF.includes(low) ? t('ingame.coreOff') : label;
}

/** Its longest values. Their room is kept from the start: an explanation that
 *  lost width to the arrows or to another value would wrap again and jump. */
const widest = (o: CoreSetting) => [...new Set(o.values.map((v) => shown(o, v.value)))].sort((a, b) => b.length - a.length).slice(0, 3);

const still = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
// Clear of the edges, and of the fade at the bottom.
const ABOVE = 8, HEAD = 48, BELOW = 44;

// How a row opens and the list scrolls: one movement, so both go by this.
const MS = 240, CURVE = [0.2, 0.6, 0.35, 1], EASE = `${MS / 1000}s cubic-bezier(${CURVE.join()})`;
function eased(x: number): number {
  const [x1, y1, x2, y2] = CURVE;
  const at = (a: number, b: number, u: number) => 3 * a * u * (1 - u) ** 2 + 3 * b * u * u * (1 - u) + u ** 3;
  let low = 0, high = 1;
  for (let i = 0; i < 20; i++) { const u = (low + high) / 2; if (at(x1, x2, u) < x) low = u; else high = u; }
  return x >= 1 ? 1 : at(y1, y2, low);
}

/** Where the list has to be scrolled to for `row`, once every row has opened or closed. */
function aim(list: HTMLElement, row: HTMLElement, head: boolean, toTop: boolean): number {
  let above = 0, own = 0, all = 0;
  for (const text of Array.from(list.querySelectorAll<HTMLElement>('.cs-i'))) {
    const grows = (text.classList.contains('cs-open') ? text.firstElementChild!.scrollHeight : 0) - text.offsetHeight;
    all += grows;
    if (row.contains(text)) own += grows;
    else if (row.compareDocumentPosition(text) & 2) above += grows;
  }
  const top = row.offsetTop - list.offsetTop + above, high = top - (head ? HEAD : ABOVE);
  const low = top + row.offsetHeight + own + BELOW - list.clientHeight;
  // What is in view now moves along with the rows above it.
  const now = list.scrollTop;
  const to = toTop || now > high ? high : now < low ? Math.min(low, high) : now;
  return Math.max(0, Math.min(list.scrollHeight + all - list.clientHeight, to));
}

/** Keep a row in view while it opens and the one before it closes. A section
 *  that was jumped to goes to the top. */
function follow(list: HTMLElement, row: HTMLElement, head: boolean, toTop: boolean): () => void {
  const win = list.ownerDocument.defaultView ?? window;
  let frame = 0, start = 0, from = 0, to = 0, more = 3;
  const step = (now: number) => {
    // From the first frame on, when the rows know whether they are open.
    if (!start) { start = now; from = list.scrollTop; to = aim(list, row, head, toTop); }
    const p = still() ? 1 : eased((now - start) / MS);
    if (to !== from) list.scrollTop = from + (to - from) * p;
    if (p < 1) { frame = win.requestAnimationFrame(step); return; }
    // A row that was still moving when this began can have ended elsewhere.
    if (more-- && Math.abs(aim(list, row, head, toTop) - list.scrollTop) > 2) { start = 0; frame = win.requestAnimationFrame(step); }
  };
  frame = win.requestAnimationFrame(step);
  return () => win.cancelAnimationFrame(frame);
}

// The heights of a value and of the box they are in, and how many fit in it.
const VALUE = 44, BOX = 8, FIT = 7;

/** All the values of one setting, over its row. */
function Values({ o, chosen, place, out, onPick, onClose }: { o: CoreSetting; chosen: string; place: () => number; out: boolean; onPick: (value: string) => void; onClose: () => void }) {
  const box = useRef<any>(null), els = useRef<any[]>([]);
  const [at, setAt] = useState(() => Math.max(0, o.values.findIndex((v) => v.value === chosen)));
  const go = (i: number) => {
    const el = els.current[i], list = box.current as HTMLElement | null;
    if (!el || !list) return;
    el.focus({ preventScroll: true });
    const y = BOX + i * VALUE;
    list.scrollTop = Math.max(y + VALUE + BOX - list.clientHeight, Math.min(y - BOX, list.scrollTop));
  };
  // In the middle of a long list, where there is more both ways.
  useLayoutEffect(() => { box.current.scrollTop = BOX + (at + 0.5) * VALUE - box.current.clientHeight / 2; go(at); }, []);
  // Opened while its row is still moving, it goes along until that rests.
  useLayoutEffect(() => {
    const win = box.current.ownerDocument.defaultView ?? window;
    let frame = 0, last = NaN, rest = 0;
    const step = () => {
      const top = place();
      rest = Math.abs(top - last) < 0.5 ? rest + 1 : 0;
      last = top;
      if (box.current) box.current.style.top = `${top}px`;
      if (rest < 20) frame = win.requestAnimationFrame(step);
    };
    step();
    return () => win.cancelAnimationFrame(frame);
  }, []);
  return (
    <Focusable noFocusRing flow-children="vertical" ref={box} role="group" aria-label={o.name} className={`cs-vals${out ? ' cs-out' : ''}`}
      onButtonDown={(e: any) => {
        const b = e?.detail?.button;
        if (b === GamepadButton.DIR_UP || b === GamepadButton.DIR_DOWN) go(at + (b === GamepadButton.DIR_UP ? -1 : 1));
        else if (![GamepadButton.DIR_LEFT, GamepadButton.DIR_RIGHT, GamepadButton.BUMPER_LEFT, GamepadButton.BUMPER_RIGHT].includes(b)) return;
        e.stopPropagation?.();
      }}>
      {o.values.map((v, i) => {
        const normal = v.value === o.default, label = shown(o, v.value);
        return (
          <Focusable key={v.value} noFocusRing ref={(el: any) => { els.current[i] = el; }} className={`cs-val${i === at ? ' cs-val-hot' : ''}`}
            aria-label={normal ? `${label}, ${t('ingame.coreDefaultTag')}` : label} aria-current={v.value === chosen ? 'true' : undefined}
            onActivate={() => onPick(v.value)} onOKActionDescription={t('ingame.coreChoose')}
            onCancelButton={(e: any) => { e?.stopPropagation?.(); onClose(); }} onCancelActionDescription={t('common.back')}
            onFocus={() => setAt(i)} onMouseEnter={() => setAt(i)}>
            <s>{v.value === chosen && <FaCheck size={13} />}</s><span>{label}</span>{normal && <em>{t('ingame.coreDefaultTag')}</em>}
          </Focusable>
        );
      })}
    </Focusable>
  );
}

/** What leaving the list asks about: each change, and what it was. */
export function CoreChanges({ options, chosen }: { options: CoreSetting[]; chosen: Record<string, string> }) {
  const changed = options.filter((o) => chosen[o.key] !== o.was), more = changed.length - 4;
  return (
    <div className="cs-ch">
      {changed.slice(0, 4).map((o) => <p key={o.key}><i />{o.name} <b>{shown(o, chosen[o.key])}</b> <u>{t('ingame.coreWas', { value: shown(o, o.was) })}</u></p>)}
      {more > 0 && <p className="cs-more">{t('ingame.coreMore', { count: more })}</p>}
    </div>
  );
}

/** The same for a screen reader. */
export function changesText(options: CoreSetting[], chosen: Record<string, string>): string {
  const changed = options.filter((o) => chosen[o.key] !== o.was), more = changed.length - 4;
  return [...changed.slice(0, 4).map((o) => `${o.name}, ${shown(o, chosen[o.key])}, ${t('ingame.coreWas', { value: shown(o, o.was) })}.`),
    more > 0 && t('ingame.coreMore', { count: more })].filter(Boolean).join(' ');
}

/** `count`: how many differ from what the game runs with. */
export function CoreSettingsList({ emulator, settings, chosen, count, onChoose, onApply, onBack, focusRef }: {
  emulator?: boolean; settings: CoreSettings; chosen: Record<string, string>; count: number;
  onChoose: (values: Record<string, string>) => void; onApply: () => void; onBack: () => void; focusRef: (id: string) => (el: any) => void;
}) {
  const sections = settings.sections ?? [];
  const rows = sections.flatMap((s, si) => s.options.map((o) => ({ o, si })));
  const [at, setAt] = useState(0);
  const els = useRef<any[]>([]);
  const list = useRef<any>(null), tabs = useRef<any[]>([]), stop = useRef(() => {}), jumped = useRef(false), said = useRef('');
  const [mark, setMark] = useState<{ top: number; height: number } | null>(null);
  // The last one changed and which way, for its value to come in from there.
  const [turned, setTurned] = useState<{ key: string; by: number } | null>(null);
  const here = rows[Math.min(at, rows.length - 1)];
  // Below the last setting: the row that resets them all.
  const onReset = at >= rows.length;
  const odd = rows.filter(({ o }) => chosen[o.key] !== o.default);
  // The row whose values are shown; `out` while they fade away.
  const [values, setValues] = useState<{ at: number; out?: boolean } | null>(null);
  const whole = useRef<any>(null), fading = useRef<any>(0);

  const startsSection = (i: number) => i < rows.length && sections.length > 1 && (!i || rows[i - 1].si !== rows[i].si);

  useLayoutEffect(() => {
    const el = tabs.current[here.si];
    if (el) setMark({ top: el.offsetTop, height: el.offsetHeight });
  }, [here.si]);
  useEffect(() => () => { stop.current(); clearTimeout(fading.current); }, []);

  const place = (i: number) => {
    const row = els.current[i], n = rows[i].o.values.length;
    if (!row || !whole.current) return 0;
    // Unscaled: the menu may be zoomed. Kept inside the list's own height.
    const high = Math.min(n, FIT) * VALUE + 2 * BOX;
    const y = row.offsetTop - list.current.offsetTop - list.current.scrollTop + 10;
    return Math.max(0, Math.min(y, whole.current.offsetHeight - high));
  };
  const show = (i: number) => {
    if (rows[i].o.values.length < 2 || !els.current[i] || !whole.current) return;
    clearTimeout(fading.current);
    setValues({ at: i });
  };
  const hide = () => {
    if (!values || values.out) return;
    clearTimeout(fading.current);
    setValues({ ...values, out: true });
    fading.current = setTimeout(() => setValues(null), 140);
    go(values.at);
  };
  const pick = (o: CoreSetting, value: string) => {
    const index = (x: string) => o.values.findIndex((v) => v.value === x);
    if (value !== chosen[o.key]) { setTurned({ key: o.key, by: index(value) - index(chosen[o.key]) }); onChoose({ [o.key]: value }); }
    hide();
  };

  const move = (o: CoreSetting, by: number) => {
    const i = o.values.findIndex((v) => v.value === chosen[o.key]);
    setTurned({ key: o.key, by });
    onChoose({ [o.key]: o.values[(i + by + o.values.length) % o.values.length].value });
  };
  const reset = (o: CoreSetting) => { setTurned({ key: o.key, by: -1 }); onChoose({ [o.key]: o.default }); };
  const resetAll = () => { setTurned(null); onChoose(Object.fromEntries(odd.map(({ o }) => [o.key, o.default]))); };
  const watch = (el: HTMLElement, head: boolean) => {
    stop.current();
    if (list.current) stop.current = follow(list.current, el, head, jumped.current);
    jumped.current = false;
  };
  // The line with the default makes its row taller.
  useEffect(() => { if (turned && els.current[at]) watch(els.current[at], startsSection(at)); }, [chosen]);
  // Without the browser's own scrolling, which is there at once.
  const go = (i: number) => els.current[i]?.focus?.({ preventScroll: true });
  const jump = (si: number) => {
    const i = rows.findIndex((r) => r.si === si);
    if (i >= 0) { jumped.current = true; go(i); }
  };
  const onButton = (e: any) => {
    const b = e?.detail?.button;
    if (b === GamepadButton.DIR_LEFT || b === GamepadButton.DIR_RIGHT) { if (!onReset) move(here.o, b === GamepadButton.DIR_LEFT ? -1 : 1); }
    else if (b === GamepadButton.BUMPER_LEFT || b === GamepadButton.BUMPER_RIGHT) jump(here.si + (b === GamepadButton.BUMPER_LEFT ? -1 : 1));
    // Row by row from here: the shell goes by what is in view, and the next one
    // may still be scrolling in. The list is left with Back alone.
    else if (b === GamepadButton.DIR_UP || b === GamepadButton.DIR_DOWN) go(at + (b === GamepadButton.DIR_UP ? -1 : 1));
    else return;
    e.stopPropagation?.();
  };

  const unused = count ? t('ingame.coreUnused', { count }) : '';
  // Still there while it fades out.
  if (unused) said.current = unused;
  const resetHint = t(odd.length ? 'ingame.coreResetAllHint' : 'ingame.coreAllDefault', { core: settings.core });
  const leave = {
    onCancelButton: (e: any) => { e?.stopPropagation?.(); onBack(); },
    onCancelActionDescription: t('common.back'),
  };

  return (
    <div className={`ig-sec cs${values && !values.out ? ' cs-dim' : ''}`} ref={whole}>
      <div className="cs-t">
        <div className="cs-h">{t(emulator ? 'ingame.emulatorSettings' : 'ingame.coreSettings')}<span>{settings.core}</span></div>
        {sections.length > 1 && <div className="cs-tabs">
          {mark && <div className="cs-mark" style={mark} />}
          {sections.map((s, si) => (
            <div key={si} ref={(el) => { tabs.current[si] = el; }} className={`cs-c${here.si === si ? ' cs-on' : ''}`} onClick={() => jump(si)}>{s.name || t('ingame.coreGeneral')}</div>
          ))}
        </div>}
        {sections.length > 1 && <div className="cs-k"><Bumper label="L1" /><Bumper label="R1" />{t('ingame.coreSection')}</div>}
        <div className={`cs-a${count ? ' cs-up' : ''}`} onClick={count ? onApply : undefined} aria-hidden><i />{said.current}</div>
        <div role="status" className="cs-sr">{unused}</div>
      </div>
      <Focusable noFocusRing flow-children="vertical" ref={list} className="cs-l" onButtonDown={onButton}>
        {sections.map((section, si) => {
          const name = section.name || t('ingame.coreGeneral');
          // A named group: a screen reader says the section on entering it.
          return <div key={si} role="group" aria-label={name} className="cs-g">
            {sections.length > 1 && <div className="cs-s" aria-hidden>{name}</div>}
            {rows.map(({ o, si: own }, i) => {
              if (own !== si) return null;
              const hot = i === at, value = shown(o, chosen[o.key]), differs = chosen[o.key] !== o.default;
              const normal = t('ingame.coreDefaultIs', { value: shown(o, o.default) });
              const arrow = (by: number, sign: string) => (
                <b aria-hidden onClick={(e: any) => { e.stopPropagation(); move(o, by); }}>{sign}</b>
              );
              return (
                <Focusable key={o.key} noFocusRing ref={(el: any) => { els.current[i] = el; if (i === 0) focusRef('core0')(el); if (hot) focusRef('coreAt')(el); }}
                  className={`cs-r${hot ? ' cs-hot' : ''}`} aria-label={`${o.name}, ${value}`}
                  aria-description={[o.info, differs && normal].filter(Boolean).join(' ') || undefined}
                  onActivate={() => show(i)}
                  onOKActionDescription={o.values.length > 1 ? t('ingame.coreValues') : null as any}
                  onSecondaryButton={(e: any) => { e?.stopPropagation?.(); if (differs) reset(o); }}
                  onSecondaryActionDescription={differs ? t('ingame.coreDefault') : undefined} {...leave}
                  onFocus={(e: any) => { setAt(i); watch(e.currentTarget, startsSection(i)); }}
                  onMouseEnter={() => setAt(i)}>
                  <div className="cs-n">{o.name}
                    {o.info && <div className={`cs-i${hot ? ' cs-open' : ''}`} aria-hidden><div><span>{o.info}</span></div></div>}
                    <div className={`cs-i cs-d${hot && differs ? ' cs-open' : ''}`} aria-hidden><div><span>{normal}</span></div></div>
                  </div>
                  <div className="cs-w"><div className="cs-v">{chosen[o.key] !== o.was && <i />}{arrow(-1, '‹')}<em key={value} className={turned?.key === o.key ? (turned.by < 0 ? 'cs-left' : 'cs-right') : undefined}>{value}</em>{arrow(1, '›')}</div>
                    <div className="cs-long" aria-hidden>{widest(o).map((v) => <div key={v}>{v}</div>)}</div></div>
                </Focusable>
              );
            })}
          </div>;
        })}
        <div className="cs-g">
          <div className="cs-s" aria-hidden>{t('ingame.coreReset')}</div>
          <Focusable noFocusRing ref={(el: any) => { els.current[rows.length] = el; if (onReset) focusRef('coreAt')(el); }}
            className={`cs-r${onReset ? ' cs-hot' : ''}${odd.length ? '' : ' cs-off'}`} aria-label={t('ingame.coreResetAll')} aria-description={resetHint}
            onActivate={() => { if (odd.length) resetAll(); }}
            onOKActionDescription={odd.length ? t('ingame.coreReset') : null as any} {...leave}
            onFocus={(e: any) => { setAt(rows.length); watch(e.currentTarget, false); }}
            onMouseEnter={() => setAt(rows.length)}>
            <div className="cs-n">{t('ingame.coreResetAll')}<div className={`cs-i${onReset ? ' cs-open' : ''}`} aria-hidden><div><span>{resetHint}</span></div></div></div>
          </Focusable>
        </div>
      </Focusable>
      {values && !values.out && <div className="cs-veil" onClick={hide} />}
      {values && <Values key={values.at} o={rows[values.at].o} chosen={chosen[rows[values.at].o.key]} place={() => place(values.at)} out={!!values.out}
        onPick={(v) => pick(rows[values.at].o, v)} onClose={hide} />}
    </div>
  );
}

export const CORE_SETTINGS_CSS = `
.cs { gap: 26px; height: 436px; animation: igTile 0.38s cubic-bezier(0.22,1,0.36,1) both; }
.cs-t { width: 236px; flex: none; display: flex; flex-direction: column; gap: 4px; overflow: hidden; }
.cs-h { font-size: 22px; font-weight: 700; margin: 2px 0 18px 14px; }
.cs-h span, .cs-q span { display: block; font-size: 14px; font-weight: 400; color: rgba(255,255,255,0.7); margin-top: 5px; line-height: 1.35; }
.cs-c { padding: 12px 14px; border-radius: 10px; font-size: 15px; font-weight: 600; color: rgba(255,255,255,0.88); background: rgba(255,255,255,0.07); cursor: pointer; transition: color 0.15s ease; }
.cs-on { color: #fff; }
.cs-tabs { position: relative; display: flex; flex-direction: column; gap: 4px; }
.cs-mark { position: absolute; left: 0; right: 0; border-radius: 10px; background: rgba(255,255,255,0.18); box-shadow: inset 4px 0 0 #8b74e8; pointer-events: none; transition: top 0.28s cubic-bezier(0.22,1,0.36,1), height 0.28s cubic-bezier(0.22,1,0.36,1); }
.cs-k { display: flex; align-items: center; gap: 6px; margin: 12px 0 0 2px; font-size: 13px; color: rgba(255,255,255,0.75); } .cs-k > :nth-child(2) { margin-right: 4px; }
.cs-s { flex: none; display: flex; align-items: center; gap: 14px; font-size: 14px; font-weight: 700; padding: 16px 4px 4px; } .cs-g:first-child > .cs-s { padding-top: 2px; }
.cs-g { display: contents; }
.cs-a { display: flex; align-items: center; gap: 9px; margin-top: 12px; padding: 10px 14px; border-radius: 10px; font-size: 14px; font-weight: 600; color: #fff; opacity: 0; transition: opacity 0.2s ease, background 0.15s ease; }
.cs-up { opacity: 1; cursor: pointer; } .cs-up:hover { background: rgba(255,255,255,0.14); }
.cs-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.cs-a i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #b7a6ff; }
.cs-s::after { content: ''; flex: 1; height: 1px; background: rgba(255,255,255,0.2); }
/* The bottom fades out, so a row is scrolled clear of it. */
.cs-l { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; scrollbar-width: none; padding: 4px 4px 40px; margin: -4px;
  -webkit-mask-image: linear-gradient(#000 91%, transparent); mask-image: linear-gradient(#000 91%, transparent); }
.cs-l::-webkit-scrollbar { display: none; }
.cs-r { min-height: 56px; box-sizing: border-box; padding: 18px 20px; border-radius: 12px; background: rgba(255,255,255,0.11); display: flex; align-items: center; font-size: 16px; font-weight: 600; flex: none; cursor: pointer; outline: none;
  transition: background 0.2s ease, box-shadow 0.2s ease, opacity 0.2s ease; }
.cs-dim .cs-r:not(.cs-hot), .cs-dim .cs-s { opacity: 0.45; } .cs-s { transition: opacity 0.2s ease; }
.cs-hot { background: rgba(255,255,255,0.2); box-shadow: 0 0 0 2px #8b74e8; }
.cs-n { flex: 1; min-width: 0; line-height: 20px; padding-right: 20px; }
.cs-i { display: grid; grid-template-rows: 0fr; opacity: 0; transition: grid-template-rows ${EASE}, opacity 0.15s ease; } .cs-i > div { min-height: 0; overflow: hidden; }
.cs-open { grid-template-rows: 1fr; opacity: 1; transition: grid-template-rows ${EASE}, opacity 0.24s ease; }
.cs-n span { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 4; overflow: hidden; font-size: 13.5px; font-weight: 400; line-height: 1.35; color: rgba(255,255,255,0.75); margin-top: 4px; }
.cs-d span { color: #cfc3ff; font-weight: 600; } .cs-off .cs-n { opacity: 0.75; }
.cs-r i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #b7a6ff; margin-right: 14px; }
.cs-w { flex: none; max-width: 45%; min-width: 0; } .cs-long { height: 0; overflow: hidden; visibility: hidden; padding: 0 24px 0 46px; font-weight: 600; white-space: nowrap; }
.cs-v { display: flex; align-items: center; justify-content: flex-end; transition: color 0.2s ease; color: rgba(255,255,255,0.75); font-weight: 500; }
.cs-v em { font-style: normal; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cs-right { animation: csRight 0.2s cubic-bezier(0.22,1,0.36,1); } .cs-left { animation: csLeft 0.2s cubic-bezier(0.22,1,0.36,1); }
@keyframes csRight { from { opacity: 0; transform: translateX(12px); } } @keyframes csLeft { from { opacity: 0; transform: translateX(-12px); } }
.cs-hot .cs-v { color: #fff; font-weight: 600; } .cs-v b { width: 0; opacity: 0; pointer-events: none; font-size: 24px; line-height: 1; margin-top: -3px; text-align: right; transition: width 0.24s cubic-bezier(0.22,1,0.36,1), opacity 0.2s ease; }
.cs-v b:last-child { display: flex; justify-content: flex-end; } .cs-hot .cs-v b { width: 24px; opacity: 0.8; pointer-events: auto; } .cs-hot .cs-v b:first-of-type { text-align: left; }
.cs-veil { position: absolute; inset: 0; }
.cs-vals { position: absolute; right: 16px; min-width: 270px; max-width: 60%; max-height: ${FIT * VALUE + 2 * BOX}px; box-sizing: border-box; padding: ${BOX}px; overflow-y: auto; scrollbar-width: none; border-radius: 14px; background: #26262e; outline: none;
  box-shadow: 0 18px 50px rgba(0,0,0,0.6), 0 0 0 1px rgba(255,255,255,0.12); transform-origin: top right; animation: csVals 0.2s cubic-bezier(0.22,1,0.36,1); }
.cs-vals::-webkit-scrollbar { display: none; }
@keyframes csVals { from { opacity: 0; transform: translateY(-6px) scale(0.97); } }
.cs-out { opacity: 0; transform: translateY(-4px) scale(0.98); pointer-events: none; transition: opacity 0.14s ease, transform 0.14s ease; }
.cs-val { display: flex; align-items: center; gap: 12px; height: ${VALUE}px; box-sizing: border-box; padding: 0 14px; border-radius: 9px; font-size: 16px; font-weight: 600; color: rgba(255,255,255,0.82); cursor: pointer; outline: none; transition: background 0.15s ease, box-shadow 0.15s ease; }
.cs-val-hot { background: rgba(255,255,255,0.2); box-shadow: 0 0 0 2px #8b74e8; color: #fff; }
.cs-val s { flex: none; width: 14px; display: flex; color: #b7a6ff; text-decoration: none; } .cs-val span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cs-val em { margin-left: auto; padding-left: 14px; font-style: normal; font-size: 13px; color: #cfc3ff; }
.cs-q { font-size: 22px; font-weight: 700; }
.cs-ch { display: flex; flex-direction: column; gap: 8px; margin-top: -4px; font-size: 16px; line-height: 20px; color: rgba(255,255,255,0.75); } .cs-ch p { margin: 0; display: flex; align-items: center; gap: 10px; }
.cs-ch i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #b7a6ff; } .cs-ch b { color: #fff; font-weight: 600; } .cs-ch u { text-decoration: none; color: rgba(255,255,255,0.55); } .cs-more { padding-left: 18px; }
.cs-ask { flex-direction: column; gap: 18px; } .cs-tiles { display: flex; gap: 14px; }
.cs-tiles > .ig-tile-in { flex: 1; display: flex; } .cs-tiles .ig-choice { flex: 1; width: auto; }
@media (prefers-reduced-motion: reduce) { .cs-mark, .cs-r, .cs-i, .cs-open, .cs-a, .cs-v b { transition: none; } .cs-right, .cs-left, .cs-vals { animation: none; } .cs-out { transition: none; } }
`;
