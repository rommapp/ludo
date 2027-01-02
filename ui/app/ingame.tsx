// The in-game menu: its buttons held in a game bring Ludo in front of it,
// showing the paused picture with a bar of actions along the bottom.
//
// The order when it opens matters. The backend takes the picture and pauses,
// the menu is mounted behind the game showing only that picture, and only then
// does the window come forward: what the player sees is their game standing
// still, and the bar rising over it.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { host, Focusable, GamepadButton, ModalRoot, showModal } from "@ludo/host";
import { toaster } from "./toast";
import { FaCheck, FaCloudUploadAlt, FaCog, FaCompactDisc, FaFolderOpen, FaPlay, FaRedoAlt, FaRegClock, FaRegSave, FaSignOutAlt, FaTv, FaUndoAlt } from "react-icons/fa";
import { dateLocale, getLocale, t } from "./i18n";
import {
  getInGameCombo, ingameCoreSettings, ingameDisc, ingameExit, ingameIntroSeen, ingameLoad, ingameOpen, ingameOwnMenu, ingamePause, ingameRestart, ingameResume, ingameRunning,
  ingameSave, ingameSetCoreSettings, ingameShaders, ingameStates, ingameUseShader, type CoreSettings, type InGameInfo, type InGameState,
  type ShaderPicture, type Shaders,
} from "./rpc";
import { beforeMenu } from "./beforeMenu";
import { CORE_SETTINGS_CSS, CoreChanges, changesText, CoreSettingsList } from "./coreSettings";
import { runLaunch } from "./launch";
import { GameCover } from "./media";
import { pollEvery } from "./poll";
import { ShaderRow, SHADERS_CSS, withoutPause } from "./shaders";
import { V2 } from "./theme";

type Section = 'load' | 'disc' | 'exit' | 'core' | 'ask' | 'shader';

const LEAVE_MS = 170;
const ARM_MS = 3000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const calm = () => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

// ── Opening, and watching for the end ───────────────────────────────────────

let _open = false;
export const menuOpen = () => _open;
let _mounted = false;   // the page of a shell with present()
// Whether the game stood still: an online one refuses to.
let _paused: Promise<boolean> = Promise.resolve(true);
let _stopWatch: (() => void) | null = null;

// While this window is hidden behind the game nothing else would bring it back
// when the player quits from inside the game.
function watchForEnd() {
  _stopWatch?.();
  let asking = false;
  const stop = host.ingame!.onTick(async () => {
    if (_open || asking) return;
    asking = true;
    try {
      if ((await ingameRunning())?.running !== false) return;
    } catch { return; } finally { asking = false; }
    if (_open || _stopWatch !== stop) return;
    stop();
    _stopWatch = null;
    host.ingame?.back();
  });
  _stopWatch = stop;
}

/** Open the menu over the running game, if there is one. */
export async function openMenu(combo = false) {
  if (_open) return;
  _open = true;
  let info: InGameInfo | null = null;
  try { info = await ingameOpen(combo); } catch { /* no backend: leave the game be */ }
  if (!info?.success) { _open = false; return; }
  beforeMenu.forEach((f) => f());
  _stopWatch?.();
  _stopWatch = null;
  if (info.picture) {
    const im = new Image();
    im.src = info.picture;
    try { await im.decode(); } catch { /* shown without it */ }
  }
  // Paused once covered, so RetroArch's pause icon is never seen.
  let shown: () => void = () => {};
  _paused = new Promise<void>((covered) => {
    shown = covered;
    window.addEventListener('focus', () => covered(), { once: true });
    setTimeout(covered, 1500);
  }).then(() => ingamePause()).then((r) => !!r?.success, () => false);
  const shell = host.ingame!, menu = info;
  if (shell.present) {
    _mounted = false;
    shell.present(() => <InGameMenu info={menu} />);
    // A page that was refused must not leave the game standing.
    setTimeout(() => {
      if (_mounted || !_open) return;
      _open = false;
      void _paused.then(() => ingameResume(true)).catch(() => { /* it is gone */ });
      shell.hide();
    }, 2500);
  } else showModal(<InGameMenu info={menu} />);
  // Only a shell that shows a page says when it is there.
  const there: any = shell.show(info.port);
  if (typeof there?.then === 'function') there.then(shown);
}

/** Start listening for the combination. Returns stop. */
export function startInGameMenu(): () => void {
  const off = host.ingame?.onCombo(() => { void openMenu(true); });
  if (host.ingame?.setButtons) {
    void getInGameCombo().then((b) => { if (Array.isArray(b)) host.ingame?.setButtons?.(b); }).catch(() => { /* the usual ones */ });
  }
  return () => { off?.(); _stopWatch?.(); _stopWatch = null; };
}

// ── The menu ────────────────────────────────────────────────────────────────

function when(sec: number): string {
  const d = new Date(sec * 1000), now = new Date();
  const time = d.toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' });
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(now) - day(d)) / 86400000);
  if (days === 0) return t('ingame.today', { time });
  if (days === 1) return t('ingame.yesterday', { time });
  const year = d.getFullYear() === now.getFullYear() ? undefined : 'numeric';
  return `${d.toLocaleDateString(dateLocale(), { day: 'numeric', month: 'short', year })}, ${time}`;
}

function Button({ id, icon, label, tone, open, hint, cancelHint, focusRef, order, onPress, onBack, onBlur, children }: {
  id: string; icon: any; label: string; tone?: 'main' | 'exit'; open?: boolean; hint?: string; cancelHint: string;
  focusRef?: (el: any) => void; order: number; onPress: () => void; onBack: () => void; onBlur?: () => void; children?: any;
}) {
  const [hot, setHot] = useState(false);
  return (
    <div className="ig-in" style={{ flex: 1, display: 'flex', '--i': order } as any}>
      <Focusable noFocusRing ref={focusRef} data-ig={id} aria-label={label}
        aria-expanded={open === undefined ? undefined : open}
        className={`ig-b${tone ? ` ig-${tone}` : ''}${hot ? ' ig-hot' : ''}${open ? ' ig-open' : ''}`}
        onActivate={onPress} onCancelButton={(e: any) => { e?.stopPropagation?.(); onBack(); }}
        onOKActionDescription={hint} onCancelActionDescription={cancelHint}
        onFocus={() => setHot(true)} onBlur={() => { setHot(false); onBlur?.(); }}
        onMouseEnter={() => setHot(true)} onMouseLeave={() => setHot(false)}>
        {/* Keyed by its text, so a changed label slides in. */}
        <div className="ig-face" key={label}>{icon}<span>{label}</span></div>
        {children}
      </Focusable>
    </div>
  );
}

// `about` is the small line under its name, for a screen reader.
function Tile({ order, className, label, about, hint, onPress, onBack, focusRef, children }: {
  order: number; className: string; label: string; about: string; hint: string; onPress?: () => void; onBack: () => void;
  focusRef?: (el: any) => void; children: any;
}) {
  const [hot, setHot] = useState(false);
  return (
    <div className={`ig-tile-in${className === 'ig-card' ? ' ig-card-in' : ''}`} style={{ '--i': order } as any}>
      <Focusable noFocusRing ref={focusRef} aria-label={label} aria-description={about} className={`${className}${hot ? ' ig-hot' : ''}`}
        onActivate={onPress} onCancelButton={(e: any) => { e?.stopPropagation?.(); onBack(); }}
        onOKActionDescription={hint} onCancelActionDescription={t('common.back')}
        onFocus={(e: any) => { setHot(true); try { e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' }); } catch { /* gone */ } }}
        onBlur={() => setHot(false)}
        onMouseEnter={() => setHot(true)} onMouseLeave={() => setHot(false)}>
        {children}
      </Focusable>
    </div>
  );
}

// The menu as a page over the game itself. Steam's own bar is at the bottom.
// Steam scales its pages (1.5 on a Deck, 854 wide): this undoes it, so that the
// menu is laid out on the same 1280 as the desktop's.
function Page({ children, onCancel }: { children: any; onCancel: () => void }) {
  const zoom = (uiDoc().defaultView?.innerWidth || 1280) / 1280;
  return (
    <Focusable noFocusRing className="ig" flow-children="vertical" style={{ position: 'absolute', inset: 0, zoom, '--desk-legend-h': '52px' } as any}
      onCancelButton={(e: any) => { e?.stopPropagation?.(); onCancel(); }}>
      {children}
    </Focusable>
  );
}

// A section is left with Back alone: its choices don't lead down to the buttons.
function stay(e: any) {
  const b = e?.detail?.button;
  if (b === GamepadButton.DIR_UP || b === GamepadButton.DIR_DOWN) { e.stopPropagation?.(); return; }
  if (b !== GamepadButton.DIR_LEFT && b !== GamepadButton.DIR_RIGHT) return;
  // One by one from here: while they come in, the shell doesn't count them as
  // there yet, and would go to the buttons below.
  const on = uiDoc().activeElement as HTMLElement | null;
  const tiles = [...(on?.closest('.cs-tiles, .ig-sec')?.querySelectorAll<HTMLElement>('.ig-choice, .ig-card') ?? [])];
  const at = tiles.findIndex((tile) => tile === on || tile.contains(on));
  if (at < 0) return;
  e.stopPropagation?.();
  const next = tiles[at + (b === GamepadButton.DIR_LEFT ? -1 : 1)];
  if (next) host.focus.force(next);
}

function uiDoc(): Document { return host.uiDocument() ?? document; }

function InGameMenu({ info, closeModal }: { info: InGameInfo; closeModal?: () => void }) {
  const [up, setUp] = useState(false);
  const [paused, setPaused] = useState(true);
  const [leaving, setLeaving] = useState(false);       // to Ludo, not to the game
  const [sec, setSec] = useState<Section | null>(null);
  const [states, setStates] = useState<InGameState[] | null>(null);
  const [saveStep, setSaveStep] = useState<'' | 'saving' | 'saved' | 'failed'>('');
  const [saved, setSaved] = useState(info.last_saved);
  const [armed, setArmed] = useState(false);
  const [disc, setDisc] = useState(info.disc);
  const [exiting, setExiting] = useState(false);
  const [fly, setFly] = useState<{ img: string; from: any; to: any } | null>(null);
  const [black, setBlack] = useState(false);
  const [core, setCore] = useState<CoreSettings | null>(null);
  const [slow, setSlow] = useState<'' | 'core' | 'shader'>('');   // what is being read
  const reading = useRef(false);
  const [shaders, setShaders] = useState<Shaders | null>(null);
  const [shots, setShots] = useState<Record<string, ShaderPicture>>({});
  const [looked, setLook] = useState<string | null>(null);  // the one the focus is on
  const [used, setUsed] = useState<string | null>(null);    // chosen since the menu opened
  const look = looked ?? (used && shots[used] ? used : null);   // shown behind the menu
  const [peek, setPeek] = useState(false);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [how, setHow] = useState<'' | 'save' | 'restart' | 'later'>('');
  const root = useRef<HTMLDivElement | null>(null);
  const picture = useRef<HTMLImageElement | null>(null);
  const els = useRef<Record<string, any>>({});
  const busy = useRef(false);
  // Kept while the section fades out, or the top of the game would jump back.
  const whole = useRef(false);
  if (sec) whole.current = sec === 'core' || sec === 'ask';
  const gone = useRef(false);
  const timers = useRef<any[]>([]);
  const later = (fn: () => void, ms: number) => { timers.current.push(setTimeout(fn, ms)); };
  const focusOn = (id: string) => host.focus.force(els.current[id]);
  const ref = (id: string) => (el: any) => { els.current[id] = el; };

  // Rises once the window is really on screen: frames stop while it's hidden.
  useEffect(() => {
    let done = false;
    const rise = () => { if (done) return; done = true; setUp(true); };
    // Then a beat: KDE zooms a shown window in, and the bar must not rise in that.
    let beat: any;
    const win = uiDoc().defaultView ?? window;
    const f = win.requestAnimationFrame(() => { beat = setTimeout(rise, calm() ? 0 : 150); });
    const fallback = setTimeout(rise, 700);
    document.body.classList.add('ig-up');
    const list = timers.current;
    return () => {
      done = true;
      win.cancelAnimationFrame(f); clearTimeout(beat); clearTimeout(fallback); list.forEach(clearTimeout);
      document.body.classList.remove('ig-up', 'ig-legend', 'ig-fade');
    };
  }, []);
  useEffect(() => {
    document.body.classList.toggle('ig-legend', up);
    // Gone at once when the window appears, faded only when the bar drops.
    if (up) document.body.classList.add('ig-fade');
    // Only now: what is still hidden can't take focus. Asked again, since the
    // window's own focus can arrive after this and land elsewhere.
    if (!up) return undefined;
    const tries = [0, 80, 250].map((ms) => setTimeout(() => {
      const at = uiDoc().activeElement as HTMLElement | null;
      if (!root.current?.contains(at) || !at?.closest('[data-ig], .ig-sec')) focusOn('continue');
    }, ms));
    return () => tries.forEach(clearTimeout);
  }, [up]);

  useEffect(() => { let on = true; void _paused.then((p) => { if (on) setPaused(p); }); return () => { on = false; }; }, []);

  // Steam's menu can lead away from the page. The game then runs on, as it
  // does behind any other of Steam's pages. Not at once: a page can be taken
  // off and put back in one go.
  const here = useRef(false);
  useEffect(() => {
    here.current = _mounted = true;
    return () => {
      here.current = false;
      if (host.ingame?.present) setTimeout(() => {
        if (here.current || !finish()) return;
        void _paused.then(() => ingameResume(true)).catch(() => { /* it is gone */ });
        host.ingame?.hide();
      }, 0);
    };
  }, []);

  // Drawn as large as the game was. It need not have filled the screen: with
  // whole multiples of the console's pixels, or inside a bezel, it doesn't.
  const [fit, setFit] = useState<any>(null);
  const [lookFit, setLookFit] = useState<any>(null);
  useLayoutEffect(() => {
    // The window it is drawn in: Steam runs this in another, which has no size.
    const win = root.current?.ownerDocument.defaultView ?? window;
    const place = (size?: [number, number] | null, part = false) => {
      if (!size) return null;
      const px = win.devicePixelRatio || 1, z = (root.current as any)?.currentCSSZoom || 1;
      // A shader's picture is the game alone. Gaming Mode's first one was all of
      // the game's window, shown as large as fits: the game keeps its part of it.
      const whole = part && !info.game_size ? info.picture_size : null;
      if (whole) {
        const r = inPage(root.current?.getBoundingClientRect())!, k = Math.min(r.width / whole[0], r.height / whole[1]);
        const width = size[0] * k, height = size[1] * k;
        return { width, height, margin: 0, left: (r.width - width) / 2, top: (r.height - height) / 2 };
      }
      // One much smaller than the screen is the console's bare picture, which
      // RetroArch gives when it can't read the screen's: that says nothing.
      const real = size[1] * 2 >= win.innerHeight * px || size[0] * 2 >= win.innerWidth * px;
      // An odd pixel left over goes to the right and below, as RetroArch has it.
      const at = (screen: number, own: number) => Math.max(0, Math.floor((Math.round(screen * px) - own) / 2)) / px / z;
      return real ? { width: size[0] / px / z, height: size[1] / px / z, margin: 0,
        left: at(win.innerWidth, size[0]), top: at(win.innerHeight, size[1]) } : null;
    };
    const measure = () => { setFit(place(info.game_size)); setLookFit(place(look ? shots[look]?.size : null, true)); };
    measure();
    win.addEventListener('resize', measure);
    return () => win.removeEventListener('resize', measure);
  }, [look]);

  useEffect(() => {
    document.body.classList.toggle('ig-peeking', peek);
    return () => document.body.classList.remove('ig-peeking');
  }, [peek]);

  const refresh = async () => {
    try { const r = await ingameStates(); if (r?.success) setStates(r.states ?? []); } catch { /* keeps the old list */ }
  };
  useEffect(() => { void refresh(); }, []);

  // The game can end under the menu: a crash, or closed from elsewhere.
  useEffect(() => pollEvery(async () => {
    if (busy.current || gone.current) return;
    try { if ((await ingameRunning())?.running !== false) return; } catch { return; }
    if (!busy.current && !gone.current) toLudo();
  }, 3000), []);

  function finish() {
    if (gone.current) return false;
    gone.current = true;
    _open = false;
    return true;
  }

  // The bar drops, then the game itself is on screen, then it runs.
  async function toGame(wait = LEAVE_MS, ownMenu = false) {
    if (gone.current) return;
    busy.current = true;
    setSec(null); setUp(false);
    await sleep(wait);
    if (!finish()) return;
    await _paused;                 // or it would pause after this
    try { await ingameResume(); } catch { /* asked again below */ }
    host.ingame?.hide();
    try { await ingameResume(true); } catch { /* its window is up; its own keys work */ }
    if (ownMenu) try { await ingameOwnMenu(); } catch { /* the game goes on */ }
    closeModal?.();
    watchForEnd();
  }

  async function toLudo() {
    if (gone.current) return;
    setUp(false); setLeaving(true);
    host.ingame?.back();
    await sleep(calm() ? 60 : 320);
    if (finish()) closeModal?.();
  }

  function openSec(s: Section) {
    if (sec === s) { setSec(null); return; }
    setSec(s);
    if (s === 'load') void refresh();
    later(() => focusOn(`${s}0`), 30);
  }

  function back() {
    if (busy.current) return;
    if (sec === 'core') { if (edited) void coreApply(); else coreLeave(); return; }
    if (sec === 'ask') { setSec('core'); later(() => focusOn('coreAt'), 30); return; }
    if (sec) { const s = sec; focusOn(s); setSec(null); return; }
    void toGame();
  }

  // ── Shaders ──
  async function openShaders() {
    if (sec === 'shader') { setSec(null); return; }
    if (reading.current) return;
    let r: Shaders | null = shaders;
    if (!r) {
      reading.current = true;
      const wait = setTimeout(() => setSlow('shader'), 300);
      timers.current.push(wait);
      try { r = await ingameShaders(); } catch { /* reported below */ }
      reading.current = false;
      clearTimeout(wait);
      setSlow('');
      if (busy.current || gone.current) return;
      if (!r?.success) { toaster.toast({ urgent: true, title: t('ingame.shadersFailed'), body: '' }); return; }
      setShaders(r);
      setShots(r.pictures ?? {});
    }
    setSec('shader');
    const at = Math.max(0, (r.shaders ?? []).findIndex((x) => x.id === r!.in_use));
    later(() => focusOn(`shader${at}`), 30);
  }

  async function useShader(id: string) {
    if (busy.current || !shaders) return;
    const was = shaders.in_use;
    setShaders({ ...shaders, in_use: id });
    const before = used;
    setUsed(id);
    let ok = false;
    try { ok = !!(await ingameUseShader(id))?.success; } catch { /* reported below */ }
    if (ok) return;
    setUsed(before);
    setShaders((s) => s && { ...s, in_use: was });
    toaster.toast({ urgent: true, title: t('ingame.shaderFailed'), body: '' });
  }

  // ── The core's settings ──
  const options = (core?.sections ?? []).flatMap((s) => s.options);
  const changed = Object.fromEntries(options.filter((o) => chosen[o.key] !== o.was).map((o) => [o.key, chosen[o.key]]));
  const count = Object.keys(changed).length;
  // Against what was put off before, which isn't asked about again.
  const edited = options.some((o) => chosen[o.key] !== o.value);

  async function openCore() {
    if (reading.current) return;
    reading.current = true;
    // Mostly read at once: a spinner for that long is only a flicker.
    const wait = setTimeout(() => setSlow('core'), 500);
    timers.current.push(wait);
    let r: CoreSettings | null = null;
    try { r = await ingameCoreSettings(getLocale()); } catch { /* reported below */ }
    reading.current = false;
    clearTimeout(wait);
    setSlow('');
    if (busy.current || gone.current) return;
    if (!r?.success) { toaster.toast({ urgent: true, title: t(info?.emulator ? 'ingame.emulatorFailed' : 'ingame.coreFailed'), body: '' }); return; }
    setCore(r);
    setChosen(Object.fromEntries((r.sections ?? []).flatMap((s) => s.options.map((o) => [o.key, o.value]))));
    setSec('core');
    later(() => focusOn('core0'), 30);
  }

  // Left as it was when the list was opened, and nothing written.
  function coreLeave() {
    setChosen(Object.fromEntries(options.map((o) => [o.key, o.value])));
    focusOn('core'); setSec(null);
  }

  async function coreApply() {
    if (count) { setSec('ask'); later(() => focusOn('ask0'), 30); return; }
    focusOn('core'); setSec(null);
    // All put back to what the game runs with: nothing is left to wait for.
    if (edited) try { await ingameSetCoreSettings({}, 'later', getLocale()); } catch { /* asked again at the next change */ }
  }

  async function useCore(w: 'save' | 'restart' | 'later') {
    if (busy.current) return;
    busy.current = true;
    setHow(w);
    let r: any = null;
    try { r = await ingameSetCoreSettings(changed, w, getLocale()); } catch { /* reported below */ }
    if (r?.success && r.start) { await startAgain(r.start); return; }
    busy.current = false;
    setHow('');
    if (r?.success) { focusOn('core'); setSec(null); return; }
    const noSave = w === 'save' && !r?.saved;
    toaster.toast({ urgent: true, title: t(noSave ? 'ingame.saveFailed' : 'ingame.coreRestartFailed'), body: noSave ? t('ingame.saveFailedExit') : '' });
  }

  // The game is closed and starts again like any other, so that its saves are
  // synced and Steam has it. The menu stays up until it is there.
  async function startAgain(start: { rom_id: number; disc: string | null; sibling_rom_id: number | null }) {
    finish();
    const close = () => { if (beforeMenu.delete(close)) closeModal?.(); };
    beforeMenu.add(close);
    host.ingame?.back();
    // Steam takes a moment to see that it is over, and starts nothing before.
    for (let i = 0; i < 75 && host.launcher.sessionRunning(); i++) await sleep(200);
    try { await ingameIntroSeen(); } catch { /* shown once more */ }
    await runLaunch(start.rom_id, info.name, start.disc, undefined, undefined, close, start.sibling_rom_id);
  }

  async function save() {
    if (busy.current) return;
    busy.current = true;
    setSec(null); setSaveStep('saving');
    let r: any = null;
    try { r = await ingameSave(); } catch { /* reported below */ }
    busy.current = false;
    setSaveStep(r?.success ? 'saved' : 'failed');
    if (r?.success) { setSaved(r.time ?? Date.now() / 1000); void refresh(); }
    later(() => setSaveStep(''), 1800);
  }

  async function load(s: InGameState, index: number) {
    if (busy.current) return;
    const el = els.current[`load${index}`] as HTMLElement | null;
    if (s.other_core) {
      el?.parentElement?.animate?.([{ transform: 'none' }, { transform: 'translateX(-7px)' }, { transform: 'translateX(5px)' }, { transform: 'none' }], 320);
      return;
    }
    busy.current = true;
    // The chosen picture grows into the game's place while the state loads.
    const im = el?.querySelector('img');
    const a = inPage(im?.getBoundingClientRect());
    const b = gameBox(im);
    if (a && b && s.picture && !calm()) setFly({ img: s.picture, from: a, to: b });
    setUp(false);
    let ok = false;
    try { [ok] = await Promise.all([ingameLoad(s.slot).then((r) => !!r?.success), sleep(400)]); } catch { /* reported below */ }
    if (!ok) {
      setFly(null); setUp(true);
      busy.current = false;
      toaster.toast({ urgent: true, title: t('ingame.loadFailed'), body: t('ingame.loadFailedBody') });
      return;
    }
    void toGame(0);
  }

  // On-screen measures as the page's own pixels, which its zoom sets apart.
  function inPage(r?: DOMRect) {
    const z = (root.current as any)?.currentCSSZoom || 1;
    return r && { left: r.left / z, top: r.top / z, width: r.width / z, height: r.height / z };
  }

  // Where the game is in the paused picture, which object-fit leaves bars
  // around and may have bars of its own: a state's picture is the game alone.
  function gameBox(state?: HTMLImageElement | null) {
    const im = picture.current, r = inPage(root.current?.getBoundingClientRect());
    const drawn = inPage(im?.getBoundingClientRect());
    if (!im?.naturalWidth || !state?.naturalWidth || !r || !drawn) return null;
    let { width, height } = drawn;
    for (const { naturalWidth: w, naturalHeight: h } of [im, state]) {
      const k = Math.min(width / w, height / h);
      width = w * k; height = h * k;
    }
    return { left: (r.width - width) / 2, top: (r.height - height) / 2, width, height };
  }

  async function restart() {
    if (busy.current) return;
    setSec(null);
    if (!armed) { setArmed(true); later(() => setArmed(false), ARM_MS); return; }
    busy.current = true;
    setArmed(false); setBlack(true);
    await sleep(200);
    try { await ingameRestart(); } catch { /* the game is shown as it is */ }
    void toGame(60);
  }

  async function changeDisc(i: number) {
    if (busy.current) return;
    busy.current = true;
    let ok = false;
    try { ok = !!(await ingameDisc(i))?.success; } catch { /* reported below */ }
    if (!ok) { busy.current = false; toaster.toast({ urgent: true, title: t('ingame.discFailed'), body: '' }); return; }
    setDisc(i);
    void toGame();
  }

  async function exit(withSave: boolean) {
    if (busy.current) return;
    busy.current = true;
    setExiting(withSave || !info.can_save);
    let r: any = null;
    try { r = await ingameExit(withSave); } catch { /* reported below */ }
    if (r?.success) { void toLudo(); return; }
    busy.current = false;
    setExiting(false);
    // Nothing was closed when the save failed: the game is still there.
    const noSave = withSave && !r?.saved;
    toaster.toast({ urgent: true, title: t(noSave ? 'ingame.saveFailed' : 'ingame.exitFailed'), body: noSave ? t('ingame.saveFailedExit') : '' });
  }

  // Over the game itself there is no need for a picture of it.
  const live = !!host.ingame?.present;
  const Frame: any = live ? Page : ModalRoot;
  const status = [info.platform, paused ? t('ingame.paused') : t('ingame.running'),
    saved ? t('ingame.lastSaved', { when: when(saved) }) : ''].filter(Boolean).join(' · ');
  // States that aren't synced are an emulator's own, bound to its version.
  const otherMaker = t(info.synced ? 'ingame.otherCore' : 'ingame.otherVersion');
  const quit = sec ? t('common.back') : t('ingame.continue');
  const saveFace = {
    '': [<FaRegSave size={21} />, t('ingame.save')], saving: [<span className="ig-spin" />, t('ingame.saving')],
    saved: [<FaCheck size={21} color={V2.success} />, t('ingame.saved')], failed: [<FaRegSave size={21} />, t('ingame.saveFailed')],
  }[saveStep] as [any, string];
  const button = (id: string, icon: any, label: string, order: number, onPress: () => void, extra: any = {}) => (
    <Button key={id} id={id} icon={icon} label={label} order={order} cancelHint={quit} focusRef={ref(id)}
      onPress={() => {
        // What was changed in the core's settings is asked about first.
        if (sec === 'core' && edited) void coreApply();
        else if (sec === 'ask') { if (id === 'core') back(); }
        else onPress();
      }} onBack={back} {...extra} />
  );
  const title = `${info.name}, ${status}`;
  const slotOf = (s: InGameState): string => s.other_core ? otherMaker
    : s.before_loading ? t('ingame.beforeLoading') : s.slot ? t('ingame.slot', { n: s.slot }) : t('ingame.quick');
  const askTile = (order: number, w: 'save' | 'restart' | 'later', icon: any, label: string, hint: string) => (
    <Tile key={w} order={order} className="ig-choice" focusRef={ref(`ask${order}`)} label={label} about={hint} hint={label}
      onPress={() => { void useCore(w); }} onBack={back}>
      {how === w ? <span className="ig-spin" /> : icon}<div>{label}<span>{hint}</span></div>
    </Tile>
  );
  const notNow = (order: number) => askTile(order, 'later', <FaRegClock size={20} />, t('ingame.coreLater'), t('ingame.coreLaterHint'));
  const discard = (order: number) => (
    <Tile key="discard" order={order} className="ig-choice" label={t('ingame.coreDiscard')} about={t('ingame.coreDiscardHint')} hint={t('ingame.coreDiscard')}
      onPress={() => { if (!busy.current) coreLeave(); }} onBack={back}>
      <FaUndoAlt size={19} /><div>{t('ingame.coreDiscard')}<span>{t('ingame.coreDiscardHint')}</span></div>
    </Tile>
  );

  return (
    <Frame {...(live ? {} : { bHideCloseIcon: true, className: 'ig', closeModal: back, 'aria-label': title }) as any} onCancel={back}>
      <style>{CSS}</style>
      <div ref={root} {...(live ? { role: 'dialog', 'aria-modal': true, 'aria-label': title } : {})} className={`ig-root${live && !info.picture ? ' ig-live' : ''}${up ? ' ig-shown' : ''}${sec ? ` ig-sec-${sec}` : ''}${leaving ? ' ig-leaving' : ''}${peek ? ' ig-peek' : ''}`}>
        {info.picture ? <img ref={picture} className="ig-game" style={fit ?? undefined} src={info.picture} alt="" />
          : live ? null : <div className="ig-art" aria-hidden><GameCover romId={info.rom_id} hasCover radius="0px" /></div>}
        {look && shots[look] && <img className="ig-game ig-look" style={{ ...lookFit, clipPath: withoutPause(shots[look].size) }} src={shots[look].picture} alt="" />}
        <Backdrop picture={info.picture} bare={live} deep={false} />
        <Backdrop picture={info.picture} bare={live} deep whole={whole.current} />
        <div className="ig-ui">
          <div className="ig-title">
            <div className="ig-in" style={{ '--i': 0, display: 'flex', alignItems: 'center', gap: 16 } as any}>
              <div className="ig-cover" aria-hidden><GameCover romId={info.rom_id} hasCover radius="6px" /></div>
              <div><div className="ig-name">{info.name}</div><div className="ig-sub">{status}</div></div>
            </div>
          </div>
          {sec === 'load' && (
            <Focusable noFocusRing flow-children="horizontal" onButtonDown={stay} className="ig-sec ig-states">
              {(states ?? []).map((s, i) => (
                <Tile key={s.slot} order={Math.min(i, 4)} className="ig-card" focusRef={ref(`load${i}`)} hint={t('ingame.load')}
                  label={when(s.time)} about={slotOf(s)}
                  onPress={() => { void load(s, i); }} onBack={back}>
                  <div className={s.other_core ? 'ig-off' : undefined}>
                    {s.picture ? <img src={s.picture} alt="" /> : <div className="ig-nopic"><FaRegSave size={26} /></div>}
                    <div className="ig-cap">{when(s.time)}
                      <span>{slotOf(s)}</span></div>
                  </div>
                </Tile>
              ))}
              {states && !states.length && (
                <Tile order={0} className="ig-choice" label={t('ingame.noStates')} about={t('ingame.noStatesHint')} hint={t('common.back')} focusRef={ref('load0')} onPress={back} onBack={back}>
                  <FaFolderOpen size={20} /><div>{t('ingame.noStates')}<span>{t('ingame.noStatesHint')}</span></div>
                </Tile>
              )}
            </Focusable>
          )}
          {sec === 'shader' && shaders && (
            <ShaderRow found={shaders} inUse={shaders.in_use ?? 'off'} pictures={shots} focusRef={ref}
              onPicture={(id, p) => setShots((s) => ({ ...s, [id]: p }))} onShow={setLook} onPeek={setPeek}
              onUse={(id) => { void useShader(id); }} onButtonDown={stay} onBack={back} />
          )}
          {sec === 'disc' && (
            <Focusable noFocusRing flow-children="horizontal" onButtonDown={stay} className="ig-sec ig-right">
              {info.discs.map((name, i) => (
                <Tile key={name + i} order={i} className="ig-choice ig-disc" focusRef={ref(`disc${i}`)} label={t('ingame.disc', { n: i + 1 })} about={i === disc ? t('ingame.discIn') : t('ingame.insert')}
                  hint={t('ingame.insert')} onPress={() => { void changeDisc(i); }} onBack={back}>
                  <FaCompactDisc size={20} /><div>{t('ingame.disc', { n: i + 1 })}<span>{i === disc ? t('ingame.discIn') : t('ingame.insert')}</span></div>
                </Tile>
              ))}
            </Focusable>
          )}
          {sec === 'exit' && !info.can_save && (
            <Focusable noFocusRing flow-children="horizontal" onButtonDown={stay} className="ig-sec ig-right">
              <Tile order={0} className="ig-choice" focusRef={ref('exit0')} label={t('ingame.exitGame')} about={t('ingame.exitGameHint')} hint={t('ingame.exit')}
                onPress={() => { void exit(false); }} onBack={back}>
                {exiting ? <span className="ig-spin" /> : <FaSignOutAlt size={19} />}
                <div>{t('ingame.exitGame')}<span>{t('ingame.exitGameHint')}</span></div>
              </Tile>
            </Focusable>
          )}
          {sec === 'exit' && info.can_save && (
            <Focusable noFocusRing flow-children="horizontal" onButtonDown={stay} className="ig-sec ig-right">
              <Tile order={0} className="ig-choice" focusRef={ref('exit0')} label={t('ingame.saveExit')} about={t(info.synced ? 'ingame.saveExitHint' : 'ingame.saveExitHere')} hint={t('ingame.saveExit')}
                onPress={() => { void exit(true); }} onBack={back}>
                {exiting ? <span className="ig-spin" /> : info.synced ? <FaCloudUploadAlt size={20} /> : <FaRegSave size={20} />}
                <div>{t('ingame.saveExit')}<span>{t(info.synced ? 'ingame.saveExitHint' : 'ingame.saveExitHere')}</span></div>
              </Tile>
              <Tile order={1} className="ig-choice" focusRef={ref('exit1')} label={t('ingame.exitNoSave')} about={t('ingame.exitNoSaveHint')} hint={t('ingame.exit')}
                onPress={() => { void exit(false); }} onBack={back}>
                <FaSignOutAlt size={19} /><div>{t('ingame.exitNoSave')}<span>{t('ingame.exitNoSaveHint')}</span></div>
              </Tile>
            </Focusable>
          )}
          {sec === 'core' && core && (
            <CoreSettingsList emulator={info.emulator} settings={core} chosen={chosen} count={count} onBack={back} onApply={() => { void coreApply(); }} focusRef={ref}
              onChoose={(values) => setChosen((c) => ({ ...c, ...values }))} />
          )}
          {sec === 'ask' && (
            <div className="ig-sec cs-ask" role="group" aria-description={changesText(options, chosen)}
              aria-label={[t('ingame.coreAsk', { count }), !info.can_save && t('ingame.coreNoStates')].filter(Boolean).join(' ')}>
              <div className="cs-q">{t('ingame.coreAsk', { count })}{!info.can_save && <span>{t('ingame.coreNoStates')}</span>}</div>
              <CoreChanges options={options} chosen={chosen} />
              <Focusable noFocusRing flow-children="horizontal" onButtonDown={stay} className="cs-tiles">
                {info.can_save ? <>
                  {askTile(0, 'save', <FaRegSave size={20} />, t('ingame.coreSaveRestart'), t('ingame.coreSaveRestartHint'))}
                  {askTile(1, 'restart', <FaRedoAlt size={19} />, t('ingame.coreNoSave'), t('ingame.coreNoSaveHint'))}
                  {notNow(2)}{discard(3)}
                </> : <>
                  {notNow(0)}
                  {askTile(1, 'restart', <FaRedoAlt size={19} />, t('ingame.coreNow'), t('ingame.coreNoSaveHint'))}{discard(2)}
                </>}
              </Focusable>
            </div>
          )}
          <Focusable noFocusRing flow-children="horizontal" className={`ig-row${info.can_save || info.core_settings ? '' : ' ig-ends'}${info.can_save ? '' : ' ig-one'}`}
            {...(info.own_menu ? {
              onOptionsButton: (e: any) => { e?.stopPropagation?.(); if (!busy.current) void toGame(LEAVE_MS, true); },
              onOptionsActionDescription: t('ingame.ownMenu'),
            } : {}) as any}>
            {button('continue', <FaPlay size={21} />, t('ingame.continue'), 1, () => { if (!busy.current) void toGame(); }, { tone: 'main' })}
            {info.can_save && button('save', saveFace[0], saveFace[1], 2, () => { void save(); })}
            {info.can_save && button('load', <FaFolderOpen size={21} />, t('ingame.load'), 3, () => { if (!busy.current) openSec('load'); }, { open: sec === 'load' })}
            {info.discs.length > 1 && button('disc', <FaCompactDisc size={21} />, t('ingame.changeDisc'), 4, () => { if (!busy.current) openSec('disc'); }, { open: sec === 'disc' })}
            {info.shaders && paused && button('shader', slow === 'shader' ? <span className="ig-spin" /> : <FaTv size={21} />, t('ingame.shaders'), 5, () => { if (!busy.current) void openShaders(); }, { open: sec === 'shader' })}
            {/* An online game doesn't stand still, and can't be left and picked up again. */}
            {info.core_settings && paused && button('core', slow === 'core' ? <span className="ig-spin" /> : <FaCog size={21} />, t(info.emulator ? 'ingame.emulatorSettings' : 'ingame.coreSettings'), 5, () => { if (!busy.current) void openCore(); }, { open: sec === 'core' || sec === 'ask' })}
            {info.can_restart && button('restart', <FaRedoAlt size={21} />, armed ? t('ingame.pressAgain') : t('ingame.restart'), 6, () => { void restart(); },
              { onBlur: () => setArmed(false), children: armed ? <span className="ig-arm" /> : null })}
            {button('exit', <FaSignOutAlt size={21} />, t('ingame.exit'), 7, () => { if (!busy.current) openSec('exit'); }, { tone: 'exit', open: sec === 'exit' })}
          </Focusable>
        </div>
        {fly && <Fly {...fly} />}
        <div className={`ig-black${black ? ' ig-on' : ''}`} />
      </div>
    </Frame>
  );
}

function Fly({ img, from, to }: { img: string; from: any; to: any }) {
  const el = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    // Laid out at its destination and only transformed, so it never reflows.
    const a = el.current?.animate([
      { transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`, borderRadius: '24px' },
      { transform: 'none', borderRadius: '0px' },
    ], { duration: 380, easing: EASE, fill: 'both' });
    return () => a?.cancel();
  }, []);
  return <div ref={el} className="ig-fly" style={{ left: to.left, top: to.top, width: to.width, height: to.height }}><img src={img} alt="" /></div>;
}

// Blur that grows downwards, handing over to a full-width blurred copy so a 4:3
// picture leaves no edges behind the buttons. Two fixed layers that only fade:
// animating the blur itself drops frames. `whole` covers the top as well, for
// the core's settings, whose list reaches up there.
function Backdrop({ picture, bare, deep, whole }: { picture: string | null; bare: boolean; deep: boolean; whole?: boolean }) {
  const mask = (a: number, b: number) => {
    if (whole) return {};
    const m = `linear-gradient(180deg, transparent ${a}%, #000 ${b}%)`;
    return { maskImage: m, WebkitMaskImage: m };
  };
  const from = deep ? 14 : 50;
  return (
    <div className={`ig-back${deep ? ' ig-deep' : ''}`}>
      {[[2, 0], [5, 5], [10, 10]].map(([px, at]) => (
        <div key={px} className="ig-fill ig-blur" style={{ backdropFilter: `blur(${px}px)`, WebkitBackdropFilter: `blur(${px}px)`, ...mask(from + at, from + at + 8) } as any} />
      ))}
      {picture && (
        <div className="ig-fill ig-blur" style={{ overflow: 'hidden', ...mask(deep ? 20 : 54, deep ? 48 : 76) }}>
          <img src={picture} alt="" style={{ position: 'absolute', inset: '-60px', width: 'calc(100% + 120px)', height: 'calc(100% + 120px)', objectFit: 'fill', filter: 'blur(30px)' }} />
        </div>
      )}
      <div className="ig-fill" style={{
        // Right over the game nothing can be blurred, and Gaming Mode mixes the
        // two in linear light, where the same black dims much less.
        background: whole ? `rgba(7,7,15,${bare && !picture ? 0.88 : 0.76})` : bare && !picture ? (deep
          ? 'linear-gradient(180deg, rgba(7,7,15,0.4) 0%, rgba(7,7,15,0.88) 45%, rgba(7,7,15,0.98) 100%)'
          : 'linear-gradient(180deg, rgba(7,7,15,0.15) 0%, rgba(7,7,15,0.2) 40%, rgba(7,7,15,0.9) 66%, rgba(7,7,15,0.97) 100%)')
          : deep
          ? 'linear-gradient(180deg, rgba(7,7,15,0.2) 0%, rgba(7,7,15,0.62) 45%, rgba(7,7,15,0.86) 100%)'
          : 'linear-gradient(180deg, rgba(7,7,15,0.08) 0%, rgba(7,7,15,0.1) 48%, rgba(7,7,15,0.6) 72%, rgba(7,7,15,0.8) 100%)',
      }} />
    </div>
  );
}

const EASE = 'cubic-bezier(0.22,1,0.36,1)';
const HOT = `background: rgba(255,255,255,0.2); transform: translateY(-1px); box-shadow: 0 8px 22px rgba(0,0,0,0.4), 0 0 0 2px ${V2.brand}, 0 0 16px rgba(139,116,232,0.45);`;

const CSS = `
@property --ig-cut { syntax: '<length-percentage>'; inherits: false; initial-value: 0px; }
.desk-modal-scrim:has(> .ig) { inset: 0; background: none; -webkit-backdrop-filter: none; backdrop-filter: none; animation: none; display: block; }
.ig.desk-modal { all: unset; position: absolute; inset: 0; display: block; }
body.ig-up .desk-legend { opacity: 0; transition: none; }
body.ig-fade .desk-legend { transition: opacity 0.16s ease-in; }
body.ig-up.ig-legend .desk-legend { opacity: 1; transition: opacity 0.3s ease-out; }
.ig-root { position: absolute; inset: 0; overflow: clip; background: #000; color: ${V2.fg}; font-family: ${V2.font}; }
.ig-root.ig-live { background: none; }
.ig-leaving { opacity: 0; transition: opacity 0.3s ease-out; pointer-events: none; }
.ig-fill { position: absolute; inset: 0; }
.ig-game { position: absolute; inset: 0; margin: auto; width: 100%; height: 100%; max-width: 100%; max-height: 100%; object-fit: contain; }
/* No picture to be had: the game's cover, blurred, in its place. */
.ig-art { position: absolute; inset: -60px; filter: blur(34px) brightness(0.6); } .ig-art > *, .ig-art img { width: 100% !important; height: 100% !important; object-fit: cover !important; }
.ig-back { position: absolute; inset: 0; }
/* Each layer fades, not the box around them: inside a box that is partly clear
   there is nothing to blur, and the blur would come all at once at the end. */
.ig-back > * { opacity: 0; transition: opacity 0.16s ease-in; }
.ig-shown .ig-back:not(.ig-deep) > *, .ig-shown:is(.ig-sec-load, .ig-sec-core, .ig-sec-ask) .ig-deep > * { opacity: 1; transition: opacity 0.3s ease-out; }
/* The blurs lie over each other and add up, so each starts slowly and leaves fast. */
.ig-back > .ig-blur { transition-timing-function: ease-out; }
.ig-shown .ig-back:not(.ig-deep) > .ig-blur, .ig-shown:is(.ig-sec-load, .ig-sec-core, .ig-sec-ask) .ig-deep > .ig-blur { transition: opacity 0.34s ease-in; }
.ig-ui { position: absolute; left: 70px; right: 70px; bottom: calc(var(--desk-legend-h, 40px) + 36px); visibility: hidden; transition: visibility 0s 0.16s; }
.ig-shown .ig-ui { visibility: visible; transition-delay: 0s; }
.ig-in { opacity: 0; transform: translateY(26px); transition: opacity 0.14s ease-in, transform 0.16s ease-in; }
.ig-shown .ig-in { opacity: 1; transform: none;
  transition: opacity 0.26s ease-out calc(var(--i) * 32ms), transform 0.42s ${EASE} calc(var(--i) * 32ms); }
/* The title never moves: it fades out where a section's buttons would cover it. */
.ig-title { position: absolute; left: 0; right: 0; bottom: 120px; white-space: nowrap; --ig-cut: 0px;
  -webkit-mask-image: linear-gradient(90deg, #000 calc(100% - var(--ig-cut) - 48px), transparent calc(100% - var(--ig-cut)));
  mask-image: linear-gradient(90deg, #000 calc(100% - var(--ig-cut) - 48px), transparent calc(100% - var(--ig-cut)));
  transition: --ig-cut 0.3s ${EASE}, opacity 0.18s ease; }
:is(.ig-sec-load, .ig-sec-core, .ig-sec-ask) .ig-title { opacity: 0; }
.ig-sec-exit .ig-title { --ig-cut: 870px; }
.ig-sec-exit .ig-title:has(~ .ig-one) { --ig-cut: 435px; }
.ig-sec-disc .ig-title { --ig-cut: 60%; }
.ig-sec-shader .ig-title { opacity: 0; }
.ig-cover { width: 72px; height: 72px; flex: none; border-radius: 6px; overflow: hidden; display: flex; align-items: center; justify-content: center; }
.ig-cover img { width: 100% !important; height: 100% !important; object-fit: contain !important; }
.ig-name { font-size: 26px; font-weight: 700; line-height: 1.2; }
.ig-sub { font-size: 14px; color: ${V2.fg2}; margin-top: 4px; }
.ig-row { display: flex; gap: 12px; }
/* Continue and Exit alone: where they are, and as wide, among the five. */
.ig-ends { justify-content: space-between; } .ig-ends > .ig-in { flex: 0 0 calc((100% - 48px) / 5) !important; }
.ig-b { flex: 1; height: 96px; box-sizing: border-box; border-radius: ${V2.radiusCard}; position: relative; overflow: hidden; cursor: pointer; outline: none;
  display: flex; align-items: center; justify-content: center; font-size: 16px; font-weight: 600; background: rgba(255,255,255,0.11);
  transition: background 0.15s ease, box-shadow 0.15s ease, transform 0.15s ${EASE}, opacity 0.25s ease; }
/* While a section's choices are being gone through, only its own button stays lit. */
.ig-ui:has(.ig-sec .ig-hot, .cs) .ig-b:not(.ig-open, .ig-hot) { opacity: 0.4; }
.ig-b svg { opacity: 0.7; } .ig-b.ig-hot svg, .ig-main svg, .ig-exit svg { opacity: 1; }
.ig-b.ig-open { background: rgba(255,255,255,0.24); }
.ig-b.ig-hot, .ig-card.ig-hot, .ig-choice.ig-hot { ${HOT} }
.ig-b.ig-main { background: #fff; color: #111117; }
.ig-b.ig-main.ig-hot { background: #e6e6e6; transform: none; box-shadow: 0 0 0 2px ${V2.brand}; }
.ig-b.ig-exit { color: ${V2.danger}; background: linear-gradient(rgba(255,80,80,0.12), rgba(255,80,80,0.12)), rgba(12,12,20,0.55); box-shadow: inset 0 0 0 1px rgba(255,80,80,0.4); }
.ig-b.ig-exit.ig-open, .ig-b.ig-exit.ig-hot { background: linear-gradient(rgba(255,80,80,0.24), rgba(255,80,80,0.24)), rgba(12,12,20,0.55); }
.ig-b.ig-exit.ig-hot { transform: none; box-shadow: 0 0 0 2px ${V2.danger}; }
.ig-b:active, .ig-card:active, .ig-choice:active { transform: scale(0.965); transition-duration: 0.07s; }
.ig-face { display: flex; flex-direction: column; align-items: center; gap: 11px; animation: igSwap 0.28s ${EASE}; }
@keyframes igSwap { from { opacity: 0; transform: translateY(9px); } to { opacity: 1; transform: none; } }
.ig-spin { flex: none; box-sizing: border-box; width: 21px; height: 21px; border-radius: 50%; border: 2.5px solid rgba(255,255,255,0.25); border-top-color: #fff; animation: igSpin 0.7s linear infinite; }
@keyframes igSpin { to { transform: rotate(360deg); } }
.ig-arm { position: absolute; left: 0; bottom: 0; height: 3px; width: 100%; background: ${V2.brand}; transform-origin: 0 0; animation: igArm ${ARM_MS}ms linear both; }
@keyframes igArm { to { transform: scaleX(0); } }
.ig-sec { position: absolute; left: 0; right: 0; bottom: 116px; display: flex; gap: 14px; }
.ig-right { justify-content: flex-end; }
/* Room for the ring and its glow, which a scrolling box would cut off. */
.ig-states { overflow-x: auto; scrollbar-width: none; padding: 24px; margin: -24px; }
.ig-tile-in { animation: igTile 0.38s ${EASE} calc(40ms + var(--i) * 38ms) both; }
.ig-card-in { flex: 0 0 calc((100% - 42px) / 4); }
@keyframes igTile { from { opacity: 0; transform: translateY(22px) scale(0.985); } to { opacity: 1; transform: none; } }
.ig-card { border-radius: ${V2.radiusLg}; overflow: hidden; background: rgba(255,255,255,0.11); cursor: pointer; outline: none; transition: background 0.15s ease, box-shadow 0.15s ease, transform 0.15s ${EASE}; }
.ig-card img, .ig-nopic { width: 100%; aspect-ratio: 16/9; object-fit: cover; display: block; }
.ig-nopic { display: flex; align-items: center; justify-content: center; color: ${V2.fgFaint}; }
.ig-cap { padding: 9px 12px 11px; font-size: 15px; font-weight: 600; }
.ig-cap span, .ig-choice span:not(.ig-spin) { display: block; font-size: 13px; font-weight: 400; color: ${V2.fg2}; margin-top: 2px; }
.ig-off img { filter: grayscale(1) brightness(0.45); } .ig-off .ig-cap { color: ${V2.fgMuted}; }
.ig-choice { width: 421px; box-sizing: border-box; padding: 17px 20px; border-radius: ${V2.radiusCard}; background: rgba(255,255,255,0.11); display: flex; align-items: center; gap: 17px; font-size: 16px; font-weight: 600; cursor: pointer; outline: none;
  transition: background 0.15s ease, box-shadow 0.15s ease, transform 0.15s ${EASE}; }
.ig-choice > svg { flex: none; } .ig-choice span:not(.ig-spin) { font-size: 14px; margin-top: 3px; }
.ig-disc { width: 240px; }
.ig-fly { position: absolute; overflow: hidden; background: #000; transform-origin: 0 0; } .ig-fly img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ig-black { position: absolute; inset: 0; background: #000; opacity: 0; pointer-events: none; transition: opacity 0.18s ease; } .ig-black.ig-on { opacity: 1; }
@media (prefers-reduced-motion: reduce) {
  .cs, .ig-in, .ig-shown .ig-in, .ig-tile-in, .ig-face { transform: none; animation: none; transition: opacity 0.12s; }
}
${CORE_SETTINGS_CSS}${SHADERS_CSS}`;
