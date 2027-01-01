// "Hold both sticks in to open the menu": shown once, between Play and the
// first game that has the in-game menu. Nothing else says the menu is there.
//
// Back leaves the game unstarted and the screen for the next time; only Start
// game is having seen it. A start from Steam doesn't come through here.
import { useEffect, useMemo, useRef, useState } from "react";
import { host, Focusable, GamepadButton, ModalRoot, showModal, type HostPad } from "@ludo/host";
import { FaFolderOpen, FaPlay, FaRedoAlt, FaRegSave, FaSignOutAlt } from "react-icons/fa";
import { peekDetail, storeDetail } from "./detailcache";
import { V2_FOCUS_STYLE } from "./focus";
import { t } from "./i18n";
import { MenuButtonsModal, STICKS, buttonsText, sameButtons, saveMenuButtons } from "./ingameButtons";
import { MODAL_SCRIM_INSET } from "./kit";
import { GameCover, ScreenshotArt } from "./media";
import type { PadArt } from "./padArt";
import { getGameDetail, ingameIntro, ingameIntroSeen, type InGameIntro } from "./rpc";
import { _forceGamepadFocus } from "./shell";
import { V2 } from "./theme";

let _asking = false;

/** Show it if this is the time. False when the player went back instead. */
export async function introBeforeLaunch(romId: number, name: string, siblingRomId: number | null): Promise<boolean> {
  if (!host.ingame || host.launcher.sessionRunning()) return true;
  if (_asking) return false;                    // Play pressed twice
  _asking = true;
  try {
    // The menu needs a controller; the desktop shell notes having seen one.
    if (host.ingame.capture && !localStorage.getItem('romm.lastPadFamily')) return true;
    // Without its tile the plugin's games have no menu.
    if (host.launcher.available && !await host.launcher.hasTile()) return true;
    const info = await ingameIntro(romId, siblingRomId);
    if (!info?.show) return true;
    const [pad = { kind: 'xbox', faces: 'sewn' }, { PAD_ART }] = await Promise.all([host.ingame.pad?.(), import('./padArt')]);
    const drawn: Drawn = { pad, art: PAD_ART[pad.kind] };
    const start = await new Promise<boolean>((resolve) => {
      showModal(<IntroModal romId={romId} name={name} info={info} drawn={drawn} onAnswer={resolve} />);
    });
    if (start) await ingameIntroSeen();
    return start;
  } catch { return true; } finally { _asking = false; }     // never in the way of a game
}

// ── The controller ──────────────────────────────────────────────────────────

// The drawings are a good part of the app's size: only read for this.
type Drawn = { pad: HostPad; art: PadArt };
// What is printed on the face buttons, by side.
const PRINTED: Record<string, Record<string, string>> = {
  ps: { s: '✕', e: '○', w: '□', n: '△' }, switch: { s: 'B', e: 'A', w: 'Y', n: 'X' }, xbox: { s: 'A', e: 'B', w: 'X', n: 'Y' },
};
// As wide as they look equally large, in em.
const WIDE: Record<HostPad['kind'], number> = { xbox: 28, ps5: 29.4, ps4: 29.4, switch: 26, deck: 32 };
const sideOf = (pad: HostPad, button: string) => pad.faces['abxy'.indexOf(button)];

function Pad({ lit, drawn: { pad, art } }: { lit: string[]; drawn: Drawn }) {
  const html = useMemo(() => art.art.replace(/<[^>]* data-b="(\w+)"[^>]*>/g, (tag, at) => {
    const name = lit.find((b) => (b.length === 1 ? sideOf(pad, b) : b) === at);
    return name ? tag.replace(/^<\w+/, `$& data-lit="${name}"`) : tag;
  }), [art, pad, lit.join()]);
  const stick = (id: string) => {
    const [x, y, r, bx = x, by = y, br = r * 1.3] = art.at[id];
    return (
      <g key={id} data-lit={id}>
        <circle className="ii-halo" cx={bx} cy={by} r={br} />
        <g className="ii-press" style={{ transformOrigin: `${x}px ${y}px` }}>
          <circle className="ii-cap" cx={x} cy={y} r={r} strokeWidth={r * 0.07} />
          <text x={x} y={y + r * 0.23} textAnchor="middle" fontSize={r * 0.66} fontWeight={700} fill="#fff">{id.toUpperCase()}</text>
        </g>
      </g>
    );
  };
  return (
    <svg className="ii-pad" data-pad={pad.kind} viewBox={art.box.join(' ')} style={{ width: `${WIDE[pad.kind]}em` }} aria-hidden="true">
      <g dangerouslySetInnerHTML={{ __html: html }} />
      {lit.filter((b) => b === 'l3' || b === 'r3').map(stick)}
    </svg>
  );
}

// ── What it opens ───────────────────────────────────────────────────────────

function Preview({ romId, name, info, open }: { romId: number; name: string; info: InGameIntro; open: boolean }) {
  // One of the game's own pictures, once there is one; its cover until then.
  const [shot, setShot] = useState<string | null>(peekDetail(romId)?.screenshots?.[0] ?? null);
  const [shotUp, setShotUp] = useState(false);
  useEffect(() => {
    if (peekDetail(romId)) return;
    let on = true;
    getGameDetail(romId).then((r) => {
      if (!r?.success) return;
      storeDetail(romId, r);
      if (on) setShot(r.screenshots?.[0] ?? null);
    }).catch(() => { /* the cover does */ });
    return () => { on = false; };
  }, [romId]);
  const picture = (
    <>
      <div className="ii-art"><GameCover romId={romId} hasCover radius="0px" /></div>
      {shot && <div className="ii-shot" style={{ opacity: shotUp ? 1 : 0 }}><ScreenshotArt path={shot} onLoaded={(u) => setShotUp(!!u)} /></div>}
    </>
  );
  const face = (icon: any, label: string, tone = '') => <div className={`ii-face ${tone}`}>{icon}<span>{label}</span></div>;
  return (
    <div className={`ii-screen${open ? '' : ' ii-still'}`} aria-hidden="true">
      <div className={shotUp ? undefined : 'ii-soft'}>{picture}</div>
      <div className="ii-dim"><div className="ii-blur">{picture}</div><div className="ii-shade" /></div>
      <div className="ii-menu">
        <div className="ii-title"><div className="ii-cover"><GameCover romId={romId} hasCover radius="0px" /></div>
          <div style={{ minWidth: 0 }}><div className="ii-name">{name}</div><div className="ii-sub">{t('ingame.paused')}</div></div></div>
        <div className={`ii-row${info.can_save ? '' : ' ii-ends'}`}>
          {face(<FaPlay />, t('ingame.continue'), 'ii-main')}
          {info.can_save && face(<FaRegSave />, t('ingame.save'))}
          {info.can_save && face(<FaFolderOpen />, t('ingame.load'))}
          {info.can_restart && face(<FaRedoAlt />, t('ingame.restart'))}
          {face(<FaSignOutAlt />, t('ingame.exit'), 'ii-exit')}
        </div>
      </div>
    </div>
  );
}

function Action({ icon, label, main, focusRef, onPress }: { icon?: any; label: string; main?: boolean; focusRef?: any; onPress: () => void }) {
  const [hot, setHot] = useState(false);
  return (
    <Focusable noFocusRing ref={focusRef} autoFocus={main} aria-label={label} onActivate={onPress} onClick={onPress}
      onFocus={() => setHot(true)} onBlur={() => setHot(false)} onMouseEnter={() => setHot(true)} onMouseLeave={() => setHot(false)}
      onOKActionDescription={label} className={`ii-act${main ? ' ii-go' : ''}${hot ? ' ii-hot' : ''}`}>{icon}{label}</Focusable>
  );
}

function IntroModal({ romId, name, info, drawn, onAnswer, closeModal }: {
  romId: number; name: string; info: InGameIntro; drawn: Drawn; onAnswer: (start: boolean) => void; closeModal?: () => void;
}) {
  const [buttons, setButtons] = useState(info.buttons ?? STICKS);
  const start = useRef<any>(null);
  useEffect(() => { const f = setTimeout(() => { if (start.current) _forceGamepadFocus(start.current); }, 60); return () => clearTimeout(f); }, []);
  const answer = (yes: boolean) => { closeModal?.(); onAnswer(yes); };
  const back = () => answer(false);
  const change = () => showModal(<MenuButtonsModal chosen={buttons}
    onPick={(b) => { void saveMenuButtons(b, buttons).then(setButtons); }} />);
  const on = buttons.length > 0;
  // By what is printed on this controller, as the drawing has it.
  const face = PRINTED[drawn.pad.kind.startsWith('ps') ? 'ps' : drawn.pad.kind] ?? PRINTED.xbox;
  const printed = Object.fromEntries([...'abxy'].map((b) => [b, face[sideOf(drawn.pad, b)]]));
  const says = !on ? t('ingameIntro.off') : sameButtons(buttons, STICKS) ? t('ingameIntro.sticks')
    : t('ingameIntro.buttons', { buttons: buttonsText(buttons, printed) });
  return (
    <ModalRoot aria-label={says} bHideCloseIcon onCancel={back} onEscKeypress={back}
      className="romm-modal-collapse" modalClassName="romm-modal-collapse">
      <Focusable noFocusRing className="romm-ui ii-root" onCancelButton={back}
        onButtonDown={(e: any) => { if (e?.detail?.button === GamepadButton.CANCEL) back(); }}
        style={{ position: 'fixed', inset: MODAL_SCRIM_INSET, zIndex: 9999 }}>
        <style>{V2_FOCUS_STYLE + CSS}</style>
        <div className="ii-behind"><GameCover romId={romId} hasCover radius="0px" /></div>
        <div className="ii-page">
          <div className="ii-game"><div className="ii-cover"><GameCover romId={romId} hasCover radius="0px" /></div>
            <div style={{ minWidth: 0 }}><div className="ii-name">{name}</div><div className="ii-sub">{t('ingameIntro.title')}</div></div></div>
          {/* Keyed, so both start over together for other buttons. */}
          <div className="ii-both" key={buttons.join()}><Pad lit={buttons} drawn={drawn} /><Preview romId={romId} name={name} info={info} open={on} /></div>
          <div className="ii-says" role="status">{says}</div>
          <div className="ii-does">{!on ? t('ingameIntro.offHint') : t(info.can_save ? 'ingameIntro.does' : 'ingameIntro.doesNoSave')}</div>
          <Focusable noFocusRing flow-children="horizontal" className="ii-acts">
            <Action main icon={<FaPlay />} label={t('ingameIntro.start')} focusRef={start} onPress={() => answer(true)} />
            <Action label={t('ingameIntro.change')} onPress={change} />
          </Focusable>
        </div>
      </Focusable>
    </ModalRoot>
  );
}

const EASE = 'cubic-bezier(0.22,1,0.36,1)';
// In em of a size taken from the screen: the Deck's page is a third smaller
// than its screen, a TV's far larger.
// The pictures behind are larger than their boxes: clip, as focus can scroll hidden.
const CSS = `
.romm-modal-collapse, .romm-modal-collapse > div { background: transparent !important; border: none !important; box-shadow: none !important; padding: 0 !important; }
/* Steam's own opening animation leaves a transform on its box, which would hold
   ours inside it: nothing would be left of a full screen. */
.romm-modal-collapse > div { animation: none !important; transform: none !important; }
.ii-root { container-type: size; overflow: clip; background: #07070f; color: ${V2.fg}; font-family: ${V2.font}; animation: iiFade 0.25s ease-out; }
@keyframes iiFade { from { opacity: 0; } to { opacity: 1; } }
.ii-behind { position: absolute; inset: -80px; filter: blur(48px) brightness(0.5); }
.ii-behind::after { content: ''; position: absolute; inset: 0; background: rgba(7,7,15,0.4); }
.ii-behind > *, .ii-art > *, .ii-cover > *, .ii-behind img, .ii-art img, .ii-cover img { width: 100% !important; height: 100% !important; aspect-ratio: auto !important; }
.ii-behind span, .ii-art span, .ii-cover span { display: none; }
.ii-page { position: absolute; inset: var(--basicui-header-height, 0px) 0 0; font-size: clamp(9px, min(1.25cqw, 2.1cqh), 30px); display: flex; flex-direction: column; align-items: center; justify-content: center; padding-top: 5em; box-sizing: border-box; }
.ii-game { position: absolute; left: 3em; top: 2.5em; right: 3em; display: flex; align-items: center; gap: 0.9em; }
.ii-game .ii-cover { width: 3.25em; height: 3.25em; } .ii-game .ii-name { font-size: 1.2em; } .ii-game .ii-sub { font-size: 0.82em; }
.ii-cover { flex: none; border-radius: 0.4em; overflow: hidden; }
.ii-name { font-weight: 700; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ii-sub { color: ${V2.fg2}; margin-top: 0.15em; }
.ii-both { display: flex; align-items: center; gap: 4em; }
.ii-pad { flex: none; height: auto; font-family: ${V2.font}; overflow: visible; }
.ii-press { animation: iiPress 5s ease infinite; } .ii-cap { animation: iiCap 5s ease infinite; }
.ii-pad [data-lit] .c, .ii-pad .c[data-lit] { animation: iiKey 5s ease infinite; } .ii-pad [data-lit] .s { fill: #fff; }
.ii-halo { fill: ${V2.brand}; fill-opacity: 0.5; animation: iiShow 5s ease infinite; }
@keyframes iiPress { 0%, 12% { transform: none; } 19%, 86% { transform: scale(0.93); } 93%, 100% { transform: none; } }
@keyframes iiKey { 0%, 12% { fill: #4a4370; } 19%, 86% { fill: ${V2.brand}; } 93%, 100% { fill: #4a4370; } }
@keyframes iiCap { 0%, 12% { fill: #4a4370; stroke: #6a5fa0; } 19%, 86% { fill: ${V2.brand}; stroke: #b7a6ff; } 93%, 100% { fill: #4a4370; stroke: #6a5fa0; } }
@keyframes iiShow { 0%, 12% { opacity: 0; } 20%, 86% { opacity: 1; } 93%, 100% { opacity: 0; } }
.ii-screen { position: relative; width: 33em; aspect-ratio: 16/9; border-radius: 0.75em; overflow: clip; background: #000; box-shadow: 0 0 0 1px rgba(255,255,255,0.16), 0 18px 50px rgba(0,0,0,0.5); }
.ii-art, .ii-shot { position: absolute; inset: 0; } .ii-shot { transition: opacity 0.3s ease; }
.ii-soft .ii-art { inset: -1.5em; filter: blur(0.3em); }
.ii-dim { position: absolute; inset: 0; animation: iiDim 5s ease infinite; }
.ii-blur { position: absolute; inset: -2em; filter: blur(0.8em) brightness(0.8); }
.ii-shade { position: absolute; inset: 0; background: linear-gradient(180deg, rgba(7,7,15,0.05) 30%, rgba(7,7,15,0.88)); }
.ii-menu { position: absolute; left: 1.4em; right: 1.4em; bottom: 1.4em; animation: iiRise 5s ${EASE} infinite; }
@keyframes iiDim { 0%, 26% { opacity: 0; } 33%, 86% { opacity: 1; } 94%, 100% { opacity: 0; } }
@keyframes iiRise { 0%, 26% { opacity: 0; transform: translateY(1em); } 36%, 86% { opacity: 1; transform: none; } 94%, 100% { opacity: 0; transform: translateY(1em); } }
.ii-still .ii-dim, .ii-still .ii-menu { animation: none; opacity: 0; }
.ii-title { display: flex; align-items: center; gap: 0.7em; margin-bottom: 0.95em; }
.ii-title .ii-cover { width: 2.4em; height: 2.4em; } .ii-title .ii-name { font-size: 0.94em; } .ii-title .ii-sub { font-size: 0.7em; }
.ii-row { display: flex; gap: 0.45em; } .ii-ends { justify-content: space-between; } .ii-ends > .ii-face { flex: 0 0 19%; }
.ii-face { flex: 1; min-width: 0; height: 3.15em; border-radius: 0.5em; background: rgba(255,255,255,0.13); display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 0.35em; }
.ii-face svg { font-size: 0.82em; } .ii-face span { font-size: 0.66em; font-weight: 600; white-space: nowrap; }
.ii-main { background: #fff; color: #111117; }
.ii-exit { color: ${V2.danger}; background: linear-gradient(rgba(255,80,80,0.12), rgba(255,80,80,0.12)), rgba(12,12,20,0.55); box-shadow: inset 0 0 0 1px rgba(255,80,80,0.4); }
.ii-says { font-size: 1.62em; font-weight: 700; margin-top: 1.7em; text-align: center; padding: 0 1em; }
.ii-does { font-size: 1em; color: ${V2.fg2}; margin-top: 0.6em; }
.ii-acts { display: flex; gap: 0.75em; margin-top: 2.2em; }
.ii-act { height: 2.9em; box-sizing: border-box; padding: 0 1.45em; border-radius: ${V2.radiusCard}; display: flex; align-items: center; gap: 0.7em; font-weight: 600; cursor: pointer; background: rgba(255,255,255,0.09); outline: none; transition: background 0.15s ease, box-shadow 0.15s ease; }
.ii-act svg { font-size: 0.8em; }
.ii-act.ii-hot { background: rgba(255,255,255,0.2); box-shadow: 0 0 0 2px ${V2.brand}, 0 0 16px rgba(139,116,232,0.45); }
.ii-act.ii-go { background: #fff; color: #111117; font-weight: 700; padding: 0 1.9em; } .ii-act.ii-go.ii-hot { background: #e6e6e6; }
@media (prefers-reduced-motion: reduce) {
  .ii-root, .ii-press, .ii-halo, .ii-dim, .ii-menu { animation: none; } .ii-cap { animation: none; fill: ${V2.brand}; stroke: #b7a6ff; }
  .ii-pad [data-lit] .c, .ii-pad .c[data-lit] { animation: none; fill: ${V2.brand}; }
}
`;
