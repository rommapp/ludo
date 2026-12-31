/**
 * A start from a game's own Steam shortcut (#105, #170).
 *
 * A game that's here just launches. One that isn't is downloaded on its own
 * page first and started when it's done, as long as that page is still open:
 * after an hour of downloading, a game must not start over something else.
 * Leaving the page keeps the download and drops only the start.
 */
import { useEffect, useState } from "react";
import { host } from "@ludo/host";
import { getGameLaunchInfo } from "./rpc";
import { openInLibrary } from "./nav";
import { libCacheFindGame, setLibGameHolder, setLibGameOrigin } from "./libcache";
import { runLaunch } from "./launch";
import type { LibGame } from "./types";

type SetBusy = (b: any) => void;

/** A game the user started from Steam that has to be downloaded first. */
export class PlayRequest {
  live = true;
  private taken = false;
  private settle!: (busy: SetBusy | null) => void;
  readonly settled = new Promise<SetBusy | null>((r) => { this.settle = r; });

  constructor(readonly romId: number) { }

  /** True for the first caller only: one page visit runs it once. */
  take(): boolean {
    if (this.taken) return false;
    this.taken = true;
    return true;
  }

  /** Over: start the game (with the page's busy setter), or null to leave it. */
  finish(busy: SetBusy | null) {
    if (!this.live) return;
    this.live = false;
    if (_request === this) _request = null;
    this.settle(busy);
    _changed();
  }
}

let _request: PlayRequest | null = null;
const _listeners = new Set<() => void>();
const _changed = () => _listeners.forEach((l) => l());
// Pages open per game: none left means the user walked away.
const _pages = new Map<number, number>();

const PAGE_OPENS_WITHIN_MS = 20000;
const STARTUP_WAIT_MS = 30000;
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

function requestPlay(romId: number): PlayRequest {
  _request?.finish(null);
  const req = _request = new PlayRequest(romId);
  // A page that never opened (signed out, say) must not leave a request that
  // a much later visit to the game would act on.
  setTimeout(() => { if (!_pages.get(romId)) req.finish(null); }, PAGE_OPENS_WITHIN_MS);
  _changed();
  return req;
}

/** The pending start for the game whose page this is, or null. */
export function usePlayRequest(romId: number | undefined): PlayRequest | null {
  const [, force] = useState(0);
  useEffect(() => {
    if (romId == null) return;
    const l = () => force((n) => n + 1);
    _listeners.add(l);
    _pages.set(romId, (_pages.get(romId) || 0) + 1);
    l();
    return () => {
      _listeners.delete(l);
      _pages.set(romId, (_pages.get(romId) || 1) - 1);
      // A moment later: a redraw (a language change) takes the page down and
      // puts it straight back.
      setTimeout(() => {
        if (!_pages.get(romId) && _request?.romId === romId) _request.finish(null);
      }, 50);
    };
  }, [romId]);
  return _request && _request.romId === romId ? _request : null;
}

/** Steam may have only just started Ludo: give it time to reach RomM. */
export async function waitForServer(req: PlayRequest): Promise<void> {
  for (const end = Date.now() + STARTUP_WAIT_MS; req.live && Date.now() < end; await sleep(1000)) {
    const info = await getGameLaunchInfo(req.romId).catch(() => null);
    if (info?.connected) return;
  }
}

async function launchInfo(romId: number): Promise<any> {
  for (const end = Date.now() + STARTUP_WAIT_MS; ; await sleep(500)) {
    const info = await getGameLaunchInfo(romId).catch(() => null);
    if (info?.known || info?.ready || Date.now() >= end) return info;
  }
}

function openPage(game: LibGame) {
  setLibGameHolder(game);
  setLibGameOrigin("/romm-sync-library");
  openInLibrary('game');
}

/**
 * Start `romId`, downloading it first if it isn't here.
 *
 * `name` is empty where the shell only knows the id (the desktop's --launch);
 * there the game's page is also what's left on screen when the game exits.
 * `beforeLaunch` runs right before the launch, `afterLaunch` with its answer.
 */
export async function startFromSteam<T>(romId: number, name: string,
  beforeLaunch: () => Promise<T>, afterLaunch: (before: T) => void): Promise<void> {
  const info = await launchInfo(romId);
  const game: LibGame | null = info?.game ?? null;
  let busy: SetBusy | undefined;
  if (game && !info.downloaded && !game.no_server_file && !host.launcher.sessionRunning()) {
    const req = requestPlay(romId);
    openPage(game);
    const go = await req.settled;
    if (!go) return;
    busy = go;
  } else if (!name) {
    openPage(game ?? libCacheFindGame(romId)
      ?? { rom_id: romId, name: '', platform: null, is_downloaded: true, has_cover: true });
  }
  const before = await beforeLaunch();
  await runLaunch(romId, game?.name || name || 'game', null, undefined, busy, undefined, null, true);
  afterLaunch(before);
}
