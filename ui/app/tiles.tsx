import { memo, useEffect, useRef, useState } from "react";
import { t, tLanguage, tMsg } from "./i18n";
import { LibGame, LibGroup } from "./types";
import { _dlSucceeded, _setDlActive, awaitDownload, claimDownloadStart, releaseDownloadStart, runCollectionBatch, useDownloadProgress, useIsDownloading } from "./downloads";
import { V2, fmtPlayTime, roundBtn} from "./theme";
import { useCollectionSync, useOffline, useSaveActivityFor} from "./status";
import { countLocalSaves, deleteCollectionRoms, downloadGame, getLibraryGames, getLocalDiscs, getLocalSiblings, resyncPlatform, toggleCollectionSync, getStateThumbnails, resolveSaveConflict } from "./rpc";
import { host, Focusable, GamepadButton, Menu, MenuItem, showContextMenu, showModal, ModalRoot } from "@ludo/host";
import { toaster } from "./toast";
import { maybePromptSwitchFirmware } from "./firmware";
import { _libGamesCache, libCacheSetDownloaded, _focusedPlatform, _setFocusedPlatform, libCacheDelete, libCacheDrop, openGameById, getPrefLang} from "./libcache";
import { gameLanguage } from "./versionOrder";
import { V2Focus, V2_FOCUS_STYLE} from "./focus";
import { CoverPip, GameCover, ScreenshotArt, awaitCover, peekCover, qGetImageBg } from "./media";
import { cancelDetailPrefetch, scheduleDetailPrefetch } from "./detailcache";
import { PlatformIcon, ProgressRing, UserMenuRow, wrapMenu, MODAL_SCRIM_INSET, PickerModal, ToastCover} from "./kit";
import { FaBan, FaBookmark, FaBoxOpen, FaCheck, FaCheckCircle, FaChevronLeft, FaChevronRight, FaClone, FaCloudUploadAlt, FaDownload, FaEllipsisH, FaGlobe, FaInfoCircle, FaPlay, FaSync, FaTrash, FaUnlink, FaGamepad, FaMicrochip, FaStopwatch} from "react-icons/fa";
import { _broadcastLibRefresh } from "./events";
import { MdFlashOn } from "react-icons/md";
import { _forceGamepadFocus } from "./shell";
import { BiosDetailModal } from "./pages/bios";
import { openGameMenu } from "./gameMenu";
import { deleteGameAsking } from "./deleteGame";
import { launchGameSmart, offerCoreInstall, cannotLaunch, runLaunch} from "./launch";
import { askSaveConflict } from "./saveConflict";
import { askPs3Link } from "./ps3Link";
import { introBeforeLaunch } from "./ingameIntro";
import { _emuStatus, emulatorProblem, loadEmulatorStatus, standaloneFor } from "./emulator";
import { _lsAvail } from "./storage";
import { NAV_MAINTAIN_X, _tileFocusScrub } from "./scrub";
// The things a grid is made of.
//
// A tile is not just a cover: it carries the download state, the focus
// treatment, the resume thumbnail and the multi-disc/region affordances, and it
// has to stay correct while a download it does not own progresses somewhere
// else. That is why it subscribes to the registries rather than taking
// everything as props — a grid of a hundred of these cannot re-render wholesale
// on every progress tick.

// memo: a focus move updates the parent page's background-art state, which
// would otherwise re-render every tile in the grid on each dpad press (felt
// like the whole grid remounting). With stable props (game ref, useCallback'd
// onOpen, useState setter onActiveCover) only the newly focused/blurred tile
// re-renders for its own scale animation.
// `resume` is set by the Continue playing row when the resume-from-state
// setting is on: the tile then boots into the newest save state and shows that
// state's own screenshot instead of the rom's marketing art.
// `stateThumb` is fetched by the ROW, not here: one batched call fills every
// card at once (see loadStateThumbs). Until it lands the card shows whatever art
// it would otherwise have had, so the row never flashes empty.
// One pill treatment per cover. The platform chip flips to a light scrim when
// its own logo is dark (PlatformIcon reports the tone; see its onTone effect),
// and every other corner badge follows it — a white platform chip sitting
// beside black region/disc/flag chips on the same cover reads as two unrelated
// systems rather than one set of badges.
/** A language code's flag ("fr" -> 🇫🇷), '' when there is none. */
export function languageFlag(code: string): string { return LANGUAGE_EMOJI[(code || '').toLowerCase()] || ''; }

const LANGUAGE_EMOJI: Record<string, string> = {
  af: '🇿🇦', afrikaans: '🇿🇦',
  ar: '🇦🇪', arabic: '🇦🇪',
  be: '🇧🇾', belarusian: '🇧🇾',
  bg: '🇧🇬', bulgarian: '🇧🇬',
  ca: '🇦🇩', catalan: '🇦🇩',
  cs: '🇨🇿', czech: '🇨🇿',
  da: '🇩🇰', danish: '🇩🇰',
  de: '🇩🇪', german: '🇩🇪',
  el: '🇬🇷', greek: '🇬🇷',
  en: '🇬🇧', english: '🇬🇧',
  es: '🇪🇸', spanish: '🇪🇸',
  et: '🇪🇪', estonian: '🇪🇪',
  fi: '🇫🇮', finnish: '🇫🇮',
  fr: '🇫🇷', french: '🇫🇷',
  he: '🇮🇱', hebrew: '🇮🇱',
  hi: '🇮🇳', hindi: '🇮🇳',
  hr: '🇭🇷', croatian: '🇭🇷',
  hu: '🇭🇺', hungarian: '🇭🇺',
  hy: '🇦🇲', armenian: '🇦🇲',
  id: '🇮🇩', indonesian: '🇮🇩',
  is: '🇮🇸', icelandic: '🇮🇸',
  it: '🇮🇹', italian: '🇮🇹',
  ja: '🇯🇵', japanese: '🇯🇵',
  ko: '🇰🇷', korean: '🇰🇷',
  la: '🇻🇦', latin: '🇻🇦',
  lt: '🇱🇹', lithuanian: '🇱🇹',
  lv: '🇱🇻', latvian: '🇱🇻',
  mk: '🇲🇰', macedonian: '🇲🇰',
  nl: '🇳🇱', dutch: '🇳🇱',
  no: '🇳🇴', norwegian: '🇳🇴',
  pl: '🇵🇱', polish: '🇵🇱',
  pt: '🇵🇹', portuguese: '🇵🇹',
  ro: '🇷🇴', romanian: '🇷🇴',
  ru: '🇷🇺', russian: '🇷🇺',
  sk: '🇸🇰', slovak: '🇸🇰',
  sl: '🇸🇮', slovenian: '🇸🇮',
  sq: '🇦🇱', albanian: '🇦🇱',
  sr: '🇷🇸', serbian: '🇷🇸',
  sv: '🇸🇪', swedish: '🇸🇪',
  th: '🇹🇭', thai: '🇹🇭',
  tr: '🇹🇷', turkish: '🇹🇷',
  uk: '🇺🇦', ukrainian: '🇺🇦',
  vi: '🇻🇳', vietnamese: '🇻🇳',
  zh: '🇨🇳', chinese: '🇨🇳',
  nolang: '🌎', 'no language': '🌎',
};

function languageToEmoji(language: string): string {
  return LANGUAGE_EMOJI[(language || '').toLowerCase()] || language;
}

// Save-state art — the same landscape box as ScreenshotArt, but for an image
// the caller already holds (get_state_thumbnail returns the bytes inline, so
// there is nothing left to fetch here).
function StateArt({ uri, onLoaded, onRatio }:
  { uri: string; onLoaded?: (uri: string | null) => void; onRatio?: (ratio: number) => void }) {
  useEffect(() => { onLoaded?.(uri); }, [uri]);
  return (
    <div style={{
      position: 'absolute', inset: 0, background: V2.coverPlaceholder,
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <img src={uri}
        onLoad={(e: any) => {
          const w = e.target?.naturalWidth, h = e.target?.naturalHeight;
          if (w && h) onRatio?.(w / h);
        }}
        style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
    </div>
  );
}

// Per-platform actions from the platforms grid, in the account-menu chrome.
// This was a Steam `showContextMenu` and looked borrowed — Steam's menu carries
// its own typography, radius and highlight, so it read as a different product
// dropped into the middle of ours. Every other menu in the library (account,
// collection, folder) is this glass panel, so this one is too.
function PlatformActionsModal({ label, slug, count, downloaded, resyncing, onSync, onOpen, closeModal }:
  {
    label: string; slug?: string; count?: number; downloaded?: number;
    resyncing: boolean; onSync: () => void; onOpen: () => void; closeModal?: () => void;
  }) {
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = setTimeout(() => { if (panelRef.current) _forceGamepadFocus(panelRef.current); }, 60); return () => clearTimeout(t); }, []);
  const sub = [
    count != null ? t('grid.games', { count }) : '',
    downloaded ? `${downloaded.toLocaleString()}${t('grid.downloadedSuffix')}` : '',
  ].filter(Boolean).join('  ·  ');
  return (
    <ModalRoot aria-label={label} bHideCloseIcon onCancel={closeModal} onEscKeypress={closeModal}
      className="romm-modal-collapse" modalClassName="romm-modal-collapse">
      <Focusable noFocusRing className="romm-ui"
        onCancelButton={() => closeModal?.()}
        onButtonDown={(e: any) => { if (e?.detail?.button === GamepadButton.CANCEL) closeModal?.(); }}
        style={{
          position: 'fixed', inset: MODAL_SCRIM_INSET, zIndex: 9999,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: 'rgba(7,7,15,0.45)',
          WebkitBackdropFilter: 'blur(8px)', backdropFilter: 'blur(8px)',
        }}>
        <style>{`
          ${V2_FOCUS_STYLE}
          .romm-modal-collapse, .romm-modal-collapse > div {
            background: transparent !important; border: none !important; box-shadow: none !important; padding: 0 !important;
          }
          @keyframes umIn { from { opacity: 0; transform: translateY(-6px) scale(0.98); } to { opacity: 1; transform: none; } }
        `}</style>
        <div onClick={() => closeModal?.()} style={{ position: 'absolute', inset: 0 }} />
        <Focusable noFocusRing autoFocus ref={panelRef} flow-children="vertical" data-menu="" onButtonDown={wrapMenu} style={{
          position: 'relative', width: '270px', maxWidth: '90vw', boxSizing: 'border-box',
          fontFamily: V2.font, color: V2.fg, padding: '8px',
          display: 'flex', flexDirection: 'column',
          background: 'linear-gradient(180deg, rgba(20,20,30,0.7) 0%, rgba(10,10,18,0.78) 100%)',
          WebkitBackdropFilter: 'blur(28px) saturate(1.1)', backdropFilter: 'blur(28px) saturate(1.1)',
          border: `1px solid rgba(255,255,255,0.12)`, borderRadius: V2.radiusCard,
          boxShadow: '0 16px 48px rgba(0,0,0,0.55)',
          maxHeight: '82vh', overflowY: 'auto',
          animation: 'umIn 0.18s cubic-bezier(0.22,1,0.36,1)',
        }}>
          {/* Identity header — the platform's own icon and name, in the slot
              UserMenuModal gives the avatar. The menu is opened from a grid of
              near-identical cards, so it has to say which one it belongs to. */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '6px 8px 12px', minWidth: 0 }}>
            <div style={{ width: '30px', height: '30px', flexShrink: 0, display: 'grid', placeItems: 'center', color: V2.fg2 }}>
              <PlatformIcon slug={slug} size={30} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{
                fontSize: '13px', fontWeight: 700, color: V2.fg, lineHeight: 1.3,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              }}>{label}</div>
              {sub && <div style={{
                fontSize: '10.5px', fontWeight: 600, color: V2.fgMuted,
                marginTop: '2px', whiteSpace: 'nowrap',
              }}>{sub}</div>}
            </div>
          </div>
          <div style={{ height: '1px', background: V2.border, margin: '0 4px 4px' }} />
          <UserMenuRow icon={<FaGamepad size={15} />} label={t('tile.openPlatform')}
            onSelect={() => { closeModal?.(); onOpen(); }} />
          <UserMenuRow
            icon={<FaSync size={15} style={resyncing ? { animation: 'spin 1s linear infinite' } : undefined} />}
            label={resyncing ? t('tile.syncing') : t('tile.syncPlatform')} disabled={resyncing}
            onSelect={() => { if (resyncing) return; closeModal?.(); onSync(); }} />
          {/* BIOS is a property of the platform, so it belongs here for the same
              reason CollectionActionsModal only offers it on platforms. */}
          {slug && (
            <UserMenuRow icon={<FaMicrochip size={15} />} label={t('grid.firmwareBios')}
              onSelect={() => { closeModal?.(); showModal(<BiosDetailModal slug={slug} platformName={label} />); }} />
          )}
        </Focusable>
      </Focusable>
    </ModalRoot>
  );
}

function coverPill(dark: boolean) {
  return {
    background: dark ? 'rgba(255,255,255,0.82)' : 'rgba(0,0,0,0.78)',
    border: dark ? '1px solid rgba(0,0,0,0.18)' : '1px solid rgba(255,255,255,0.12)',
    color: dark ? 'rgba(0,0,0,0.82)' : V2.fg,
  };
}

// Semantic accents restated for the light pill: V2.warning and V2.success are
// picked to carry on a dark scrim and both wash out on the white one.
const pillWarning = (dark: boolean) => (dark ? '#b45309' : V2.warning);

const pillSuccess = (dark: boolean) => (dark ? '#15803d' : V2.success);

// Flags are pairs of regional-indicator letters, and not every system font
// draws the pair as a flag: Chromium in the desktop AppImage can end up on one
// that shows two boxed letters. The desktop app ships "Ludo Flags" for that
// (see desktop/src/host/host.css); Steam has its own emoji font, so on the
// Deck the name simply doesn't resolve and the system ones take over. Only the
// chips use this: emoji fonts carry digits and spaces too.
export const EMOJI_FONT = '"Ludo Flags", "Noto Color Emoji", "Apple Color Emoji", "Segoe UI Emoji", sans-serif';

function regionToEmoji(region: string): string {
  return REGION_EMOJI[(region || '').toLowerCase()] || region;
}

// Short region codes ("U", "E", "eur") spelled out from the full names that
// share their flag in REGION_EMOJI: "u" -> "USA".
function regionName(code: string): string | null {
  const k = code.trim().toLowerCase();
  const flag = REGION_EMOJI[k];
  if (!flag) return null;
  // A code's name is the longest key with its flag and first letter: "usa"
  // for "u", "world" for "w" (not "unlicensed", which shares the globe).
  const name = k.length > 2 ? k : Object.keys(REGION_EMOJI)
    .filter((n) => REGION_EMOJI[n] === flag && n[0] === k[0])
    .reduce((a, b) => (b.length > a.length ? b : a), k);
  return name === 'usa' || name.length <= 3 ? name.toUpperCase()
    : name.replace(/\b\w/g, (c) => c.toUpperCase());
}

// The parenthesised tags of a ROM file name, region first and spelled out:
// "Toy Story 2 (Europe) (En,Fr,De)" -> "Europe · En,Fr,De", GoodTools'
// "(U) (V1.1) [S] [!]" -> "USA · V1.1". Square-bracket dump flags are left
// out: they mark the dump, not the version. Empty when the name has no tags.
export function versionTags(file?: string): string {
  const groups = [...(file || '').matchAll(/\(([^)]+)\)/g)].map((m) => m[1].trim()).filter(Boolean);
  const asRegion = (g: string) => {
    const names = g.split(',').map(regionName);
    return names.every(Boolean) ? names.join(', ') : null;
  };
  const region = groups.findIndex((g) => asRegion(g) !== null);
  if (region < 0) return groups.join(' · ');
  return [asRegion(groups[region]), ...groups.filter((_, i) => i !== region)].join(' · ');
}

// versionTags split for display: the region's flags and name, the language
// flags of a group like "(En,Fr,De)", and whatever else ("Rev 1", "Disc 1").
export function versionParts(file?: string): { flags: string[]; region: string; langs: string[]; langCodes: string[]; rest: string[] } {
  const groups = [...(file || '').matchAll(/\(([^)]+)\)/g)].map((m) => m[1].trim()).filter(Boolean);
  const out = { flags: [] as string[], region: '', langs: [] as string[], langCodes: [] as string[], rest: [] as string[] };
  for (const g of groups) {
    const items = g.split(',').map((x) => x.trim()).filter(Boolean);
    const names = items.map(regionName);
    if (!out.region && names.every(Boolean)) {
      out.region = names.join(', ');
      out.flags = items.map(regionToEmoji);
    } else if (!out.langs.length && items.every((x) => x.length === 2 && x.toLowerCase() in LANGUAGE_EMOJI)) {
      out.langs = items.map(languageToEmoji);
      out.langCodes = items.map((x) => x.toLowerCase());
    } else out.rest.push(g);
  }
  return out;
}

export function openRegionPicker(
  romId: number, gameName: string,
  siblings: { rom_id: number; name: string; fs_name_no_ext?: string; fs_extension?: string }[],
  downloadedIds: Set<number>,
  lastUsedId?: number,
  onSelected?: (sibRomId: number) => void,
  mainFile?: string,
  mainDownloaded?: boolean,
  noFileIds?: Set<number>,
) {
  const mainEntry = { rom_id: romId, name: gameName, file: mainFile?.replace(/\.[^.]+$/, ''),
    ext: mainFile?.match(/\.([^.]+)$/)?.[1] };
  const sorted = [...siblings].sort((a, b) => {
    const aDl = downloadedIds.has(a.rom_id) ? 0 : 1;
    const bDl = downloadedIds.has(b.rom_id) ? 0 : 1;
    if (aDl !== bDl) return aDl - bDl;
    return a.name.localeCompare(b.name);
  });
  // Versions RomM has no file for go last: they can't be downloaded.
  const noFile = (id: number) => !!noFileIds?.has(id);
  const listed = [mainEntry, ...sorted.map((s) => ({ ...s, file: s.fs_name_no_ext, ext: s.fs_extension }))];
  const all = [...listed.filter((e) => !noFile(e.rom_id)), ...listed.filter((e) => noFile(e.rom_id))];
  // Versions of one game usually share its title (two Wii U formats of Terraria
  // are both "Terraria"), so the title cannot tell the rows apart. Their file
  // names can, and are only shown when the titles actually collide.
  const names = all.map((e) => e.name);
  const clash = names.some((n, i) => names.indexOf(n) !== i);
  // The same file in two formats: only the extension tells them apart.
  const base = (e: typeof all[number]) => (clash && e.file ? e.file : e.name);
  const bases = all.map(base);
  const baseClash = (e: typeof all[number]) => !!e.ext && bases.indexOf(base(e)) !== bases.lastIndexOf(base(e));

  // What tells versions apart is the tags in their file names: "(Italy)",
  // "(Europe) (En,Fr,De)", "(Rev 1)", shown as flags and a region name. When
  // two versions carry the same tags (one game as .bin and as .chd), the
  // format follows; the title is the fallback for files with no tags at all.
  const tagsOf = (e: typeof all[number]) => versionTags(e.file);
  const tags = all.map(tagsOf);
  const tagClash = (t: string) => tags.indexOf(t) !== tags.lastIndexOf(t);
  // What the file name adds after its tags ("_wua" in "Terraria (Europe)_wua"),
  // else its format: the tell between two versions whose tags are the same.
  const tellOf = (e: typeof all[number]) => {
    const after = (e.file || '').replace(/^.*\)/, '').replace(/^[\s_.-]+/, '').trim();
    return (e.file || '').includes(')') && after ? after : e.ext ? `.${e.ext}` : '';
  };
  const tagExt = (e: typeof all[number]) => tagsOf(e) + '|' + tellOf(e);
  const tagExts = all.map(tagExt);
  const flagStyle = { fontFamily: EMOJI_FONT, letterSpacing: '2px' };
  const nameOf = (e: typeof all[number]): any => {
    const t = tagsOf(e);
    const plain = base(e) + (baseClash(e) ? ` (.${e.ext})` : '');
    if (!t || tagExts.indexOf(tagExt(e)) !== tagExts.lastIndexOf(tagExt(e))) return plain;
    const p = versionParts(e.file);
    const text = [p.region, ...p.rest].filter(Boolean).join(' · ')
      + (tagClash(t) && tellOf(e) ? ` · ${tellOf(e)}` : '');
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '7px', flexWrap: 'wrap' }}>
        {p.flags.length > 0 && <span style={flagStyle}>{p.flags.join('')}</span>}
        <span>{text}</span>
        {p.langs.length > 0 && <span style={{ ...flagStyle, fontSize: '12px', opacity: 0.85 }}>{p.langs.join('')}</span>}
      </span>
    );
  };
  const statusOf = (id: number) => (noFile(id) ? t('tile.noFileShort') : !onDisk(id) ? t('tile.notDownloaded') : '');

  const onDisk = (id: number) => (id === romId ? !!mainDownloaded : downloadedIds.has(id));

  showModal(
    <PickerModal title={t('tile.selectRegion')} items={all.map((entry) => ({
      key: entry.rom_id,
      label: <>
        {nameOf(entry)}
        {statusOf(entry.rom_id) && <span style={{ color: V2.fgMuted, marginLeft: '6px', whiteSpace: 'nowrap' }}>({statusOf(entry.rom_id)})</span>}
      </>,
      // On disk, to download, or not downloadable: the icon says it before the
      // text does. The version last played says so after its name.
      icon: noFile(entry.rom_id) ? <FaBan size={13} style={{ color: V2.fgFaint }} />
        : onDisk(entry.rom_id) ? <FaCheckCircle size={14} style={{ color: V2.success }} />
        : <FaDownload size={13} style={{ color: V2.fgMuted }} />,
      // Only a version on disk can have been the last one played: the tile's
      // default before any launch is the game itself, wherever its file is.
      trailing: entry.rom_id === lastUsedId && onDisk(entry.rom_id) && !noFile(entry.rom_id)
        ? <span style={{ marginLeft: 'auto', paddingLeft: '12px', fontSize: '11px', fontWeight: 600, color: V2.brand, whiteSpace: 'nowrap' }}>{t('tile.lastPlayed')}</span>
        : undefined,
      // A on a row downloads that version or starts it: say which.
      okHint: noFile(entry.rom_id) ? undefined : onDisk(entry.rom_id) ? t('tile.play') : t('tile.download'),
      onSelect: () => onSelected?.(entry.rom_id),
    }))} />
  );
}

// Region/language code -> flag emoji, ported from RomM's
// frontend/src/utils/index.ts (regionToEmoji / languageToEmoji). RomM accepts
// both the short ROM-tag code ("u", "j", "e") and the spelled-out name, since
// which one a row carries depends on the naming convention the file came from.
// An unrecognised value falls through to itself, so it still shows as text
// rather than vanishing — same as RomM.
const REGION_EMOJI: Record<string, string> = {
  as: '🇦🇺', australia: '🇦🇺',
  a: '🌏', asia: '🌏',
  b: '🇧🇷', bra: '🇧🇷', brazil: '🇧🇷',
  c: '🇨🇦', canada: '🇨🇦',
  ch: '🇨🇳', chn: '🇨🇳', china: '🇨🇳',
  e: '🇪🇺', eu: '🇪🇺', eur: '🇪🇺', europe: '🇪🇺',
  f: '🇫🇷', france: '🇫🇷',
  fn: '🇫🇮', finland: '🇫🇮',
  g: '🇩🇪', germany: '🇩🇪',
  gr: '🇬🇷', greece: '🇬🇷',
  h: '🇳🇱', holland: '🇳🇱',
  hk: '🇭🇰', 'hong kong': '🇭🇰',
  i: '🇮🇹', italy: '🇮🇹',
  j: '🇯🇵', jp: '🇯🇵', japan: '🇯🇵',
  k: '🇰🇷', korea: '🇰🇷',
  nl: '🇳🇱', netherlands: '🇳🇱',
  no: '🇳🇴', norway: '🇳🇴',
  r: '🇷🇺', russia: '🇷🇺',
  s: '🇪🇸', spain: '🇪🇸',
  sw: '🇸🇪', sweden: '🇸🇪',
  t: '🇹🇼', taiwan: '🇹🇼',
  u: '🇺🇸', us: '🇺🇸', usa: '🇺🇸',
  uk: '🇬🇧', england: '🇬🇧',
  unk: '🌎', unknown: '🌎',
  unl: '🌎', unlicensed: '🌎',
  w: '🌎', global: '🌎', world: '🌎',
};

export const GameTile = memo(function GameTile({ game, onOpen, onActiveCover, focusRef, index, onFocusIdx, focusable, resume, stateThumb, playMs }:
  { game: LibGame; onOpen: (g: LibGame) => void; onActiveCover: (uri: string | null) => void; focusRef?: React.Ref<any>; index?: number; onFocusIdx?: (i: number) => void; focusable?: boolean; resume?: boolean; stateThumb?: string | null; playMs?: number }) {
  const wide = !!game.screenshot || !!stateThumb;
  // Wide cards adopt the screenshot's NATURAL aspect ratio (RomM derives the
  // card width from the cover's true shape at a fixed height); 16:9 until loaded.
  const [shotRatio, setShotRatio] = useState(16 / 9);
  const uriRef = useRef<string | null>(null);
  const [focused, setFocused] = useState(false);
  const [iconDark, setIconDark] = useState(false);
  // _dlSucceeded: a list loaded before this session's download still says no.
  const [dl, setDl] = useState(!!game.is_downloaded || _dlSucceeded.has(game.rom_id));
  const [busy, setBusy] = useState<null | 'download' | 'delete' | 'launch'>(null);
  const [activeDlRomId, setActiveDlRomId] = useState<number>(game.rom_id);
  const dlProgress = useDownloadProgress(activeDlRomId, busy === 'download');
  // The ring is a fill, so it takes the unrounded value and moves every chunk.
  const dlPct = dlProgress?.exact ?? dlProgress?.percent ?? null;
  const globalDownloading = useIsDownloading(activeDlRomId);
  const downloading = busy === 'download' || globalDownloading;
  const ringColor = V2.brand;
  // A batch/global download for this tile finished successfully → light the dot
  // now instead of waiting for the next list refetch.
  const wasGlobalDl = useRef(false);
  useEffect(() => {
    if (wasGlobalDl.current && !globalDownloading && _dlSucceeded.has(game.rom_id)) setDl(true);
    wasGlobalDl.current = globalDownloading;
  }, [globalDownloading, game.rom_id]);
  // Track the list prop both ways: light when it turns downloaded, and CLEAR
  // when it turns not-downloaded (bulk "Remove downloaded" flips the prop with
  // no tile handler involved — the dot used to stay lit until re-entry). The
  // guards keep a transient refetch from undoing an in-flight or just-finished
  // download (_dlSucceeded is dropped again on delete by libCacheSetDownloaded).
  useEffect(() => {
    if (game.is_downloaded) setDl(true);
    else if (!downloading && !_dlSucceeded.has(game.rom_id)) setDl(false);
  }, [game.is_downloaded, downloading, game.rom_id]);
  // Offline: downloaded games still launch, but a fetch from the server can't
  // succeed — so block + visually dim download on not-yet-downloaded tiles
  // rather than letting the user trigger a guaranteed failure.
  // A save for this game on its way to RomM. Transient, and it takes the
  // top-left corner from whatever normally holds it — see the badge below.
  const syncing = useSaveActivityFor(game);
  const offline = useOffline();
  // An orphan blocks the same way: the server has no row to serve. This only
  // becomes reachable after its file is deleted (dl flips false while the entry
  // survives until the next walk), and without it the tile would offer a
  // download that is certain to 404.
  const downloadBlocked = (offline || !!game.is_orphan) && !dl;
  const [confirmDelete, setConfirmDelete] = useState(false);
  const confirmTimer = useRef<any>(null);
  const activate = () => { onActiveCover(uriRef.current); };

  // Multi-disc support on the cover: fetch the on-disk disc list when the tile
  // is first focused (for the disc-picker menu). The badge visibility is driven
  // by the backend is_multi_disc flag so it appears immediately.
  const [discs, setDiscs] = useState<LocalDisc[]>([]);
  const [discLast, setDiscLast] = useState<string>('');
  const discsTried = useRef(false);
  const pickableDiscs = discs.filter((d) => !d.is_m3u);
  const isMultiDisc = !!game.is_multi_disc && dl;
  // A version of this game speaks the device's preferred language.
  const prefLang = getPrefLang();
  const inPrefLang = !!prefLang && gameLanguage(prefLang, game) === 'yes';
  // A downloaded multi-FILE ROM whose members are regional variants (no disc
  // playlist). Detected once the on-disk entries are fetched (on focus).
  const discsAreRegion = discs.length > 0 && discs.every((d) => d.is_region);
  const isMultiRegion = !!game.region_count && game.region_count > 1;
  const [activeRegionId, setActiveRegionId] = useState<number>(game.rom_id);
  const [downloadedRegionIds, setDownloadedRegionIds] = useState<Set<number>>(new Set());
  const siblingFetchTried = useRef(false);
  const noFileRegionIds = useRef<Set<number>>(new Set());
  const ensureDiscs = async (force?: boolean) => {
    if ((discsTried.current && !force) || !dl) return;
    discsTried.current = true;
    try {
      const r = await getLocalDiscs(game.rom_id);
      setDiscs(r?.success ? (r.discs || []) : []);
      setDiscLast(r?.last || '');
    } catch { /* leave empty */ }
  };
  const ensureSiblings = async (force?: boolean): Promise<Set<number> | null> => {
    if ((siblingFetchTried.current && !force) || !isMultiRegion) return null;
    siblingFetchTried.current = true;
    try {
      const r = await getLocalSiblings(game.rom_id);
      if (r?.success) {
        const ids = new Set<number>(r.downloaded_ids || []);
        setDownloadedRegionIds(ids);
        noFileRegionIds.current = new Set<number>(r.no_file_ids || []);
        if (r.last) setActiveRegionId(r.last);
        return ids;
      }
    } catch { /* leave empty */ }
    return null;
  };
  // The picker must show what is on disk now, not what was there when the tile
  // was first focused: a delete or a download since then would read stale.
  const showRegionPicker = async () => {
    const ids = (await ensureSiblings(true)) || downloadedRegionIds;
    openRegionPicker(game.rom_id, game.name, game.sibling_roms || [], ids,
      activeRegionId, (picked) => handleRegionSelected(picked, ids), game.file_name,
      // The backend lists which versions are on disk, this one included; `dl`
      // is true once any version is.
      ids.has(game.rom_id), noFileRegionIds.current);
  };
  // Hold A to open the disc/region picker; a quick press launches. The OK
  // button's onActivate fires on the PRESS edge on Steam Deck, so we can't let
  // it launch (it would fire before a hold is recognised). Instead, for multi
  // games launch is driven entirely from the release handler: arm a timer on
  // A-down that opens the picker at 500ms; on release, if the timer hasn't fired
  // yet it was a short press → launch. onActivate is suppressed for multi games.
  const isMulti = isMultiRegion || isMultiDisc;
  const longFired = useRef(false);
  const pressTimer = useRef<any>(null);
  // Set when a press starts on an overlay sub-button (Details / Delete). The
  // multi-game OK handlers below run on the PARENT and aren't stopped by the
  // child's stopPropagation, so without this a tap on Details would also launch.
  const subPress = useRef(false);
  const openVersions = () => {
    if (isMultiRegion) {
      void showRegionPicker();
    } else {
      openDiscPicker(game.rom_id, game.name, discs, discLast, setBusy,
        () => ensureDiscs(true));
    }
  };
  const onBtnDown = (e: any) => {
    if (subPress.current) return;
    if (e?.detail?.button === GamepadButton.OK && isMulti) {
      longFired.current = false;
      if (pressTimer.current) clearTimeout(pressTimer.current);
      pressTimer.current = setTimeout(() => {
        longFired.current = true;
        pressTimer.current = null;
        openVersions();
      }, 500);
    }
  };
  const onBtnUp = (e: any) => {
    if (subPress.current) {
      subPress.current = false;
      if (pressTimer.current) { clearTimeout(pressTimer.current); pressTimer.current = null; }
      return;
    }
    if (e?.detail?.button === GamepadButton.OK && isMulti) {
      // Short press (timer still pending) → launch the default; long press
      // already opened the picker, so do nothing.
      if (pressTimer.current) {
        clearTimeout(pressTimer.current); pressTimer.current = null;
        if (!longFired.current) primary();
      }
    }
  };

  // Button scheme (RomM GameActions): A = download (if absent) / launch (if
  // present); X = details; Y = delete. Mouse: overlay buttons mirror these.
  const doDownload = async () => {
    if (busy) return;
    if (downloadBlocked) {
      toaster.toast({ title: t('tile.offline'), body: t('tile.offlineGame') });
      return;
    }
    // Before the busy/active flags: they repaint the tile as downloading, and
    // nothing is downloading until this modal has been answered.
    if (!claimDownloadStart(game.rom_id)) return;
    await maybePromptSwitchFirmware(game.rom_id);
    setBusy('download');
    setActiveDlRomId(game.rom_id);
    _setDlActive(game.rom_id, true, game.name);
    releaseDownloadStart(game.rom_id);
    try {
      const start = await downloadGame(game.rom_id);
      if (!start?.success) { toaster.toast({ title: t('tile.downloadFailed'), body: start?.message || t('common.error') }); return; }
      const res = await awaitDownload(game.rom_id);
      if (res.ok) {
        setDl(true); libCacheSetDownloaded(game.rom_id, true);
        if (!res.warning) toaster.toast({
          title: t('tile.downloaded'), body: game.name,
          logo: <ToastCover romId={game.rom_id} hasCover={game.has_cover} />,
          // Clicking the toast opens the game it names. Origin is the library
          // root because the toast can outlive whatever page started the
          // download — backing out to a page that's no longer there would strand
          // the user.
          onClick: () => openGameById(game.rom_id, game.name, "/romm-sync-library"),
        });
      }
      else if (res.removed) {
        // Not a failure. The game was deleted on RomM and we have just found
        // out the only way counts allow — by touching it.
        toaster.toast({ title: t('tile.goneFromRomm'), body: t('tile.removedFromServer', { name: game.name }) });
        libCacheDrop(game.rom_id);
      }
      else if (!res.cancelled && !res.shown) toaster.toast({ title: t('tile.downloadFailed'), body: res.message || t('common.error') });
    } catch (e) { toaster.toast({ title: t('tile.downloadFailed'), body: String(e) }); }
    finally { _setDlActive(game.rom_id, false); setBusy(null); }
  };
  const doLaunch = async () => {
    if (busy) return;
    // A on a tile has no dimmed state to read, so say it out loud instead.
    if (emulatorProblem(standaloneFor(_emuStatus, game.platform, game.platform_slug))) await loadEmulatorStatus();
    if (cannotLaunch(_emuStatus, game.platform, game.platform_slug)) {
      const alt = standaloneFor(_emuStatus, game.platform, game.platform_slug);
      toaster.toast({
        title: t('tile.noEmulator'),
        body: emulatorProblem(alt) || (alt ? t('tile.emulatorMissing', { emulator: alt.name, platform: game.platform || t('tile.thisPlatform') })
                  : t('tile.installFromHome')),
      });
      return;
    }
    setBusy('launch');
    try {
      if (!await introBeforeLaunch(game.rom_id, game.name, null)) return;
      const r = await launchGameSmart(game.rom_id, null, null, !!resume);
      if (r?.save_conflict) {
        // Same as runLaunch: ask, then the relaunch applies the answer.
        const a = await askSaveConflict(r.save_conflict);
        if (a !== 'later') {
          await resolveSaveConflict(r.save_conflict.id, a, false);
          setTimeout(() => void doLaunch(), 0);
        }
        return;
      }
      if (r?.ps3_link) {
        if (await askPs3Link(r.ps3_link)) setTimeout(() => void doLaunch(), 0);
        return;
      }
      // No success toast — the screen transitions to the launch immediately, so
      // the toast just races the thing it announces. Surface failures only.
      if (!r?.success && !offerCoreInstall(r, () => void doLaunch())) {
        toaster.toast({ title: t('common.launchFailed'),
          body: tMsg(r?.message_key, r?.message_vars, r?.message || t('common.error')) });
      }
    } catch (e) { toaster.toast({ title: t('common.launchFailed'), body: String(e) }); }
    finally { setBusy(null); }
  };
  const handleRegionSelected = async (selectedRomId: number, onDisk?: Set<number>) => {
    // `onDisk` is what the picker was opened with: this closure is older than
    // the state update ensureSiblings made just before.
    const isAlreadyDownloaded = (onDisk || downloadedRegionIds).has(selectedRomId);
    if (!isAlreadyDownloaded) {
      if (busy) { toaster.toast({ title: t('tile.busy'), body: t('tile.busyBody') }); return; }
      if (offline) {
        toaster.toast({ title: t('tile.offline'), body: t('tile.offlineVersion') });
        return;
      }
      // Before the busy/active flags — see doDownload above.
      if (!claimDownloadStart(selectedRomId)) return;
      await maybePromptSwitchFirmware(selectedRomId);
      setBusy('download');
      setActiveDlRomId(selectedRomId);
      _setDlActive(selectedRomId, true, game.name);
      releaseDownloadStart(selectedRomId);
      try {
        const start = await downloadGame(selectedRomId);
        if (!start?.success) { toaster.toast({ title: t('tile.downloadFailed'), body: start?.message || t('common.error') }); return; }
        const res = await awaitDownload(selectedRomId);
        if (res.ok) {
          setDownloadedRegionIds(prev => new Set([...prev, selectedRomId]));
          // Any version counts: the backend marks the whole game downloaded
          // once one of its versions is on disk.
          setDl(true); libCacheSetDownloaded(game.rom_id, true);
          // The main rom's art even when a regional sibling was the download —
          // it's the same game, and only `game` carries a known has_cover.
          if (!res.warning) toaster.toast({
            title: t('tile.downloaded'), body: game.name,
            logo: <ToastCover romId={game.rom_id} hasCover={game.has_cover} />,
            // The main rom again, not selectedRomId: the detail page is the
            // game's, and regional siblings don't have one of their own.
            onClick: () => openGameById(game.rom_id, game.name, "/romm-sync-library"),
          });
        } else {
          if (!res.cancelled && !res.shown) toaster.toast({ title: t('tile.downloadFailed'), body: res.message || t('common.error') });
          return;
        }
      } catch (e) { toaster.toast({ title: t('tile.downloadFailed'), body: String(e) }); return; }
      finally { _setDlActive(selectedRomId, false); setBusy(null); }
    }
    // After download (or if already downloaded): check if this region is multi-disc
    try {
      const localDiscs = await getLocalDiscs(selectedRomId);
      const discList: LocalDisc[] = localDiscs?.success ? (localDiscs.discs || []) : [];
      const pickable = discList.filter((d: LocalDisc) => !d.is_m3u);
      if (discList.length > 1 || pickable.length > 1) {
        openDiscPicker(selectedRomId, game.name, discList, localDiscs?.last || '', setBusy);
      } else {
        await runLaunch(game.rom_id, game.name, null, game.name, setBusy, undefined, selectedRomId);
      }
    } catch {
      await runLaunch(game.rom_id, game.name, null, game.name, setBusy, undefined, selectedRomId);
    }
  };
  const doDelete = async () => {
    if (busy) return;
    setBusy('delete');
    try {
      const r = await deleteGameAsking(game.rom_id, game.name);
      if (!r) return;
      if (r.success) {
        setDl(false); libCacheSetDownloaded(game.rom_id, false);
        // The backend takes the other versions with it.
        setDownloadedRegionIds(new Set());
        toaster.toast({ title: t('tile.deleted'), body: game.name });
      }
      else toaster.toast({ title: t('tile.deleteFailed'), body: r?.message || t('common.error') });
    } catch (e) { toaster.toast({ title: t('tile.deleteFailed'), body: String(e) }); }
    finally { setConfirmDelete(false); setBusy(null); }
  };
  // Two-step confirm on the cover (matching the details page): the first delete
  // press arms it (button turns into a check), the second within 3s commits.
  const requestDelete = () => {
    if (busy) {
      if (busy === 'delete') toaster.toast({ title: t('tile.deleting'), body: game.name });
      return;
    }
    // An orphan's local copy is the only one left, and a two-press gesture on a
    // cover tile is too easy to fire by accident for something unrecoverable.
    // Send it to the details page, which has room to say why.
    if (game.is_orphan) {
      toaster.toast({ title: t('tile.goneFromRomm'), body: t('tile.openToDeleteOnlyCopy') });
      onOpen(game);
      return;
    }
    if (confirmDelete) { doDelete(); return; }
    void countLocalSaves(game.rom_id).catch(() => 0).then((n) => toaster.toast({ title: t('tile.deleteAsk'),
      body: t(n > 0 ? 'tile.pressAgainDeleteSaves' : 'tile.pressAgainDelete', { name: game.name }) }));
    setConfirmDelete(true);
    if (confirmTimer.current) clearTimeout(confirmTimer.current);
    confirmTimer.current = setTimeout(() => setConfirmDelete(false), 3000);
  };
  // Y: the game's menu. Delete lives there now (confirmed inside the panel),
  // so a stray Y can no longer arm it straight from the grid.
  const openMenu = () => openGameMenu({
    romId: game.rom_id, name: game.name, platform: game.platform, hasCover: game.has_cover,
    downloaded: dl, noFile: !!game.no_server_file,
    primary: {
      label: dl ? (resume ? t('tile.resume') : t('tile.play')) : game.no_server_file ? t('tile.noFile') : t('tile.download'),
      disabled: !dl && (!!game.no_server_file || downloadBlocked),
      run: primary,
    },
    onDetails: () => onOpen(game),
    onRegions: isMultiRegion ? () => { void showRegionPicker(); } : undefined,
    onDiscs: isMultiDisc && !isMultiRegion
      ? () => openDiscPicker(game.rom_id, game.name, discs, discLast, setBusy, () => ensureDiscs(true))
      : undefined,
    // An orphan's local copy is the only one left: Details has room to say so.
    onDelete: game.is_orphan ? undefined : () => { void doDelete(); },
  });
  const primary = () => {
    if (dl) doLaunch();
    else if (game.no_server_file) toaster.toast({ title: t('tile.noFile'), body: t('tile.noFileBody') });
    else doDownload();
  };

  // Keep our own handle on the DOM node (for the focus reveal/glimpse) while
  // still honoring the parent's object-or-callback focusRef.
  const selfRef = useRef<any>(null);
  const setRefs = (el: any) => {
    const prev = selfRef.current;
    selfRef.current = el;
    // Register by rom_id so the post-session focus restore can aim at the tile
    // the user actually launched instead of the first one in the grid. Cleared
    // on unmount (el === null) so detached nodes are not held or focused.
    // Every copy is kept: the same game is on Home twice (Continue playing +
    // Recently Downloaded) and again in the library, and the one to focus is
    // whichever is on screen — see tileElFor.
    try {
      if (el) {
        let set = _tileElsByRomId.get(game.rom_id);
        if (!set) _tileElsByRomId.set(game.rom_id, set = new Set());
        set.add(el);
      } else if (prev) {
        const set = _tileElsByRomId.get(game.rom_id);
        set?.delete(prev);
        if (set && !set.size) _tileElsByRomId.delete(game.rom_id);
      }
    } catch { /* ignore */ }
    if (typeof focusRef === 'function') focusRef(el);
    else if (focusRef) (focusRef as any).current = el;
  };
  // `focusable: false` while the containing panel is hidden — display:none does
  // NOT drop a Focusable from Steam's nav tree (verified on-device: hidden
  // tiles sit at rect 0×0 and spatial nav happily jumps to them — "phantom"
  // focus with a live footer legend but no visible selection).
  return (
    <Focusable noFocusRing className="romm-gt-wrap" data-nav-id={`game:${game.rom_id}`}
      aria-label={[game.name, dl && t('tile.downloaded'), syncing && t('tile.syncing')].filter(Boolean).join(', ')}
      {...({ focusable: focusable !== false } as any)}
      ref={setRefs}
      onActivate={(e: any) => {
        // A press that started on an overlay sub-button (Details / Delete) must
        // not also activate the cover — Steam routes the tap to this parent
        // Focusable since the sub-buttons are plain divs.
        if (subPress.current) { subPress.current = false; return; }
        // A real mouse click on the cover opens the game, as RomM's card does;
        // launching takes the Play button in the middle. The desktop host
        // routes clicks here too, and only a pointer click carries a click
        // count — the pad's A arrives as a synthetic click with detail 0.
        if (typeof e?.detail === 'number' && e.detail > 0) { onOpen(game); return; }
        // Multi games drive launch from the release handler (onBtnUp) so a hold
        // can open the picker without the press-edge activation launching first.
        // The keyboard has no onButtonUp behind it, so Enter / Space follows the
        // same tap-or-hold split on its own key release.
        if (isMulti && e?.type === 'keydown') {
          if (e.repeat || pressTimer.current) return;
          const key = e.key;
          longFired.current = false;
          const onKeyUp = (ke: KeyboardEvent) => {
            if (ke.key !== key) return;
            window.removeEventListener('keyup', onKeyUp, true);
            if (pressTimer.current) {
              clearTimeout(pressTimer.current); pressTimer.current = null;
              if (!longFired.current) primary();
            }
          };
          window.addEventListener('keyup', onKeyUp, true);
          pressTimer.current = setTimeout(() => {
            longFired.current = true;
            pressTimer.current = null;
            openVersions();
          }, 500);
          return;
        }
        if (isMulti) { longFired.current = false; return; }
        primary();
      }}
      onClick={() => onOpen(game)}
      onButtonDown={onBtnDown}
      onButtonUp={onBtnUp}
      onSecondaryButton={() => onOpen(game)}
      onSecondaryActionDescription={t('tile.details')}
      onOptionsButton={openMenu}
      onOptionsActionDescription={t('tile.options')}
      onOKActionDescription={dl ? (resume ? t('tile.resume') : t('tile.launch')) : game.no_server_file ? t('tile.noFile') : t('tile.download')}
      onFocus={() => { setFocused(true); activate(); ensureDiscs(); ensureSiblings(); scheduleDetailPrefetch(game.rom_id); if (index !== undefined) onFocusIdx?.(index); _tileFocusScrub(selfRef.current, game.name); }}
      onBlur={() => { setFocused(false); cancelDetailPrefetch(); }}
      onMouseEnter={() => { setFocused(true); activate(); ensureDiscs(); ensureSiblings(); }}
      onMouseLeave={() => setFocused(false)}
      style={{
        cursor: 'pointer', display: 'flex', flexDirection: 'column', gap: '7px',
        // Resume tiles size themselves: the row can't know in advance whether a
        // state screenshot will arrive and turn a portrait card landscape, so
        // the portrait width lives here rather than on the row's wrapper.
        ...(resume && !wide ? { width: '132px' } : {}),
      }}
    >
      <div className="romm-gt-cover" style={{
        position: 'relative', overflow: 'hidden',
        // Wide (continue-playing) cards are a fixed-height 16:9 screenshot with
        // natural width; portrait cards keep the cover's 3:4 footprint.
        ...(wide ? { height: '176px', aspectRatio: String(shotRatio) } : {}),
        transform: 'scale(1)',
        transition: 'transform 0.18s ease, box-shadow 0.18s ease',
        borderRadius: V2.radiusArt,
        ...V2Focus.tile(focused),
      }}>
        {wide ? (
          <>
            {stateThumb
              ? <StateArt uri={stateThumb} onLoaded={(u) => { uriRef.current = u; }} onRatio={setShotRatio} />
              : <ScreenshotArt path={game.screenshot!} onLoaded={(u) => { uriRef.current = u; }} onRatio={setShotRatio} />}
            <CoverPip romId={game.rom_id} hasCover={game.has_cover} hidden={focused} />
          </>
        ) : (
          <GameCover romId={game.rom_id} hasCover={game.has_cover}
            onLoaded={(u) => { uriRef.current = u; }} />
        )}
        {/* Platform icon badge — top-right circular scrim with the real RomM
            platform icon (RomM GameCard .r-gc__platform-icon: 7px inset, 3px
            pad, 78% black scrim, 12%-white border, always visible). */}
        {game.platform_slug && (
          <div style={{
            position: 'absolute', top: '7px', right: '7px', zIndex: 2,
            padding: '3px', borderRadius: '50%',
            ...coverPill(iconDark),
            lineHeight: 0, transition: 'background 0.2s ease, border-color 0.2s ease',
          }}>
            <div style={{
              width: '22px', height: '22px', display: 'flex',
              alignItems: 'center', justifyContent: 'center', color: 'inherit',
            }}>
              <PlatformIcon slug={game.platform_slug} size={22} onTone={setIconDark} />
            </div>
          </div>
        )}
        {/* Save going up — top-left, and it takes that corner from the
            downloaded dot, the region badge and the orphan badge for as long
            as it lasts. It wins because it is the only one of the four that is
            about to stop being true: the others state a standing fact and can
            wait a few seconds to say it again.

            Unlike its neighbours this does NOT fade out on focus. They step
            aside so the action overlay reads cleanly; this is the answer to
            "did my save go up?", and hiding it from the person looking
            straight at the tile would defeat it. */}
        {syncing && (
          <div style={{
            position: 'absolute', left: '7px', top: '7px', zIndex: 3,
            display: 'inline-flex', alignItems: 'center', gap: '4px',
            padding: '2px 6px', borderRadius: V2.radiusPill, fontSize: '10px', fontWeight: 600,
            ...coverPill(iconDark),
            transition: 'background 0.2s ease, border-color 0.2s ease',
          }}>
            <FaCloudUploadAlt size={9} />
          </div>
        )}

        {/* Downloaded status dot — top-left corner, opposite the platform
            icon so the two affordances don't collide. Hidden for multi-region
            games (the region badge replaces it). */}
        {dl && !isMultiRegion && !game.is_orphan && !syncing && (
          <div style={{
            position: 'absolute', top: '7px', left: '7px', zIndex: 2,
            width: '10px', height: '10px', borderRadius: '50%',
            background: V2.success, boxShadow: '0 0 0 2px rgba(0,0,0,0.45)',
          }} />
        )}

        {/* Region badge — globe icon + region count, top-left corner. Shown for
            multi-region games so the region picker is discoverable. */}
        {isMultiRegion && !syncing && (
          <div style={{
            position: 'absolute', left: '7px', top: '7px', zIndex: 2,
            display: 'inline-flex', alignItems: 'center', gap: '4px',
            padding: '2px 6px', borderRadius: V2.radiusPill, fontSize: '10px', fontWeight: 600,
            ...coverPill(iconDark),
            opacity: focused ? 0 : 1,
            transition: 'opacity 0.18s ease, background 0.2s ease, border-color 0.2s ease',
          }}>
            <FaGlobe size={9} />{game.region_count}
          </div>
        )}

        {/* Orphan badge — this game is on disk but no longer exists on RomM, so
            the copy in front of the user is the only one left. Warning-toned
            rather than danger: nothing is broken, the game just stands alone now.

            Top-left, and it REPLACES the downloaded dot rather than sitting over
            it — same corner, same coordinates, and an orphan is downloaded by
            construction, so stacking them was a guaranteed overlap. The dot is
            absorbed into the pill instead (still conditional on dl, which can
            turn false if the user deletes the file before the next walk drops
            the entry), so one element carries both facts.

            Cannot co-occur with the region badge: a removed game has no server
            rows left to have regions with. */}
        {game.is_orphan && !syncing && (
          <div style={{
            position: 'absolute', left: '7px', top: '7px', zIndex: 2,
            display: 'inline-flex', alignItems: 'center', gap: '5px',
            padding: '2px 6px', borderRadius: V2.radiusPill, fontSize: '10px', fontWeight: 600,
            ...coverPill(iconDark),
            // Keeps its warning tone, restated for whichever scrim it landed on.
            border: `1px solid ${pillWarning(iconDark)}`, color: pillWarning(iconDark),
            opacity: focused ? 0 : 1,
            transition: 'opacity 0.18s ease, background 0.2s ease, border-color 0.2s ease',
          }}>
            {dl && (
              <span style={{
                width: '7px', height: '7px', borderRadius: '50%',
                background: pillSuccess(iconDark), flexShrink: 0,
              }} />
            )}
            <FaUnlink size={9} />
          </div>
        )}

        {/* Multi-disc badge — a small disc-count pill (RomM-style scrim chip)
            shown for downloaded multi-disc games so the hold-A picker is
            discoverable. Shows the actual count once fetched, otherwise a
            generic disc icon. */}
        {/* Play time (Home's Most played row) — bottom-left; a disc-count
            pill, when there is one, steps up above it. */}
        {playMs != null && (
          <div style={{
            position: 'absolute', left: '7px', bottom: '7px', zIndex: 2,
            display: 'inline-flex', alignItems: 'center', gap: '4px',
            padding: '3px 7px', borderRadius: V2.radiusPill, fontSize: '11px', fontWeight: 700,
            ...coverPill(iconDark),
            opacity: focused ? 0 : 1,
            transition: 'opacity 0.18s ease, background 0.2s ease, border-color 0.2s ease',
          }}>
            <FaStopwatch size={9} />{fmtPlayTime(playMs)}
          </div>
        )}
        {dl && isMultiDisc && (
          <div style={{
            position: 'absolute', left: '7px', bottom: playMs != null ? '32px' : '7px', zIndex: 2,
            display: 'inline-flex', alignItems: 'center', gap: '4px',
            padding: '2px 6px', borderRadius: V2.radiusPill, fontSize: '10px', fontWeight: 600,
            ...coverPill(iconDark),
            opacity: focused ? 0 : 1,
            transition: 'opacity 0.18s ease, background 0.2s ease, border-color 0.2s ease',
          }}>
            {discsAreRegion
              ? <><FaGlobe size={9} />{discs.length || game.disc_count || ''}</>
              : <><FaClone size={9} />{game.disc_count || pickableDiscs.length || ''}</>}
          </div>
        )}

        {/* Region + language flag chips — bottom-right, the one corner the
            other badges don't use (platform icon top-right, downloaded dot /
            region / orphan top-left, disc count bottom-left).

            This is RomM's Card Flags.vue: one translucent chip per axis, at
            most three emoji each, titled with the full list. Like the rest of
            the corner badges they fade out on focus so the action overlay is
            unobstructed.

            On a wide (continue-playing) card the same corner already holds the
            CoverPip box art, so the chips step to the left of it — 46px pip +
            its 6px inset + a 6px gap — instead of covering the cover. */}
        {/* Not on Most played covers: the play time pill is the point there. */}
        {playMs == null && ((game.regions?.length || 0) > 0 || (game.languages?.length || 0) > 0 || inPrefLang) && (
          <div style={{
            position: 'absolute', bottom: '7px', zIndex: 2,
            right: wide && game.has_cover ? '58px' : '7px',
            display: 'flex', alignItems: 'center', gap: '4px',
            maxWidth: 'calc(100% - 14px)', overflow: 'hidden',
            opacity: focused ? 0 : 1, transition: 'opacity 0.18s ease',
            // Faded is not gone: an invisible chip still takes the click, and this
            // corner is where the action overlay puts Delete and Versions.
            pointerEvents: focused ? 'none' : 'auto',
          }}>
            {/* The preferred language's code, when any version of the game
                speaks it: the one chip that answers the question a reader
                has, whichever version is the tile. */}
            {inPrefLang && (
              <div title={t('tile.versionIn', { language: tLanguage(prefLang) })}
                style={{
                  display: 'inline-flex', alignItems: 'center',
                  padding: '2px 5px', borderRadius: V2.radiusPill,
                  fontSize: '10px', fontWeight: 700, lineHeight: 1.2, letterSpacing: '0.04em',
                  ...coverPill(iconDark), color: V2.brandHover,
                  transition: 'background 0.2s ease, border-color 0.2s ease',
                }}>{prefLang.toUpperCase()}</div>
            )}
            {([['regions', game.regions, regionToEmoji],
               ['languages', game.languages, languageToEmoji]] as const)
              .filter(([, vals]) => (vals?.length || 0) > 0)
              .map(([kind, vals, toEmoji]) => (
                <div key={kind} title={`${kind === 'regions' ? t('tile.regions') : t('tile.languages')}: ${vals!.join(', ')}`}
                  style={{
                    display: 'inline-flex', alignItems: 'center', gap: '2px',
                    padding: '2px 5px', borderRadius: V2.radiusPill,
                    fontSize: '10px', lineHeight: 1.2, whiteSpace: 'nowrap',
                    fontFamily: EMOJI_FONT,
                    ...coverPill(iconDark),
                    transition: 'background 0.2s ease, border-color 0.2s ease',
                  }}>
                  {vals!.slice(0, 3).map((v) => <span key={v}>{toEmoji(v)}</span>)}
                </div>
              ))}
          </div>
        )}

        {/* GameActions overlay — gradient scrim, center primary (download/play),
            bottom Details + Delete; revealed on hover/focus. The reveal is
            ALSO driven by CSS :hover (.romm-gt-actions/.romm-gt-primary/
            .romm-gt-scrim) so the mouse can reach the buttons even when no
            React onMouseEnter fires — on desktop the pointer often ends up
            inside a cover without crossing its boundary (gamepad mode toggles
            body pointer-events), which left the buttons unclickable. */}
        <div className="romm-gt-scrim" style={{
          position: 'absolute', inset: 0, borderRadius: V2.radiusArt, pointerEvents: 'none',
          background: 'linear-gradient(to top, rgba(0,0,0,0.78) 0%, rgba(0,0,0,0) 55%)',
          opacity: focused ? 1 : 0, transition: 'opacity 0.18s ease',
        }} />
        {/* Outer-only download glow — a blurred copy of the arc painted BEHIND
            the opaque white button, so the button masks the inner half and only
            the outward halo escapes. */}
        {downloading && (
          <div style={{
            position: 'absolute', top: '50%', left: '50%',
            transform: 'translate(-50%,-50%)', pointerEvents: 'none',
          }}>
            <ProgressRing pct={dlPct} size={48} stroke={4} glow color={ringColor} />
          </div>
        )}
        {/* Center primary (A) — emphasized white round button (RomM Play). */}
        <div
          className="romm-gt-primary"
          onClick={(e: any) => { e.stopPropagation(); primary(); }}
          style={{
            position: 'absolute', top: '50%', left: '50%', transform: 'translate(-50%,-50%)',
            ...roundBtn(44, 'emphasized'), boxShadow: '0 2px 10px rgba(0,0,0,0.55)',
            // Stay visible while downloading so the fill ring is always shown,
            // even if focus moves away mid-download. Same for a save going up:
            // the corner chip is the unfocused tile's answer, but on the tile
            // you are actually pointing at, the button is where the eye is —
            // and a plain Play there says nothing about the upload.
            opacity: (focused || downloading || syncing) ? (downloadBlocked ? 0.4 : 1) : 0,
            filter: downloadBlocked ? 'grayscale(1)' : 'none',
            transition: 'opacity 0.18s ease',
          }}>
          {/* While downloading, the progress ring rides ON the button's border:
              the 44px button has radius 22, so a 48px ring with a 4px stroke has
              its circle radius at exactly (48-4)/2 = 22, centered on the rim. */}
          {downloading && (
            <div style={{
              position: 'absolute', top: '50%', left: '50%',
              transform: 'translate(-50%,-50%)', pointerEvents: 'none',
            }}>
              <ProgressRing pct={dlPct} size={48} stroke={4} color={ringColor} />
            </div>
          )}
          {downloading
            ? (dlProgress?.state === 'extracting' ? <FaBoxOpen size={15} /> : <FaDownload size={15} />)
            : busy === 'launch'
              ? <FaSync size={16} style={{ animation: 'spin 1s linear infinite' }} />
              /* Ranked below launching: if you just pressed Play, what that
                 press did outranks a background upload. The button still
                 launches while it shows this — the glyph reports what is
                 happening, it does not change what A does. */
              : syncing ? <FaCloudUploadAlt size={15} />
                : dl ? <FaPlay size={15} style={{ marginLeft: '2px' }} /> : game.no_server_file ? <FaBan size={15} /> : <FaDownload size={15} />}
        </div>
        {/* Bottom row: Details (X) + Delete (Y, when downloaded) — glass buttons. */}
        <div className="romm-gt-actions" style={{
          position: 'absolute', left: '8px', right: '8px', bottom: '8px',
          display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          opacity: focused ? 1 : 0, transform: focused ? 'translateY(0)' : 'translateY(6px)',
          transition: 'opacity 0.18s ease, transform 0.18s ease',
        }}>
          <div onPointerDown={() => { subPress.current = true; }}
            onClick={(e: any) => { e.stopPropagation(); subPress.current = false; onOpen(game); }} className="romm-gt-btn" style={roundBtn(30, 'glass')}>
            <FaInfoCircle size={13} />
          </div>
          {/* The picker is otherwise a gamepad hold only (OK for 500ms); this is
              the way to it from a mouse or keyboard. Same picker, same handler. */}
          {isMultiRegion && (
            <div onPointerDown={() => { subPress.current = true; }}
              onClick={(e: any) => {
                e.stopPropagation(); subPress.current = false;
                void showRegionPicker();
              }}
              title={t('tile.versions')} className="romm-gt-btn" style={roundBtn(30, 'glass')}>
              <FaGlobe size={13} />
            </div>
          )}
          {dl && (
            <div onPointerDown={() => { subPress.current = true; }}
              onClick={(e: any) => { e.stopPropagation(); subPress.current = false; requestDelete(); }}
              className="romm-gt-btn"
              style={{
                ...roundBtn(30, 'danger'),
                // Armed state: solid red fill + check glyph, so it's clear the
                // next press commits the delete.
                ...(confirmDelete ? { background: V2.danger, borderColor: V2.danger, color: '#fff' } : {})
              }}>
              {busy === 'delete'
                ? <FaSync size={12} style={{ animation: 'spin 1s linear infinite' }} />
                : confirmDelete ? <FaCheck size={12} /> : <FaTrash size={12} />}
            </div>
          )}
        </div>
      </div>
      <div style={{
        fontSize: '11.5px', color: focused ? V2.fg : V2.fg2, textAlign: 'center',
        whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
        transition: 'color 0.18s', padding: '0 1px',
        // Wide cards have no fixed-width parent — pin the label to the art's
        // width so a long name ellipsises instead of widening the card.
        ...(wide ? { width: 0, minWidth: '100%', maxWidth: '100%' } : {}),
      }}>
        {game.name}
      </div>
    </Focusable>
  );
});

// One image fetched by RomM resource path (collection mosaic cells), base64
// via the backend, cached. Renders nothing visible until loaded.
export function PathImage({ path }: { path: string }) {
  const ik = `img:${path}`;
  const [uri, setUri] = useState<string | null>(peekCover(ik) ?? null);
  // Not viewport-gated: IO doesn't fire on gamepad focus-scroll under gamescope.
  useEffect(() => {
    let alive = true;
    const p = peekCover(ik);
    if (p !== undefined) { setUri(p); return; }
    (async () => {
      try { const u = await awaitCover(ik, () => qGetImageBg(path)); if (alive) setUri(u); }
      catch { /* ignore */ }
    })();
    return () => { alive = false; };
  }, [path]);
  return (
    <div style={{ width: '100%', height: '100%', background: V2.coverPlaceholder, overflow: 'hidden' }}>
      {uri && <img src={uri} style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />}
    </div>
  );
}

// Collection cover mosaic — 1 cover fills the box, 2+ paint a 2×2 grid
// (RomM CollectionMosaic). Portrait 3:4 to match the game cards.
export function CollectionMosaic({ covers }: { covers: string[] }) {
  const cs = (covers || []).slice(0, 4);
  return (
    <div style={{
      position: 'relative', width: '100%', aspectRatio: '3 / 4',
      borderRadius: V2.radiusLg, overflow: 'hidden', background: V2.coverPlaceholder,
      display: 'grid',
      gridTemplateColumns: cs.length <= 1 ? '1fr' : '1fr 1fr',
      gridTemplateRows: cs.length <= 1 ? '1fr' : '1fr 1fr',
    }}>
      {cs.length === 0 ? (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: V2.fgMuted }}>
          <FaBookmark size={20} />
        </div>
      ) : cs.map((p, i) => <PathImage key={i} path={p} />)}
    </div>
  );
}

// Collection tile — mosaic cover + kind badge + name/count below, with the
// focus scale + brand glow (RomM CollectionTile).
export const CollectionTile = memo(function CollectionTile({ group, onOpen, focusRef, focusable }: { group: LibGroup; onOpen: (g: LibGroup) => void; focusRef?: React.Ref<any>; focusable?: boolean }) {
  const [focused, setFocused] = useState(false);
  // Virtual (autogenerated) collections key their sync by the opaque base64 id
  // (== group.key), and still can't be local-deleted wholesale — removal below
  // looks collections up by name.
  const isVirtual = !!group.virtual;
  // Per-tile auto-sync state (optimistic), so Y toggles sync straight from the
  // collections grid/rail and the green dot reflects it instantly.
  const [synced, setSynced] = useState(!!group.synced);
  // Live sync state from the shared poll — drives the download ring (same as
  // game covers) while this collection is actively downloading.
  const live = useCollectionSync(group.key);
  const syncing = live?.state === 'syncing';
  const syncPct = live?.pct != null ? live.pct
    : (live && live.total ? Math.round(((live.downloaded || 0) / live.total) * 100) : 0);
  const toggleSync = async () => {
    const next = !synced;
    setSynced(next);
    try {
      const ok = await toggleCollectionSync(group.key, next);
      if (ok === false) throw new Error('backend declined');
      toaster.toast({ title: next ? t('sync.on') : t('sync.off'), body: group.label });
    } catch (e) {
      setSynced(!next); // revert
      toaster.toast({ title: t('sync.toggleFailed'), body: String(e) });
    }
  };
  // Collection actions menu (same as the in-collection header menu): one-shot
  // "Sync missing" + destructive "Remove downloaded" (arm→confirm). Reached by
  // HOLDING A on the tile (or right-click / the ⋯ chip for mouse).
  const removeArmed = useRef(false);
  const doTileRemove = async () => {
    try {
      if (synced) { await toggleCollectionSync(group.key, false); setSynced(false); }
      const ok = await deleteCollectionRoms(group.key, 'collection');
      if (ok === false) throw new Error('backend declined');
      // Mirror the deletion into the shared caches (these games also live in
      // their platform lists), then refetch whatever is mounted — without this
      // the dots stayed lit until the group was re-entered.
      const list = _libGamesCache.get(`collection:${group.key}`) || [];
      for (const g of list) if (g.is_downloaded) libCacheSetDownloaded(g.rom_id, false);
      libCacheDelete(`collection:${group.key}`);
      _broadcastLibRefresh();
    } catch (e) { toaster.toast({ title: t('tile.removeFailed'), body: String(e) }); }
  };
  const openMenu = () => {
    const armed = removeArmed.current;
    showContextMenu(
      <Menu label={group.label} onCancel={() => { removeArmed.current = false; }}>
        <MenuItem onSelected={async () => {
          const res = await getLibraryGames('collection', group.key).catch(() => null);
          const missing = res?.success ? (res.games || []).filter((g: LibGame) => !g.is_downloaded && !g.no_server_file).map((g: LibGame) => ({ id: g.rom_id, name: g.name })) : [];
          if (!missing.length) { toaster.toast({ title: t('sync.nothing'), body: t('sync.allDownloaded') }); return; }
          // Shared module-level batch: same job key as the collection page, so
          // opening the collection mid-batch shows the running header progress.
          // Toast click reuses the tile's own open handler, so it lands on the
          // collection with the same sibling list the tile would have given it.
          runCollectionBatch(`collection:${group.key}`, missing, () => onOpen(group));
        }}>{isVirtual ? t('grid.downloadMissing') : t('tile.syncMissing')}</MenuItem>
        {!isVirtual && (
          <MenuItem tone="destructive" onSelected={() => {
            if (!armed) {
              removeArmed.current = true;
              setTimeout(() => { removeArmed.current = false; }, 4000);
              requestAnimationFrame(openMenu);
            } else { removeArmed.current = false; doTileRemove(); }
          }}>{armed ? t('grid.confirmRemove') : t('grid.removeDownloaded')}</MenuItem>
        )}
      </Menu>,
    );
  };

  // Distinguish tap (open) from hold (actions menu) on the A button. onButtonDown
  // starts the hold timer; onActivate (fires on release) opens only if the hold
  // didn't already trigger the menu. Repeats are ignored so the timer fires once.
  const holdTimer = useRef<any>(null);
  const held = useRef(false);
  const onBtnDown = (e: any) => {
    if (e?.detail?.button !== GamepadButton.OK || e?.detail?.is_repeat) return;
    held.current = false;
    clearTimeout(holdTimer.current);
    holdTimer.current = setTimeout(() => { held.current = true; openMenu(); }, 500);
  };
  const onActivate = () => {
    clearTimeout(holdTimer.current);
    if (held.current) { held.current = false; return; } // hold opened the menu
    onOpen(group);
  };

  // Kind badges match RomM's exact tokens: smart is the mdi-flash glyph
  // (MdFlash here) in the warm brand accent #e1a38d, virtual the cool
  // brand-primary #8b74e8, favorites --r-color-fav #ff4f6b. Icon-only on a
  // translucent dark chip so it stays readable over any cover, like RomM's
  // colored-on-dark kind badges.
  const badge = group.kind === 'smart' ? { icon: <MdFlashOn size={10} />, label: '', bg: 'rgba(16,16,20,0.65)', fg: '#e1a38d' }
    : group.kind === 'virtual' ? { label: t('tile.virtual'), bg: 'rgba(16,16,20,0.65)', fg: '#8b74e8' }
      : group.kind === 'favorite' ? { label: '★', bg: 'rgba(16,16,20,0.65)', fg: '#ff4f6b' }
        : null;
  // Terse footer labels — the long "Open · Hold: Actions" + "Sync collection"
  // pair wrapped the Deck's button legend onto two rows. The hold affordance
  // is already advertised by the tile's ⋯ HOLD chip.
  const selfRef = useRef<any>(null);
  const setRefs = (el: any) => {
    selfRef.current = el;
    if (typeof focusRef === 'function') focusRef(el);
    else if (focusRef) (focusRef as any).current = el;
  };
  return (
    <Focusable noFocusRing className="romm-ct-wrap" data-nav-id={`collection:${group.key}`}
      aria-label={`${group.label}, ${t('grid.games', { count: group.count })}`}
      {...({ focusable: focusable !== false } as any)}
      ref={setRefs}
      onClick={() => onOpen(group)}
      onActivate={onActivate}
      onButtonDown={onBtnDown}
      onOKActionDescription={t('tile.open')}
      onOptionsButton={toggleSync}
      onOptionsActionDescription={synced ? t('tile.syncOff') : t('tile.sync')}
      onFocus={() => { setFocused(true); _tileFocusScrub(selfRef.current, group.label); }} onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
      style={{ cursor: 'pointer', display: 'flex', flexDirection: 'column', gap: '8px' }}
    >
      <div className="romm-ct-cover" style={{
        position: 'relative', borderRadius: V2.radiusLg,
        transform: 'scale(1)', transition: 'transform 0.18s ease, box-shadow 0.18s ease',
        boxShadow: '0 2px 8px rgba(0,0,0,0.35)',
        ...V2Focus.tile(focused),
      }}>
        <CollectionMosaic covers={group.covers || []} />
        {/* Download ring + glyph while syncing — mirrors the game-cover affordance
            so a downloading collection reads the same as a downloading game. */}
        {syncing && (
          <>
            <div style={{
              position: 'absolute', inset: 0, borderRadius: V2.radiusLg,
              background: 'rgba(0,0,0,0.45)', pointerEvents: 'none', zIndex: 1,
            }} />
            <div style={{
              position: 'absolute', top: '50%', left: '50%', transform: 'translate(-50%,-50%)',
              zIndex: 2, ...roundBtn(44, 'emphasized'), boxShadow: '0 2px 10px rgba(0,0,0,0.55)',
            }}>
              <div style={{
                position: 'absolute', top: '50%', left: '50%',
                transform: 'translate(-50%,-50%)', pointerEvents: 'none',
              }}>
                <ProgressRing pct={syncPct} size={48} stroke={4} />
              </div>
              <FaDownload size={15} />
            </div>
          </>
        )}
        {/* Synced status dot — same green dot as downloaded games, placed
            top-right so it never collides with the kind badge (top-left).
            Hidden while the ring is showing. */}
        {synced && !syncing && (
          <div style={{
            position: 'absolute', top: '7px', right: '7px', zIndex: 2,
            width: '10px', height: '10px', borderRadius: '50%',
            background: V2.success, boxShadow: '0 0 0 2px rgba(0,0,0,0.45)',
          }} />
        )}
        {badge && (
          <span style={{
            position: 'absolute', top: '6px', left: '6px',
            fontSize: '9px', fontWeight: 800, letterSpacing: '0.04em',
            padding: '2px 7px', borderRadius: V2.radiusChip, color: badge.fg,
            background: badge.bg, boxShadow: '0 1px 3px rgba(0,0,0,0.5)',
            display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
          }}>{badge.icon ?? badge.label}</span>
        )}
        {/* Actions hint — a ⋯ chip on focus/hover signals the long-press (hold A)
            / right-click actions menu exists; also clickable for mouse users. */}
        {focused && !syncing && (
          <div
            onClick={(e: any) => { e.stopPropagation(); openMenu(); }}
            style={{
              position: 'absolute', bottom: '6px', right: '6px', zIndex: 3,
              display: 'flex', alignItems: 'center', gap: '4px',
              padding: '2px 6px', borderRadius: V2.radiusChip,
              background: 'rgba(0,0,0,0.62)', color: V2.fg,
              fontSize: '9px', fontWeight: 700, letterSpacing: '0.02em',
              boxShadow: '0 1px 3px rgba(0,0,0,0.5)', pointerEvents: 'auto',
            }}>
            <FaEllipsisH size={9} /><span>{t('tile.hold')}</span>
          </div>
        )}
      </div>
      <div>
        <div style={{
          fontSize: '12.5px', fontWeight: 600, color: focused ? V2.fg : V2.fg2,
          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
          transition: 'color 0.18s',
        }}>{group.label}</div>
        <div style={{ fontSize: '11px', color: V2.fgMuted }}>
          {group.count} {group.count === 1 ? 'game' : 'games'}
        </div>
      </div>
    </Focusable>
  );
});

// Platform tile — centered icon-led card (RomM PlatformTile): bg-elevated
// card, large icon on top, name + count, focus brand glow.
export const PlatformTile = memo(function PlatformTile({ group, onOpen, focusRef, focusable }: { group: LibGroup; onOpen: (g: LibGroup) => void; focusRef?: React.Ref<any>; focusable?: boolean }) {
  const [focused, setFocused] = useState(false);
  const selfRef = useRef<any>(null);
  const setRefs = (el: any) => {
    selfRef.current = el;
    if (typeof focusRef === 'function') focusRef(el);
    else if (focusRef) (focusRef as any).current = el;
  };

  // Re-read this one platform from RomM. The automatic check only reacts to a
  // platform's server count changing, which cannot see an add and a delete that
  // net out — and cannot be hurried by someone who already knows they just
  // added games here. This walks it unconditionally, in seconds, where a
  // library-wide refresh is minutes.
  const [resyncing, setResyncing] = useState(false);
  const doResync = async () => {
    if (resyncing) return;
    setResyncing(true);
    try {
      // slug when the group carries one (RomM's own identifier), else the
      // display key — resync_platform resolves either against /api/platforms.
      const res = await resyncPlatform(String(group.slug || group.key));
      if (res?.success) {
        toaster.toast({ title: t('tile.groupSynced', { name: group.label }), body: res.message || t('tile.noChanges') });
        libCacheDelete(`platform:${group.key}`);
        _broadcastLibRefresh();
      } else if (res?.busy) {
        toaster.toast({ title: t('lib.alreadyRefreshing'), body: t('lib.fetchInProgress') });
      } else {
        toaster.toast({ title: t('tile.syncFailed'), body: res?.message ?? t('common.unknownError') });
      }
    } catch (e) {
      toaster.toast({ title: t('tile.syncFailed'), body: String(e) });
    } finally {
      setResyncing(false);
    }
  };
  const openMenu = () => showModal(
    <PlatformActionsModal
      label={group.label} slug={group.slug || group.fs_slug || undefined}
      count={group.count} downloaded={group.downloaded ?? undefined}
      resyncing={resyncing} onSync={doResync} onOpen={() => onOpen(group)} />,
  );

  // Y opens this menu while the tile is focused — published to the page root,
  // which owns the button handler. Cleared on blur only if we are still the
  // current holder: focus moves as leave-then-enter on some transitions, and a
  // blind clear on blur would drop the tile that just took over.
  const openRef = useRef(openMenu);
  openRef.current = openMenu;
  const claimFocus = () => _setFocusedPlatform({ label: group.label, open: () => openRef.current() });
  const releaseFocus = () => { if (_focusedPlatform?.label === group.label) _setFocusedPlatform(null); };
  useEffect(() => releaseFocus, []);

  // Hold A as well, exactly as CollectionTile does it — the grid already
  // teaches that idiom, and it comes with the ⋯ chip that advertises itself.
  const holdTimer = useRef<any>(null);
  const held = useRef(false);
  const onBtnDown = (e: any) => {
    if (e?.detail?.button !== GamepadButton.OK || e?.detail?.is_repeat) return;
    held.current = false;
    clearTimeout(holdTimer.current);
    holdTimer.current = setTimeout(() => { held.current = true; openMenu(); }, 500);
  };
  const onActivate = () => {
    clearTimeout(holdTimer.current);
    if (held.current) { held.current = false; return; } // hold opened the menu
    onOpen(group);
  };
  useEffect(() => () => clearTimeout(holdTimer.current), []);

  return (
    <Focusable noFocusRing className="romm-ptile-wrap" data-nav-id={`platform:${group.key}`}
      aria-label={`${group.label}, ${t('grid.games', { count: group.count })}`}
      {...({ focusable: focusable !== false } as any)}
      ref={setRefs}
      onActivate={onActivate} onClick={() => onOpen(group)}
      onButtonDown={onBtnDown}
      onOKActionDescription={t('tile.open')}
      onContextMenu={(e: any) => { e.preventDefault(); e.stopPropagation(); openMenu(); }}
      onFocus={() => { setFocused(true); claimFocus(); _tileFocusScrub(selfRef.current, group.label); }}
      onBlur={() => { setFocused(false); releaseFocus(); }}
      onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
      style={{ cursor: 'pointer' }}
    >
      {/* Visuals live on this inner wrapper — NOT the Focusable itself — so the
          gamepad-focusable box carries no ring of its own (Steam otherwise draws
          a faint default outline over our brand ring). Mirrors GameTile. The
          focused look is ALSO expressed as CSS :focus-within (romm-ptile-*
          classes, see V2_ROW_STYLE) so a forced gamepad focus that skips React's
          onFocus still highlights. */}
      <div className="romm-ptile-v" style={{
        display: 'flex', flexDirection: 'column', alignItems: 'center',
        gap: '12px', padding: '24px 16px 18px',
        background: focused ? V2.surface : 'rgba(255,255,255,0.045)',
        border: `1px solid ${focused ? V2.brand : V2.border}`, borderRadius: V2.radiusCard,
        transform: 'scale(1)',
        transition: 'background 0.15s, border-color 0.15s, transform 0.15s, box-shadow 0.15s',
        ...V2Focus.tile(focused),
        position: 'relative',
      }}>
        {/* Same ⋯ HOLD chip CollectionTile uses, so the actions affordance
            reads identically on both grids — and is clickable for mouse users
            on the desktop shell. */}
        {focused && (
          <div
            onClick={(e: any) => { e.stopPropagation(); openMenu(); }}
            style={{
              position: 'absolute', bottom: '6px', right: '6px', zIndex: 3,
              display: 'flex', alignItems: 'center', gap: '4px',
              padding: '2px 6px', borderRadius: V2.radiusChip,
              background: 'rgba(0,0,0,0.62)', color: V2.fg,
              fontSize: '9px', fontWeight: 700, letterSpacing: '0.02em',
              boxShadow: '0 1px 3px rgba(0,0,0,0.5)', pointerEvents: 'auto',
            }}>
            <FaEllipsisH size={9} /><span>{resyncing ? t('tile.syncingChip') : t('tile.hold')}</span>
          </div>
        )}
        <div className="romm-ptile-ic" style={{
          width: '72px', height: '72px', display: 'grid', placeItems: 'center',
          color: focused ? V2.brandHover : V2.fg2, opacity: focused ? 1 : 0.9,
          transition: 'color 0.15s',
        }}>
          <PlatformIcon slug={group.slug} fsSlug={group.fs_slug} size={72} />
        </div>
        {/* Fixed two-line box (clamped) so a long name can't make its tile
            taller than its row siblings — every tile ends up the same height
            regardless of label length. */}
        <div className="romm-ptile-lb" style={{
          fontSize: '12px', fontWeight: 600, textAlign: 'center', lineHeight: 1.35,
          color: focused ? V2.fg : V2.fg2,
          height: '2.7em', display: '-webkit-box', WebkitLineClamp: 2,
          WebkitBoxOrient: 'vertical', overflow: 'hidden',
        }}>
          {group.label}
        </div>
        <div style={{ fontSize: '11px', color: V2.fgMuted }}>
          {group.count} {group.count === 1 ? 'game' : 'games'}
          {group.downloaded != null && group.downloaded > 0 && (
            <span style={{ color: V2.success }}>{`  ·  ${group.downloaded} ↓`}</span>
          )}
        </div>
      </div>
    </Focusable>
  );
});

// Small count tag — RomM RTag x-small used in CardRow headers.
export function Tag({ children }: { children: any }) {
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      minWidth: '18px', height: '18px', padding: '0 6px', borderRadius: V2.radiusChip,
      background: V2.surface, border: `1px solid ${V2.border}`,
      fontSize: '11px', fontWeight: 700, color: V2.fg2, fontVariantNumeric: 'tabular-nums',
    }}>{children}</span>
  );
}

// Row glide shared by every host. Steam's Big Picture reveals a focused tile
// with scrollIntoView({inline:'nearest'}): the row sits still until focus hits
// the edge, then each press runs its own ease, so a held D-pad crawls behind
// the focus and lands in one late swoop. Desktop centres the tile with a
// critically damped spring that keeps its velocity when retargeted. Tiles in a
// CardRow get that same spring here; vertical reveal still goes to the host.
type Spring = { target: number; pos: number; vel: number; last: number; raf: number };
type Axis = 'scrollLeft' | 'scrollTop';
const _springs: Record<Axis, WeakMap<HTMLElement, Spring>> = { scrollLeft: new WeakMap(), scrollTop: new WeakMap() };
const _rowSprings = _springs.scrollLeft;
const ROW_OMEGA = 22; // rad/s — settles in ~250ms, matching desktop

// Critically damped spring on one scroll axis. Retargeting a running spring
// only moves its target, so repeated presses keep the velocity instead of
// restarting an ease. Writes the scroll position directly each frame: nothing
// else on the page can cancel it, unlike a native smooth scroll.
function springTo(sc: HTMLElement, axis: Axis, target: number, onDone?: () => void) {
  const map = _springs[axis];
  const cur = map.get(sc);
  if (cur) { cur.target = target; return; }
  if (Math.abs(sc[axis] - target) < 0.5) { onDone?.(); return; }
  const a: Spring = { target, pos: sc[axis], vel: 0, last: performance.now(), raf: 0 };
  map.set(sc, a);
  const frame = (now: number) => {
    if (map.get(sc) !== a) return;
    const dt = Math.min(0.064, (now - a.last) / 1000); a.last = now;
    const x = a.pos - a.target, k = ROW_OMEGA, e = Math.exp(-k * dt), c = a.vel + k * x;
    a.pos = a.target + (x + c * dt) * e;
    a.vel = (c - k * (x + c * dt)) * e;
    if (Math.abs(a.pos - a.target) < 0.5 && Math.abs(a.vel) < 5) { sc[axis] = a.target; map.delete(sc); onDone?.(); return; }
    sc[axis] = a.pos;
    a.raf = requestAnimationFrame(frame);
  };
  a.raf = requestAnimationFrame(frame);
}

function cancelSpring(sc: HTMLElement | null, axis: Axis) {
  const a = sc && _springs[axis].get(sc);
  if (a) { cancelAnimationFrame(a.raf); _springs[axis].delete(sc!); }
}

// `center`: focus moved along the row. Otherwise (focus arrived from another
// row) only bring the tile into view, as desktop does, so the row doesn't jump.
function glideRowTo(row: HTMLElement, el: HTMLElement, center: boolean, onDone?: () => void) {
  const rr = row.getBoundingClientRect(), r = el.getBoundingClientRect();
  const cur = _rowSprings.get(row);
  const base = cur ? cur.target : row.scrollLeft; // judge against where it's heading
  const left = r.left - rr.left + row.scrollLeft;
  const max = row.scrollWidth - row.clientWidth;
  const pad = 28; // the track's scroll-padding-inline
  let want: number;
  if (center) want = left + r.width / 2 - row.clientWidth / 2;
  else if (left - pad < base) want = left - pad;
  else if (left + r.width + pad > base + row.clientWidth) want = left + r.width + pad - row.clientWidth;
  else return;
  springTo(row, 'scrollLeft', Math.max(0, Math.min(max, want)), onDone);
}

// Touch, wheel or mouse took the row: stop gliding. Listening for input
// instead of reading scrollLeft back each frame avoids a forced layout per
// frame while the focused tile's style is still settling.
function cancelRowGlide(row: HTMLElement | null) { cancelSpring(row, 'scrollLeft'); }

// The page scroller a row sits in.
function pageScroller(row: HTMLElement): HTMLElement | null {
  for (let p = row.parentElement; p; p = p.parentElement) {
    const oy = getComputedStyle(p).overflowY;
    if ((oy === 'auto' || oy === 'scroll') && p.scrollHeight > p.clientHeight + 1) return p;
  }
  return null;
}

// Vertical reveal of a row, block:'nearest' judged against where the page is
// heading. Steam asks for this with a native smooth scroll, but the focus
// change that comes with it cancels that scroll before its first frame, so a
// slow Up/Down left the new row off screen (fast presses got an instant
// scroll and looked fine). Desktop springs the page itself; so do we.
const _pageInputHooked = new WeakSet<HTMLElement>();
function revealRow(row: HTMLElement, el: HTMLElement) {
  const sc = pageScroller(row);
  if (!sc) return;
  if (!_pageInputHooked.has(sc)) {
    _pageInputHooked.add(sc);
    const stop = () => cancelSpring(sc, 'scrollTop');
    for (const ev of ['wheel', 'touchstart', 'pointerdown']) sc.addEventListener(ev, stop, { passive: true });
  }
  const cs = getComputedStyle(sc);
  const padTop = parseFloat(cs.scrollPaddingTop) || 0, padBot = parseFloat(cs.scrollPaddingBottom) || 0;
  // The focused cover plus room for its focus glow, not the whole track: the
  // track's glow padding made Home's first row overhang a Deck's screen by a
  // few px, so focusing it scrolled the page 4px, and every tab (they share
  // the scroller) then sat at a different offset — the banners above jumped.
  const GLOW = 16;
  const sr = sc.getBoundingClientRect(), r = el.getBoundingClientRect();
  const top = r.top - GLOW - sr.top + sc.scrollTop, bottom = top + r.height + 2 * GLOW;
  const cur = _springs.scrollTop.get(sc);
  const base = cur ? cur.target : sc.scrollTop;
  let target = base;
  if (top - padTop < base) target = top - padTop;
  else if (bottom + padBot > base + sc.clientHeight) target = Math.min(top - padTop, bottom + padBot - sc.clientHeight);
  // A cover that is fully on screen with the page at the top keeps the page
  // there. The glow + bottom padding above can still ask for a few px on a
  // short screen (RG556: a wrapped two-line banner made it ~20), and that
  // slid the banners under the sticky nav bar for nothing. 42 = Steam's
  // footer legend, which overlays the scroller's bottom.
  const coverBottomAtTop = r.bottom - sr.top + sc.scrollTop;
  if (target > 0 && coverBottomAtTop + 42 <= sc.clientHeight) target = 0;
  target = Math.max(0, Math.min(sc.scrollHeight - sc.clientHeight, target));
  if (target !== base || cur) springTo(sc, 'scrollTop', target);
}

// Route the host's scrollIntoView on a row tile to our own reveal: vertical
// for the row in the page, horizontal (the onFocus glide) along the track.
// Instance property, so nothing outside CardRow is touched.
const _rowPatched = new WeakSet<HTMLElement>();
function claimRowScroll(row: HTMLElement, el: HTMLElement) {
  if (_rowPatched.has(el)) return;
  _rowPatched.add(el);
  el.scrollIntoView = () => revealRow(row, el);
}

// CardRow — RomM v2 Home section: header (icon + title + count) over a
// horizontal-scroll track. Gamepad focus scrolls the track natively; the
// gradient chevron arrows (RomM style) appear only when the track overflows
// in that direction, signaling "more to the right".
export function CardRow({ icon, title, count, onNearEnd, children }:
  { icon: any; title: string; count?: number; onNearEnd?: () => void; children: any }) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [canLeft, setCanLeft] = useState(false);
  const [canRight, setCanRight] = useState(false);

  const update = () => {
    const el = trackRef.current;
    if (!el) return;
    setCanLeft(el.scrollLeft > 8);
    setCanRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 8);
    // Windowed rows mount more tiles once a touch/mouse scroll nears the end.
    // clientWidth is 0 while the panel is hidden (display:none), where 0 >= 0
    // would read as "at the end" and grow the row to everything.
    if (onNearEnd && el.clientWidth > 0 && el.scrollLeft + 2 * el.clientWidth >= el.scrollWidth) onNearEnd();
  };
  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    requestAnimationFrame(update);
    const ro = new ResizeObserver(update);
    ro.observe(el);
    for (const c of Array.from(el.children)) ro.observe(c as Element);
    return () => ro.disconnect();
  }, [children]);
  const scroll = (dir: -1 | 1) => {
    const el = trackRef.current;
    if (!el) return;
    el.scrollBy({ left: dir * el.clientWidth * 0.8, behavior: 'smooth' });
  };

  // Arrows are always mounted and fade in/out (opacity + slide) with the
  // overflow state so they don't pop; hidden ones drop pointer events.
  const arrow = (dir: -1 | 1, show: boolean): any => ({
    position: 'absolute', top: '50%', zIndex: 10,
    [dir < 0 ? 'left' : 'right']: '8px',
    width: '36px', height: '36px', borderRadius: '50%',
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    cursor: show ? 'pointer' : 'default', pointerEvents: show ? 'auto' : 'none',
    background: 'rgba(0,0,0,0.4)', color: V2.fg2, border: `1px solid ${V2.border}`,
    backdropFilter: 'blur(10px)', WebkitBackdropFilter: 'blur(10px)',
    boxShadow: '0 2px 10px rgba(0,0,0,0.4)',
    opacity: show ? 1 : 0,
    transform: `translateY(-50%) translateX(${show ? '0' : `${dir < 0 ? -6 : 6}px`})`,
    transition: 'opacity 0.2s ease, transform 0.2s ease',
  });

  return (
    // A named group: a screen reader says the title on entering the row, and
    // not again for each tile in it.
    <section role="group" aria-label={title} style={{ marginBottom: '22px' }}>
      <header style={{
        display: 'flex', alignItems: 'center', gap: '10px',
        padding: '0 16px', marginBottom: '12px', color: V2.fg2,
      }}>
        <span style={{ opacity: 0.6, display: 'inline-flex', alignItems: 'center' }}>{icon}</span>
        <h2 style={{ fontSize: '14.5px', fontWeight: 600, letterSpacing: '0.01em', lineHeight: 1.2, margin: 0 }}>{title}</h2>
        {count != null && <Tag>{count}</Tag>}
      </header>
      <div style={{ position: 'relative' }}>
        <div style={arrow(-1, canLeft)} onClick={() => canLeft && scroll(-1)}><FaChevronLeft size={15} /></div>
        <div style={arrow(1, canRight)} onClick={() => canRight && scroll(1)}><FaChevronRight size={15} /></div>
        {/* Top/bottom padding gives the focus scale + glow room so the
            scroll container (overflow-x:auto clips y too) doesn't crop the
            top of hovered covers. Matches RomM's 16/20 track padding. */}
        <div
          ref={trackRef}
          // Mid-glide every frame fires a scroll; re-measuring the track for the
          // arrows then forced a layout per frame (~8ms each on a Deck). The
          // glide refreshes them once it lands.
          onScroll={() => { if (!trackRef.current || !_rowSprings.has(trackRef.current)) update(); }}
          onTouchStart={() => cancelRowGlide(trackRef.current)}
          onWheel={() => cancelRowGlide(trackRef.current)}
          onPointerDown={() => cancelRowGlide(trackRef.current)}
          onFocus={(e) => {
            const row = trackRef.current, el = e.target as HTMLElement;
            if (host.capabilities.rowScroll || !row || el === row) return;
            claimRowScroll(row, el);
            const from = e.relatedTarget as Node | null;
            glideRowTo(row, el, !!from && row.contains(from), update);
          }}
          className="romm-cardrow-track"
          // Steam scrolls a focused tile only until it touches the track's
          // edge, cropping its focus scale and glow (the first tile once the
          // row has shifted, the last always). The padding keeps the
          // track's own 16px gutter plus room for the glow in view.
          style={{ overflowX: 'auto', overflowY: 'visible', scrollPaddingInline: '28px' }}
        >
          <Focusable noFocusRing flow-children="horizontal" {...NAV_MAINTAIN_X} style={{ display: 'flex', gap: '12px', padding: '24px 16px 28px',
            // Grow with the tiles: a block child is only as wide as the track, so the
            // tiles overflow it and its right padding never counts as scrollable
            // room, leaving the last tile flush against the edge.
            width: 'max-content', minWidth: '100%' }}>
            {children}
          </Focusable>
        </div>
      </div>
    </section>
  );
}

// Live game tiles by rom_id, and the rom_id of the last game launched. Coming
// back from a session, restoring focus to the FIRST tile lost the user's place
// — on a long list the game they just played could be scrolled far off screen.
// Aiming at the tile they launched keeps the selection where they left it.
// A plain Map (not WeakMap): the value IS the key's only strong ref here, and
// entries are removed on unmount.
export const _tileElsByRomId = new Map<number, Set<any>>();

// The game's tile that can take focus now. Hidden panels stay mounted
// (display:none), so a tile can be connected and still impossible to focus;
// keeping one entry per game used to hand back whichever copy registered
// last — often Home's hidden one — and focus fell back to the first tile.
export function tileElFor(romId: number | null | undefined): any {
  if (romId == null) return null;
  for (const el of _tileElsByRomId.get(romId) || [])
    if (el.isConnected && el.offsetParent !== null) return el;
  return null;
}

// Last known value of the resume-from-state preference. Persisted, because the
// Home row has to decide how to draw itself on the FIRST frame: read from the
// backend it arrives a round-trip late, and the row visibly re-lays-itself out
// from box art to state screenshots every time Home opens.
export const _LS_RESUME_PREF = 'romm:resumestates:v1';

export let _resumeStatesPref = (() => {
  try { return _lsAvail && localStorage.getItem(_LS_RESUME_PREF) === '1'; }
  catch { return false; }
})();

export function _setResumeStatesPref(v: boolean) {
  _resumeStatesPref = v;
  try { if (_lsAvail) localStorage.setItem(_LS_RESUME_PREF, v ? '1' : '0'); } catch { }
}

// Save-state screenshots for the Continue playing row, rom_id → data URI (null
// = this game has no state picture). Module-level so returning to Home repaints
// from memory instead of re-asking, and shared by every mount of the row.
export const _stateThumbs = new Map<number, string | null>();

export let _stateThumbsInflight: Promise<void> | null = null;

// Fetches every missing thumbnail in ONE backend call. Per-tile calls turned a
// 15-card row into 15 websocket round-trips, each of which could fall through
// to its own RomM request; batched, the backend overlaps the misses on a thread
// pool and answers once. Resolves when the map has been filled.
// A play session creates or replaces save states, and "this game has no state"
// is cached as null just as firmly as a picture — so after playing, the row
// would keep showing box art until the next app start. Drop the lot; the row's
// own effect refetches, and a Continue-playing-sized batch is one call.
export const _stateThumbListeners = new Set<() => void>();

export function invalidateStateThumbs() {
  _stateThumbs.clear();
  // Clearing alone isn't enough: the row refetches from an effect keyed on the
  // games it shows, and after a session those are usually the same games.
  _stateThumbListeners.forEach((l) => { try { l(); } catch { } });
}

export async function loadStateThumbs(romIds: number[], force = false): Promise<void> {
  const missing = romIds.filter((id) => !_stateThumbs.has(id));
  if (!missing.length) return;
  if (_stateThumbsInflight) await _stateThumbsInflight;
  const still = romIds.filter((id) => !_stateThumbs.has(id));
  if (!still.length) return;
  _stateThumbsInflight = (async () => {
    try {
      const r = await getStateThumbnails(still, force);
      const thumbs = r?.thumbs || {};
      // Absent keys are recorded as null too: the backend answered, and without
      // this the next visit would ask again for the same nothing.
      for (const id of still) _stateThumbs.set(id, thumbs[String(id)] ?? null);
    } catch {
      // Leave them unset so the next visit retries rather than caching a
      // failure as "no state".
    } finally {
      _stateThumbsInflight = null;
    }
  })();
  await _stateThumbsInflight;
}

// ── Multi-disc helpers (shared by the cover tile, the Play button and the
// Files tab) ────────────────────────────────────────────────────────────────
export type LocalDisc = { name: string; path: string; is_m3u: boolean; is_region?: boolean };

// Friendly label for a disc file: keep the "(Disc N)" tail when present, else
// fall back to the bare filename (sans extension).
export function discDisplayLabel(fname: string): string {
  const base = fname.replace(/\.[^.]+$/, '');
  const m = base.match(/\(dis[ck]\s*\d+[^)]*\)/i);
  return m ? m[0].replace(/[()]/g, '') : base;
}

// Friendly label for a regional variant file: surface the "(Region)" tag
// (e.g. "(Italy)", "(USA, Europe)") that RomM/No-Intro dumps carry, else the
// bare filename (sans extension).
export function regionDisplayLabel(fname: string): string {
  const base = fname.replace(/\.[^.]+$/, '');
  const m = base.match(/\(([^)]+)\)\s*$/);
  return m ? m[1] : base;
}

// Picker listing the bootable discs (V2 modal). The first item launches the
// .m3u playlist (in-game disc swap) when present, else disc 1. `last` is the
// remembered disc (what a plain Play resumes) and is checkmarked. Choosing the
// playlist persists the .m3u name so a later plain Play resumes the playlist.
export function openDiscPicker(romId: number, gameName: string, discs: LocalDisc[],
  last?: string, setBusy?: (b: any) => void, onLaunched?: () => void) {
  // A regional multi-file ROM has no playlist — every entry is a standalone
  // region. Present it as a region picker (no "all discs" default).
  const isRegion = discs.length > 0 && discs.every((d) => d.is_region);
  if (isRegion) {
    // Default to the remembered region, else the first one.
    const activeName = (last && discs.some((d) => d.name === last)) ? last : discs[0]?.name;
    showModal(
      <PickerModal title={t('tile.selectRegion')} items={discs.map((d) => ({
        key: d.name, label: regionDisplayLabel(d.name), active: d.name === activeName,
        onSelect: () => runLaunch(romId, gameName, d.name, regionDisplayLabel(d.name), setBusy, onLaunched),
      }))} />
    );
    return;
  }
  const m3u = discs.find((d) => d.is_m3u);
  const pickable = discs.filter((d) => !d.is_m3u);
  // The playlist is the active default when it is the remembered choice, or when
  // nothing is remembered yet (the implicit first-launch default).
  const m3uActive = !!m3u && (last === m3u.name || !last);
  showModal(
    <PickerModal title={t('kit.selectDisc')} items={[
      {
        key: '__all__', label: m3u ? t('tile.playAllDiscs') : t('tile.playDiscOne'),
        active: m3uActive,
        onSelect: () => runLaunch(romId, gameName, m3u ? m3u.name : null,
          m3u ? t('discs.all') : undefined, setBusy, onLaunched),
      },
      ...pickable.map((d) => ({
        key: d.name, label: discDisplayLabel(d.name), active: last === d.name,
        onSelect: () => runLaunch(romId, gameName, d.name, discDisplayLabel(d.name), setBusy, onLaunched),
      })),
    ]} />
  );
}
