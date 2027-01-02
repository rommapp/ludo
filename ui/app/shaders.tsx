// RetroArch's shaders in the in-game menu: a row of looks, each shown on the
// player's own paused game. The one the focus is on also takes the place of the
// game's picture behind the menu.
//
// RetroArch does the drawing, one at a time, so the pictures come in one by one.
// The ones that take it seconds wait to be asked for.
import { useEffect, useRef, useState } from "react";
import { host, Focusable, GamepadButton, type HostPad } from "@ludo/host";
import { FaCheck } from "react-icons/fa";
import { t } from "./i18n";
import { ingameShowShader, type ShaderPicture, type Shaders } from "./rpc";
import { V2 } from "./theme";

// What is printed on the button that is X on an Xbox controller.
const X_ON: Record<HostPad['kind'], string> = { xbox: 'X', deck: 'X', ps5: '□', ps4: '□', switch: 'Y' };
const name = (id: string) => t(`ingame.shader.${id}` as any);
const hint = (id: string) => t(`ingame.shader.${id}Hint` as any);

const WIDTH = 177, HEIGHT = WIDTH * 9 / 16;

// A piece of the picture, pixel for pixel: made smaller, a screen's fine lines
// turn into bands and waves that the shader doesn't have.
function piece(size: [number, number] | null, spot: [number, number], el: HTMLElement | null): any {
  if (!size) return undefined;
  const px = ((el?.ownerDocument.defaultView ?? window).devicePixelRatio || 1) * ((el as any)?.currentCSSZoom || 1);
  const at = (own: number, room: number, part: number) => -Math.round(Math.min(Math.max(0, own * part - room * px / 2), Math.max(0, own - room * px))) / px;
  return { position: 'absolute', width: size[0] / px, height: size[1] / px, maxWidth: 'none',
    left: at(size[0], WIDTH, spot[0]), top: at(size[1], HEIGHT, spot[1]) };
}

/** RetroArch draws its pause sign in the corner of the picture, a square of
 *  about a ninth of its height: cut out, the game as it was shows there. */
export function withoutPause(size: [number, number] | null): string | undefined {
  if (!size) return undefined;
  const h = 12.5, w = h * size[1] / size[0];
  return `polygon(0 0, ${100 - w}% 0, ${100 - w}% ${h}%, 100% ${h}%, 100% 100%, 0 100%)`;
}

export function ShaderRow({ found, inUse, pictures, onPicture, onShow, onUse, onPeek, onBack, onButtonDown, focusRef }: {
  found: Shaders; inUse: string;
  /** Kept by the menu: the game stands still, so they hold until it goes on. */
  pictures: Record<string, ShaderPicture>; onPicture: (id: string, p: ShaderPicture) => void;
  /** The one to show behind the menu; null for the game as it is. */
  onShow: (id: string | null) => void;
  onUse: (id: string) => void; onPeek: (on: boolean) => void; onBack: () => void;
  onButtonDown: (e: any) => void; focusRef: (id: string) => (el: any) => void;
}) {
  const list = found.shaders ?? [];
  const [hot, setHot] = useState('');
  const [loading, setLoading] = useState('');
  const [failed, setFailed] = useState<Record<string, boolean>>({});
  const wanted = useRef<string[]>([]);      // heavy ones asked for
  const have = useRef(pictures);
  have.current = pictures;
  const row = useRef<HTMLDivElement | null>(null);
  const wake = useRef<() => void>(() => {});

  useEffect(() => {
    let on = true;
    const done = new Set<string>();
    (async () => {
      while (on) {
        const waiting = (id: string) => !have.current[id] && !done.has(id);
        const next = wanted.current.find(waiting) ?? list.find((s) => !s.heavy && waiting(s.id))?.id;
        if (!next) { await new Promise<void>((r) => { wake.current = r; }); continue; }
        setLoading(next);
        let r: any = null;
        try { r = await ingameShowShader(next); } catch { /* left without a picture */ }
        if (!on) return;
        done.add(next);
        setLoading('');
        if (r?.success && r.picture) onPicture(next, { picture: r.picture, size: r.size ?? null });
        else setFailed((f) => ({ ...f, [next]: true }));
      }
    })();
    return () => { on = false; wake.current(); };
  }, []);

  useEffect(() => { onShow(hot && pictures[hot] ? hot : null); }, [hot, pictures]);
  useEffect(() => () => { onShow(null); onPeek(false); }, []);

  // X, as it is on the controller in hand. On a keyboard the legend tells.
  const [x, setX] = useState('');
  useEffect(() => {
    let on = true;
    void Promise.resolve(host.ingame?.pad?.()).then((p) => { if (on) setX(p ? X_ON[p.kind] : ''); }, () => { /* none drawn */ });
    return () => { on = false; };
  }, []);

  const peek = useRef(false);
  const setPeek = (on: boolean) => { if (peek.current !== on) { peek.current = on; onPeek(on); } };
  // Held on a keyboard: its release comes to no Focusable. A mouse has clicked
  // and let go already, so the next thing it does brings the menu back.
  useEffect(() => {
    const off = () => setPeek(false);
    const win = (host.uiDocument() ?? document).defaultView ?? window;
    for (const e of ['keyup', 'mousedown', 'blur']) win.addEventListener(e, off, true);
    return () => { for (const e of ['keyup', 'mousedown', 'blur']) win.removeEventListener(e, off, true); };
  }, []);

  return (
    <div className="ig-sec sh" ref={row}>
      <div className="sh-h">{t('ingame.shaders')}<span>{t('ingame.shadersFor', { console: found.console })}</span></div>
      <Focusable noFocusRing flow-children="horizontal" className="sh-r"
        onWheel={(e: any) => { if (!e.deltaX) e.currentTarget.scrollLeft += e.deltaY; }}
        onButtonDown={(e: any) => { if (peek.current && e?.detail?.button !== GamepadButton.OPTIONS) setPeek(false); onButtonDown(e); }}
        onButtonUp={(e: any) => { if (e?.detail?.button === GamepadButton.OPTIONS) setPeek(false); }}
        onOptionsButton={(e: any) => { e?.stopPropagation?.(); setPeek(true); }}
        onOptionsActionDescription={t('ingame.shaderPeek')}>
        {list.map(({ id, heavy }, i) => {
          const shown = pictures[id], used = id === inUse;
          const asks = heavy && !shown && !failed[id] && loading !== id && !wanted.current.includes(id);
          const busy = !shown && !failed[id] && !asks;
          const ask = () => { if (!asks) return; wanted.current.push(id); setLoading((l) => l || id); wake.current(); };
          return (
            <div key={id} className="ig-tile-in sh-in" style={{ '--i': Math.min(i, 6) } as any}>
              <Focusable noFocusRing ref={focusRef(`shader${i}`)} className={`ig-card${hot === id ? ' ig-hot' : ''}`}
                data-shader={id} aria-label={name(id)} aria-description={used ? t('ingame.shaderInUse') : hint(id)} aria-pressed={used}
                onActivate={() => onUse(id)} onOKActionDescription={t('ingame.shaderUse')}
                onSecondaryButton={(e: any) => { e?.stopPropagation?.(); ask(); }}
                onSecondaryActionDescription={asks ? t('ingame.shaderPreview') : undefined}
                onCancelButton={(e: any) => { e?.stopPropagation?.(); onBack(); }} onCancelActionDescription={t('common.back')}
                onFocus={(e: any) => { setHot(id); try { e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' }); } catch { /* gone */ } }}
                onMouseEnter={() => setHot(id)}>
                <div className="sh-p">
                  {shown ? <img src={shown.picture} style={piece(shown.size, found.spot ?? [0.5, 0.5], row.current)} alt="" />
                    : <div className="sh-no">{busy ? <><span className="ig-spin" />{heavy && t('ingame.shaderLoading')}</> : asks ? <>{x && <div className="sh-x">{x}</div>}{t('ingame.shaderPreview')}</> : null}</div>}
                  {used && <div className="sh-on"><FaCheck size={11} /></div>}
                </div>
                <div className="ig-cap">{name(id)}<span>{used ? t('ingame.shaderInUse') : hint(id)}</span></div>
              </Focusable>
            </div>
          );
        })}
      </Focusable>
    </div>
  );
}

export const SHADERS_CSS = `
.sh { flex-direction: column; gap: 14px; }
.sh-h { align-self: flex-start; font-size: 18px; font-weight: 700; padding: 8px 16px; border-radius: 10px; background: rgba(12,12,20,0.72); }
.sh-h span { font-size: 14px; font-weight: 400; color: rgba(255,255,255,0.85); margin-left: 12px; }
/* From one edge of the screen to the other, fading out there. The first and the
   last rest clear of the fade, and the next one over is always partly in view. */
.sh-r { --sh-edge: 70px; align-self: stretch; display: flex; gap: 14px; overflow-x: auto; scrollbar-width: none;
  margin: -24px calc(-1 * var(--sh-edge)); padding: 24px var(--sh-edge); scroll-padding-inline: 170px;
  -webkit-mask-image: linear-gradient(90deg, transparent, #000 var(--sh-edge), #000 calc(100% - var(--sh-edge)), transparent);
  mask-image: linear-gradient(90deg, transparent, #000 var(--sh-edge), #000 calc(100% - var(--sh-edge)), transparent); }
.sh-in { flex: 0 0 ${WIDTH}px; }
.sh-p { position: relative; overflow: hidden; aspect-ratio: 16/9; }
.ig-card .sh-p img { aspect-ratio: auto; object-fit: fill; }
.ig-card .sh-p img:not([style]) { aspect-ratio: 16/9; object-fit: cover; }
.sh-no { aspect-ratio: 16/9; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; font-size: 12.5px; color: rgba(255,255,255,0.8); background: rgba(0,0,0,0.28); }
.sh-x { width: 24px; height: 24px; border-radius: 50%; background: rgba(255,255,255,0.18); display: grid; place-items: center; font-weight: 800; font-size: 13px; color: #fff; }
.sh-on { position: absolute; right: 8px; top: 8px; width: 22px; height: 22px; border-radius: 50%; background: ${V2.brand}; color: #fff; display: grid; place-items: center; }
/* Held: the picture alone. */
.ig-ui, .ig-back { transition: opacity 0.16s ease, visibility 0s 0.16s; }
.ig-peek .ig-ui, .ig-peek .ig-back { opacity: 0; }
body.ig-peeking.ig-up .desk-legend { opacity: 0; }
.ig-game.ig-look { -webkit-mask-image: linear-gradient(#000 92%, transparent 95%); mask-image: linear-gradient(#000 92%, transparent 95%); }
`;
